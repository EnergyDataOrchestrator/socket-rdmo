"""Headless TUI tests for the transformation generate/edit screens
(CF2-013-T02-S01 / T02-S02) — Textual App.run_test, no RDMO needed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from rdmo_questionary.pattern_catalogue import load_catalogue
from rdmo_questionary.transform_registry import DiscoveryResult, discover
from rdmo_questionary.transform_scaffold import (
    SchemaDiscovery,
    SchemaInfo,
    discover_schemas,
)
from rdmo_questionary.tui import (
    PatternPickerScreen,
    TransformEditScreen,
    TransformGenerateScreen,
    TransformsScreen,
)

try:
    import textual  # noqa: F401
    from textual.widgets import Label, OptionList, TextArea
except ImportError:  # pragma: no cover - safety net for unusual runner setups
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)


SCHEMA_YAML = """\
id: https://example.org/test-schema
name: test-schema
classes:
  Answer:
    attributes:
      attribute:
        range: string
"""

TARGET_YAML = """\
id: https://example.org/target-schema
name: target-schema
classes:
  Dmp:
    attributes:
      title:
        range: string
"""


@pytest.fixture
def schema_tree(tmp_path: Path) -> tuple[Path, Path, Path]:
    src_dir = tmp_path / "schemas"
    src_dir.mkdir()
    source = src_dir / "answers-source-schema.yaml"
    source.write_text(SCHEMA_YAML, encoding="utf-8")
    target = src_dir / "madmp-schema.yaml"
    target.write_text(TARGET_YAML, encoding="utf-8")
    root = tmp_path / "transformations"
    root.mkdir()
    return source, target, root


def _schemas(source: Path, target: Path) -> SchemaDiscovery:
    return discover_schemas([source.parent])


# ----------------------------------------------------------------------
# pattern catalogue picker (CF3-001-T01-S02)
# ----------------------------------------------------------------------

def test_pattern_picker_renders_catalogue_and_selects() -> None:
    """All 14 identifiers + 4 category headers render; selecting a pattern
    dismisses with its PatternSpec (note included)."""
    screen = PatternPickerScreen(load_catalogue())
    results: list[object] = []

    def _host():
        from textual.app import App

        class _Host(App):
            def on_mount(self) -> None:
                self.push_screen(screen, results.append)

        return _Host()

    app = _host()

    async def scenario() -> None:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            option_list = screen.query_one("#pattern-list", OptionList)
            assert option_list.option_count == 18  # 14 patterns + 4 headers
            # category headers are non-selectable guidance
            disabled = [option_list.get_option_at_index(i).disabled
                        for i in range(option_list.option_count)]
            assert disabled.count(True) == 4
            # select literal-to-node-promotion and confirm the choice
            for i in range(option_list.option_count):
                if option_list.get_option_at_index(i).id == "literal-to-node-promotion":
                    option_list.highlighted = i
                    await pilot.pause()
                    break
            else:
                pytest.fail("literal-to-node-promotion not rendered")
            await pilot.press("enter")
            await pilot.pause()
            assert results == [load_catalogue()[6]]  # document order: index 6

    asyncio.run(scenario())


# ----------------------------------------------------------------------
# generate screen (T02-S01)
# ----------------------------------------------------------------------

def test_generate_screen_scaffolds_draft(schema_tree) -> None:
    source, target, root = schema_tree
    schemas = _schemas(source, target)
    app_screen = TransformGenerateScreen(
        schemas=schemas, roots=[root])
    app = _single_screen_app(app_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            # both options lists show the two discovered schemas
            src = app_screen.query_one("#source-list", OptionList)
            tgt = app_screen.query_one("#target-list", OptionList)
            assert src.option_count == 2 and tgt.option_count == 2
            # source = first schema (index 0), target = second (index 1)
            src.highlighted = 0
            tgt.highlighted = 1
            await pilot.pause()
            await pilot.click("#generate-btn")
            await pilot.pause()
            status = str(app_screen.query_one("#generate-status", Label).content)
            assert "scaffolded" in status
            folder = root / "answers-source-schema__to__madmp-schema"
            assert (folder / "map.linkml-map.yaml").is_file()
            assert (folder / "README.md").is_file()

    asyncio.run(scenario())


def test_generate_screen_guards_default_picks(schema_tree) -> None:
    """With no explicit selection both lists highlight index 0 — the SAME
    schema — so the generate guard must fire loudly and write nothing."""
    source, target, root = schema_tree
    app_screen = TransformGenerateScreen(schemas=_schemas(source, target),
                                         roots=[root])
    app = _single_screen_app(app_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.click("#generate-btn")
            await pilot.pause()
            status = str(app_screen.query_one("#generate-status", Label).content)
            assert "scaffold failed" in status and "same file" in status
            assert not any(root.iterdir())  # nothing written

    asyncio.run(scenario())


def test_generate_screen_requires_picks_when_empty(tmp_path) -> None:
    """No schemas discovered → the pick-BOTH guard fires, nothing written."""
    root = tmp_path / "transformations"
    root.mkdir()
    app_screen = TransformGenerateScreen(schemas=SchemaDiscovery(), roots=[root])
    app = _single_screen_app(app_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.click("#generate-btn")
            await pilot.pause()
            status = str(app_screen.query_one("#generate-status", Label).content)
            assert "pick BOTH" in status
            assert not any(root.iterdir())  # nothing written

    asyncio.run(scenario())


def test_transforms_screen_bindings_open_new_screens(schema_tree) -> None:
    source, target, root = schema_tree
    result = discover([root])  # empty registry — g must still work
    screen = TransformsScreen(result, [root], schemas=_schemas(source, target),
                              schema_dirs=[source.parent])
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.press("g")
            await pilot.pause()
            assert isinstance(app.screen, TransformGenerateScreen)

    asyncio.run(scenario())


# ----------------------------------------------------------------------
# edit screen (T02-S02)
# ----------------------------------------------------------------------

def test_edit_screen_rejects_invalid_save(schema_tree) -> None:
    source, target, root = schema_tree
    folder = root / "draft"
    folder.mkdir()
    (folder / "s.yaml").write_text(SCHEMA_YAML, encoding="utf-8")
    (folder / "t.yaml").write_text(TARGET_YAML, encoding="utf-8")
    map_file = folder / "map.linkml-map.yaml"
    map_file.write_text(
        "id: x\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
        "class_derivations: {Dmp: {populated_from: Answer}}\n", encoding="utf-8")
    screen = TransformEditScreen(map_file)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            editor = screen.query_one("#spec-editor", TextArea)
            # break the spec: drop target_schema
            editor.text = "id: x\nsource_schema: s.yaml\n"
            await pilot.press("ctrl+s")
            await pilot.pause()
            status = str(screen.query_one("#edit-status", Label).content)
            assert "SAVE REJECTED" in status
            # the PREVIOUS content was restored (invalid spec never survives)
            data = yaml.safe_load(map_file.read_text())
            assert isinstance(data, dict)
            assert "target_schema" in data

    asyncio.run(scenario())


def test_edit_screen_saves_valid_spec(schema_tree) -> None:
    source, target, root = schema_tree
    folder = root / "draft"
    folder.mkdir()
    # the referenced schemas must EXIST relative to the spec (engine load)
    (folder / "s.yaml").write_text(SCHEMA_YAML, encoding="utf-8")
    (folder / "t.yaml").write_text(TARGET_YAML, encoding="utf-8")
    map_file = folder / "map.linkml-map.yaml"
    map_file.write_text(
        "id: x\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
        "class_derivations: {Dmp: {populated_from: Answer}}\n", encoding="utf-8")
    screen = TransformEditScreen(map_file)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            editor = screen.query_one("#spec-editor", TextArea)
            new_text = (
                "id: x\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
                "class_derivations:\n  Dmp:\n    populated_from: Answer\n"
                "  Project:\n    populated_from: Answer\n")
            editor.text = new_text
            await pilot.press("ctrl+s")
            await pilot.pause()
            status = str(screen.query_one("#edit-status", Label).content)
            assert "saved + validated" in status
            # round-trip: saved spec is discoverable, engine-loadable
            discovery = discover([folder])
            assert not discovery.errors
            assert [s.key for s in discovery.specs] == ["draft"]
            assert discovery.specs[0].class_count == 2

    asyncio.run(scenario())


def test_edit_screen_upfront_validation_of_broken_file(tmp_path: Path) -> None:
    junk = tmp_path / "junk.linkml-map.yaml"
    junk.write_text("just: a mapping\n", encoding="utf-8")
    screen = TransformEditScreen(junk)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            status = str(screen.query_one("#edit-status", Label).content)
            assert "INVALID" in status or "not a recognised" in status

    asyncio.run(scenario())


# ----------------------------------------------------------------------
# helper: bare app hosting one screen (no QuestionaryApp/RDMO machinery)
# ----------------------------------------------------------------------

def _single_screen_app(screen):
    from textual.app import App

    class _Host(App):
        def on_mount(self) -> None:
            self.push_screen(screen)

    return _Host()
