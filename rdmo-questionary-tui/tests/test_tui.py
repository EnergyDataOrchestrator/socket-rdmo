"""Headless tests for the Textual TUI (T03-S01 / T03-S02).

These use Textual's ``App.run_test`` so they need no real RDMO — the app is
driven in ``dry_run`` mode, which swaps in a :class:`FakeRdmoConnection`.
They cover the previously-broken ``_selected_key`` (which used the removed
``DataTable.get_row_coordinate`` API), the preview-before-add flow, the
remove/confirm flow and the catalog-based installed check.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rdmo_questionary_tui import dropin
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection
from rdmo_questionary_tui.tui import (
    ConfirmScreen,
    DropinScreen,
    PreviewScreen,
    QuestionaryApp,
)
from rdmo_questionary_tui.variants import OEP, all_variants, get_variant

try:
    import textual  # noqa: F401
    from textual.widgets import Button
except ImportError:  # pragma: no cover - safety net for unusual runner setups
    pytest.skip("textual not importable; TUI tests skipped", allow_module_level=True)


def _make_app() -> QuestionaryApp:
    return QuestionaryApp(dry_run=True)


def test_selected_key_tracks_cursor_over_rows() -> None:
    """_selected_key returns the variant key under the DataTable cursor."""
    app = _make_app()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            assert app._selected_key() == "oep"
            await pilot.press("down")
            assert app._selected_key() == "kit"
            await pilot.press("down")
            assert app._selected_key() == "dublin-core"

    asyncio.run(scenario())


def test_preview_selected_opens_preview_screen() -> None:
    """Press 'p' on the selected row opens the PreviewScreen."""
    app = _make_app()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            await pilot.press("p")
            assert isinstance(app.screen, PreviewScreen)
            # pop back to the main screen
            await pilot.press("escape")
            assert not isinstance(app.screen, PreviewScreen)

    asyncio.run(scenario())


def test_remove_selected_shows_confirm_and_dismisses() -> None:
    """The remove action opens the ConfirmScreen and does not crash.

    Regression for the NoActiveWorker traceback: the variant must travel on the
    screen (not as a third positional arg to push_screen, which Textual treats
    as the truthy ``wait_for_dismiss`` flag).
    """
    app = _make_app()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            await pilot.press("r")
            assert isinstance(app.screen, ConfirmScreen)
            # confirm the removal (pushes the dismiss result back to the app)
            await pilot.press("y")
            await pilot.pause()
            assert not isinstance(app.screen, ConfirmScreen)

    asyncio.run(scenario())


def test_installed_requires_own_catalog_not_shared_sections() -> None:
    """_installed keys on the inspect's ``catalogs``, not ``sections``.

    Regression: sections are shared across OEP/KIT/DC, so keying on sections
    made ``add oep`` report all three variants as installed. (That the inspect
    script filters catalogs per variant is covered by
    ``test_orm_inspect_script_scopes_to_variant_catalog_and_kit_scope``.)
    """
    app = _make_app()
    app.dry_run = False  # exercise the inspect path (still via FakeRdmoConnection)

    def _state(catalogs: list[str], sections: list[str]) -> str:
        return "RESULT " + json.dumps(
            {"catalogs": catalogs, "sections": sections,
             "attributes": [], "options": [], "optionsets": []})

    async def scenario() -> None:
        async with app.run_test():
            # shared sections present but no catalog -> NOT installed
            app.conn.stdout = _state(
                [],
                ["https://kit.edu/terms/questions/sections/pigeon_publication_settings"])
            assert app._installed(get_variant("oep")) is False
            # the variant's own catalog exists -> installed
            app.conn.stdout = _state(
                ["https://kit.edu/terms/questions/catalog/pigeon"], [])
            assert app._installed(get_variant("oep")) is True

    asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# DOI drop-in screen (FEAT-013 / CF1-015-T03-S02)
# --------------------------------------------------------------------------- #
EDO_PREFIX = "https://kit.edu/terms/domain/"


def _dropin_report_stdout(status="mapped", kind="text") -> str:
    payload = {
        "catalog_uri": "https://kit.edu/terms/questions/catalog/pigeon",
        "entries": [{
            "intent": "creator", "kind": kind,
            "attribute_uri": EDO_PREFIX + "project/dataset/creator",
            "collection_index": 0, "in_dataset_set": False,
            "status": status, "attribute_path": "project/dataset/creator",
            "question_uri": "q", "value_type": "text",
            "is_collection": False, "option_uri": "",
            "option_text_resolved": "", "expected": "",
        }],
        "mandatory_open": [],
    }
    return "RESULT " + json.dumps(payload, sort_keys=True) + "\n"


def _make_dropin_app() -> QuestionaryApp:
    app = QuestionaryApp(dry_run=True)
    return app


def test_dropin_binding_opens_screen_with_all_variants_in_dry_run() -> None:
    """'d' opens the drop-in screen; dry-run offers every variant."""
    app = _make_dropin_app()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            await pilot.press("d")
            assert isinstance(app.screen, DropinScreen)
            assert app.screen.variants == list(all_variants())
            await pilot.press("escape")
            assert not isinstance(app.screen, DropinScreen)

    asyncio.run(scenario())


def _report_from(variant, stdout: str):
    from rdmo_questionary_tui.feasibility import report_from_stdout

    return report_from_stdout(variant, stdout)


def test_dropin_screen_render_gates_create_button() -> None:
    """_show_report enables 'create' only for a FEASIBLE verdict."""
    app = _make_dropin_app()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            screen = DropinScreen(app.conn, [OEP])
            await app.push_screen(screen)
            await pilot.pause()
            create = screen.query_one("#create")

            # feasible report -> create enabled
            screen._show_report(dropin.DropinResult(
                doi="10.1/x", variant=OEP,
                meta={"title": "T", "doi": "10.1/x"}, mapped=(),
                report=_report_from(OEP, _dropin_report_stdout("mapped"))))
            await pilot.pause()
            assert create.disabled is False
            assert screen.status_text.startswith("FEASIBLE")
            assert "verdict: FEASIBLE" in screen.report_text

            # infeasible report -> create disabled
            screen._show_report(dropin.DropinResult(
                doi="10.1/x", variant=OEP,
                meta={"title": "T", "doi": "10.1/x"}, mapped=(),
                report=_report_from(
                    OEP, _dropin_report_stdout("option miss", kind="option"))))
            await pilot.pause()
            assert create.disabled is True
            assert screen.status_text.startswith("NOT FEASIBLE")

    asyncio.run(scenario())


def test_dropin_screen_worker_produces_report_and_verdict(monkeypatch) -> None:
    """Pressing 'c' runs the feasibility worker and renders the report."""
    payload = json.loads(
        (Path(__file__).parent / "fixtures"
         / "datacite-10.5445-ir-1000162908.json").read_text())
    monkeypatch.setattr(dropin, "fetch_doi_metadata",
                        lambda doi, doi_json=None: payload)

    app = _make_dropin_app()
    app.conn.stdout = _dropin_report_stdout("mapped")

    async def scenario() -> None:
        async with app.run_test() as pilot:
            screen = DropinScreen(app.conn, [OEP])
            await app.push_screen(screen)
            await pilot.pause()
            # the DOI Input owns printable keys — drive the button, not 'c'
            await pilot.click("#check")
            for _ in range(20):
                await pilot.pause()
            assert screen.result is not None, "worker produced no result"
            assert screen.result.feasible
            assert screen.result.variant is OEP
            assert "verdict: FEASIBLE" in screen.report_text

    asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# DOI drop-in creation (FEAT-013 / CF1-015-T04)
# --------------------------------------------------------------------------- #
class CreationFakeConn(FakeRdmoConnection):
    """FakeRdmoConnection that serves a creation ``RESULT`` for the write
    payload (sentinel ``payload_json``) and the canned stdout otherwise."""

    def __init__(self):
        super().__init__()
        self.creation_stdout = "RESULT " + json.dumps({
            "project_id": 42, "title": "Semantico",
            "catalog_uri": "https://kit.edu/terms/questions/catalog/pigeon",
            "values": 1, "set_values": 0, "skipped": [],
            "xml_out": "/tmp/doi.project.xml"}) + "\n"

    def run_python(self, script):
        if "payload_json" in script:
            self.stdout = self.creation_stdout
        return super().run_python(script)


def test_dropin_screen_create_button_runs_creation_worker() -> None:
    """Clicking 'create' on a feasible report creates the project (T04)."""
    app = _make_dropin_app()
    app.conn = CreationFakeConn()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            screen = DropinScreen(app.conn, [OEP])
            await app.push_screen(screen)
            await pilot.pause()
            screen._show_report(dropin.DropinResult(
                doi="10.1/x", variant=OEP,
                meta={"title": "Semantico", "doi": "10.1/x"}, mapped=(),
                report=_report_from(OEP, _dropin_report_stdout("mapped"))))
            await pilot.pause()
            # #create sits below the report scroll (off-viewport) — press it
            # directly instead of pilot.click
            screen.query_one("#create", Button).press()
            for _ in range(20):
                await pilot.pause()
            assert screen.status_text.startswith("Created project #42"), \
                screen.status_text
            # after success the report is consumed: create stays disabled
            assert screen.result is None
            assert screen.query_one("#create").disabled is True

    asyncio.run(scenario())
