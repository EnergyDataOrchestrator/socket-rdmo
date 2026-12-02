"""Renderer tests against the RDMO mock, fed with the REAL answers of
RDMO project #14 (shared fixture `testing/rdmo/project-measurement-02/
ground-truth-answers.json`, the
re-imported Measurement_02 walkthrough — photovoltaic active-power dataset).

The expectations below are the same as in the live tests
(`test_live_rdmo.py`) — proving that the mock mirrors the real RDMO
behaviour for the exercised contract.
"""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from rdmo_madmp_exporter.mapping import load_mapping
from rdmo_madmp_exporter.renderer import MaDMPRenderer
from conftest import GROUND_TRUTH
from fakes import FakeExport, FakeProject

TESTS = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def answers():
    data = json.loads(
        GROUND_TRUTH.read_text(encoding="utf-8"))
    return data["answers"]


@pytest.fixture(scope="module")
def dmp(answers):
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    return renderer.get_dmp()


def test_dmp_title_and_timestamps(dmp):
    assert dmp["title"] == "maDMP for " + FakeProject().title
    # ISO shape, not pinned values — created/modified follow the project record
    assert "T" in dmp["created"]
    assert "T" in dmp["modified"]
    assert dmp["modified"] >= dmp["created"]


def test_contact_via_fallback(dmp):
    # project/data_management/{name,mbox} are NOT answered in project #14 —
    # the contact spec lists [project/data_management, project/coordination],
    # so the contact resolves via the second candidate (an email, no mbox).
    assert dmp["contact"]["name"] == "mohamed.koubaa@kit.edu"
    assert "mbox" not in dmp["contact"]


def test_contact_first_answered_candidate_wins():
    # when both candidates answer <base>/name, the first listed wins
    answers = [
        {"attribute": "project/coordination/name", "set_index": 0,
         "text": "Coordination Person", "value": "Coordination Person"},
        {"attribute": "project/data_management/name", "set_index": 0,
         "text": "Data Manager", "value": "Data Manager"},
        {"attribute": "project/data_management/mbox", "set_index": 0,
         "text": "dm@example.org", "value": "dm@example.org"},
    ]
    renderer = MaDMPRenderer(load_mapping(), FakeExport(answers))
    contact = renderer.get_person(load_mapping()["dmp"]["contact"])
    assert contact == {
        "name": "Data Manager", "mbox": "dm@example.org"}


def test_contact_absent_when_no_candidate_answers(answers):
    trimmed = [row for row in answers
               if not row["attribute"].startswith("project/coordination")
               and not row["attribute"].startswith("project/data_management")]
    dmp = MaDMPRenderer(load_mapping(), FakeExport(trimmed)).get_dmp()
    assert "contact" not in dmp


def test_contributor_absent_when_unanswered(dmp):
    # project #14 answers no responsible-person question, so no contributor
    # block is emitted (optional in maDMP) — same expectation as the live test
    assert "contributor" not in dmp


def test_contributor_rendered_from_ground_truth():
    # synthetic responsible-person answers exercise the contributor rendering
    # (spec: base_attribute project/dataset/preservation/responsible_person,
    # mbox_suffix email, role template "Responsible for preservation")
    answers = [
        {"attribute": "project/dataset/preservation/responsible_person/name",
         "set_index": 0, "text": "A. Koubaa", "value": "A. Koubaa"},
        {"attribute": "project/dataset/preservation/responsible_person/email",
         "set_index": 0, "text": "mohamed-anis.koubaa@kit.edu",
         "value": "mohamed-anis.koubaa@kit.edu"},
    ]
    dmp = MaDMPRenderer(load_mapping(), FakeExport(answers)).get_dmp()
    contributor = dmp.get("contributor", [{}])[0]
    assert contributor.get("name") == "A. Koubaa"
    assert contributor.get("mbox") == "mohamed-anis.koubaa@kit.edu"
    assert contributor.get("role") == ["Responsible for preservation"]


# ---------------------------------------------------------------------------
# generated dmp_id (gap register item #6)
# ---------------------------------------------------------------------------


def test_dmp_id_is_generated_and_stable(dmp):
    # minted deterministically from the project seed, not from an answer
    expected = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'rdmo:project:14')}"
    assert dmp["dmp_id"]["identifier"] == expected


def test_dmp_id_type_is_urn(dmp):
    assert dmp["dmp_id"]["type"] == "urn"


def test_dmp_id_identical_across_renders(answers):
    # two renders of the same project must carry the same DMP identifier
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    first = renderer.get_dmp()["dmp_id"]
    second = renderer.get_dmp()["dmp_id"]
    assert first == second


def test_dmp_id_differs_per_project(answers):
    from fakes import FakeProject

    provider = FakeExport(answers, project=FakeProject())
    renderer = MaDMPRenderer(load_mapping(), provider)
    provider.project.pk = 5
    assert renderer.get_dmp()["dmp_id"] != MaDMPRenderer(
        load_mapping(), FakeExport(answers)).get_dmp()["dmp_id"]


def test_fixed_spec_resolution():
    renderer = MaDMPRenderer({"options": {}}, FakeExport([]))
    assert renderer.resolve_option({"fixed": "urn"}) == "urn"
    assert renderer.resolve_option({"fixed": "urn"}, set_index=3) == "urn"


# ---------------------------------------------------------------------------
# value_list extract + join modifier (checkbox collections, e.g. preservation)
# ---------------------------------------------------------------------------

CHECKBOX_ANSWERS = [
    # one Value per ticked option; option text lives in `.value`, `.text` empty;
    # collection indices are non-contiguous, as RDMO keeps them on deselect
    {"attribute": "project/dataset/preservation/purpose", "set_index": 0,
     "collection_index": 0, "text": "", "value": "Basis of a publication",
     "option": "preservation_motivation_options/131"},
    {"attribute": "project/dataset/preservation/purpose", "set_index": 0,
     "collection_index": 2, "text": "", "value": "Legal obligations",
     "option": "preservation_motivation_options/132"},
    {"attribute": "project/dataset/preservation/purpose", "set_index": 0,
     "collection_index": 4, "text": "", "value": "Self-commitment",
     "option": "preservation_motivation_options/134"},
]


def test_costs_rendered_from_ground_truth(dmp):
    # all 18 project/costs/* questions are answered in project #14
    costs = dmp["cost"]
    assert len(costs) == 18
    by_title = {c["title"]: c["value"] for c in costs}
    assert by_title["Personal costs for data creation"] == 2.0
    assert by_title["Non personal costs for data storage"] == 2400
    assert by_title["Personal costs for data anonymization"] == 0


def test_costs_omitted_when_unanswered(answers):
    trimmed = [row for row in answers
               if not row["attribute"].startswith("project/costs")]
    dmp = MaDMPRenderer(load_mapping(), FakeExport(trimmed)).get_dmp()
    assert "cost" not in dmp
def test_value_list_joins_checkbox_values():
    provider = FakeExport(CHECKBOX_ANSWERS)
    renderer = MaDMPRenderer({"options": {}}, provider)
    spec = {"attribute": "project/dataset/preservation/purpose",
            "extract": "value_list"}
    assert renderer.resolve(spec) == ["Basis of a publication", "Legal obligations",
                                      "Self-commitment"]


def test_text_extract_stays_empty_for_checkbox_values():
    # documents WHY extract: text silently dropped the field (gap register #14-adjacent)
    provider = FakeExport(CHECKBOX_ANSWERS)
    renderer = MaDMPRenderer({"options": {}}, provider)
    assert renderer.resolve({"attribute": "project/dataset/preservation/purpose"}) == ""


# ---------------------------------------------------------------------------
# items_list extract (dash-formatted textarea, e.g. quality assurance)
# ---------------------------------------------------------------------------

ITEMS_LIST_ANSWERS = [
    {"attribute": "project/dataset/quality_assurance", "set_index": 0,
     "text": "- completeness checks\n- data reconciliation\n- sampling procedures"},
]


def test_items_list_splits_dash_lines_into_proper_list():
    provider = FakeExport(ITEMS_LIST_ANSWERS)
    renderer = MaDMPRenderer({"options": {}}, provider)
    spec = {"attribute": "project/dataset/quality_assurance",
            "extract": "items_list"}
    assert renderer.resolve(spec) == ["completeness checks", "data reconciliation",
                                      "sampling procedures"]


def test_items_list_drops_blank_lines_and_stray_dashes():
    provider = FakeExport([
        {"attribute": "project/dataset/quality_assurance", "set_index": 0,
         "text": "- first\n\n-\n  - indented second\nplain line"},
    ])
    renderer = MaDMPRenderer({"options": {}}, provider)
    spec = {"attribute": "project/dataset/quality_assurance",
            "extract": "items_list"}
    # blank lines dropped, stray "-" alone dropped, indented dash handled,
    # non-dash lines kept as-is (lossless for plain line lists)
    assert renderer.resolve(spec) == ["first", "indented second", "plain line"]


def test_items_list_empty_text_yields_empty_list():
    provider = FakeExport([
        {"attribute": "project/dataset/quality_assurance", "set_index": 0,
         "text": ""},
    ])
    renderer = MaDMPRenderer({"options": {}}, provider)
    spec = {"attribute": "project/dataset/quality_assurance",
            "extract": "items_list"}
    assert renderer.resolve(spec) == []


def test_items_list_unanswered_yields_empty_list():
    provider = FakeExport([])
    renderer = MaDMPRenderer({"options": {}}, provider)
    spec = {"attribute": "project/dataset/quality_assurance",
            "extract": "items_list"}
    assert renderer.resolve(spec) == []


def test_dataset_from_ground_truth(dmp):
    assert len(dmp["dataset"]) == 1
    dataset = dmp["dataset"][0]

    # title falls back to the dataset set value (project/dataset/id)
    assert dataset["title"] == "Active power generation through a photovoltaic installation in February 2023"
    assert dataset["dataset_id"] == {
        "identifier": "Active power generation through a photovoltaic installation in February 2023",
        "type": "other",
    }
    assert dataset["description"].startswith("Measured active power produced")
    assert dataset["personal_data"] == "unknown"   # yesno question unanswered
    assert dataset["sensitive_data"] == "unknown"  # not answered
    # no keyword questions answered in project #14
    assert "keyword" not in dataset


def test_dataset_distributions(dmp):
    dataset = dmp["dataset"][0]
    during, after = dataset["distribution"]

    assert during["title"] == "Storage during the project"
    assert during["format"] == [
        "CSV (672 rows x 3 columns; columns: id, datetime, active_power)"]
    # sharing/yesno answered 'open' in project #14
    assert during["data_access"] == "open"

    assert after["title"] == "Preservation after the project"
    # derived: open iff during == open, else closed
    assert after["data_access"] == "open"


def test_project_section(dmp):
    project = dmp["project"][0]
    assert project["title"] == FakeProject().title
    assert project["description"] == FakeProject().description
    assert project["start"] == "2017-01-01"
    assert project["end"] == "2017-07-31"


def test_funding_from_ground_truth(dmp):
    # project #14 answers project/funder/name only (no funder/id), so the
    # funder block carries just the name
    funding = dmp["funding"]
    assert len(funding) == 1
    entry = funding[0]
    assert entry["funder"] == {"name": "Helmholtz Metadata Collaboration"}
    assert entry["funding_status"] == "granted"
    # the standard catalog has no grant questions — grant_id stays absent
    assert "grant_id" not in entry


def test_funding_absent_when_unanswered(answers):
    trimmed = [row for row in answers if "funder" not in row["attribute"]]
    dmp = MaDMPRenderer(load_mapping(), FakeExport(trimmed)).get_dmp()
    assert "funding" not in dmp


def test_unanswered_paths_resolve_to_none(answers):
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    assert renderer.resolve({"attribute": "project/dataset/storage/uri"}) is None
    # personal_data yesno is unanswered in project #14 (personal_data == unknown)
    assert renderer.resolve_option(
        {"attribute": "project/dataset/sensitive_data/personal_data_yesno/yesno",
         "options": "yesno_options"}) is None


def test_extract_kinds(answers):
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    # list
    assert renderer.resolve(
        {"attribute": "project/dataset/format", "extract": "list"}) == [
        "CSV (672 rows x 3 columns; columns: id, datetime, active_power)"]
    # timestamp
    started: Any = renderer.resolve(
        {"attribute": "project/schedule/project_start", "extract": "timestamp"}
    )
    assert started.isoformat() == "2017-01-01"
    # value
    assert renderer.resolve(
        {"attribute": "project/dataset/id", "extract": "value"}) == \
        "Active power generation through a photovoltaic installation in February 2023"
    # bool — synthetic answer (the yesno question is unanswered in #14)
    provider._values["project/dataset/sensitive_data/personal_data_yesno/yesno"] = [
        type(provider._values["project/dataset/id"][0])(
            attribute="project/dataset/sensitive_data/personal_data_yesno/yesno",
            set_index=0, text="0", value="0")]
    assert renderer.resolve(
        {"attribute": "project/dataset/sensitive_data/personal_data_yesno/yesno",
         "extract": "bool"}) is False


def test_unknown_extract_kind_raises(answers):
    renderer = MaDMPRenderer(load_mapping(), FakeExport(answers))
    with pytest.raises(ValueError, match="Unknown extract kind"):
        renderer.resolve({"attribute": "project/dataset/id", "extract": "blob"})


def test_identifier_fallback(answers):
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    # dataset_identifier (maDMP-example path) does not exist -> fallback to set value
    spec = load_mapping()["dataset"]["fields"]["dataset_id"]
    assert renderer.resolve_identifier(spec, set_index=0) == {
        "identifier": "Active power generation through a photovoltaic installation in February 2023",
        "type": "other"}


def test_option_map_translation(answers):
    provider = FakeExport(answers)
    renderer = MaDMPRenderer(load_mapping(), provider)
    provider._values["project/dataset/sharing/yesno"] = [
        type(provider._values["project/dataset/id"][0])(
            attribute="project/dataset/sharing/yesno", set_index=0,
            option=type(provider._values["project/dataset/id"][0].option)(uri_path="dataset_sharing_options/69"))
    ]
    resolved = renderer.resolve_option(
        {"attribute": "project/dataset/sharing/yesno", "options": "data_access_options"})
    assert resolved == "open"
