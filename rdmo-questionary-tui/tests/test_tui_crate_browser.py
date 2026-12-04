"""Headless TUI tests for the round-trip crate browser (CF2-014-T02-S02) —
Textual App.run_test, no RDMO needed, verifier injected (no engine runs).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rdmo_questionary_tui.roundtrip_crate import PROFILE_ID, VerifyResult
from rdmo_questionary_tui.tui import CrateBrowserScreen

try:
    import textual  # noqa: F401
    from textual.widgets import Label, ListView
except ImportError:  # pragma: no cover - safety net for unusual runner setups
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)


def _write_crate(home: Path, name: str, *, parity_verdict: str = "IDENTICAL",
                 broken: bool = False) -> Path:
    """A minimal crate folder with recipe + evidence (no engine execution)."""
    crate = home / name
    (crate / "data" / "inputs").mkdir(parents=True)
    (crate / "data" / "spec").mkdir(parents=True)
    (crate / "data" / "outputs").mkdir(parents=True)
    (crate / "data" / "evidence").mkdir(parents=True)
    (crate / "provenance").mkdir(parents=True)
    seed = crate / "data/inputs/seed.json"
    if broken:
        seed.write_text("not the recorded bytes")
        sha = "0" * 64  # manifest will not match → reader must reject loudly
    else:
        seed.write_text('{"answers": []}')
        import hashlib

        sha = hashlib.sha256(seed.read_bytes()).hexdigest()
    (crate / "provenance/recipe.json").write_text(json.dumps({
        "profile": PROFILE_ID,
        "created_utc": "2026-12-03T12:00:00Z",
        "transformation": {"key": "answers__to__madmp",
                           "source": "answers", "target": "madmp"},
        "engines": {"linkml-map": {"spec_file": "map.linkml-map.yaml",
                                   "params": {"engine": "linkml-map",
                                              "sections": None,
                                              "apply_currency_cv": True}},
                    "bespoke": {"spec_file": "madmp-export.mapping.yaml",
                                "params": {"engine": "bespoke",
                                           "sections": None,
                                           "apply_currency_cv": True}}},
        "manifest": [{"name": "seed", "path": "data/inputs/seed.json",
                      "sha256": sha}],
        "tool_versions": {"rdmo-questionary-tui": "test"},
        "command": "test",
    }))
    (crate / "data/evidence/structural.json").write_text(json.dumps(
        {"linkml-map": {"passed": 37, "total": 37, "failed": []},
         "bespoke": {"passed": 37, "total": 37, "failed": []}}))
    (crate / "data/evidence/parity.json").write_text(json.dumps(
        {"verdict": parity_verdict, "deviation_count": 0, "deviations": []}))
    (crate / "data/outputs/linkml-map.json").write_text("{}")
    (crate / "data/outputs/bespoke.json").write_text("{}")
    (crate / "ro-crate-metadata.json").write_text("{}")
    return crate


def _single_screen_app(screen):
    from textual.app import App

    class _Host(App):
        def on_mount(self) -> None:
            self.push_screen(screen)

    return _Host()


def test_crate_browser_lists_crates_and_shows_evidence(tmp_path: Path) -> None:
    home = tmp_path / "09_ROCrates"
    _write_crate(home, "20261203-120000-answers__to__madmp")
    screen = CrateBrowserScreen(home)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            list_view = screen.query_one("#crate-list", ListView)
            assert len(list_view.children) == 1
            # evidence pane shows the recorded verdict + structural state
            pane = str(screen.query_one("#crate-evidence-text", Label).content)
            assert "answers__to__madmp" in pane
            assert "IDENTICAL" in pane
            assert "37/37" in pane

    asyncio.run(scenario())


def test_crate_browser_guided_rerun_shows_loud_verdict(tmp_path: Path) -> None:
    home = tmp_path / "09_ROCrates"
    crate = _write_crate(home, "20261203-120001-answers__to__madmp")
    calls: list[Path] = []

    def fake_verifier(path: Path) -> VerifyResult:
        calls.append(path)
        return VerifyResult(verdict="REPRODUCIBLE", crate=path,
                            reasons=[], deviations=[], structural={})

    screen = CrateBrowserScreen(home, verifier=fake_verifier)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            await pilot.press("v")
            await pilot.pause()
            assert calls == [crate]
            status = str(screen.query_one("#crate-status", Label).content)
            assert "REPRODUCIBLE" in status

    asyncio.run(scenario())


def test_crate_browser_flags_broken_crate_loudly(tmp_path: Path) -> None:
    home = tmp_path / "09_ROCrates"
    _write_crate(home, "20261203-120002-answers__to__madmp", broken=True)
    screen = CrateBrowserScreen(home)
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            # the broken crate stays VISIBLE (not dropped) and the pane is loud
            list_view = screen.query_one("#crate-list", ListView)
            assert len(list_view.children) == 1
            pane = str(screen.query_one("#crate-evidence-text", Label).content)
            assert "ERROR" in pane
            assert "hash mismatch" in pane

    asyncio.run(scenario())


def test_crate_browser_empty_home_is_loud(tmp_path: Path) -> None:
    screen = CrateBrowserScreen(tmp_path / "does-not-exist")
    app = _single_screen_app(screen)

    async def scenario() -> None:
        async with app.run_test(size=(120, 60)) as pilot:
            await pilot.pause()
            status = str(screen.query_one("#crate-status", Label).content)
            assert "no crates found" in status

    asyncio.run(scenario())
