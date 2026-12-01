"""Unit tests for the DOI drop-in project creation (FEAT-013 / CF1-015-T04).

Covers :mod:`rdmo_questionary_tui.creation` (entry assembly, payload, RESULT
parsing, orchestration), the ``orm_ops.creation_script`` payload and the CLI
``add-project`` write path.  No live RDMO: everything runs through
:class:`FakeRdmoConnection` variants with canned ``RESULT`` payloads.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from rdmo_questionary_tui import cli, dropin
from rdmo_questionary_tui import orm_ops
from rdmo_questionary_tui.creation import (
    CreationResult,
    create_project,
    creation_entries,
    creation_payload,
    default_xml_out,
    parse_creation,
)
from rdmo_questionary_tui.doi_plan import EDO_DOMAIN_PREFIX, MappedEntry, PlanEntry
from rdmo_questionary_tui.dropin import DropinResult, EXIT_ERROR, EXIT_OK
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection
from rdmo_questionary_tui.variants import OEP

CATALOG = "https://kit.edu/terms/questions/catalog/pigeon"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def mapped(intent: str, kind: str = "text", payload=(), index: int = 0,
           in_dataset: bool = False, option_text: str = "") -> MappedEntry:
    return MappedEntry(
        entry=PlanEntry(intent, kind, tuple(payload), collection_index=index,
                        in_dataset_set=in_dataset),
        variant_key="oep",
        attribute_uri=EDO_DOMAIN_PREFIX + f"project/dataset/{intent}",
        option_text=option_text,
    )


def feasible_eval(intent: str, kind: str = "text", index: int = 0,
                  option_uri: str = "") -> dict:
    return {
        "intent": intent, "kind": kind,
        "attribute_uri": EDO_DOMAIN_PREFIX + f"project/dataset/{intent}",
        "collection_index": index, "in_dataset_set": False,
        "status": "mapped", "attribute_path": f"project/dataset/{intent}",
        "question_uri": f"q/{intent}", "value_type": "text",
        "is_collection": False, "option_uri": option_uri,
        "option_text_resolved": "", "expected": "",
    }


def feasibility_stdout(entries) -> str:
    payload = {"catalog_uri": CATALOG, "entries": entries, "mandatory_open": []}
    return "RESULT " + json.dumps(payload, sort_keys=True) + "\n"


def creation_stdout(**overrides) -> str:
    payload = {
        "project_id": 42, "title": "Semantico",
        "catalog_uri": CATALOG, "values": 3, "set_values": 1,
        "skipped": [], "xml_out": "/tmp/x.xml",
    }
    payload.update(overrides)
    return "RESULT " + json.dumps(payload, sort_keys=True) + "\n"


def embedded_payload(script: str) -> dict:
    """Parse the ``payload_json = …`` line of a creation script."""
    line = next(line for line in script.splitlines()
                if line.startswith("payload_json"))
    return json.loads(ast.literal_eval(line.split("= ", 1)[1]))


def make_result(mapped_entries, eval_entries, meta=None) -> DropinResult:
    from rdmo_questionary_tui.feasibility import report_from_stdout

    report = report_from_stdout(OEP, feasibility_stdout(eval_entries))
    return DropinResult(
        doi="10.5445/IR/1000162908", variant=OEP,
        meta=meta or {"title": "Semantico", "abstract": "An abstract.",
                      "doi": "10.5445/IR/1000162908"},
        mapped=tuple(mapped_entries), report=report)


# ---------------------------------------------------------------------------
# creation_entries: only writable entries, keyed by (intent, index)
# ---------------------------------------------------------------------------
def test_creation_entries_takes_only_writable():
    evals = [feasible_eval("creator"),
             {**feasible_eval("platform", kind="option"),
              "status": "option miss", "expected": "Open Access"}]
    result = make_result(
        [mapped("creator", payload=("Doe",)),
         mapped("platform", kind="option", payload=("Open Access",))],
        evals)
    entries = creation_entries(result)
    assert [e["intent"] for e in entries] == ["creator"]


def test_creation_entries_repeats_intent_per_collection_index():
    """keyword 0 and keyword 1 are two plan entries — both must survive."""
    evals = [feasible_eval("keyword", index=0), feasible_eval("keyword", index=1)]
    result = make_result(
        [mapped("keyword", payload=("wind",), index=0),
         mapped("keyword", payload=("solar",), index=1)],
        evals)
    entries = creation_entries(result)
    assert [e["collection_index"] for e in entries] == [0, 1]
    assert [e["text"] for e in entries] == ["wind", "solar"]


def test_creation_entries_text_and_option_kinds():
    evals = [feasible_eval("creator"),
             feasible_eval("platform", kind="option", option_uri="opt/1"),
             feasible_eval("funder", kind="option+text", option_uri="opt/2")]
    result = make_result(
        [mapped("creator", payload=("Doe",)),
         mapped("platform", kind="option", payload=("Open Access",)),
         mapped("funder", kind="option+text", payload=("HMC", "extra"))],
        evals)
    entries = creation_entries(result)
    by_intent = {e["intent"]: e for e in entries}
    assert by_intent["creator"]["text"] == "Doe"
    # option kinds carry the resolved option URI, not a text
    assert by_intent["platform"]["text"] == ""
    assert by_intent["platform"]["option_uri"] == "opt/1"
    assert by_intent["funder"]["text"] == "extra"
    assert by_intent["funder"]["option_uri"] == "opt/2"


# ---------------------------------------------------------------------------
# creation_payload / default_xml_out
# ---------------------------------------------------------------------------
def test_creation_payload_defaults():
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")])
    payload = creation_payload(result)
    assert payload["catalog_uri"] == OEP.catalog_uris[0]
    assert payload["owner"] == "admin"
    assert payload["title"] == "Semantico"
    assert payload["description"] == "An abstract."
    assert payload["force"] is False
    assert payload["xml_out"].endswith(
        "doi-10.5445-IR-1000162908.oep.project.xml")
    assert len(payload["entries"]) == 1


def test_creation_payload_overrides():
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")])
    payload = creation_payload(result, owner="steward", force=True,
                               xml_out=Path("/tmp/out.xml"))
    assert payload["owner"] == "steward"
    assert payload["force"] is True
    assert payload["xml_out"] == "/tmp/out.xml"


def test_creation_payload_title_falls_back_to_doi():
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")], meta={"abstract": "a"})
    assert creation_payload(result)["title"] == "10.5445/IR/1000162908"


def test_default_xml_out_lands_in_repo_fixtures():
    out = default_xml_out("10.1/x", "zenodo")
    assert out.name == "doi-10.1-x.zenodo.project.xml"
    assert out.parent.name == "rdmo"


# ---------------------------------------------------------------------------
# orm_ops.creation_script: the payload is self-contained
# ---------------------------------------------------------------------------
def test_creation_script_embeds_payload_and_semantics():
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")])
    script = orm_ops.creation_script(creation_payload(result, force=True))
    embedded = embedded_payload(script)
    assert embedded["force"] is True
    assert embedded["entries"][0]["question_uri"] == "q/creator"
    # the proven doi_project semantics must all be in the payload body
    for marker in ("transaction.atomic", "RDMOXMLExport",
                   "Membership.objects.create", 'role="owner"',
                   "set_collection", "value.save()",
                   # the UI sets site from the request — the payload must too
                   # (project detail view crashes on project.site = None)
                   "site=site", "Site.objects.get(pk=settings.SITE_ID)"):
        assert marker in script, marker


def test_creation_script_escapes_quotes_in_title():
    """repr round-trips a title with quotes into the JSON payload."""
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")],
                         meta={"title": 'Wind and "Solar"', "abstract": ""})
    script = orm_ops.creation_script(creation_payload(result))
    assert embedded_payload(script)["title"] == 'Wind and "Solar"'


# ---------------------------------------------------------------------------
# parse_creation / create_project
# ---------------------------------------------------------------------------
def test_parse_creation_roundtrip():
    parsed = parse_creation(creation_stdout(values=5, set_values=2,
                                            skipped=[["kw", "no question"]]))
    assert isinstance(parsed, CreationResult)
    assert parsed.project_id == 42
    assert parsed.values == 5
    assert parsed.set_values == 2
    assert parsed.skipped == (("kw", "no question"),)
    assert "Created project #42 'Semantico'" in parsed.render()
    assert "- [kw] no question" in parsed.render()
    assert "/tmp/x.xml" in parsed.render()


def test_parse_creation_without_result_line_raises():
    with pytest.raises(ValueError, match="no RESULT line"):
        parse_creation("nothing here\n")


def test_create_project_runs_payload_and_parses():
    conn = FakeRdmoConnection(stdout=creation_stdout())
    result = make_result([mapped("creator", payload=("Doe",))],
                         [feasible_eval("creator")])
    created = create_project(conn, result, owner="steward", force=True)
    assert created.project_id == 42
    assert len(conn.calls) == 1
    script = conn.calls[0]
    assert "payload_json" in script
    assert "transaction.atomic" in script


# ---------------------------------------------------------------------------
# CLI add-project write path (dry-run must never create)
# ---------------------------------------------------------------------------
class CreationFake(FakeRdmoConnection):
    """Serves inspect / feasibility / creation payloads differently.

    Routing by the payload's sentinel variables: inspects have neither
    ``entries_json`` nor ``payload_json``; the feasibility payload carries
    ``entries_json``; creation carries ``payload_json``.
    """

    def __init__(self):
        super().__init__()
        self.installed_catalogs = [OEP.catalog_uris[0]]
        self.feasibility_entries = [feasible_eval("creator")]
        self.creation_stdout = creation_stdout()
        self.creation_calls: list[str] = []

    def run_python(self, script):
        if "entries_json" in script:
            self.stdout = feasibility_stdout(self.feasibility_entries)
        elif "payload_json" in script:
            self.creation_calls.append(script)
            self.returncode = 0
            self.stderr = ""
            self.stdout = self.creation_stdout
            return super().run_python(script)
        else:
            self.stdout = "RESULT " + json.dumps({
                "catalogs": [u for u in self.installed_catalogs
                             if f"'{u}'" in script],
                "sections": [], "attributes": [], "options": [],
                "optionsets": []}) + "\n"
        return super().run_python(script)


@pytest.fixture
def fake_conn(monkeypatch):
    conn = CreationFake()
    monkeypatch.setattr(cli, "_make_conn", lambda args: conn)
    return conn


@pytest.fixture
def fetch_patched(monkeypatch):
    fixture = (Path(__file__).parent / "fixtures"
               / "datacite-10.5445-ir-1000162908.json")
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    monkeypatch.setattr(dropin, "fetch_doi_metadata",
                        lambda doi, doi_json=None: payload)


def test_cli_add_project_creates_project(fake_conn, fetch_patched, capsys):
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == EXIT_OK
    out = capsys.readouterr().out
    assert "Created project #42 'Semantico'" in out
    assert len(fake_conn.creation_calls) == 1


def test_cli_add_project_guard_failure_exits_one(fake_conn, fetch_patched,
                                                 capsys):
    from subprocess import CompletedProcess

    real_run = FakeRdmoConnection.run_python

    def failing_creation(script):
        if "payload_json" not in script:
            fake_conn.stdout = feasibility_stdout(fake_conn.feasibility_entries)
            return real_run(fake_conn, script)
        fake_conn.creation_calls.append(script)
        return CompletedProcess(
            args=["fake"], returncode=1, stdout="",
            stderr="ERROR: a project titled 'Semantico' already exists "
                   "(use --force to create a duplicate)")

    fake_conn.run_python = failing_creation
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == EXIT_ERROR
    assert "already exists" in capsys.readouterr().err


def test_cli_add_project_dry_run_never_creates(fake_conn, fetch_patched,
                                               capsys):
    rc = cli.main(["--dry-run", "add-project", "--catalog", "oep"])
    assert rc == EXIT_OK
    assert "[dry-run] feasibility only" in capsys.readouterr().out
    assert fake_conn.creation_calls == []


def test_cli_add_project_passes_owner_and_force(fake_conn, fetch_patched):
    cli.main(["add-project", "--catalog", "oep", "--owner", "steward",
              "--force"])
    embedded = embedded_payload(fake_conn.creation_calls[0])
    assert embedded["owner"] == "steward"
    assert embedded["force"] is True


def test_cli_add_project_infeasible_never_creates(fake_conn, fetch_patched):
    fake_conn.feasibility_entries = [
        {**feasible_eval("platform", kind="option"), "status": "option miss",
         "expected": "Open Access"}]
    rc = cli.main(["add-project", "--catalog", "oep"])
    assert rc == dropin.EXIT_NOT_FEASIBLE
    assert fake_conn.creation_calls == []


def test_creation_module_never_imports_django():
    """The outer half must stay Django-free (bridge pattern)."""
    import rdmo_questionary_tui.creation as module

    assert "django" not in Path(module.__file__).read_text(encoding="utf-8")
