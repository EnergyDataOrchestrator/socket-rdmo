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


# --------------------------------------------------------------------------- #
# CF3-001-T03-S02 — re-edit via pre-filled interview; legacy tagging
# --------------------------------------------------------------------------- #
def _spec_file(tmp_path):
    """A spec file with one tagged class (with a tagged slot) and one
    untagged legacy class — the inspector's working material."""
    spec = (
        "id: t\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
        "class_derivations:\n"
        "  # pattern:literal-to-node-promotion\n"
        "  Node:\n"
        "    populated_from: Source\n"
        "    slot_derivations:\n"
        "      # pattern:default-injection\n"
        "      label:\n"
        "        expr: name\n"
        "  Other:\n"
        "    populated_from: Source2\n"
        "    slot_derivations:\n"
        "      title:\n"
        "        expr: name\n")
    (tmp_path / "s.yaml").write_text(
        "id: s\nname: s\nprefixes: {}\nclasses:\n  Source: {}\n"
        "  Source2: {}\nslots:\n  name: {}\n", encoding="utf-8")
    (tmp_path / "t.yaml").write_text(
        "id: t\nname: t\nprefixes: {}\nclasses:\n  Node: {}\n"
        "  Other: {}\nslots:\n  label: {}\n  title: {}\n", encoding="utf-8")
    path = tmp_path / "map.linkml-map.yaml"
    path.write_text(spec, encoding="utf-8")
    return path


def _inspector_for(spec_path: Path) -> InspectorScreen:
    steps = inspect_spec(spec_path.read_text(encoding="utf-8"))
    return InspectorScreen(spec_path, steps, load_catalogue())


def test_reedit_opens_interview_prefilled_from_step(tmp_path) -> None:
    """Enter on an untagged slot step: picker first, then the interview
    pre-filled with the recorded inputs (target/slot/source)."""
    spec_path = _spec_file(tmp_path)
    screen = _inspector_for(spec_path)

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            steps = [s.path for s in screen.steps]
            assert steps == ["Node", "Node.label", "Other", "Other.title"]
            # move to row 3 (Other.title, untagged) and re-edit
            table = screen.query_one("#inspector-table", DataTable)
            table.action_cursor_down()
            table.action_cursor_down()
            table.action_cursor_down()
            await pilot.press("r")
            from rdmo_questionary.tui import PatternPickerScreen
            await pilot.pause()
            picker = app.screen
            assert isinstance(picker, PatternPickerScreen)
            # navigate to direct-property-mapping (slot-level): the disabled
            # category headers are skipped by the highlight movement
            for _ in range(4):
                await pilot.press("down")
            await pilot.press("enter")
            await pilot.pause()
            from rdmo_questionary.tui import PatternInterviewScreen
            interview = app.screen
            assert isinstance(interview, PatternInterviewScreen)
            assert interview.existing_step is not None
            assert interview.existing_step.path == "Other.title"
            # pre-filled from the recorded inputs
            assert interview._class_answer("target_class") == "Other"
            assert interview._answer("target_slot") == "title"
            assert interview._answer("source_slot") == "name"

    asyncio.run(scenario())


def test_tag_only_assigns_pattern_to_legacy_step(tmp_path) -> None:
    spec_path = _spec_file(tmp_path)
    screen = _inspector_for(spec_path)

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            # highlight the untagged legacy class (row 2: Other), press t
            table = screen.query_one("#inspector-table", DataTable)
            table.action_cursor_down()
            table.action_cursor_down()
            await pilot.press("t")
            await pilot.pause()
            from rdmo_questionary.tui import PatternPickerScreen
            picker = app.screen
            assert isinstance(picker, PatternPickerScreen)
            # choose direct-class-mapping (first option)
            await pilot.press("enter")
            for _ in range(50):
                await pilot.pause()
            # the write landed and the inspector re-parsed
            steps = inspect_spec(spec_path.read_text(encoding="utf-8"))
            other = next(s for s in steps if s.path == "Other")
            assert other.pattern == "direct-class-mapping"
            # only the legacy slot remains untagged
            assert "1 UNTAGGED" in _status(screen)

    asyncio.run(scenario())
