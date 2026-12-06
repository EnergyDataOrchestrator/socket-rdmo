"""Headless TUI tests for the RDMO domain pivot TUI (Textual App.run_test)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

import pytest

from rdmo_steward.model_tui import RdmoModelApp
from conftest import TESTING

try:
    import textual  # noqa: F401
    from textual.widgets import Label, Static, Tree
except ImportError:  # pragma: no cover
    pytest.skip("textual not importable; TUI tests skipped",
                allow_module_level=True)

FIXTURE = TESTING / "rdmo" / "attributes.xml"


@asynccontextmanager
async def app_for(tmp_path: Path, output: Path | None = None):
    app = RdmoModelApp(xml_path=FIXTURE,
                        output_path=output or tmp_path / "out.yaml")
    async with app.run_test() as pilot:
        for _ in range(20):
            if app.roots is not None:
                break
            await pilot.pause()
        else:
            pytest.fail("export never loaded")
        await pilot.pause()
        yield app, pilot


def test_tree_and_preview_render(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with app_for(tmp_path) as (app, pilot):
            tree = app.query_one("#attr-tree", Tree)
            # 3 roots: dataset, language, project
            assert len(tree.root.children) == 3
            status = str(app.query_one("#status", Label).content)
            assert "8 attribute(s)" in status
            preview = app.query_one("#preview", Static)
            content = str(preview.content)
            # whole-schema preview shows the generated classes
            assert "Project" in content
            assert "default_range: string" in content

    asyncio.run(scenario())


def test_node_selection_previews_subtree(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with app_for(tmp_path) as (app, pilot):
            tree = app.query_one("#attr-tree", Tree)
            project_root = next(node for node in tree.root.children
                                if str(node.label).startswith("project"))
            project_root.expand()
            await pilot.pause()
            # select the contact child (a class) → its subtree preview
            contact = next(node for node in project_root.children
                           if str(node.label).startswith("contact"))
            tree.select_node(contact)
            await pilot.pause()
            preview = app.query_one("#preview", Static)
            content = str(preview.content)
            assert "Contact" in content
            assert "Project" not in content.split("classes:")[1][:200]

    asyncio.run(scenario())


def test_save_writes_schema(tmp_path: Path) -> None:
    output = tmp_path / "pivot.yaml"

    async def scenario() -> None:
        async with app_for(tmp_path, output) as (app, pilot):
            await pilot.press("s")
            await pilot.pause()
            for _ in range(20):
                if output.exists():
                    break
                await pilot.pause()
            else:
                pytest.fail("schema never saved")
            assert "Dataset" in output.read_text(encoding="utf-8")

    asyncio.run(scenario())


def test_open_screen_loads_new_export(tmp_path: Path) -> None:
    other = tmp_path / "other.xml"
    other.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")

    async def scenario() -> None:
        app = RdmoModelApp(xml_path=None)
        async with app.run_test() as pilot:
            await pilot.press("o")
            from textual.widgets import Input
            for _ in range(20):
                await pilot.pause()
                if app.screen is not app.default_screen:
                    break
            else:
                pytest.fail("open screen never appeared")
            app.screen.query_one("#open-input", Input).value = str(other)
            await pilot.press("enter")
            await pilot.pause()
            for _ in range(20):
                if app.roots is not None:
                    break
                await pilot.pause()
            else:
                pytest.fail("opened export never loaded")
            assert len(app.query_one("#attr-tree", Tree).root.children) == 3

    asyncio.run(scenario())
