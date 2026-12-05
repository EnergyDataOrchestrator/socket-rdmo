"""Headless tests for the mapping inspector screen (CF3-001-T03-S01).

The steps are the ones :func:`mapping_inspector.inspect_spec` produces; the
catalogue is loaded from the authored markdown (same as the TUI does).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

import pytest

from rdmo_questionary.mapping_inspector import MappingStep, inspect_spec
from rdmo_questionary.pattern_catalogue import load_catalogue
from rdmo_questionary.tui import InspectorScreen, QuestionaryApp

try:
    import textual  # noqa: F401
    from textual.widgets import DataTable, Label
except ImportError:  # pragma: no cover
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)


def _steps() -> list[MappingStep]:
    return inspect_spec(
        "id: t\nclass_derivations:\n"
        "  # pattern:literal-to-node-promotion\n"
        "  Node:\n"
        "    populated_from: Source\n"
        "    slot_derivations:\n"
        "      # pattern:default-injection\n"
        "      label:\n"
        '        expr: "fixed"\n'
        "  Other:\n"
        "    populated_from: Source2\n"
        "    slot_derivations:\n"
        "      title:\n"
        "        expr: name\n")


@asynccontextmanager
async def screen_app(screen: InspectorScreen):
    """Drive one screen inside a headless QuestionaryApp."""
    app = QuestionaryApp(dry_run=True)
    async with app.run_test() as pilot:
        app.push_screen(screen)
        await pilot.pause()
        yield app, pilot


def _rows(screen: InspectorScreen) -> list[tuple[str, ...]]:
    table = screen.query_one("#inspector-table", DataTable)
    return [tuple(str(cell) for cell in table.get_row(row_key))
            for row_key in table.rows]


def _status(screen: InspectorScreen) -> str:
    return str(screen.query_one("#inspector-status", Label).content)


def test_inspector_lists_steps_and_flags_untagged_loudly() -> None:
    screen = InspectorScreen(Path("spec.yaml"), _steps(), load_catalogue())

    async def scenario() -> None:
        async with screen_app(screen):
            rows = _rows(screen)
            assert len(rows) == 4
            patterns = {r[1]: r[2] for r in rows}
            assert patterns["Node"] == "literal-to-node-promotion"
            assert patterns["Node.label"] == "default-injection"
            assert patterns["Other"] == "UNTAGGED"
            assert patterns["Other.title"] == "UNTAGGED"
            assert "2 UNTAGGED" in _status(screen)

    asyncio.run(scenario())


def test_inspector_filters_by_category() -> None:
    screen = InspectorScreen(Path("spec.yaml"), _steps(), load_catalogue())

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            # literal-to-node-promotion is Property-Level -> only Node survives
            await pilot.press("2")
            assert [r[1] for r in _rows(screen)] == ["Node"]
            assert "Property-Level" in _status(screen)
            # default-injection is Structural Reconstruction -> only the slot
            await pilot.press("4")
            assert [r[1] for r in _rows(screen)] == ["Node.label"]
            # pressing 4 again toggles the filter off
            await pilot.press("4")
            assert len(_rows(screen)) == 4

    asyncio.run(scenario())


def test_inspector_untagged_filter_and_reset() -> None:
    screen = InspectorScreen(Path("spec.yaml"), _steps(), load_catalogue())

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            await pilot.press("u")
            assert [r[1] for r in _rows(screen)] == ["Other", "Other.title"]
            await pilot.press("a")
            assert len(_rows(screen)) == 4

    asyncio.run(scenario())


def test_inspector_fully_tagged_spec_shows_green_state() -> None:
    tagged = [MappingStep(path="X", kind="class", target_class="X",
                          slot_name=None, source=None,
                          pattern="default-injection", description="")]
    screen = InspectorScreen(Path("t.yaml"), tagged, load_catalogue())

    async def scenario() -> None:
        async with screen_app(screen):
            assert "all steps carry a pattern tag" in _status(screen)

    asyncio.run(scenario())


def test_transforms_inspect_binding_opens_inspector() -> None:
    """'i' on a highlighted registry spec opens the inspector (S01 wiring)."""
    from rdmo_questionary.tui import TransformsScreen
    from rdmo_questionary.transform_registry import (
        DiscoveryResult, default_roots, discover)

    app = QuestionaryApp(dry_run=True)

    async def scenario() -> None:
        async with app.run_test() as pilot:
            roots = default_roots()
            screen = TransformsScreen(discover(roots), roots)
            app.push_screen(screen)
            await pilot.pause()
            if not screen._selected_spec_path():
                pytest.skip("no transformation specs discovered on this checkout")
            await pilot.press("i")
            await pilot.pause()
            assert isinstance(app.screen, InspectorScreen)
            await pilot.press("escape")
            assert not isinstance(app.screen, InspectorScreen)

    asyncio.run(scenario())
