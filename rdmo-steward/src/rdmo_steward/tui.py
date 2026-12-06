"""Textual terminal UI for managing the EDO questionaries on a running RDMO.

Task T03-S01 (variant list + add/remove), T03-S02 (preview-before-add) and
CF1-015-T04 (DOI drop-in with feasibility + project creation).

The app is a thin layer over :mod:`rdmo_bridge` + :mod:`orm_ops`: it shows the
variants with their current installed state and an **inline preview** of the
selected variant (parsed from the source XML in the outer env, so no RDMO is
needed for that view), lets the datasteward **add** or **remove** one, and
opens a full-screen, scrollable preview via ``p``.

Key bindings:
``Enter``   add the selected variant
``r``       remove the selected variant (with a confirmation dialog)
``p``       full-screen preview of the selected variant
``d``       DOI drop-in screen — add a project from a DOI (FEAT-013)
``t``       transformation registry — discovered linkml-map specs (FEAT-015)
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
from textual.containers import Horizontal, VerticalScroll, Container, Vertical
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
from textual.widget import Widget
from rich.text import Text

from . import exporters, orm_ops, preview
from .creation import create_project
from .doi_plan import DEFAULT_DOI
from .dropin import DropinResult, run_feasibility
from .mapping_inspector import (
    MappingInspectorError,
    MappingStep,
    inspect_spec,
    prefill_answers,
)
from .pattern_catalogue import (
    CATEGORIES,
    PatternCatalogueError,
    PatternSpec,
    by_category,
    load_catalogue,
)
from .pattern_interview import (
    CLASS_FIELD_SIDE,
    PatternInterviewError,
    SchemaIndex,
    SpecFragment,
    apply_pattern,
    apply_pattern_replace,
    class_options,
    derive_defaults,
    derived_classes,
    emit_fragment,
    index_schema,
    interview_for,
    tag_step_validated,
    validate_answers,
)
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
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
from .transformation_preview import TransformationPreviewError, build_preview
from .variants import all_variants, QuestionaryVariant, get_variant


def _parse_inspect(stdout: str) -> dict:
    marker = "RESULT "
    for line in stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker):])
    return {}


# --------------------------------------------------------------------------- #
# preview view source (pure, from the XML — no RDMO needed; each variant is
# self-contained in schema/source_models/pigeon/variants/<key>/xml)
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
        # preview_variant walks every catalog/page/question of the XML — done
        # off the UI thread so big variants cannot freeze the app.
        scroll = self.query_one("#preview-scroll", VerticalScroll)
        scroll.mount(Static("Building preview …", id="preview-loading"))
        self.run_worker(self._load_preview(), exclusive=True)

    async def _load_preview(self) -> None:
        catalogs = await asyncio.to_thread(
            preview.preview_variant, self.variant.xml_dir,
            self.variant.catalog_uris)
        scroll = self.query_one("#preview-scroll", VerticalScroll)
        try:
            scroll.query_one("#preview-loading", Static).remove()
        except NoMatches:
            pass  # already replaced (e.g. rapid remount)
        scroll.mount(Markdown("".join(_preview_markdown(self.variant, catalogs))))


def _preview_markdown(variant: QuestionaryVariant,
                      catalogs: list[dict]) -> list[str]:
    """Pure markdown rendering of ``preview.preview_variant``'s output."""
    lines = [f"# {variant.label}\n"]
    lines.append(f"_{variant.description}_\n")
    for cat in catalogs:
        lines.append(f"## Catalog: {cat['title']}\n")
        for s in cat["sections"]:
            lines.append(f"### Section: {s['title']}\n")
            for p in s["pages"]:
                lines.append(f"**Page: {p['title']}**  \n\n")
                for q in p.get("questions", []):
                    lines.append(_question_md(q))
                for qs in p.get("questionsets", []):
                    _questionset_md(lines, qs, level=1)
    return lines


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
    relies on the running instance's database state.  Install and remove both
    run their blocking subprocesses in a thread; remove asks for confirmation
    first.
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
        # column 0 holds the exporter *key* (folder name) — get_exporter looks
        # specs up by key, not by package import name
        return table.get_row(row_key)[0] if row_key is not None else None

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
        if not confirmed or self._busy:
            return
        # remove_exporter shells out (uv uninstall + unwiring) — same off-load
        # as install so a slow subprocess cannot freeze the UI.
        self._busy = True
        self.query_one("#exporters-status", Static).update(
            f"Removing {spec.key} …")
        self.run_worker(self._remove_worker(spec), exclusive=True)

    async def _remove_worker(self, spec) -> None:
        try:
            summary = await asyncio.to_thread(
                exporters.remove_exporter, spec, self.rdmo_app)
        except Exception as exc:  # noqa: BLE001 — surface any failure in the UI
            self.notify(f"Remove failed: {exc}", severity="error")
        else:
            self.notify(summary, title=f"Removed {spec.key}", severity="warning")
        finally:
            self._busy = False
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
        Binding("p", "patterns", "Pattern catalogue"),
        Binding("i", "inspect", "Inspect patterns"),
        Binding("v", "preview", "Preview schemas"),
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
                        "v = preview schemas, escape to go back)")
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

    def action_inspect(self) -> None:
        """Open the mapping inspector for the highlighted spec
        (CF3-001-T03-S01): its steps, pattern provenance and — loudly — the
        untagged ones."""
        path = self._selected_spec_path()
        if path is None:
            self.notify("Nothing highlighted — move the cursor over a spec.",
                        severity="warning")
            return
        try:
            steps = inspect_spec(path.read_text(encoding="utf-8"))
            patterns = load_catalogue()
        except (OSError, MappingInspectorError, PatternCatalogueError) as exc:
            self.notify(f"Spec cannot be inspected: {exc}", severity="error")
            return
        self.app.push_screen(InspectorScreen(path, steps, patterns))

    def action_preview(self) -> None:
        """Side-by-side preview of the highlighted transformation (read-only):
        source schema outline left, target schema outline right, the spec's
        derivation steps below. Broken specs fail loudly inside the screen."""
        path = self._selected_spec_path()
        if path is None:
            self.notify("Nothing highlighted — move the cursor over a spec.",
                        severity="warning")
            return
        self.app.push_screen(PreviewTransformationScreen(path))

    def action_patterns(self) -> None:
        """Open the Pattern Catalogue picker (CF3-001-T01-S02); the chosen
        pattern is the decision the steward tagged — its identifier is the
        vocabulary the pattern-driven edit screens (CF3-001-T02) consume."""
        try:
            patterns = load_catalogue()
        except PatternCatalogueError as exc:
            self.notify(f"Pattern catalogue unusable: {exc}",
                        severity="error")
            return
        self.app.push_screen(
            PatternPickerScreen(patterns),
            self._on_pattern_chosen,
        )

    def _on_pattern_chosen(self, chosen: "PatternSpec | None") -> None:
        if chosen is None:
            return
        path = self._selected_spec_path()
        if path is None:
            self.notify("Nothing highlighted — highlight a spec (or error) "
                        "in the registry first, then pick a pattern.",
                        severity="warning")
            return
        self.app.push_screen(PatternInterviewScreen(chosen, path))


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


# --------------------------------------------------------------------------- #
# pattern catalogue picker (CF3-001-T01-S02)
# --------------------------------------------------------------------------- #
class PatternPickerScreen(Screen):
    """Pick a mapping pattern from the Pattern Catalogue (CF3-001-T01-S02).

    The fourteen identifiers of ``schema/transformations/patterns.md``
    (§ Pattern Catalogue) grouped by category, each with its per-pattern
    guidance — the catalogue is the decision vocabulary the data steward
    edits mappings with ([[CF3-001-mapping-procedure]]). Selecting a
    pattern dismisses with its :class:`PatternSpec`; escape cancels.
    """

    BINDINGS = [Binding("escape", "dismiss_screen", "Cancel")]

    def __init__(self, patterns: list["PatternSpec"], **kwargs):
        super().__init__(**kwargs)
        self.patterns = patterns

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="patterns-body"):
            yield Label("[b]Pattern Catalogue[/b] — pick the pattern to apply "
                        "(enter = choose, escape = cancel)")
            options: list[Option] = []
            for category, group in by_category(self.patterns).items():
                options.append(Option(
                    f"[b]{category}[/b] ({len(group)})", disabled=True))
                for pattern in group:
                    note = f" — {pattern.note}" if pattern.note else ""
                    options.append(Option(
                        f"{pattern.identifier}  {pattern.name}\n"
                        f"    [dim]{note}[/dim]",
                        id=pattern.identifier))
            if not options:
                options = [Option("(pattern catalogue is empty)",
                                  disabled=True)]
            yield OptionList(*options, id="pattern-list")
        yield Footer()

    def on_option_list_option_selected(
            self, event: OptionList.OptionSelected) -> None:
        identifier = str(event.option.id) if event.option.id else ""
        chosen = next((p for p in self.patterns
                       if p.identifier == identifier), None)
        if chosen is not None:
            self.dismiss(chosen)

    def action_dismiss_screen(self) -> None:
        self.dismiss(None)


# --------------------------------------------------------------------------- #
# pattern-driven edit screen: interview -> fragment -> validated write
# (CF3-001-T02: S01 interview forms, S02 emission + loud re-validation)
# --------------------------------------------------------------------------- #
class PatternInterviewScreen(Screen):
    """Be interviewed per pattern, preview the fragment, save or reject.

    The interview collects EXACTLY the inputs the chosen catalogue pattern
    needs (S01); applying it emits the matching linkml-map fragment tagged
    with the pattern identifier (S02). The steward can REJECT the produced
    fragment before anything is saved (undoable in the session); saving
    re-validates the spec loudly through the registry's grammar-aware
    validation — an invalid spec never lands.
    """

    BINDINGS = [Binding("escape", "dismiss_screen", "Cancel")]

    def __init__(self, pattern: "PatternSpec", spec_path: Path,
                 prefill: "dict[str, str] | None" = None,
                 existing_step: "MappingStep | None" = None, **kwargs):
        super().__init__(**kwargs)
        self.pattern = pattern
        self.spec_path = Path(spec_path)
        #: review-by-pattern (CF3-001-T03-S02): re-editing an existing step
        self.prefill: dict[str, str] = prefill or {}
        self.existing_step = existing_step
        self.interview = interview_for(pattern.identifier)
        self.source_schema, self.target_schema = self._spec_schemas()
        self.fragment: SpecFragment | None = None
        try:
            self.derived: dict[str, str | None] = derived_classes(
                self.spec_path.read_text(encoding="utf-8"))
        except (OSError, PatternInterviewError, ValueError):
            self.derived = {}
        self._indexes: dict[str, "SchemaIndex | None"] = {}

    def _index(self, side: str) -> "SchemaIndex | None":
        """The schema index for one side (cached; unreadable -> None —
        the class lists degrade to a loud placeholder)."""
        if side not in self._indexes:
            path = self.source_schema if side == "source" \
                else self.target_schema
            index: SchemaIndex | None = None
            if path is not None:
                try:
                    index = index_schema(path)
                except (OSError, ValueError):
                    index = None
            self._indexes[side] = index
        return self._indexes[side]

    def _spec_schemas(self) -> tuple["Path | None", "Path | None"]:
        """Resolve the spec's source/target schema files (for in-place
        validation of the answers); missing/absent -> None (checks skipped)."""
        import yaml

        try:
            data = yaml.safe_load(
                self.spec_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None, None
        if not isinstance(data, dict):
            return None, None
        resolved: list[Path | None] = []
        for key in ("source_schema", "target_schema"):
            rel = data.get(key)
            if not rel:
                resolved.append(None)
                continue
            path = (self.spec_path.parent / str(rel)).resolve()
            resolved.append(path if path.is_file() else None)
        return resolved[0], resolved[1]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="interview-body"):
            yield Label(
                f"[b]{'Re-edit step ' + self.existing_step.path + ' — '
                  if self.existing_step else 'Apply pattern — '}"
                f"{self.pattern.identifier} ({self.pattern.category})\n"
                f"    [dim]{self.interview.prompt}[/dim]\n"
                f"    [dim]into {self.spec_path}[/dim]")
            for field_ in self.interview.fields:
                yield Label(f"[b]{field_.label}[/b]"
                            + (" [red]*[/red]" if field_.required else "")
                            + (f" — [dim]{field_.hint}[/dim]"
                               if field_.hint else ""))
                if field_.key in CLASS_FIELD_SIDE:
                    # class names are SELECTED from the schema, not typed
                    yield OptionList(*self._class_options(field_.key),
                                     id=f"field-{field_.key}")
                elif field_.kind == "text":
                    yield Input(placeholder=field_.hint or field_.label,
                                id=f"field-{field_.key}")
                else:
                    yield TextArea.code_editor(id=f"field-{field_.key}")
            yield Button("Apply pattern", id="apply-btn", variant="primary")
            with Vertical(id="preview-panel"):
                yield Label("[b]Fragment preview[/b] — Save writes + "
                            "re-validates loudly, Reject keeps the spec "
                            "unchanged")
                yield TextArea.code_editor(id="fragment-preview",
                                           read_only=True)
                with Horizontal(id="preview-actions"):
                    yield Button("Save (validated)", id="save-btn",
                                 variant="success")
                    yield Button("Reject", id="reject-btn", variant="error")
            yield Label(id="interview-status")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#preview-panel", Vertical).display = False
        self._apply_prefill()
        self._prefill_defaults()
        if not self.prefill:
            # first authoring: preselect from the spec (re-edit mode keeps
            # the step's own recorded values — no auto-preselect on top)
            self._initial_preselect()

    def _apply_prefill(self) -> None:
        """Pre-fill the interview from the re-edited step's recorded inputs
        (CF3-001-T03-S02): the steward confirms instead of re-typing."""
        if not self.prefill:
            return
        for field_ in self.interview.fields:
            value = self.prefill.get(field_.key)
            if not value:
                continue
            if field_.key in CLASS_FIELD_SIDE:
                self._highlight_class(field_.key, value)
            elif field_.kind == "text":
                self.query_one(f"#field-{field_.key}", Input).value = value
            else:
                self.query_one(f"#field-{field_.key}", TextArea).text = value

    def _highlight_class(self, key: str, name: str) -> None:
        try:
            widget = self.query_one(f"#field-{key}", OptionList)
        except NoMatches:
            return
        for i in range(widget.option_count):
            if str(widget.get_option_at_index(i).id or "") == name:
                widget.highlighted = i
                return

    def _class_options(self, key: str) -> list[Option]:
        """Selectable options for a class-name field (with the available
        information in the labels; loud placeholders when nothing can be
        resolved)."""
        side = CLASS_FIELD_SIDE[key]
        class_level = self.interview.class_level
        if side == "target" and not class_level:
            # a slot fragment lands INSIDE an existing derivation: only
            # the spec's derived classes are legitimate targets
            if self.derived:
                return [Option(f"{name}  (populated_from: {populated or '?'})",
                               id=name)
                        for name, populated in sorted(self.derived.items())]
            return [Option("(no class_derivations in the spec — apply a "
                           "class-level pattern first)", disabled=True)]
        index = self._index(side)
        if index is None or not index.classes:
            which = "source" if side == "source" else "target"
            return [Option(f"(no {which} schema resolvable — check the "
                           "spec's schema paths)", disabled=True)]
        return [Option(label, id=name) for name, label in class_options(
            index, side=side, derived=self.derived, class_level=class_level)]

    def _prefill_defaults(self) -> None:
        """default-injection: prefill the defaults table from the TARGET
        schema's mandatory attributes (the schema decides, not memory)."""
        if self.pattern.identifier != "default-injection":
            return
        if self.target_schema is None:
            return
        editor = self.query_one("#field-defaults", TextArea)
        if editor.text.strip():
            return
        try:
            defaults = derive_defaults(self.target_schema,
                                       self._class_answer("target_class"))
        except (ValueError, OSError):
            return
        if defaults:
            editor.text = "\n".join(f"{slot} -> {value}"
                                    for slot, value in defaults.items())

    def _answer(self, key: str) -> str:
        return self.query_one(f"#field-{key}", Input).value.strip()

    def _table_answer(self, key: str) -> str:
        return self.query_one(f"#field-{key}", TextArea).text

    def _class_answer(self, key: str) -> str:
        """The highlighted class of a selection list (empty = nothing)."""
        widget = self.query_one(f"#field-{key}", OptionList)
        if widget.highlighted is None:
            return ""
        option = widget.get_option_at_index(widget.highlighted)
        return str(option.id) if option.id else ""

    def _collect(self) -> dict[str, str]:
        answers: dict[str, str] = {}
        for field_ in self.interview.fields:
            if field_.key in CLASS_FIELD_SIDE:
                answers[field_.key] = self._class_answer(field_.key)
            elif field_.kind == "text":
                answers[field_.key] = self._answer(field_.key)
            else:
                answers[field_.key] = self._table_answer(field_.key)
        return answers

    # --- class preselection -------------------------------------------

    def _initial_preselect(self) -> None:
        """Preselect on mount: when the spec derives exactly ONE source
        class, highlight it in the source list and preselect its derived
        target — the steward sees the existing transformation at a glance."""
        source_field = "source_class"
        if source_field not in CLASS_FIELD_SIDE \
                or not any(f.key == source_field
                           for f in self.interview.fields):
            return
        populated = {p for p in self.derived.values() if p}
        if len(populated) != 1:
            return
        try:
            source_list = self.query_one("#field-source_class", OptionList)
        except NoMatches:
            return
        source = next(iter(populated))
        for i in range(source_list.option_count):
            if str(source_list.get_option_at_index(i).id or "") == source:
                source_list.highlighted = i
                break
        self._preselect_target()

    def _preselect_target(self) -> None:
        """If the spec already derives the chosen source class, preselect
        its target (marked 'already derived') in the target list."""
        try:
            widget = self.query_one("#field-target_class", OptionList)
        except NoMatches:
            return
        source = self._class_answer("source_class")
        if not source:
            return
        for i in range(widget.option_count):
            option_id = str(widget.get_option_at_index(i).id or "")
            if option_id and self.derived.get(option_id) == source:
                widget.highlighted = i
                return
        widget.highlighted = None  # no match — no stale preselect

    def on_option_list_option_highlighted(
            self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "field-source_class":
            self._preselect_target()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "apply-btn":
            self._apply()
        elif event.button.id == "save-btn":
            self._save()
        elif event.button.id == "reject-btn":
            self._reject()

    def _apply(self) -> None:
        """Validate the answers in place, emit the fragment, show the
        preview — nothing is written yet (undoable: Reject)."""
        status = self.query_one("#interview-status", Label)
        answers = self._collect()
        errors = validate_answers(
            self.interview, answers,
            source_schema=self.source_schema,
            target_schema=self.target_schema)
        if errors:
            status.update("[b red]interview rejected:[/b red]\n  "
                          + "\n  ".join(errors))
            return
        self.fragment = emit_fragment(self.interview, answers)
        preview = self.query_one("#fragment-preview", TextArea)
        preview.text = self.fragment.yaml_block
        self.query_one("#preview-panel", Vertical).display = True
        status.update("[green]fragment emitted — review it, then Save "
                      "(validated) or Reject.[/green]")

    def _reject(self) -> None:
        """Undo: back to the interview, answers kept, spec untouched."""
        self.query_one("#preview-panel", Vertical).display = False
        self.fragment = None
        self.query_one("#interview-status", Label).update(
            "[yellow]fragment rejected — nothing written; the interview "
            "keeps your answers.[/yellow]")

    def _save(self) -> None:
        status = self.query_one("#interview-status", Label)
        if self.fragment is None:
            status.update("[b red]no fragment to save — apply the pattern "
                          "first.[/b red]")
            return
        answers = self._collect()
        try:
            if self.existing_step is not None:
                result = apply_pattern_replace(
                    self.spec_path, self.existing_step,
                    self.pattern.identifier, answers,
                    source_schema=self.source_schema,
                    target_schema=self.target_schema)
            else:
                result = apply_pattern(
                    self.spec_path, self.pattern.identifier, answers,
                    source_schema=self.source_schema,
                    target_schema=self.target_schema)
        except PatternInterviewError as exc:
            status.update(f"[b red]{exc}[/b red]")
            return
        status.update(f"[b green]{result.render()}[/b green]")
        self.dismiss(result)

    def action_dismiss_screen(self) -> None:
        self.dismiss(None)


class InspectorScreen(Screen):
    """Review-by-pattern view of one spec's mapping steps (CF3-001-T03-S01).

    Lists every class/slot derivation with its pattern provenance; filters by
    catalogue category (1–4), untagged-only (u) or all (a). Untagged steps
    are surfaced loudly — no silent legacy drift (CF2-012 rule).
    """

    BINDINGS = [
        Binding("escape", "dismiss_screen", "Back"),
        Binding("1", "category_one", "Entity/Class"),
        Binding("2", "category_two", "Property"),
        Binding("3", "category_three", "Guard"),
        Binding("4", "category_four", "Structural"),
        Binding("u", "untagged", "Untagged only"),
        Binding("a", "all", "All steps"),
        Binding("r", "reedit", "Re-edit step"),
        Binding("t", "tag", "Tag pattern"),
    ]

    def __init__(self, spec_path: Path, steps: list[MappingStep],
                 patterns: list[PatternSpec], **kwargs):
        super().__init__(**kwargs)
        self.spec_path = spec_path
        self.steps = steps
        self._patterns = {p.identifier: p for p in patterns}
        self._category: str | None = None
        self._untagged_only = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Label(id="inspector-status"),
            DataTable(id="inspector-table", zebra_stripes=True),
            id="inspector-body",
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#inspector-table", DataTable)
        table.add_columns("Kind", "Step", "Pattern", "Category", "Source")
        self._refresh()

    def _visible(self) -> list[MappingStep]:
        return [
            s for s in self.steps
            if (self._category is None
                or self._pattern_category(s) == self._category)
            and (not self._untagged_only or s.pattern is None)
        ]

    def _pattern_category(self, step: MappingStep) -> str | None:
        pattern = self._patterns.get(step.pattern) if step.pattern else None
        return pattern.category if pattern else None

    def _refresh(self) -> None:
        table = self.query_one("#inspector-table", DataTable)
        table.clear()
        visible = self._visible()
        for step in visible:
            if step.pattern:
                pattern_cell = Text(step.pattern)
            else:
                pattern_cell = Text("UNTAGGED", style="bold red")
            table.add_row(
                step.kind,
                step.path,
                pattern_cell,
                self._pattern_category(step) or "—",
                step.source or "—",
                key=step.path,
            )
        self._update_status(visible)

    def _update_status(self, visible: list[MappingStep]) -> None:
        untagged = [s for s in self.steps if s.pattern is None]
        status = self.query_one("#inspector-status", Label)
        filter_note = f"filter: {self._category}" if self._category \
            else "filter: all categories"
        if self._untagged_only:
            filter_note += " · untagged only"
        loud = (f"[b red]{len(untagged)} UNTAGGED step(s) — legacy drift: "
                f"walk and tag them[/b red]" if untagged
                else "[green]all steps carry a pattern tag[/green]")
        status.update(
            f"[b]{self.spec_path.name}[/b] — {len(visible)}/{len(self.steps)} "
            f"steps shown · {loud}\n{filter_note} · 1–4 category · u untagged "
            "· a all · escape back")

    # -- filters ----------------------------------------------------------
    def action_category_one(self) -> None:
        self._set_category(CATEGORIES[0])

    def action_category_two(self) -> None:
        self._set_category(CATEGORIES[1])

    def action_category_three(self) -> None:
        self._set_category(CATEGORIES[2])

    def action_category_four(self) -> None:
        self._set_category(CATEGORIES[3])

    def _set_category(self, category: str) -> None:
        self._category = None if self._category == category else category
        self._untagged_only = False
        self._refresh()

    def action_untagged(self) -> None:
        self._untagged_only = not self._untagged_only
        self._refresh()

    def action_all(self) -> None:
        self._category = None
        self._untagged_only = False
        self._refresh()

    def action_dismiss_screen(self) -> None:
        self.dismiss(None)

    # -- review-by-pattern (CF3-001-T03-S02) ------------------------------
    def _highlighted_step(self) -> MappingStep | None:
        table = self.query_one("#inspector-table", DataTable)
        coord = table.cursor_coordinate
        if not table.is_valid_coordinate(coord):
            return None
        row_key = table.coordinate_to_cell_key(coord).row_key
        if row_key is None or row_key.value is None:
            return None
        path = str(row_key.value)
        return next((s for s in self.steps if s.path == path), None)

    def _reload(self) -> None:
        """Re-parse the spec after a write (round-trip honesty: the inspector
        shows what is IN the file, not what was intended)."""
        try:
            self.steps = inspect_spec(
                self.spec_path.read_text(encoding="utf-8"))
        except (OSError, MappingInspectorError) as exc:
            self.notify(f"Spec not readable after write: {exc}",
                        severity="error")
            return
        self._refresh()

    def action_reedit(self) -> None:
        """r: re-open the highlighted step's pattern interview (pre-filled);
        an untagged step first asks for the pattern. (DataTable owns enter.)"""
        step = self._highlighted_step()
        if step is None:
            self.notify("Nothing highlighted — move the cursor over a step.",
                        severity="warning")
            return
        if step.pattern is None:
            self._pick_pattern_for(step)
            return
        pattern = self._patterns.get(step.pattern)
        if pattern is None:
            self.notify(
                f"step {step.path} is tagged with unknown pattern "
                f"{step.pattern!r} — not in the catalogue; re-tag it "
                "(t) with a known identifier", severity="error")
            return
        self._open_interview(step, pattern)

    def _pick_pattern_for(self, step: MappingStep) -> None:
        try:
            patterns = load_catalogue()
        except PatternCatalogueError as exc:
            self.notify(f"Pattern catalogue unusable: {exc}", severity="error")
            return
        self.app.push_screen(
            PatternPickerScreen(patterns),
            lambda chosen: self._on_pattern_chosen(step, chosen))

    def _on_pattern_chosen(self, step: MappingStep,
                           chosen: "PatternSpec | None") -> None:
        if chosen is None:
            return
        self._open_interview(step, chosen)

    def _open_interview(self, step: MappingStep,
                        pattern: "PatternSpec") -> None:
        interview = interview_for(pattern.identifier)
        if interview.class_level and step.kind != "class":
            self.notify(
                f"{pattern.identifier} is class-level but {step.path} is a "
                "slot derivation — pick a slot-level pattern",
                severity="error")
            return
        if not interview.class_level and step.kind != "slot":
            self.notify(
                f"{pattern.identifier} is slot-level but {step.path} is a "
                "class derivation — re-edit its slots individually",
                severity="error")
            return
        if step.kind == "class" and step.has_slots:
            self.notify(
                f"{step.path} carries slot derivations — re-editing the "
                "class block here would DROP them; re-edit its slot "
                "steps individually (or tag it with t)", severity="error")
            return
        self.app.push_screen(
            PatternInterviewScreen(
                pattern, self.spec_path, prefill=prefill_answers(step),
                existing_step=step),
            lambda result: self._on_reedit_done(result))

    def _on_reedit_done(self, result) -> None:
        if result is None:
            return
        self.notify(result.render(), severity="information")
        self._reload()

    def action_tag(self) -> None:
        """t: assign a pattern identifier to an UNTAGGED step without touching
        its semantics — the legacy-spec initial-tagging run."""
        step = self._highlighted_step()
        if step is None:
            self.notify("Nothing highlighted — move the cursor over a step.",
                        severity="warning")
            return
        if step.pattern is not None:
            self.notify(
                f"{step.path} is already tagged {step.pattern!r} — re-edit "
                "it via its pattern interview (enter)", severity="warning")
            return
        try:
            patterns = load_catalogue()
        except PatternCatalogueError as exc:
            self.notify(f"Pattern catalogue unusable: {exc}", severity="error")
            return
        self.app.push_screen(
            PatternPickerScreen(patterns),
            lambda chosen: self._on_tag_chosen(step, chosen))

    def _on_tag_chosen(self, step: MappingStep,
                       chosen: "PatternSpec | None") -> None:
        if chosen is None:
            return
        try:
            tag_step_validated(self.spec_path, step, chosen.identifier)
        except PatternInterviewError as exc:
            self.notify(f"Tagging failed: {exc}", severity="error")
            return
        self.notify(
            f"{step.path} tagged pattern:{chosen.identifier} "
            f"({chosen.category})", severity="information")
        self._reload()


# --------------------------------------------------------------------------- #
# transformation preview: source schema | target schema | the map's steps
# --------------------------------------------------------------------------- #
class PreviewTransformationScreen(Screen):
    """Read-only side-by-side preview of one linkml-map transformation.

    The source schema outline is on the left, the target schema outline on
    the right, and the spec's class/slot derivation steps (with their pattern
    provenance) below. All three documents are built off the UI thread in a
    worker; a broken spec fails loudly in the steps pane instead of half-
    rendering the schemas.
    """

    BINDINGS = [Binding("escape", "dismiss_screen", "Back")]

    #: pane ids in composition order (source, target, steps)
    _PANE_IDS = ("preview-source-pane", "preview-target-pane",
                 "preview-steps-pane")

    def __init__(self, spec_path: Path, **kwargs):
        super().__init__(**kwargs)
        self.spec_path = spec_path

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="preview-transformation-body"):
            yield Label(
                f"[b]Transformation preview[/b] — [dim]{self.spec_path}[/dim]"
                "\nsource schema (left) · target schema (right) · "
                "mapping steps (below)")
            with Horizontal(id="preview-panes"):
                yield VerticalScroll(id="preview-source-pane")
                yield VerticalScroll(id="preview-target-pane")
            yield VerticalScroll(id="preview-steps-pane")
        yield Footer()

    def on_mount(self) -> None:
        for pane_id in self._PANE_IDS:
            self.query_one(f"#{pane_id}", VerticalScroll).mount(
                Static("Building preview …", id=f"{pane_id}-loading"))
        self.run_worker(self._load_preview(), exclusive=True)

    async def _load_preview(self) -> None:
        try:
            source_md, target_md, steps_md = await asyncio.to_thread(
                build_preview, self.spec_path)
        except TransformationPreviewError as exc:
            self._mount("preview-steps-pane",
                        Static(f"[b red]Preview failed:[/b red] {exc}"))
            self.notify(f"Spec cannot be previewed: {exc}", severity="error")
            return
        self._mount("preview-source-pane", Markdown(source_md))
        self._mount("preview-target-pane", Markdown(target_md))
        self._mount("preview-steps-pane", Markdown(steps_md))

    def _mount(self, pane_id: str, widget: Widget) -> None:
        """Mount ``widget`` into a pane, dropping its loading placeholder
        first (it may already be gone — e.g. after a rapid remount)."""
        pane = self.query_one(f"#{pane_id}", VerticalScroll)
        try:
            pane.query_one(f"#{pane_id}-loading", Static).remove()
        except NoMatches:
            pass
        pane.mount(widget)

    def action_dismiss_screen(self) -> None:
        self.dismiss()


class DropinScreen(Screen):
    """Add a project from a DOI: pick an installed catalog, check the
    feasibility, review the report and create the project.

    The create button is only enabled for a FEASIBLE verdict; pressing it
    runs :func:`rdmo_steward.creation.create_project` in a worker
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
    #main    { height: 1fr; }
    #table   { width: 2fr; height: 1fr; }
    #preview-pane {
        width: 3fr; height: 1fr;
        border: round $primary; padding: 0 1;
    }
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
        Binding("t", "transformations", "Transformations"),
        Binding("s", "seed", "Seed project"),
        Binding("x", "exporters", "Exporters"),
        Binding("f5", "scan", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, rdmo_app: Path | None = None, dry_run: bool = False,
                 transform_roots: list[Path] | None = None,
                 **kwargs):
        super().__init__(**kwargs)
        self.dry_run = dry_run
        self.transform_roots = transform_roots
        self._installed_state: dict[str, bool] = {}
        self._preview_key: str | None = None
        self.conn: RdmoConnection
        if dry_run:
            # Never touch a live instance.
            from .rdmo_bridge import FakeRdmoConnection

            self.conn = FakeRdmoConnection(stdout='RESULT {}')
        else:
            self.conn = HostRdmoConnection(rdmo_app=rdmo_app)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main"):
            yield DataTable(id="table", zebra_stripes=True)
            yield VerticalScroll(id="preview-pane")
        yield Container(
            Static(id="status"),
            id="app-body",
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#table", DataTable)
        table.add_columns("Variant", "Key", "Installed")
        # The table is row-oriented ("add the selected variant"): with the
        # default cursor_type="cell" Textual posts CellSelected on Enter and
        # the app's row-selected handler (and thus the Enter=add binding,
        # shadowed by the focused table) never fires.
        table.cursor_type = "row"
        self._refresh_labels()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_add_selected()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._show_preview(event.row_key.value if event.row_key else None)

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
            "Enter: add · r: remove · p: full preview · d: drop-in DOI · "
            "t: transformations · s: seed · x: exporters · F5: refresh · q: quit "
            "(instance: " + str(getattr(self.conn, "rdmo_app", "dry-run")) + ")"
        )
        # rebuild rows → cursor/highlight resets → re-show the selected preview
        self._preview_key = None
        self._show_preview(self._selected_key())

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

    def _show_preview(self, key: str | None) -> None:
        """Show the selected variant's structure in the inline preview pane.

        Parsing the XML runs in a worker (off the UI thread, like
        :class:`PreviewScreen`); an exclusive worker plus the ``_preview_key``
        guard make rapid cursor moves cheap and race-free.
        """
        if not key or key == self._preview_key:
            return
        self._preview_key = key
        pane = self.query_one("#preview-pane", VerticalScroll)
        # No widget ids here: removal is asynchronous in Textual, so re-mounting
        # an id'd "loading" placeholder can raise DuplicateIds on rapid moves.
        pane.remove_children()
        pane.mount(Static("Building preview …"))
        self.run_worker(self._build_preview(get_variant(key), key), exclusive=True)

    async def _build_preview(self, variant: QuestionaryVariant,
                             key: str) -> None:
        catalogs = await asyncio.to_thread(
            preview.preview_variant, variant.xml_dir, variant.catalog_uris)
        if self._preview_key != key:
            return  # the cursor already moved on — drop the stale build
        pane = self.query_one("#preview-pane", VerticalScroll)
        pane.remove_children()
        pane.mount(Markdown("".join(_preview_markdown(variant, catalogs))))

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

    def action_transformations(self) -> None:
        """Open the transformation registry view (FEAT-015, CF2-013-T02)."""
        roots = self.transform_roots if self.transform_roots is not None \
            else default_roots()
        schema_dirs = default_schema_dirs()
        self.push_screen(TransformsScreen(
            discover(roots), roots,
            schemas=discover_schemas(schema_dirs), schema_dirs=schema_dirs))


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
