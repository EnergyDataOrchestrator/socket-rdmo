"""Headless TUI tests for the pattern-driven edit screens (CF3-001-T02):
the interview → preview → save/reject flow on top of the registry.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from rdmo_questionary.pattern_catalogue import load_catalogue
from rdmo_questionary.pattern_interview import (
    CLASS_FIELD_SIDE,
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
  Response:
    attributes:
      text:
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
  Project:
    attributes:
      name:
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
                if field_.key in CLASS_FIELD_SIDE:
                    assert isinstance(widget, OptionList), field_.key
                elif field_.kind == "text":
                    assert isinstance(widget, Input), field_.key
                else:
                    assert isinstance(widget, TextArea), field_.key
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
            screen.query_one("#field-target_class", OptionList).highlighted = 0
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
            screen.query_one("#field-target_class", OptionList).highlighted = 0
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
            # target_class is a selection list — nothing highlighted yet
            assert editor.text == ""
            screen.query_one("#field-target_class", OptionList).highlighted = 0
            screen._prefill_defaults()
            # the schema decides: Dmp declares no mandatory attributes —
            # prefill stays empty
            assert editor.text == ""

    asyncio.run(scenario())


# ----------------------------------------------------------------------
# class selection: selectable lists + preselection from the spec
# ----------------------------------------------------------------------

def test_class_fields_render_as_selectable_lists_with_info(spec_tree) -> None:
    """direct-class-mapping: source/target class names are SELECTED from
    the schemas (with slot/mandatory counts), not typed; the already-derived
    target is marked."""
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-class-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            source_list = screen.query_one("#field-source_class", OptionList)
            target_list = screen.query_one("#field-target_class", OptionList)
            source_labels = [str(source_list.get_option_at_index(i).prompt)
                             for i in range(source_list.option_count)]
            target_labels = [str(target_list.get_option_at_index(i).prompt)
                             for i in range(target_list.option_count)]
            assert len(source_labels) == 2  # Answer, Response
            assert any("Answer" in l and "1 slot" in l for l in source_labels)
            assert len(target_labels) == 2  # Dmp, Project
            assert any("Dmp" in l and "already derived" in l
                       for l in target_labels)
            assert any("Project" in l and "already derived" not in l
                       for l in target_labels)

    asyncio.run(scenario())


def test_target_class_preselected_when_transformation_exists(spec_tree) -> None:
    """The spec derives Dmp from Answer: on mount the source list highlights
    Answer and the target list preselects Dmp ('already derived'). Choosing
    another source clears the match (no phantom preselect)."""
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-class-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            source_list = screen.query_one("#field-source_class", OptionList)
            target_list = screen.query_one("#field-target_class", OptionList)
            source_option = source_list.get_option_at_index(
                source_list.highlighted or 0)
            assert str(source_option.id) == "Answer"
            target_highlight = target_list.highlighted
            assert target_highlight is not None, "target must be preselected"
            target_option = target_list.get_option_at_index(target_highlight)
            assert str(target_option.id) == "Dmp"
            # switching the source away clears the preselect target
            response_index = next(
                i for i in range(source_list.option_count)
                if str(source_list.get_option_at_index(i).id) == "Response")
            source_list.highlighted = response_index
            await pilot.pause()
            assert target_list.highlighted is None  # no stale preselect

    asyncio.run(scenario())


def test_applying_to_already_derived_target_is_loud(spec_tree) -> None:
    """Preselected 'already derived' target + Save: loud refusal naming the
    class, spec untouched (the steward edits the existing derivation)."""
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-class-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)
    before = spec_tree.read_text(encoding="utf-8")

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()  # initial preselect: Answer -> Dmp
            await pilot.click("#apply-btn")
            await pilot.pause()
            assert screen.query_one("#preview-panel").display is True
            await pilot.click("#save-btn")
            await pilot.pause()
            status = str(screen.query_one("#interview-status", Label).content)
            assert "already derived" in status and "Dmp" in status
            assert spec_tree.read_text(encoding="utf-8") == before

    asyncio.run(scenario())


def test_slot_level_target_lists_only_derived_classes(spec_tree) -> None:
    """Slot-level patterns land INSIDE an existing derivation: the target
    list shows the spec's derived classes with their populated_from."""
    pattern = next(p for p in load_catalogue()
                   if p.identifier == "direct-property-mapping")
    screen = PatternInterviewScreen(pattern, spec_tree)
    app = _host(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            target_list = screen.query_one("#field-target_class", OptionList)
            assert target_list.option_count == 1
            label = str(target_list.get_option_at_index(0).prompt)
            assert "Dmp" in label and "populated_from: Answer" in label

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
