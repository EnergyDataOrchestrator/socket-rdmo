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

import pytest

from rdmo_questionary_tui.tui import ConfirmScreen, QuestionaryApp, PreviewScreen
from rdmo_questionary_tui.variants import get_variant

try:
    import textual  # noqa: F401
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
        async with app.run_test() as pilot:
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
