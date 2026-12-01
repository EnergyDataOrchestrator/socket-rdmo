"""Unit tests for the DOI drop-in UX surfaces (FEAT-013 / CF1-015-T03).

Covers :mod:`rdmo_questionary_tui.dropin` (orchestration + installed-catalog
resolution) and the CLI ``add-project`` command (exit codes 0 / 2 / 1).  No
live RDMO: the ORM half runs through :class:`FakeRdmoConnection` with canned
``RESULT`` payloads, the DataCite fetch is replaced by the cached fixture.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rdmo_questionary_tui import cli, dropin
from rdmo_questionary_tui.dropin import (
    EXIT_ERROR,
    EXIT_NOT_FEASIBLE,
    EXIT_OK,
    DropinResult,
    installed_variants,
    resolve_catalog,
    run_feasibility,
)
from rdmo_questionary_tui.doi_plan import EDO_DOMAIN_PREFIX
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection
from rdmo_questionary_tui.variants import OEP, ZENODO, all_variants

FIXTURE = Path(__file__).parent / "fixtures" / "datacite-10.5445-ir-1000162908.json"

CATALOG = "https://kit.edu/terms/questions/catalog/pigeon"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def feasibility_stdout(entries, mandatory_open=None) -> str:
    payload = {"catalog_uri": CATALOG, "entries": entries,
               "mandatory_open": mandatory_open or []}
    return "RESULT " + json.dumps(payload, sort_keys=True) + "\n"


def feasible_entry(intent="creator") -> dict:
    return {
        "intent": intent, "kind": "text",
        "attribute_uri": EDO_DOMAIN_PREFIX + "project/dataset/creator",
        "collection_index": 0, "in_dataset_set": False,
        "status": "mapped", "attribute_path": "project/dataset/creator",
        "question_uri": "q", "value_type": "text", "is_collection": False,
        "option_uri": "", "option_text_resolved": "", "expected": "",
    }


def infeasible_entry(intent="platform") -> dict:
    entry = feasible_entry(intent)
    # option-bearing kind: only an option miss on an option/option+text kind
    # is a blocker (a text entry with 'option miss' would be a warning)
    entry.update(kind="option", status="option miss", expected="Open Access")
    return entry


class RoutingFake(FakeRdmoConnection):
    """Serves inspect stdout per variant, feasibility stdout otherwise.

    The feasibility payload embeds ``entries_json`` and the creation payload
    ``payload_json``; the inspect payload has neither.  For inspects, only
    the catalog URIs this fake was told about that appear in the script are
    reported — so install state is per-variant.
    """

    def __init__(self, installed_catalogs=()):
        super().__init__()
        self.installed_catalogs = list(installed_catalogs)
        self.feasibility_entries = [feasible_entry()]
        self.creation_calls: list[str] = []
        self.creation_stdout = "RESULT " + json.dumps({
            "project_id": 42, "title": "Semantico", "catalog_uri": CATALOG,
            "values": 1, "set_values": 0, "skipped": [],
            "xml_out": "/tmp/x.xml"}) + "\n"

    def run_python(self, script):
        if "entries_json" in script:
            self.stdout = feasibility_stdout(self.feasibility_entries)
        elif "payload_json" in script:
            self.creation_calls.append(script)
            self.stdout = self.creation_stdout
        else:
            self.stdout = "RESULT " + json.dumps({
                "catalogs": [u for u in self.installed_catalogs
                             # quoted, so 'pigeon' does not match 'pigeon_kit'
                             if f"'{u}'" in script],
                "sections": [], "attributes": [], "options": [],
                "optionsets": []}) + "\n"
        return super().run_python(script)


@pytest.fixture
def fetch_patched(monkeypatch):
    """Replace the DataCite fetch with the cached fixture payload."""
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    seen = {}

    def fake_fetch(doi, doi_json=None):
        seen["doi"] = doi
        seen["doi_json"] = doi_json
        return payload

    monkeypatch.setattr(dropin, "fetch_doi_metadata", fake_fetch)
    return seen


# ---------------------------------------------------------------------------
# run_feasibility (orchestration)
# ---------------------------------------------------------------------------
def test_run_feasibility_returns_complete_result(fetch_patched):
    conn = FakeRdmoConnection(stdout=feasibility_stdout([feasible_entry()]))
    result = run_feasibility(conn, "10.5445/IR/1000162908", OEP)

    assert fetch_patched["doi"] == "10.5445/IR/1000162908"
    assert isinstance(result, DropinResult)
    assert result.variant is OEP
    assert result.feasible
    assert result.mapped, "the fixture plan maps intents onto oep"
    rendered = result.render()
    assert "Feasibility for catalog 'oep'" in rendered
    assert "verdict: FEASIBLE" in rendered


def test_run_feasibility_with_cached_json_file(tmp_path):
    """doi_json replaces the API fetch (offline mode) — no monkeypatching."""
    cache = tmp_path / "doi.json"
    cache.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    conn = FakeRdmoConnection(stdout=feasibility_stdout([feasible_entry()]))
    result = run_feasibility(conn, "unused-doi", OEP, doi_json=cache)
    assert result.feasible
    assert result.meta["doi"]  # metadata came from the cached file


# ---------------------------------------------------------------------------
# installed-catalog resolution
# ---------------------------------------------------------------------------
def test_installed_variants_keys_on_own_catalog():
    conn = RoutingFake(installed_catalogs=[OEP.catalog_uris[0]])
    installed = installed_variants(conn)
    assert [v.key for v in installed] == ["oep"]


def test_installed_variants_empty_when_no_catalog():
    conn = RoutingFake()
    assert installed_variants(conn) == []


def test_resolve_catalog_prefers_explicit_key():
    conn = RoutingFake()
    assert resolve_catalog(conn, "zenodo") is ZENODO


def test_resolve_catalog_falls_back_to_first_installed():
    conn = RoutingFake(installed_catalogs=[ZENODO.catalog_uris[0]])
    assert resolve_catalog(conn, None) is ZENODO


def test_resolve_catalog_errors_without_install(capsys):
    conn = RoutingFake()  # no catalogs anywhere
    with pytest.raises(RuntimeError, match="no installed catalog"):
        resolve_catalog(conn, None)


# ---------------------------------------------------------------------------
# CLI add-project: exit codes 0 / 2 / 1
# ---------------------------------------------------------------------------
@pytest.fixture
def fake_conn(monkeypatch):
    conn = RoutingFake()
    monkeypatch.setattr(cli, "_make_conn", lambda args: conn)
    return conn


def test_cli_feasible_exits_zero(fake_conn, fetch_patched, capsys):
    rc = cli.main(["add-project", "10.5445/IR/1000162908", "--catalog", "oep"])
    assert rc == EXIT_OK
    out = capsys.readouterr().out
    assert "verdict: FEASIBLE" in out
    assert "Created project #42 'Semantico'" in out


def test_cli_infeasible_exits_two(fake_conn, fetch_patched, capsys):
    fake_conn.feasibility_entries = [feasible_entry(), infeasible_entry()]
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == EXIT_NOT_FEASIBLE
    err = capsys.readouterr().err
    assert "Drop-in blocked" in err


def test_cli_dry_run_reports_and_skips_creation(fake_conn, fetch_patched, capsys):
    rc = cli.main(["--dry-run", "add-project", "--catalog", "oep"])
    assert rc == EXIT_OK
    out = capsys.readouterr().out
    assert "[dry-run] feasibility only" in out
    assert "CF1-015-T04" not in out


def test_cli_dry_run_requires_catalog(fake_conn, fetch_patched, capsys):
    rc = cli.main(["--dry-run", "add-project"])
    assert rc == EXIT_ERROR
    assert "--catalog" in capsys.readouterr().err


def test_cli_picks_first_installed_without_catalog(fake_conn, fetch_patched,
                                                   capsys):
    fake_conn.installed_catalogs = [ZENODO.catalog_uris[0]]
    rc = cli.main(["add-project"])
    assert rc == EXIT_OK
    out = capsys.readouterr().out
    assert "first installed catalog: zenodo" in out
    assert "Feasibility for catalog 'zenodo'" in out
    assert "Created project #42" in out


def test_cli_instance_error_exits_one(fake_conn, fetch_patched, capsys,
                                      monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("RDMO ORM phase failed (rc=1): nope")

    monkeypatch.setattr(cli, "run_feasibility", boom)
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == EXIT_ERROR
    assert "ERROR" in capsys.readouterr().err


def test_cli_fetch_error_exits_one(fake_conn, monkeypatch, capsys):
    import urllib.error

    def boom(doi, doi_json=None):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(dropin, "fetch_doi_metadata", boom)
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == EXIT_ERROR


def test_all_variants_are_valid_catalog_choices():
    """--catalog choices cover every registered variant."""
    assert [v.key for v in all_variants()] == \
        ["oep", "kit", "dublin-core", "zenodo"]
