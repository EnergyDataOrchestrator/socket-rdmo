"""Headless TUI tests for the round-trip crate composer (FEAT-018 TUI) —
Textual App.run_test; the real round trip runs against the repo seed, no
RDMO instance needed."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rdmo_questionary_tui.roundtrip_crate import (
    SeedInfo,
    discover_seeds,
)
from rdmo_questionary_tui.tui import RoundtripComposerScreen

try:
    import textual  # noqa: F401
    from textual.widgets import Button, Input, Label, ListView, RadioSet, TextArea
except ImportError:  # pragma: no cover - safety net for unusual runner setups
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)

REPO_ROOT = Path(__file__).resolve().parents[4]


# --------------------------------------------------------------------------- #
# seed discovery (pure)
# --------------------------------------------------------------------------- #

def test_discover_seeds_only_lists_valid_answer_seeds(tmp_path: Path) -> None:
    good = tmp_path / "seeds" / "ground-truth-answers.json"
    good.parent.mkdir()
    good.write_text(json.dumps({"answers": [{"attribute": "a", "text": "x"},
                                           {"attribute": "b", "text": "y"}]}))
    not_a_seed = tmp_path / "seeds" / "meta.json"
    not_a_seed.write_text(json.dumps({"projects": []}))
    broken = tmp_path / "seeds" / "broken.json"
    broken.write_text("{not json")
    (tmp_path / "other").mkdir()

    seeds = discover_seeds([tmp_path / "seeds", tmp_path / "other"])
    assert [s.path for s in seeds] == [good]
    assert seeds[0].answer_count == 2


def test_discover_seeds_env_dirs(monkeypatch, tmp_path: Path) -> None:
    from rdmo_questionary_tui.roundtrip_crate import SEED_DIRS_ENV_VAR

    seed = tmp_path / "s.json"
    seed.write_text(json.dumps({"answers": []}))
    monkeypatch.setenv(SEED_DIRS_ENV_VAR, str(tmp_path))
    seeds = discover_seeds()
    assert seed in [s.path for s in seeds]


def test_default_seed_dirs_include_testing() -> None:
    from rdmo_questionary_tui.roundtrip_crate import default_seed_dirs

    dirs = default_seed_dirs()
    assert any(d.name == "testing" for d in dirs)


# --------------------------------------------------------------------------- #
# composer screen (choices, not questions)
# --------------------------------------------------------------------------- #

def _single_screen_app(screen):
    from textual.app import App

    class _Host(App):
        def on_mount(self) -> None:
            self.push_screen(screen)

    return _Host()


@pytest.fixture
def composer_screen(tmp_path: Path) -> RoundtripComposerScreen:
    from rdmo_questionary_tui.transform_registry import discover, default_roots

    seed_dir = tmp_path / "seeds"
    seed_dir.mkdir()
    seed = seed_dir / "composer-seed.json"
    seed.write_text(json.dumps({"answers": [
        {"attribute": "project/costs/creation/personnel", "text": "5"},
        {"attribute": "project/dataset/id", "text": "composer set"},
    ]}))
    roots = [REPO_ROOT / "schema" / "transformations"]
    return RoundtripComposerScreen(
        crate_home=tmp_path / "home",
        result=discover(roots),
        seeds=[SeedInfo(path=seed, answer_count=2)],
        roots=roots)


def test_composer_lists_choices_and_previews(composer_screen: RoundtripComposerScreen) -> None:
    app = _single_screen_app(composer_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            spec_list = composer_screen.query_one("#rt-spec-list", ListView)
            seed_list = composer_screen.query_one("#rt-seed-list", ListView)
            assert len(spec_list.children) >= 1
            assert len(seed_list.children) == 1
            preview = composer_screen.query_one("#rt-preview-text", Label).content
            assert "answers__to__madmp" in preview
            assert "composer-seed.json" in preview

    asyncio.run(scenario())


def test_composer_run_requires_choices(composer_screen: RoundtripComposerScreen) -> None:
    app = _single_screen_app(composer_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            # no seed chosen: clear the list, then run — must refuse loudly
            composer_screen.query_one("#rt-seed-list", ListView).clear()
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()
            status = composer_screen.query_one("#rt-status", TextArea).text
            assert "crate written" not in status
            assert status == ""

    asyncio.run(scenario())


def test_composer_creates_crate_end_to_end(
        composer_screen: RoundtripComposerScreen) -> None:
    app = _single_screen_app(composer_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            await pilot.press("r")
            for _ in range(120):  # the round trip runs in a worker thread
                await pilot.pause(0.25)
                status = composer_screen.query_one("#rt-status", TextArea).text
                if "crate written" in status or "ERROR" in status:
                    break
            status = composer_screen.query_one("#rt-status", TextArea).text
            assert "crate written" in status, status
            assert "parity:" in status
            crate = composer_screen.created_crate
            assert crate is not None and crate.is_dir()
            assert (crate / "ro-crate-metadata.json").is_file()
            assert Path(str(crate) + ".zip").is_file()

    asyncio.run(scenario())


def test_composer_custom_destination_choice(
        composer_screen: RoundtripComposerScreen) -> None:
    app = _single_screen_app(composer_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            dest_set = composer_screen.query_one("#rt-dest-set", RadioSet)
            dest_input = composer_screen.query_one("#rt-dest-input", Input)
            assert dest_input.disabled
            # switch to the custom-path radio option (focus the set first;
            # down moves the selection, space presses it)
            dest_set.focus()
            await pilot.press("down")
            await pilot.press("space")
            await pilot.pause()
            assert not dest_input.disabled
            custom = composer_screen.crate_home / "custom-home"
            dest_input.value = str(custom)
            assert composer_screen._destination() == custom
            # back to the vault default
            await pilot.press("up")
            await pilot.press("space")
            await pilot.pause()
            assert dest_input.disabled
            assert composer_screen._destination() == composer_screen.crate_home
            assert dest_set.pressed_index == 0

    asyncio.run(scenario())


def test_composer_currency_option_choice(
        composer_screen: RoundtripComposerScreen) -> None:
    app = _single_screen_app(composer_screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            assert composer_screen._apply_currency_cv() is True
            cv_set = composer_screen.query_one("#rt-cv-set", RadioSet)
            cv_set.focus()
            await pilot.press("down")
            await pilot.press("space")
            await pilot.pause()
            assert composer_screen._apply_currency_cv() is False

    asyncio.run(scenario())
