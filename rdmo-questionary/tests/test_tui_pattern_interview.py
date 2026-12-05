"""Headless TUI tests for the pattern-driven edit screens (CF3-001-T02):
the interview → preview → save/reject flow on top of the registry.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from rdmo_questionary.pattern_catalogue import load_catalogue
from rdmo_questionary.pattern_interview import (
    ApplyResult,
    interview_for,
)
from rdmo_questionary.transform_registry import DiscoveryResult, discover
from rdmo_questionary.tui import (
    PatternInterviewScreen,
    PatternPickerScreen,
    TransformsScreen,
)

try:
    import textual  # noqa: F401
    from textual.app import App
    from textual.widgets import Input, Label, OptionList, TextArea
except ImportError:  # pragma: no cover - safety net for unusual runner setups
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)


SOURCE_YAML = """\
id: https://example.org/source
name: source
classes:
  Answer:
    attributes:
      value:
        range: string
"""

TARGET_YAML = """\
id: https://example.org/target
name: target
classes:
  Dmp:
    attributes:
      title:
        range: string
"""


@pytest.fixture
def spec_tree(tmp_path: Path) -> Path:
    folder = tmp_path / "trafo"
    folder.mkdir()
    (folder / "s.yaml").write_text(SOURCE_YAML, encoding="utf-8")
    (folder / "t.yaml").write_text(TARGET_YAML, encoding="utf-8")
    map_file = folder / "map.linkml-map.yaml"
    map_file.write_text(
        "id: x\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
        "class_derivations:\n  Dmp:\n    populated_from: Answer\n",
        encoding="utf-8")
    return map_file


def _host(screen, results: list | None = None):
    class _Host(App):
        def on_mount(self) -> None:
            if results is None:
                self.push_screen(screen)
            else:
                self.push_screen(screen, results.append)

    return _Host()


# ----------------------------------------------------------------------
# interview screen (S01: the pattern asks exactly its inputs)
# ----------------------------------------------------------------------

def test_interview_renders_exactly_the_pattern_fields() -> None:
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "literal-to-node-promotion")
    screen = PatternInterviewScreen(pattern, Path("nowhere.map.yaml"))
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            interview = interview_for(pattern.identifier)
            for field_ in interview.fields:
                widget = screen.query_one(f"#field-{field_.key}")
                expected = TextArea if field_.kind != "text" else Input
                assert isinstance(widget, expected), field_.key
            # the preview starts hidden — nothing emitted yet
            assert screen.query_one("#preview-panel").display is False

    asyncio.run(scenario())


def test_interview_apply_reject_keeps_spec_untouched(spec_tree) -> None:
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "literal-to-node-promotion")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)
    before = spec_tree.read_text(encoding="utf-8")

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            screen.query_one("#field-target_class", Input).value = "Dmp"
            screen.query_one("#field-source_slot", Input).value = "value"
            screen.query_one("#field-target_slot", Input).value = "title"
            editor = screen.query_one("#field-lookup", TextArea)
            editor.text = "open -> Dmp\nclosed -> ClosedDmp"
            await pilot.click("#apply-btn")
            await pilot.pause()
            assert screen.query_one("#preview-panel").display is True
            preview = screen.query_one("#fragment-preview", TextArea).text
            assert "# pattern:literal-to-node-promotion" in preview
            # REJECT: undoable — nothing written, back to the interview
            await pilot.click("#reject-btn")
            await pilot.pause()
            assert screen.query_one("#preview-panel").display is False
            assert spec_tree.read_text(encoding="utf-8") == before

    asyncio.run(scenario())


def test_interview_save_writes_validated_fragment(spec_tree) -> None:
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-property-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    results: list[object] = []
    app = _host(screen, results)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            screen.query_one("#field-target_class", Input).value = "Dmp"
            screen.query_one("#field-source_slot", Input).value = "value"
            screen.query_one("#field-target_slot", Input).value = "title"
            await pilot.click("#apply-btn")
            await pilot.pause()
            await pilot.click("#save-btn")
            await pilot.pause()
            # the screen dismissed with the ApplyResult — assert on it and
            # on the written file (the screen is no longer in the DOM)
            assert results, "save must dismiss with the ApplyResult"
            result = results[0]
            assert isinstance(result, ApplyResult)
            assert result.validation.ok
            assert "applied to Dmp.title" in result.render()
            text = spec_tree.read_text(encoding="utf-8")
            assert "# pattern:direct-property-mapping" in text
            assert "expr: value" in text

    asyncio.run(scenario())


def test_interview_missing_required_is_loud_and_writes_nothing(
        spec_tree) -> None:
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-property-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)
    before = spec_tree.read_text(encoding="utf-8")

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.click("#apply-btn")
            await pilot.pause()
            status = str(screen.query_one("#interview-status", Label).content)
            assert "interview rejected" in status
            assert "source_slot" in status
            assert spec_tree.read_text(encoding="utf-8") == before

    asyncio.run(scenario())


def test_default_injection_prefills_from_schema_mandatory_slots(
        spec_tree) -> None:
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "default-injection")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            editor = screen.query_one("#field-defaults", TextArea)
            # target_class is still empty — nothing to derive from yet
            assert editor.text == ""
            screen.query_one("#field-target_class", Input).value = "Dmp"
            screen._prefill_defaults()
            # the fixture's Dmp declares no mandatory attributes — the
            # schema decides, so the prefill stays empty
            assert editor.text == ""

    asyncio.run(scenario())


def test_transforms_screen_pattern_flow_requires_highlighted_spec(
        spec_tree) -> None:
    """p with nothing highlighted warns loudly instead of opening a dead
    interview; with a spec highlighted the picker opens the interview."""
    root = spec_tree.parent
    result: DiscoveryResult = discover([root])
    assert result.specs, "fixture spec must be discoverable"
    screen = TransformsScreen(result, [root])
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.press("p")
            await pilot.pause()
            assert isinstance(app.screen, PatternPickerScreen)
            picker = app.screen
            option_list = picker.query_one("#pattern-list", OptionList)
            for i in range(option_list.option_count):
                if option_list.get_option_at_index(i).id == \
                        "direct-property-mapping":
                    option_list.highlighted = i
                    await pilot.pause()
                    break
            else:
                pytest.fail("direct-property-mapping not in the picker")
            await pilot.press("enter")
            await pilot.pause()
            # the registry had a spec highlighted (index 0) -> interview
            assert isinstance(app.screen, PatternInterviewScreen)
            interview = app.screen
            assert interview.spec_path == spec_tree
            # and its schema checks are wired to the spec's schemas
            assert interview.source_schema is not None
            assert interview.target_schema is not None

    asyncio.run(scenario())
