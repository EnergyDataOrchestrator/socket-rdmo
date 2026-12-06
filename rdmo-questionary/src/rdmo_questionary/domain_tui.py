"""Interactive terminal UI for the RDMO domain pivot (Textual).

Left: the RDMO attribute tree. Right: the generated LinkML preview (whole
schema on load; the selected subtree's fragment on selection). Parsing and
generation run in a worker off the UI thread (a big attribute tree must not
freeze the app); problems are loud — notifications and a red status line
instead of half-rendered panes.

Launched via ``rdmo-questionary domain tui`` (previously the standalone
``rdmo-domain`` tool).

Bindings: ``o`` open an export, ``s`` save the schema, ``q`` quit.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Input, Label, Static, Tree

from .rdmo_attributes_to_linkml import (
    AttributeNode,
    RdmoAttributesError,
    build_schema,
    count_nodes,
    emit_linkml,
    parse_attributes_xml,
)


class OpenScreen(ModalScreen[str | None]):
    """Ask for an attributes-export path (``o``)."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, current: str | None = None, **kwargs):
        super().__init__(**kwargs)
        self._current = current

    def compose(self) -> ComposeResult:
        yield Label("[b]Open attributes XML export[/b]")
        yield Input(placeholder="path to attributes.xml",
                    value=self._current or "", id="open-input")
        yield Label("[dim]enter = open · escape = cancel[/dim]")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class RdmoDomainApp(App[None]):
    """Browse an RDMO attributes export, preview and save its LinkML."""

    TITLE = "RDMO attributes → LinkML (standard RDMO domain)"

    BINDINGS = [
        Binding("o", "open", "Open export"),
        Binding("s", "save", "Save LinkML"),
        Binding("q", "quit", "Quit"),
    ]

    CSS = """
    #body { height: 1fr; }
    #attr-tree { width: 40; border: round $primary; }
    #preview { border: round $secondary; padding: 0 1; }
    #status { height: 1; color: $text-muted; }
    """

    def __init__(self, xml_path: Path | None = None,
                 output_path: Path | None = None, **kwargs):
        super().__init__(**kwargs)
        self.xml_path = xml_path
        self.output_path = output_path
        self.roots: list[AttributeNode] | None = None
        self.schema_id = "https://w3id.org/edo/domains/rdmo"
        self.schema_name = "rdmo-schema"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="body"):
            yield Tree("attributes", id="attr-tree")
            yield Static("no export loaded — press o to open one",
                         id="preview")
        yield Label(id="status")
        yield Footer()

    def on_mount(self) -> None:
        tree = self.query_one("#attr-tree", Tree)
        tree.show_root = False
        if self.xml_path is not None:
            self.load_export(self.xml_path)

    # ------------------------------------------------------------------ #
    # loading (worker: parse + schema off the UI thread)
    # ------------------------------------------------------------------ #
    def load_export(self, path: Path) -> None:
        self.xml_path = path
        status = self.query_one("#status", Label)
        status.update(f"loading {path} …")
        self.run_worker(self._load_worker(path), exclusive=True)

    async def _load_worker(self, path: Path) -> None:
        try:
            text = await asyncio.to_thread(path.read_text, encoding="utf-8")
            roots = await asyncio.to_thread(parse_attributes_xml, text)
        except (OSError, RdmoAttributesError) as exc:
            self._fail(f"cannot load {path}: {exc}")
            return
        self.roots = roots
        self._populate_tree(roots)
        await self._refresh_preview()
        total = count_nodes(roots)
        self.query_one("#status", Label).update(
            f"[green]{path} — {total} attribute(s), "
            f"{len(roots)} root(s)[/green]")

    def _populate_tree(self, roots: list[AttributeNode]) -> None:
        tree = self.query_one("#attr-tree", Tree)
        tree.clear()
        tree.root.label = "attributes"
        for root_node in roots:
            self._add_node(tree.root, root_node)
        tree.root.expand()

    def _add_node(self, tree_node, node: AttributeNode) -> None:
        child = tree_node.add(node.label(), data=node)
        if node.children:
            for grandchild in node.children:
                self._add_node(child, grandchild)
            child.expand()

    async def _refresh_preview(self) -> None:
        if self.roots is None:
            return
        markdown = await asyncio.to_thread(
            emit_linkml, build_schema(self.roots, self.schema_id,
                                      self.schema_name))
        self.query_one("#preview", Static).update(markdown)

    def _fail(self, message: str) -> None:
        self.query_one("#status", Label).update(f"[b red]{message}[/b red]")
        self.notify(message, severity="error")
        self.roots = None

    # ------------------------------------------------------------------ #
    # tree selection → preview the selected subtree
    # ------------------------------------------------------------------ #
    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        node = event.node.data
        if not isinstance(node, AttributeNode):
            return
        self.run_worker(self._preview_worker(node), exclusive=True)

    async def _preview_worker(self, node: AttributeNode) -> None:
        focus = [node] if node.children else []
        schema = await asyncio.to_thread(
            build_schema, focus, self.schema_id, self.schema_name)
        markdown = await asyncio.to_thread(emit_linkml, schema)
        self.query_one("#preview", Static).update(markdown)

    # ------------------------------------------------------------------ #
    # bindings
    # ------------------------------------------------------------------ #
    def action_open(self) -> None:
        current = str(self.xml_path) if self.xml_path else None
        self.push_screen(OpenScreen(current), self._on_opened)

    def _on_opened(self, path: str | None) -> None:
        if not path:
            return
        self.load_export(Path(path))

    def action_save(self) -> None:
        if self.roots is None:
            self.notify("Nothing to save — open an export first.",
                        severity="warning")
            return
        self.run_worker(self._save_worker(), exclusive=True)

    async def _save_worker(self) -> None:
        assert self.roots is not None
        output = self.output_path or (
            self.xml_path.parent / "rdmo.linkml.yaml"
            if self.xml_path else Path("rdmo.linkml.yaml"))
        try:
            schema = await asyncio.to_thread(
                build_schema, self.roots, self.schema_id, self.schema_name)
            yaml_text = await asyncio.to_thread(emit_linkml, schema)
            await asyncio.to_thread(output.write_text, yaml_text,
                                    encoding="utf-8")
        except OSError as exc:
            self._fail(f"cannot save {output}: {exc}")
            return
        self.notify(f"Saved {output}", severity="information")
        self.query_one("#status", Label).update(f"[green]saved {output}"
                                                "[/green]")


def run(argv: list[str] | None = None) -> None:  # pragma: no cover
    RdmoDomainApp().run()
