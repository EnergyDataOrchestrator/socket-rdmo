"""Unit tests for the feasibility evaluation (FEAT-013 / CF1-015-T02).

No live RDMO needed: the ORM half is exercised through ``FakeRdmoConnection``
with canned ``RESULT`` payloads; the payload *script* itself is checked
textually (same pattern as ``test_rdmo_bridge.py``).
"""

from __future__ import annotations

import json

import pytest

from rdmo_questionary_tui import feasibility, orm_ops
from rdmo_questionary_tui.doi_plan import (
    KIND_OPTION,
    KIND_TEXT,
    EDO_DOMAIN_PREFIX,
    MappedEntry,
    PlanEntry,
    build_value_plan,
    extract_metadata,
    map_plan,
    serialize_entries,
)
from rdmo_questionary_tui.feasibility import (
    FeasibilityReport,
    EntryEvaluation,
    evaluate,
    report_from_stdout,
)
from rdmo_questionary_tui.variants import KIT, OEP, ZENODO
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection

from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "datacite-10.5445-ir-1000162908.json"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def mapped_for(variant) -> list[MappedEntry]:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    meta = extract_metadata(payload)
    return map_plan(build_value_plan(meta), variant)


def entry(intent: str, kind: str, path: str = "", status: str = "mapped",
          option_uri: str = "", expected: str = "", **kw) -> dict:
    return {
        "intent": intent, "kind": kind,
        "attribute_uri": EDO_DOMAIN_PREFIX + path,
        "collection_index": 0, "in_dataset_set": False,
        "status": status, "attribute_path": path,
        "question_uri": "q", "value_type": "text", "is_collection": False,
        "option_uri": option_uri, "option_text_resolved": "",
        "expected": expected, **kw,
    }


def canned_stdout(entries: list[dict], mandatory_open=None) -> str:
    payload = {"catalog_uri": "https://kit.edu/terms/questions/catalog/pigeon",
               "entries": entries,
               "mandatory_open": mandatory_open or []}
    return "RESULT " + json.dumps(payload, sort_keys=True) + "\n"


# ---------------------------------------------------------------------------
# payload script (textual checks)
# ---------------------------------------------------------------------------
def test_feasibility_script_binds_catalog_and_entries_readonly():
    entries = serialize_entries(mapped_for(OEP))
    script = orm_ops.feasibility_script(OEP, entries)
    assert script.startswith(orm_ops._PROLOGUE)
    assert OEP.catalog_uris[0] in script
    assert json.dumps(entries, sort_keys=True)[1:-1] in script  # embedded data
    # read-only: no .save(), no .create(), no .delete() anywhere
    for forbidden in (".save(", ".create(", ".delete("):
        assert forbidden not in script
    # resolves like the interview: attribute → question in this catalog → option
    assert "pages__sections__catalogs__uri" in script
    assert "questionsets__pages__sections__catalogs__uri" in script
    assert "is_optional=False" in script
    assert "RESULT" in script


def test_feasibility_script_json_is_escaped_safely():
    """Entries containing quotes/newlines survive the embedding."""
    entries = [{"intent": "abstract", "kind": "text", "payload": ["a'b\n"],
                "collection_index": 0, "in_dataset_set": False,
                "attribute_uri": "https://kit.edu/terms/domain/project/dataset/oep/description",
                "option_text": ""}]
    script = orm_ops.feasibility_script(OEP, entries)
    assert "entries_json = " in script
    # the embedded literal must round-trip through the Python parser
    import ast

    line = next(l for l in script.splitlines()
                if l.startswith("entries_json = "))
    embedded = ast.literal_eval(line.split("= ", 1)[1])
    import json
    assert json.loads(embedded) == entries


# ---------------------------------------------------------------------------
# verdict rules (canned payloads)
# ---------------------------------------------------------------------------
def _report(entries, mandatory_open=None, variant=OEP) -> FeasibilityReport:
    return report_from_stdout(variant, canned_stdout(entries, mandatory_open))


def test_all_mapped_is_feasible():
    entries = [
        entry("abstract", KIND_TEXT, "project/dataset/oep/description"),
        entry("dataset_description", KIND_TEXT,
              "project/dataset/distribution/title"),
    ]
    report = _report(entries)
    assert report.feasible
    assert not report.blockers
    assert not report.warnings
    assert len(report.writable) == 2


def test_option_miss_is_a_blocker():
    entries = [
        entry("abstract", KIND_TEXT, "project/dataset/oep/description"),
        entry("platform", KIND_OPTION, "project/dataset/publication/platform",
              status="option miss", expected="Open Access"),
    ]
    report = _report(entries)
    assert not report.feasible
    assert [e.intent for e in report.blockers] == ["platform"]
    assert report.render().count("NOT FEASIBLE") == 1


def test_option_entry_without_question_is_a_blocker():
    entries = [
        entry("platform", KIND_OPTION, "project/dataset/publication/platform",
              status="no question in catalog"),
    ]
    report = _report(entries)
    assert not report.feasible


def test_no_attribute_is_always_a_blocker():
    entries = [
        entry("abstract", KIND_TEXT, "project/dataset/oep/description",
              status="no attribute"),
    ]
    report = _report(entries)
    assert not report.feasible
    assert report.blockers[0].status == "no attribute"


def test_text_without_question_is_a_warning_not_a_blocker():
    """Proven doi_project behaviour: plain text values are storable."""
    entries = [
        entry("abstract", KIND_TEXT, "project/dataset/oep/description"),
        entry("funder_id", KIND_TEXT, "project/dataset/oep/description",
              status="no question in catalog"),
    ]
    report = _report(entries)
    assert report.feasible
    assert [e.intent for e in report.warnings] == ["funder_id"]
    # the funder_id text itself is not writable through the interview path,
    # but it is a warning, not a blocker
    assert [e.intent for e in report.writable] == ["abstract"]


def test_no_writable_value_is_not_feasible():
    """CF1-015-T04-S03 live finding: an all-warnings plan would create an
    empty project — that is not a drop-in, so the verdict must block."""
    entries = [
        entry("funder_id", KIND_TEXT, "project/dataset/oep/description",
              status="no question in catalog"),
        entry("language", KIND_TEXT, "", status="unmapped"),
    ]
    report = _report(entries)
    assert not report.feasible
    assert not report.blockers          # nothing is *wrong* — nothing is writable
    assert len(report.warnings) == 2
    assert "NOT FEASIBLE" in report.render()
    assert "0 writable value(s)" in report.render()


def test_unmapped_is_a_warning():
    entries = [
        entry("funder_name", KIND_TEXT, "", status="unmapped"),
        entry("abstract", KIND_TEXT, "project/dataset/oep/description"),
    ]
    report = _report(entries)
    assert report.feasible
    assert [e.intent for e in report.warnings] == ["funder_name"]
    assert [e.intent for e in report.writable] == ["abstract"]


def test_mandatory_open_is_listed_as_warning_not_blocker():
    """Documented deviation: mandatory coverage warns, never blocks."""
    mandatory_open = [
        {"attribute_uri": EDO_DOMAIN_PREFIX + "project/dataset/instrument/pidinst",
         "question_uri": "https://kit.edu/terms/questions/pigeon_instrument_pidinst",
         "text": "Which instrument do you plan to use?"},
    ]
    entries = [entry("abstract", KIND_TEXT, "project/dataset/oep/description")]
    report = _report(entries, mandatory_open)
    assert report.feasible
    assert report.mandatory_open[0]["text"].startswith("Which instrument")
    rendered = report.render()
    assert "mandatory questions left open (1)" in rendered
    assert "Which instrument" in rendered


def test_render_shows_writable_count_and_open_items():
    entries = [
        entry("abstract", KIND_TEXT, "project/dataset/oep/description"),
        entry("keyword", KIND_TEXT, "", status="unmapped"),
    ]
    report = _report(entries)
    text = report.render()
    assert "1 writable value(s)" in text
    assert "[keyword] unmapped" in text
    assert "[abstract]" in text


def test_report_carries_variant_and_catalog():
    report = _report([], variant=ZENODO)
    assert report.variant_key == "zenodo"
    assert report.catalog_uri == "https://kit.edu/terms/questions/catalog/pigeon"


# ---------------------------------------------------------------------------
# end-to-end through the fake connection
# ---------------------------------------------------------------------------
def test_evaluate_runs_payload_and_parses(monkeypatch):
    """evaluate() → payload script → canned RESULT → parsed report."""
    result = mapped_for(KIT)
    script_holder = {}

    class ScriptCapturingFake(FakeRdmoConnection):
        def run_python(self, script):
            script_holder["script"] = script
            return super().run_python(script)

    conn = ScriptCapturingFake(stdout=canned_stdout(
        [entry("creator", KIND_TEXT,
               "project/dataset/publication/radar/creator/name")],
        mandatory_open=[{"attribute_uri": "https://kit.edu/terms/domain/project/dataset/publication/radar/title",
                         "question_uri": "q", "text": "Resource title"}]))
    report = evaluate(conn, KIT, result)

    assert "catalog_uris = ['https://kit.edu/terms/questions/catalog/pigeon_kit']" \
        in script_holder["script"]
    assert report.variant_key == "kit"
    assert report.feasible
    assert [e.intent for e in report.entries] == ["creator"]


def test_evaluate_raises_without_result_line():
    conn = FakeRdmoConnection(stdout="no marker here\n")
    with pytest.raises(ValueError, match="RESULT"):
        evaluate(conn, KIT, mapped_for(KIT))


# ---------------------------------------------------------------------------
# serialization round-trip
# ---------------------------------------------------------------------------
def test_serialize_entries_covers_plan_fields():
    entries = serialize_entries(mapped_for(ZENODO))
    assert entries
    for e in entries:
        assert set(e) == {"intent", "kind", "payload", "collection_index",
                          "in_dataset_set", "attribute_uri", "option_text"}
        assert isinstance(e["payload"], list)


def test_entry_evaluation_ok_for_writing_matrix():
    assert EntryEvaluation("i", "text", "u", "mapped").ok_for_writing
    assert EntryEvaluation("i", "option", "u", "mapped").ok_for_writing
    assert not EntryEvaluation("i", "text", "u", "unmapped").ok_for_writing
    assert not EntryEvaluation("i", "text", "u", "no question in catalog").ok_for_writing
    assert not EntryEvaluation("i", "option", "u", "no question in catalog").ok_for_writing
    assert not EntryEvaluation("i", "option", "u", "option miss").ok_for_writing
    assert not EntryEvaluation("i", "text", "u", "no attribute").ok_for_writing
