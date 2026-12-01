"""Live integration tests — real RDMO in the loop.

These tests run against a real RDMO instance (default:
`infrastructure/Servers/rdmo-app`) and exercise the actual
`rdmo.projects.exports.Export` base class with the real project values:

1. configure Django (`config.settings`) and `django.setup()`
2. render the project through `rdmo_madmp_exporter.rdmo.MaDMPExport`
3. assert the same ground-truth expectations as the mock tests, plus the
   structural checks of `rdmo_madmp_exporter.validation`

They are auto-skipped when no RDMO installation is present, and they must be
run **with the RDMO env's Python**:

    infrastructure/Servers/rdmo-app/env/bin/python -m pytest \
        tests/test_live_rdmo.py -m live

The walkthrough project is located **by title** (shared seed
`testing/rdmo/project-measurement-02/`); if the instance does not have it,
the seed is instantiated automatically — no test depends on a project id.
"""

import json
import os
import sys

import pytest

from conftest import GROUND_TRUTH, REPO_ROOT, RDMO_APP

pytestmark = pytest.mark.live

if not RDMO_APP.exists():
    pytest.skip(f"no RDMO instance at {RDMO_APP}", allow_module_level=True)

#: The seed project is located **by title**, never by pk (a re-import gets a
#: new id); if it is not in the instance, the shared seed is instantiated.
SEED_TITLE = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["project_title"]


@pytest.fixture(scope="module")
def django_ready():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, str(RDMO_APP))
    os.chdir(RDMO_APP)  # db.sqlite3 path is relative to the rdmo-app dir
    import django
    django.setup()


@pytest.fixture(scope="module")
def project(django_ready):
    from rdmo.projects.models import Project

    project = Project.objects.filter(title=SEED_TITLE).first()
    if project is None:
        # instantiate the shared seed (testing/rdmo/seed_project.py)
        sys.path.insert(0, str(REPO_ROOT / "testing" / "rdmo"))
        import seed_project
        project, created = seed_project.ensure_project(SEED_TITLE)
        print(f"seed instantiated: project {project.pk} (created={created})")
    return project


@pytest.fixture(scope="module")
def ground_truth():
    return json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def document(django_ready, project):
    from rdmo_madmp_exporter.rdmo import MaDMPExport

    export = MaDMPExport("madmp", "as maDMP", "rdmo_madmp_exporter.rdmo.MaDMPExport")
    export.project = project
    return {"dmp": export.get_dmp()}


# ---------------------------------------------------------------------------
# ground-truth expectations (same as the mock tests)
# ---------------------------------------------------------------------------

def test_title_and_timestamps(document, ground_truth):
    dmp = document["dmp"]
    assert dmp["title"] == f"maDMP for {ground_truth['project_title']}"
    # created/modified come from the project record — only assert the ISO
    # shape, not pinned values (both change with re-imports and edits)
    assert "T" in dmp["created"]
    assert "T" in dmp["modified"]
    assert dmp["modified"] >= dmp["created"]


def test_dataset_matches_ground_truth(document, ground_truth):
    dmp = document["dmp"]
    assert len(dmp["dataset"]) == 1
    dataset = dmp["dataset"][0]
    assert dataset["title"] == ground_truth["project_title"]
    assert dataset["personal_data"] == "unknown"
    assert dataset["sensitive_data"] == "unknown"
    # two distributions: storage during + preservation after the project
    titles = [dist["title"] for dist in dataset["distribution"]]
    assert titles == ["Storage during the project", "Preservation after the project"]
    assert dataset["distribution"][0]["data_access"] == "open"


def test_contributor_is_optional(document, ground_truth):
    # the re-imported walkthrough project answers no responsible-person
    # question, so no contributor block is emitted (optional in maDMP)
    assert document["dmp"].get("contributor") is None


def test_contact_resolves_via_fallback(document, ground_truth):
    # project/data_management/{name,mbox} are not answered; the contact spec
    # falls back to project/coordination/name (an email here)
    assert document["dmp"]["contact"]["name"] == "mohamed.koubaa@kit.edu"


def test_project_dates(document, ground_truth):
    project = document["dmp"]["project"][0]
    assert project["start"] == "2017-01-01"
    assert project["end"] == "2017-07-31"
    assert project["title"] == ground_truth["project_title"]


def test_render_produces_http_response(document, project, ground_truth):
    from rdmo_madmp_exporter.rdmo import MaDMPExport

    export = MaDMPExport("madmp", "as maDMP", "rdmo_madmp_exporter.rdmo.MaDMPExport")
    export.project = project
    response = export.render()
    assert response["Content-Type"].startswith("application/json")
    assert json.loads(response.content.decode("utf-8")) == document


# ---------------------------------------------------------------------------
# structural conformance
# ---------------------------------------------------------------------------

def test_structural_checks(document):
    from rdmo_madmp_exporter.validation import structural_checks, summarize_checks

    summary = summarize_checks(structural_checks(document))
    # The only tolerated failure is distribution.data_access when the
    # sharing question is unanswered in the project (answer gap, not a
    # plugin defect) — every other failure is a real regression.
    unexpected = [f for f in summary["failed"] if "data_access" not in f]
    assert not unexpected, summary

    sharing_answered = any(
        a["attribute"] == "project/dataset/sharing/yesno"
        for a in ground_truth_answers())
    if sharing_answered:
        assert summary["failed"] == [], summary


def ground_truth_answers():
    data = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))
    return data["answers"]
