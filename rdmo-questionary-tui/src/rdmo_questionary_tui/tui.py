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
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Markdown,
    RadioButton,
    RadioSet,
    Static,
)

from . import orm_ops, preview
from .creation import create_project
from .doi_plan import DEFAULT_DOI
from .dropin import DropinResult, run_feasibility
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
from .transform_registry import DiscoveryResult, default_roots, discover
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
    """Ask before deleting a variant from RDMO."""

    BINDINGS = [
        Binding("y", "confirm(True)", "Yes"),
        Binding("n", "confirm(False)", "No", show=False),
        Binding("escape", "confirm(False)", "No", show=False),
    ]

    def __init__(self, variant: QuestionaryVariant, **kwargs):
        super().__init__(**kwargs)
        self.variant = variant

    def compose(self) -> ComposeResult:
        yield Container(
            Label(f"Remove '{self.variant.label}' from RDMO?", id="confirm-label"),
            Button("Yes — remove", variant="error", id="yes"),
            Button("Cancel", variant="primary", id="no"),
            id="confirm-dialog",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_confirm(self, value: bool) -> None:
        self.dismiss(value)


# --------------------------------------------------------------------------- #
# DOI drop-in screen (FEAT-013 / CF1-015-T03-S02)
# --------------------------------------------------------------------------- #
class TransformsScreen(Screen):
    """Registry view: the linkml-map transformations the system recognises.

    Read-only exposure of the canonical transformation tree (FEAT-015):
    valid specs and — loudly — every broken one (``SpecError``), so a bad
    mapping is visible instead of silently missing.
    """

    BINDINGS = [Binding("escape", "dismiss_screen", "Back")]

    def __init__(self, result: DiscoveryResult, roots: list[Path], **kwargs):
        super().__init__(**kwargs)
        self.result = result
        self.roots = roots

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield VerticalScroll(id="transforms-body")
        yield Footer()

    def on_mount(self) -> None:
        body = self.query_one("#transforms-body", VerticalScroll)
        body.mount(Label("[b]Transformation registry[/b] — linkml-map specs "
                         "(escape to go back)"))
        for root in self.roots:
            body.mount(Label(f"root: {root}"))
        body.mount(Label(""))
        if not self.result.specs and not self.result.errors:
            body.mount(Label("no transformation specifications found — "
                             "drop a folder with map.linkml-map.yaml into a "
                             "root (see transformations/README.md)"))
        for spec in sorted(self.result.specs, key=lambda s: s.key):
            body.mount(Label(
                f"[b]{spec.key}[/b]  ({spec.class_count} classes)\n"
                f"  {spec.source_schema} -> {spec.target_schema}\n"
                f"  {spec.title}\n"
                f"  {spec.id}\n"
                f"  [dim]{spec.path}[/dim]"))
        for error in sorted(self.result.errors, key=lambda e: str(e.path)):
            body.mount(Label(
                f"[b red]ERROR[/b red] {error.path}\n"
                f"  {error.reason}"))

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
    """
    BINDINGS = [
        Binding("enter", "add_selected", "Add"),
        Binding("r", "remove_selected", "Remove"),
        Binding("p", "preview_selected", "Preview"),
        Binding("d", "dropin", "Drop-in DOI"),
        Binding("t", "transforms", "Transforms"),
        Binding("f5", "scan", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, rdmo_app: Path | None = None, dry_run: bool = False,
                 transform_roots: list[Path] | None = None, **kwargs):
        super().__init__(**kwargs)
        self.dry_run = dry_run
        self.transform_roots = transform_roots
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
            "t: transforms · F5: refresh · q: quit "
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
        screen = ConfirmScreen(get_variant(key))
        self.push_screen(
            screen,
            lambda confirmed: self._on_confirm_remove(screen.variant, bool(confirmed)),
        )

    def _on_confirm_remove(self, variant: QuestionaryVariant, confirmed: bool) -> None:
        if confirmed:
            self._do_remove(variant)

    def action_preview_selected(self) -> None:
        key = self._selected_key()
        if key:
            self.push_screen(PreviewScreen(get_variant(key)))

    def action_transforms(self) -> None:
        """Open the transformation registry view (FEAT-015)."""
        roots = self.transform_roots if self.transform_roots is not None \
            else default_roots()
        self.push_screen(TransformsScreen(discover(roots), roots))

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
