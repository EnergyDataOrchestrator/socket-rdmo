"""Headless tests for PreviewTransformationScreen (schema side-by-side +
mapping steps), driven via QuestionaryApp.run_test — no RDMO needed."""

from __future__ import annotations

import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

import pytest

from rdmo_questionary.tui import PreviewTransformationScreen, QuestionaryApp

try:
    import textual  # noqa: F401
    from textual.widgets import Label, Markdown, Static
except ImportError:  # pragma: no cover
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)

SOURCE_SCHEMA = """\
id: https://example.org/source
name: source-schema
classes:
  Device:
    slots: [short_name]
slots:
  short_name: {}
"""

TARGET_SCHEMA = """\
id: https://example.org/target
name: target-schema
classes:
  Sensor:
    attributes:
      title:
        range: string
"""

SPEC = """\
id: https://example.org/trafos/test
title: test trafo
source_schema: source-schema.yaml
target_schema: target-schema.yaml
class_derivations:
  Sensor:
    populated_from: Device
    slot_derivations:
      title:
        expr: short_name
"""

BROKEN_SPEC = """\
id: https://example.org/trafos/broken
title: broken trafo
source_schema: missing-source.yaml
target_schema: target-schema.yaml
class_derivations:
  Sensor:
    populated_from: Device
"""


def _write_tree(tmp_path: Path, spec_text: str) -> Path:
    (tmp_path / "source-schema.yaml").write_text(SOURCE_SCHEMA, encoding="utf-8")
    (tmp_path / "target-schema.yaml").write_text(TARGET_SCHEMA, encoding="utf-8")
    spec = tmp_path / "map.linkml-map.yaml"
    spec.write_text(spec_text, encoding="utf-8")
    return spec


@asynccontextmanager
async def screen_app(screen: PreviewTransformationScreen):
    """Drive one screen inside a headless QuestionaryApp."""
    app = QuestionaryApp(dry_run=True)
    async with app.run_test() as pilot:
        app.push_screen(screen)
        await pilot.pause()
        yield app, pilot


def _pane_markdown(screen: PreviewTransformationScreen, pane_id: str) -> str:
    return screen.query_one(f"#{pane_id} Markdown", Markdown).source


def test_preview_screen_renders_panes(tmp_path: Path) -> None:
    spec = _write_tree(tmp_path, SPEC)
    screen = PreviewTransformationScreen(spec)

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            for _ in range(20):
                if screen.query("#preview-source-pane Markdown"):
                    break
                await pilot.pause()
            else:
                pytest.fail("preview markdown never mounted")
            await pilot.pause()
            source_md = _pane_markdown(screen, "preview-source-pane")
            target_md = _pane_markdown(screen, "preview-target-pane")
            steps_md = _pane_markdown(screen, "preview-steps-pane")
            assert "#### Device" in source_md
            assert "Source schema" in source_md
            assert "#### Sensor" in target_md
            assert "**Sensor** ← `Device`" in steps_md
            assert "**UNTAGGED**" in steps_md
            # loading placeholders are gone
            assert not screen.query("#preview-source-pane-loading")

    asyncio.run(scenario())


def test_preview_screen_fails_loudly_on_broken_spec(tmp_path: Path) -> None:
    spec = _write_tree(tmp_path, BROKEN_SPEC)
    screen = PreviewTransformationScreen(spec)

    async def scenario() -> None:
        async with screen_app(screen) as (app, pilot):
            for _ in range(20):
                if screen.query("#preview-steps-pane Static"):
                    break
                await pilot.pause()
            else:
                pytest.fail("error static never mounted")
            await pilot.pause()
            error = screen.query_one("#preview-steps-pane Static", Static)
            assert "Preview failed" in str(error.content)
            assert "missing-source.yaml" in str(error.content)

    asyncio.run(scenario())
