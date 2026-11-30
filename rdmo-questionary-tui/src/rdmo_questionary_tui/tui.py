"""Textual terminal UI for managing the EDO questionaries on a running RDMO.

Task T03-S01 (variant list + add/remove) and T03-S02 (preview-before-add).

The app is a thin layer over :mod:`rdmo_bridge` + :mod:`orm_ops`: it shows the
three variants with their current installed state, lets the datasteward **add**
or **remove** one, and shows a scrollable **preview** of a variant (parsed from
the source XML in the outer env, so no RDMO is needed for that view).

Key bindings:
``Enter``   add the selected variant
``r``       remove the selected variant (with a confirmation dialog)
``p``       preview the selected variant
``f5``      refresh installed state
``q``       quit  (:class:`~textual.binding.Binding`)
"""

from __future__ import annotations

import json
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll, Container
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Footer, Header, Label, Button, Static, Markdown

from . import orm_ops, preview
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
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
    """
    BINDINGS = [
        Binding("enter", "add_selected", "Add"),
        Binding("r", "remove_selected", "Remove"),
        Binding("p", "preview_selected", "Preview"),
        Binding("f5", "scan", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, rdmo_app: Path | None = None, dry_run: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.dry_run = dry_run
        if dry_run:
            # Never touch a live instance.
            from .rdmo_bridge import FakeRdmoConnection

            self.conn: RdmoConnection = FakeRdmoConnection(stdout='RESULT {}')
        else:
            self.conn: RdmoConnection = HostRdmoConnection(rdmo_app=rdmo_app)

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
            table.add_row(
                variant.label, variant.key,
                "yes" if installed else "—",
                key=variant.key,
            )
        self.query_one("#status", Static).update(
            "Enter: add · r: remove · p: preview · F5: refresh · q: quit "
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


def run_tui(rdmo_app: Path | None = None, dry_run: bool = False) -> int:
    QuestionaryApp(rdmo_app=rdmo_app, dry_run=dry_run).run()
    return 0
