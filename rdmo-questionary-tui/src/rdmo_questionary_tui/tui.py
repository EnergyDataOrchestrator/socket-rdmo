"""Textual terminal UI for managing the EDO questionaries on a running RDMO.

Task T03-S01 (variant list + add/remove), T03-S02 (preview-before-add) and
CF1-015-T04 (DOI drop-in with feasibility + project creation).

The app is a thin layer over :mod:`rdmo_bridge` + :mod:`orm_ops`: it shows the
three variants with their current installed state, lets the datasteward **add**
or **remove** one, and shows a scrollable **preview** of a variant (parsed from
the source XML in the outer env, so no RDMO is needed for that view).

Key bindings:
``Enter``   add the selected variant
``r``       remove the selected variant (with a confirmation dialog)
``p``       preview the selected variant
``d``       DOI drop-in screen — add a project from a DOI (FEAT-013)
``t``       transformation registry — discovered linkml-map specs (FEAT-015)
``c``       round-trip crate browser — verify recorded round trips (FEAT-018)
``s``       seed the shared test project (idempotent, by title)
``x``       exporter management — install/de-register detected
            ``*-exporter`` plugins
``f5``      refresh installed state
``q``       quit  (:class:`~textual.binding.Binding`)
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll, Container, Vertical
from textual.screen import ModalScreen, Screen
from textual.css.query import NoMatches
from textual.widgets.option_list import Option
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    Markdown,
    OptionList,
    RadioButton,
    RadioSet,
    Static,
    TextArea,
)

from . import exporters, orm_ops, preview
from .creation import create_project
from .doi_plan import DEFAULT_DOI
from .dropin import DropinResult, run_feasibility
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
from .roundtrip_crate import VerifyResult, discover_crates, read_crate, verify_crate
from .transform_registry import DiscoveryResult, default_roots, discover
from .transform_scaffold import (
    SchemaDiscovery,
    SchemaInfo,
    ScaffoldError,
    default_schema_dirs,
    discover_schemas,
    scaffold_transformation,
    validate_spec,
)
from .variants import all_variants, QuestionaryVariant, get_variant


def _parse_inspect(stdout: str) -> dict:
    marker = "RESULT "
    for line in stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    return {}


# --------------------------------------------------------------------------- #
# preview view source (pure, from the XML — no RDMO needed; each variant is
# self-contained in pigeon-questionary/<key>/xml)
# --------------------------------------------------------------------------- #


class PreviewScreen(Screen):
    """Full-screen, scrollable preview of a variant's structure."""

    BINDINGS = [
        Binding("escape", "app.pop_screen", "Back"),
        Binding("q", "app.pop_screen", "Back"),
    ]

    def __init__(self, variant: QuestionaryVariant, **kwargs):
        super().__init__(**kwargs)
        self.variant = variant

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield VerticalScroll(id="preview-scroll")
        yield Footer()

    def on_mount(self) -> None:
        scroll = self.query_one("#preview-scroll", VerticalScroll)
        lines = [f"# {self.variant.label}\n"]
        lines.append(f"_{self.variant.description}_\n")
        for cat in preview.preview_variant(self.variant.xml_dir, self.variant.catalog_uris):
            lines.append(f"## Catalog: {cat['title']}\n")
            for s in cat["sections"]:
                lines.append(f"### Section: {s['title']}\n")
                for p in s["pages"]:
                    lines.append(f"**Page: {p['title']}**  \n\n")
                    for q in p.get("questions", []):
                        lines.append(_question_md(q))
                    for qs in p.get("questionsets", []):
                        _questionset_md(lines, qs, level=1)
        scroll.mount(Markdown("".join(lines)))


def _questionset_md(lines: list[str], qs: dict, level: int) -> None:
    """Append a questionset (and its nested questionsets) as markdown lines."""
    tag = " (repeatable)" if qs.get("is_collection") else ""
    lines.append(f"{'#' * (4 + level)} Questionset{tag}: {qs.get('title')} → {qs.get('attribute')}\n\n")
    for q in qs.get("questions", []):
        lines.append(_question_md(q))
    for nested in qs.get("questionsets", []):
        _questionset_md(lines, nested, level=level + 1)


def _question_md(q: dict) -> str:
    text = q.get("text") or q.get("uri", "")
    attr = q.get("attribute") or ""
    opts = q.get("options") or []
    extra = f"  \n  options: {', '.join(opts)}" if opts else ""
    if q.get("is_optional") is False:
        marker = " **(required)**"
    elif q.get("is_optional") is True:
        marker = " *(optional)*"
    else:
        marker = ""
    return f"- `{q.get('widget_type','')}` {text}{marker}  \n  attribute: `{attr}`{extra}\n\n"


# --------------------------------------------------------------------------- #
# confirmation dialog for destructive remove
# --------------------------------------------------------------------------- #
class ConfirmScreen(ModalScreen[bool]):
    """Ask before a destructive action (message-driven, reusable)."""

    BINDINGS = [
        Binding("y", "confirm(True)", "Yes"),
        Binding("n", "confirm(False)", "No", show=False),
        Binding("escape", "confirm(False)", "No", show=False),
    ]

    def __init__(self, message: str, **kwargs):
        super().__init__(**kwargs)
        self.message = message

    def compose(self) -> ComposeResult:
        yield Container(
            Label(self.message, id="confirm-label"),
            Button("Yes", variant="error", id="yes"),
            Button("Cancel", variant="primary", id="no"),
            id="confirm-dialog",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_confirm(self, value: bool) -> None:
        self.dismiss(value)


# --------------------------------------------------------------------------- #
# exporter management screen (FEAT-011 slice — auto-detected *-exporter)
# --------------------------------------------------------------------------- #
class ExportersScreen(Screen):
    """List the detected ``*-exporter`` packages and (de)register them.

    Install state is read from the instance's config files — the screen never
    relies on the running instance's database state.  Install runs the uv
    editable install + settings/urls wiring in a thread (blocking subprocess);
    remove asks for confirmation first.
    """

    BINDINGS = [
        Binding("escape", "app.pop_screen", "Back"),
        Binding("q", "app.pop_screen", "Back"),
        Binding("enter", "install_selected", "Install"),
        Binding("r", "remove_selected", "Remove"),
        Binding("f5", "scan", "Refresh"),
    ]

    def __init__(self, rdmo_app: Path, dry_run: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.rdmo_app = rdmo_app
        self.dry_run = dry_run
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static(id="exporters-status"),
            DataTable(id="exporters-table", zebra_stripes=True),
            id="exporters-body",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#exporters-table", DataTable).add_columns(
            "Exporter", "Package", "Installed")
        self.refresh_rows()

    def _selected_key(self) -> str | None:
        table = self.query_one("#exporters-table", DataTable)
        coord = table.cursor_coordinate
        if not table.is_valid_coordinate(coord):
            return None
        row_key = table.coordinate_to_cell_key(coord).row_key
        return table.get_row(row_key)[1] if row_key is not None else None

    def refresh_rows(self) -> None:
        table = self.query_one("#exporters-table", DataTable)
        table.clear()
        specs = exporters.discover_exporters()
        if not specs:
            self.query_one("#exporters-status", Static).update(
                "no *-exporter packages detected under "
                + str(exporters.EXPORTER_ROOT))
            return
        for spec in specs:
            installed = ("?" if self.dry_run
                         else "yes" if exporters.is_installed(spec, self.rdmo_app)
                         else "—")
            table.add_row(spec.key, spec.package, installed, key=spec.key)
        self.query_one("#exporters-status", Static).update(
            "Enter: install · r: remove · F5: refresh · escape: back "
            "(instance: " + str(self.rdmo_app) + ")")

    def action_scan(self) -> None:
        self.refresh_rows()

    async def action_install_selected(self) -> None:
        key = self._selected_key()
        if not key or self._busy:
            return
        spec = exporters.get_exporter(key)
        if self.dry_run:
            self.notify(f"[dry-run] would install {spec.key}")
            return
        self._busy = True
        self.query_one("#exporters-status", Static).update(
            f"Installing {spec.key} (uv editable install + wiring) …")
        try:
            summary = await asyncio.to_thread(
                exporters.install_exporter, spec, self.rdmo_app)
        except Exception as exc:  # noqa: BLE001 — surface any failure in the UI
            self.notify(f"Install failed: {exc}", severity="error")
        else:
            self.notify(summary, title=f"Installed {spec.key}",
                        severity="information")
        finally:
            self._busy = False
            self.refresh_rows()

    def action_remove_selected(self) -> None:
        key = self._selected_key()
        if not key or self._busy:
            return
        spec = exporters.get_exporter(key)
        if self.dry_run:
            self.notify(f"[dry-run] would remove {spec.key}")
            return
        screen = ConfirmScreen(
            f"De-register exporter '{spec.key}' from the RDMO instance?\n"
            "(the package stays installed in the env)")
        self.app.push_screen(
            screen,
            lambda confirmed: self._on_confirm_remove(spec, bool(confirmed)),
        )

    def _on_confirm_remove(self, spec, confirmed: bool) -> None:
        if not confirmed:
            return
        try:
            summary = exporters.remove_exporter(spec, self.rdmo_app)
        except (RuntimeError, OSError) as exc:
            self.notify(f"Remove failed: {exc}", severity="error")
            return
        self.notify(summary, title=f"Removed {spec.key}", severity="warning")
        self.refresh_rows()


# --------------------------------------------------------------------------- #
# DOI drop-in screen (FEAT-013 / CF1-015-T03-S02)
# --------------------------------------------------------------------------- #
class TransformsScreen(Screen):
    """Registry view: the linkml-map transformations the system recognises.

    Selectable exposure of the canonical transformation tree (FEAT-015):
    valid specs and — loudly — every broken one (``SpecError``). The
    highlighted spec can be opened in the editor (``e``, CF2-013-T02-S02);
    ``g`` scaffolds a new draft from a schema pair (CF2-013-T02-S01).
    """

    BINDINGS = [
        Binding("escape", "dismiss_screen", "Back"),
        Binding("g", "generate", "Generate draft"),
        Binding("e", "edit", "Edit spec"),
    ]

    def __init__(self, result: DiscoveryResult, roots: list[Path],
                 schemas: "SchemaDiscovery | None" = None,
                 schema_dirs: list[Path] | None = None, **kwargs):
        super().__init__(**kwargs)
        self.result = result
        self.roots = roots
        self.schemas = schemas
        self.schema_dirs = schema_dirs

    def compose(self) -> ComposeResult:
        items: list[ListItem] = []
        for spec in sorted(self.result.specs, key=lambda s: s.key):
            items.append(ListItem(Label(
                f"[b]{spec.key}[/b]  ({spec.class_count} classes)\n"
                f"  {spec.source_schema} -> {spec.target_schema}\n"
                f"  {spec.title}\n"
                f"  {spec.id}\n"
                f"  [dim]{spec.path}[/dim]"), name=str(spec.path)))
        for error in sorted(self.result.errors, key=lambda e: str(e.path)):
            items.append(ListItem(Label(
                f"[b red]ERROR[/b red] {error.path}\n"
                f"  {error.reason}"), name=str(error.path)))
        yield Header(show_clock=True)
        with Vertical(id="transforms-body"):
            yield Label("[b]Transformation registry[/b] — linkml-map specs "
                        "(g = generate draft, e = edit highlighted, "
                        "escape to go back)")
            for root in self.roots:
                yield Label(f"root: {root}")
            if not items:
                yield Label("no transformation specifications found — "
                            "drop a folder with map.linkml-map.yaml into a "
                            "root (see schema/transformations/README.md), or "
                            "press g to scaffold a draft")
            yield ListView(*items, id="spec-list")
        yield Footer()

    def _selected_spec_path(self) -> Path | None:
        """The path of the highlighted registry entry (spec or error)."""
        try:
            list_view = self.query_one("#spec-list", ListView)
        except NoMatches:
            return None
        item = list_view.highlighted_child
        if item is None or item.name is None:
            return None
        return Path(item.name)

    def action_dismiss_screen(self) -> None:
        self.dismiss()

    def action_generate(self) -> None:
        self.app.push_screen(TransformGenerateScreen(
            schemas=self.schemas, schema_dirs=self.schema_dirs,
            roots=self.roots))

    def action_edit(self) -> None:
        path = self._selected_spec_path()
        if path is None:
            self.notify("Nothing highlighted — move the cursor over a spec.",
                        severity="warning")
            return
        self.app.push_screen(TransformEditScreen(path))


# --------------------------------------------------------------------------- #
# round-trip crate browser (FEAT-018 / CF2-014-T02-S02)
# --------------------------------------------------------------------------- #
class CrateBrowserScreen(Screen):
    """Round-trip RO-Crate browser: list, evidence pane, guided re-run.

    Lists the crates under the crate home (``09_ROCrates/``), shows the
    recorded evidence of the highlighted crate (structural checks, parity
    verdict, recipe) and re-runs the recorded round trip from the crate
    alone (``v``) for the loud REPRODUCIBLE / NOT REPRODUCIBLE verdict
    ([[CF2-014-T02-S01]]). The verifier is injectable for headless tests —
    the same pattern as the connection injection in the questionary view.
    """

    BINDINGS = [
        Binding("escape", "dismiss_screen", "Back"),
        Binding("v", "verify", "Verify (re-run)"),
    ]

    def __init__(self, crate_home: Path,
                 verifier=None, **kwargs):
        super().__init__(**kwargs)
        self.crate_home = crate_home
        self._verifier = verifier or verify_crate
        self._last_result: VerifyResult | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="crate-body"):
            yield Label("[b]Round-trip crates[/b] — "
                        "(v = verify highlighted crate, escape to go back)")
            yield Label(f"crate home: {self.crate_home}")
            yield ListView(*self._crate_items(), id="crate-list")
            with VerticalScroll(id="crate-evidence"):
                yield Label("", id="crate-evidence-text")
            yield Label("", id="crate-status")
        yield Footer()

    def _crate_items(self) -> list[ListItem]:
        items: list[ListItem] = []
        for crate in discover_crates(self.crate_home):
            try:
                recipe = read_crate(crate).recipe
                summary = (f"{recipe['transformation']['key']} · "
                           f"{recipe['created_utc']} · "
                           f"{', '.join(recipe['engines'])}")
            except Exception as exc:  # loud: a broken crate stays visible
                summary = f"[b red]ERROR[/b red] {exc}"
            items.append(ListItem(
                Label(f"[b]{crate.name}[/b]\n  {summary}\n  [dim]{crate}[/dim]"),
                name=str(crate)))
        return items

    def on_mount(self) -> None:
        if not discover_crates(self.crate_home):
            self.query_one("#crate-status", Label).update(
                "no crates found — emit one with "
                "'rdmo-questionary-tui roundtrip-crate <spec> --seed <seed>'")
        else:
            self._show_evidence()

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        self._show_evidence()

    def _selected_crate(self) -> Path | None:
        try:
            list_view = self.query_one("#crate-list", ListView)
        except NoMatches:
            return None
        item = list_view.highlighted_child
        if item is None or item.name is None:
            return None
        return Path(item.name)

    def _show_evidence(self, extra: str | None = None) -> None:
        pane = self.query_one("#crate-evidence-text", Label)
        crate = self._selected_crate()
        if crate is None:
            pane.update("no crate highlighted")
            return
        try:
            data = read_crate(crate)
        except Exception as exc:
            pane.update(f"[b red]ERROR[/b red] {exc}")
            return
        recipe = data.recipe
        parity = data.recorded_evidence["parity"]
        structural = data.recorded_evidence["structural"]
        lines = [
            f"[b]{crate.name}[/b]  (recorded {recipe['created_utc']})",
            f"transformation: {recipe['transformation']['key']}",
            f"engines: {', '.join(recipe['engines'])}"
            f" · tools: {', '.join(f'{k} {v}' for k, v in recipe['tool_versions'].items())}",
            "structural: " + " · ".join(
                f"{engine} {checks['passed']}/{checks['total']}"
                for engine, checks in structural.items()),
            f"parity: [b]{parity['verdict']}[/b] "
            f"({parity['deviation_count']} deviation(s))",
        ]
        if extra:
            lines.append("")
            lines.append(extra)
        pane.update("\n".join(lines))

    def action_dismiss_screen(self) -> None:
        self.dismiss()

    def action_verify(self) -> None:
        crate = self._selected_crate()
        if crate is None:
            self.notify("Nothing highlighted — move the cursor over a crate.",
                        severity="warning")
            return
        self.query_one("#crate-status", Label).update(
            f"verifying {crate.name} … (re-running the recorded round trip "
            "from the crate alone)")
        try:
            result = self._verifier(crate)
        except Exception as exc:  # loud: CrateError taxonomy
            self.query_one("#crate-status", Label).update(
                f"[b red]ERROR[/b red] {exc}")
            return
        self._last_result = result
        self.query_one("#crate-status", Label).update(result.render())
        self._show_evidence()


class TransformGenerateScreen(Screen):
    """Scaffold a draft transformation from a schema pair (T02-S01).

    Pick source + target from the discovered LinkML schemas, generate a
    ``<source>__to__<target>/`` folder with a starter ``map.linkml-map.yaml``
    + provenance README in the chosen root — immediately discoverable.
    """

    BINDINGS = [Binding("escape", "dismiss_screen", "Back")]

    def __init__(self, schemas: "SchemaDiscovery | None" = None,
                 schema_dirs: list[Path] | None = None,
                 roots: list[Path] | None = None, **kwargs):
        super().__init__(**kwargs)
        self.discovery = schemas or SchemaDiscovery()
        self.schema_dirs = schema_dirs
        self.roots = roots or default_roots()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="generate-body"):
            yield Label("[b]Generate transformation draft[/b] — pick source "
                        "and target schema, then Generate")
            yield Label("[b]Source schema[/b]")
            yield OptionList(*self._schema_options(), id="source-list")
            yield Label("[b]Target schema[/b]")
            yield OptionList(*self._schema_options(), id="target-list")
            yield Button("Generate draft", id="generate-btn", variant="primary")
            yield Label(id="generate-status")
        yield Footer()

    def _schema_options(self) -> list[Option]:
        options = [Option(f"{s.label}  —  {s.path}") for s in self.discovery.schemas]
        if not options:
            options = [Option("(no schemas discovered)", disabled=True)]
        return options

    def on_mount(self) -> None:
        status = self.query_one("#generate-status", Label)
        if self.discovery.errors:
            status.update("[b red]schema discovery errors:[/b red]\n  "
                          + "\n  ".join(f"{e.path}: {e.reason}"
                                        for e in self.discovery.errors))
        elif not self.discovery.schemas:
            status.update("[b red]no LinkML schemas discovered[/b red] — "
                          "check the schema dirs (EDO_SCHEMA_DIRS)")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "generate-btn":
            return
        self._generate()

    def _selected(self, list_id: str) -> SchemaInfo | None:
        try:
            option_list = self.query_one(f"#{list_id}", OptionList)
        except NoMatches:
            return None
        index = option_list.highlighted
        if index is None or not self.discovery.schemas:
            return None
        return self.discovery.schemas[index]

    def _generate(self) -> None:
        status = self.query_one("#generate-status", Label)
        source = self._selected("source-list")
        target = self._selected("target-list")
        if source is None or target is None:
            status.update("[b red]pick BOTH a source and a target schema "
                          "first[/b red]")
            return
        root = self.roots[0] if self.roots else Path("transformations")
        try:
            result = scaffold_transformation(source, target, root)
        except ScaffoldError as exc:
            status.update(f"[b red]scaffold failed:[/b red] {exc}")
            return
        status.update(f"[b green]{result.render()}[/b green] — press escape, "
                      "then re-open the registry (t) to see it listed")

    def action_dismiss_screen(self) -> None:
        self.dismiss()


class TransformEditScreen(Screen):
    """Open + edit a spec with grammar-aware validation on save (T02-S02).

    ``ctrl+s`` validates BEFORE writing: an invalid spec never lands on
    disk — the loud ``SpecError``-style report names file + reason.
    """

    BINDINGS = [
        Binding("escape", "dismiss_screen", "Back"),
        Binding("ctrl+s", "save", "Save (validated)"),
    ]

    def __init__(self, path: Path, **kwargs):
        super().__init__(**kwargs)
        self.path = Path(path)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="edit-body"):
            yield Label(f"[b]Edit spec[/b] — {self.path} "
                        "(ctrl+s = validate + save, escape = back)")
            yield TextArea.code_editor(id="spec-editor")
            yield Label(id="edit-status")
        yield Footer()

    def on_mount(self) -> None:
        editor = self.query_one("#spec-editor", TextArea)
        try:
            editor.text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            self.query_one("#edit-status", Label).update(
                f"[b red]cannot read {self.path}: {exc}[/b red]")
            return
        # upfront kind + validity so the steward knows the baseline state
        validation = validate_spec(self.path)
        status = self.query_one("#edit-status", Label)
        status.update("[green]" + validation.render().replace("\n", "\n  ")
                      + "[/green]" if validation.ok else
                      "[b red]" + validation.render().replace("\n", "\n  ")
                      + "[/b red]")

    def action_save(self) -> None:
        editor = self.query_one("#spec-editor", TextArea)
        status = self.query_one("#edit-status", Label)
        # Write the new content, then re-validate AT THE REAL PATH: the
        # linkml-map engine re-discovers the spec by folder convention and
        # resolves its schema paths relative to the spec's location, so a
        # tmp copy cannot be validated. Single-writer screen: on failure the
        # previous content is restored, so an invalid spec never survives.
        try:
            previous = self.path.read_text(encoding="utf-8")
        except OSError:
            previous = None
        try:
            self.path.write_text(editor.text, encoding="utf-8")
        except OSError as exc:
            status.update(f"[b red]write failed: {exc}[/b red]")
            return
        validation = validate_spec(self.path)
        if not validation.ok:
            if previous is not None:
                self.path.write_text(previous, encoding="utf-8")
            status.update("[b red]SAVE REJECTED (previous content restored) — "
                          + validation.render().replace("\n", "\n  ")
                          + "[/b red]")
            return
        status.update("[b green]saved + validated: "
                      f"{validation.render()}[/b green]")

    def action_dismiss_screen(self) -> None:
        self.dismiss()


class DropinScreen(Screen):
    """Add a project from a DOI: pick an installed catalog, check the
    feasibility, review the report and create the project.

    The create button is only enabled for a FEASIBLE verdict; pressing it
    runs :func:`rdmo_questionary_tui.creation.create_project` in a worker
    (CF1-015-T04) — a duplicate title there is reported as an error with the
    CLI ``--force`` hint, the TUI never silently overwrites.
    """

    BINDINGS = [
        Binding("escape", "app.pop_screen", "Back"),
        Binding("q", "app.pop_screen", "Back"),
        Binding("c", "check", "Check feasibility"),
    ]

    def __init__(self, conn: RdmoConnection, variants: list[QuestionaryVariant],
                 **kwargs):
        super().__init__(**kwargs)
        self.conn = conn
        self.variants = variants
        self.result: DropinResult | None = None
        #: plain-text copies for tests / logging (the widgets are Textual state)
        self.status_text = ""
        self.report_text = ""

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Vertical(
            Label("Add a project from a DOI", id="dropin-title"),
            Input(value=DEFAULT_DOI, placeholder="DOI (e.g. 10.5445/IR/1000162908)",
                  id="doi-input"),
            RadioSet(*[f"{v.label} ({v.key})" for v in self.variants],
                     id="catalog-picker"),
            Button("Check feasibility", id="check", variant="primary"),
            Static("", id="dropin-status"),
            VerticalScroll(id="report-scroll"),
            Button("Create project", id="create", variant="success",
                   disabled=True),
            id="dropin-body",
        )
        yield Footer()

    # -- helpers -------------------------------------------------------------
    def _selected_variant(self) -> QuestionaryVariant:
        picker = self.query_one("#catalog-picker", RadioSet)
        buttons = list(picker.query(RadioButton))
        for index, button in enumerate(buttons):
            if button.value:
                return self.variants[index]
        return self.variants[0]

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status_text = text
        status = self.query_one("#dropin-status", Static)
        status.update(text)
        status.add_class("error") if error else status.remove_class("error")

    def _show_report(self, result: DropinResult) -> None:
        """Render a finished evaluation (pure UI — unit-testable)."""
        self.result = result
        self.report_text = result.render()
        scroll = self.query_one("#report-scroll", VerticalScroll)
        scroll.remove_children()
        # no id on the mounted report: remove_children is async, so re-rendering
        # with the same id would collide (DuplicateIds)
        scroll.mount(Static(self.report_text))
        self.query_one("#create", Button).disabled = not result.feasible
        verdict = "FEASIBLE" if result.feasible else "NOT FEASIBLE"
        self._set_status(
            f"{verdict} — {result.meta.get('title') or result.doi} "
            f"into '{result.variant.key}'")

    # -- feasibility worker (blocking fetch + subprocess off the UI loop) ----
    @work(group="dropin-feasibility")
    async def action_check(self) -> None:
        doi = self.query_one("#doi-input", Input).value.strip() or DEFAULT_DOI
        variant = self._selected_variant()
        check = self.query_one("#check", Button)
        check.disabled = True
        self._set_status(f"Fetching {doi} and evaluating against "
                         f"'{variant.key}' …")
        try:
            result = await asyncio.to_thread(
                run_feasibility, self.conn, doi, variant)
        except Exception as exc:  # noqa: BLE001 — surface any failure in the UI
            self._set_status(f"Error: {exc}", error=True)
            self.result = None
        else:
            self._show_report(result)
        finally:
            check.disabled = False

    # -- creation worker (blocking subprocess off the UI loop) ---------------
    @work(group="dropin-create")
    async def action_create(self) -> None:
        """Create the project for the last feasible evaluation."""
        if self.result is None or not self.result.feasible:
            return
        create = self.query_one("#create", Button)
        create.disabled = True
        self._set_status(f"Creating the project in "
                         f"'{self.result.variant.key}' …")
        try:
            created = await asyncio.to_thread(
                create_project, self.conn, self.result)
        except Exception as exc:  # noqa: BLE001 — surface any failure in the UI
            self._set_status(
                f"Error: {exc} (the CLI offers --force for duplicate titles)",
                error=True)
        else:
            self._set_status(
                f"Created project #{created.project_id} "
                f"({created.values} values) — XML: {created.xml_path}")
            self.notify(created.render(), title="Project created",
                        severity="information")
            self.result = None
            create.disabled = True
        finally:
            if self.result is not None:
                create.disabled = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "check":
            self.action_check()
        elif event.button.id == "create" and self.result is not None \
                and self.result.feasible:
            self.action_create()


# --------------------------------------------------------------------------- #
# main app
# --------------------------------------------------------------------------- #
class QuestionaryApp(App):
    """Textual app to add / remove / preview the EDO questionaries on RDMO."""

    TITLE = "EDO Questionary Manager"
    SUB_TITLE = "FEAT-010 · CF1-014 · Datasteward adapting RDMO"
    CSS = """
    #app-body { padding: 1; }
    #status  { height: 3; }
    #table   { height: 1fr; }
    DataTable { border: round $primary; }
    #confirm-dialog {
        padding: 2 4; width: 60; height: auto; border: thick $error;
        background: $surface;
        & Label { width: 1fr; margin-bottom: 2; }
        & Button { margin-right: 2; }
    }
    DropinScreen {
        #dropin-body { padding: 1 2; height: 1fr; }
        #dropin-title { margin-bottom: 1; }
        #doi-input { margin-bottom: 1; }
        #catalog-picker { margin-bottom: 1; border: round $primary; padding: 0 1; }
        #check { margin-bottom: 1; }
        #dropin-status { height: 3; color: $text-muted; }
        #dropin-status.error { color: $error; }
        #report-scroll { height: 1fr; border: round $primary; padding: 0 1; }
        #create { margin-top: 1; }
    }
    ExportersScreen {
        #exporters-body { padding: 1; }
        #exporters-status { height: 3; color: $text-muted; }
        #exporters-table { height: 1fr; }
        DataTable { border: round $primary; }
    }
    """
    BINDINGS = [
        Binding("enter", "add_selected", "Add"),
        Binding("r", "remove_selected", "Remove"),
        Binding("p", "preview_selected", "Preview"),
        Binding("d", "dropin", "Drop-in DOI"),
        Binding("t", "transforms", "Transforms"),
        Binding("c", "crates", "Crates"),
        Binding("s", "seed", "Seed project"),
        Binding("x", "exporters", "Exporters"),
        Binding("f5", "scan", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, rdmo_app: Path | None = None, dry_run: bool = False,
                 transform_roots: list[Path] | None = None,
                 crate_home: Path | None = None, **kwargs):
        super().__init__(**kwargs)
        self.dry_run = dry_run
        self.transform_roots = transform_roots
        self.crate_home = crate_home
        self._installed_state: dict[str, bool] = {}
        self.conn: RdmoConnection
        if dry_run:
            # Never touch a live instance.
            from .rdmo_bridge import FakeRdmoConnection

            self.conn = FakeRdmoConnection(stdout='RESULT {}')
        else:
            self.conn = HostRdmoConnection(rdmo_app=rdmo_app)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static(id="status"),
            DataTable(id="table", zebra_stripes=True),
            id="app-body",
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#table", DataTable)
        table.add_columns("Variant", "Key", "Installed")
        self._refresh_labels()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_add_selected()

    def action_scan(self) -> None:
        self._refresh_labels()

    def _selected_key(self) -> str | None:
        table = self.query_one("#table", DataTable)
        coord = table.cursor_coordinate
        if not table.is_valid_coordinate(coord):
            return None
        row_key = table.coordinate_to_cell_key(coord).row_key
        return table.get_row(row_key)[1] if row_key is not None else None

    def _installed(self, variant: QuestionaryVariant) -> bool:
        if self.dry_run:
            return False
        script = orm_ops.inspect_script(variant)
        state = _parse_inspect(run_in_host(self.conn, "inspect", script))
        # Installed means this variant's *own* catalog exists; sections are
        # shared across variants, so they cannot distinguish install state.
        return bool(state.get("catalogs"))

    def _refresh_labels(self) -> None:
        table = self.query_one("#table", DataTable)
        table.clear()
        for variant in all_variants():
            installed = self._installed(variant)
            # Snapshot for action_dropin: opening the drop-in screen must not
            # re-inspect every variant with one subprocess each.
            self._installed_state[variant.key] = installed
            table.add_row(
                variant.label, variant.key,
                "yes" if installed else "—",
                key=variant.key,
            )
        self.query_one("#status", Static).update(
            "Enter: add · r: remove · p: preview · d: drop-in DOI · "
            "t: transforms · c: crates · s: seed · x: exporters · F5: refresh · q: quit "
            "(instance: " + str(getattr(self.conn, "rdmo_app", "dry-run")) + ")"
        )

    def _do_add(self, variant: QuestionaryVariant) -> None:
        if self.dry_run:
            self.notify(f"[dry-run] would import {variant.key}")
            return
        script = orm_ops.import_script(variant)
        run_in_host(self.conn, "import", script)
        self.notify(f"Imported {variant.label}", severity="information")
        self._refresh_labels()

    def _do_remove(self, variant: QuestionaryVariant) -> None:
        if self.dry_run:
            self.notify(f"[dry-run] would remove {variant.key}")
            return
        script = orm_ops.remove_script(variant)
        run_in_host(self.conn, "remove", script)
        self.notify(f"Removed {variant.label}", severity="warning")
        self._refresh_labels()

    def action_add_selected(self) -> None:
        key = self._selected_key()
        if key:
            self._do_add(get_variant(key))

    def action_remove_selected(self) -> None:
        key = self._selected_key()
        if not key:
            return
        # Carry the variant on the screen itself (like PreviewScreen) and bind
        # it in the callback. We must NOT pass the variant as a third positional
        # arg to push_screen: that slot is Textual's ``wait_for_dismiss`` flag,
        # not a pass-through argument, and a truthy value makes push_screen
        # demand a worker and raise NoActiveWorker here. The dismissed screen
        # object survives the pop, so reading ``screen.variant`` here is safe.
        screen = ConfirmScreen(
            f"Remove '{get_variant(key).label}' from RDMO?")
        self.push_screen(
            screen,
            lambda confirmed: self._on_confirm_remove(get_variant(key), bool(confirmed)),
        )

    def _on_confirm_remove(self, variant: QuestionaryVariant, confirmed: bool) -> None:
        if confirmed:
            self._do_remove(variant)

    def action_preview_selected(self) -> None:
        key = self._selected_key()
        if key:
            self.push_screen(PreviewScreen(get_variant(key)))

    def action_transforms(self) -> None:
        """Open the transformation registry view (FEAT-015, CF2-013-T02)."""
        roots = self.transform_roots if self.transform_roots is not None \
            else default_roots()
        schema_dirs = default_schema_dirs()
        self.push_screen(TransformsScreen(
            discover(roots), roots,
            schemas=discover_schemas(schema_dirs), schema_dirs=schema_dirs))

    def action_crates(self) -> None:
        """Open the round-trip crate browser (FEAT-018, CF2-014-T02-S02)."""
        home = self.crate_home or Path("projecting_spaces/EDO/Artefacts/09_ROCrates")
        self.push_screen(CrateBrowserScreen(home))

    def _do_seed(self) -> None:
        """Ensure the shared seed project exists (idempotent, by title)."""
        if self.dry_run:
            self.notify("[dry-run] would seed the shared test project")
            return
        from .seed import seed_project

        try:
            result = seed_project(self.conn)
        except (RuntimeError, OSError, ValueError) as exc:
            self.notify(f"Seed failed: {exc}", severity="error")
            return
        self.notify(result.render(), severity="information")

    def action_seed(self) -> None:
        self._do_seed()

    def action_exporters(self) -> None:
        """Open the exporter management screen."""
        rdmo_app = getattr(self.conn, "rdmo_app", None) or Path("?")
        self.push_screen(ExportersScreen(rdmo_app, dry_run=self.dry_run))

    def action_dropin(self) -> None:
        """Open the DOI drop-in screen over the installed catalogs."""
        if self.dry_run:
            # No live instance to inspect: offer every variant so the screen
            # stays usable headless (tests / offline demos).
            variants = list(all_variants())
        elif self._installed_state:
            variants = [v for v in all_variants() if self._installed_state.get(v.key)]
        else:
            variants = [v for v in all_variants() if self._installed(v)]
        if not variants:
            self.notify(
                "No installed catalog to drop into — add one first (Enter).",
                severity="warning")
            return
        self.push_screen(DropinScreen(self.conn, variants))


def run_tui(rdmo_app: Path | None = None, dry_run: bool = False) -> int:
    QuestionaryApp(rdmo_app=rdmo_app, dry_run=dry_run).run()
    return 0
