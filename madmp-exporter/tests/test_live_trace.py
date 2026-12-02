"""Live traceability run — the walkthrough validation procedure as a test.

This is the former standalone validation script
(the former standalone validator, deleted after this port)
integrated into the test suite:

1. dump the live project's answers from the DB (ground truth)
2. render the project through the deployed `MaDMPExport` plugin
3. trace every mapping-spec leaf (catalog -> answer -> render -> export)
   via `rdmo_madmp_exporter.traceability`
4. assert no real regression: no `NOT-IN-OUTPUT` rows, and the structural
   checks of `rdmo_madmp_exporter.validation` pass

Auto-skipped without an RDMO instance; run with the instance Python:

    infrastructure/Servers/rdmo-app/env/bin/python -m pytest \
        tests/test_live_trace.py -m live

Optional: point `RDMO_UI_JSON` at a UI-downloaded export to additionally
assert byte-identity with the offline render.
"""

import json
import os
import sys
from pathlib import Path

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
def ground_truth(project):
    from django.utils import timezone
    from rdmo.projects.models import Value

    rows = []
    values = (Value.objects.filter(project=project, snapshot=None)
              .select_related("attribute", "option"))
    for v in values.order_by("attribute__path", "set_index", "collection_index"):
        rows.append({
            "attribute": v.attribute.path if v.attribute else None,
            "set_prefix": v.set_prefix or "",
            "set_index": v.set_index,
            "collection_index": v.collection_index,
            "text": v.text,
            "value": v.value,
            "option": v.option.uri_path if v.option else None,
        })
    return {
        "project_id": project.id,
        "project_title": project.title,
        "dumped": timezone.now().isoformat(),
        "answers": rows,
    }


@pytest.fixture(scope="module")
def document(project):
    from rdmo_madmp_exporter.rdmo import MaDMPExport

    export = MaDMPExport("madmp", "as maDMP", "rdmo_madmp_exporter.rdmo.MaDMPExport")
    export.project = project
    return export.get_dmp()


@pytest.fixture(scope="module")
def rows(document, project):
    from rdmo_madmp_exporter.mapping import load_mapping
    from rdmo_madmp_exporter.rdmo import MaDMPExport
    from rdmo_madmp_exporter.traceability import trace_matrix

    export = MaDMPExport("madmp", "as maDMP", "rdmo_madmp_exporter.rdmo.MaDMPExport")
    export.project = project
    return trace_matrix(export, document, load_mapping())


# ---------------------------------------------------------------------------
# traceability assertions
# ---------------------------------------------------------------------------

def test_no_mapping_leaf_is_lost(rows):
    """Every answered, resolved leaf must appear in the export."""
    lost = [r for r in rows if r["status"] == "NOT-IN-OUTPUT"]
    assert not lost, f"mapping leaves resolved but missing in output: {lost}"


def test_cost_rows_are_ok(rows):
    """The dmp/cost leaves that exist in the catalog are answered and exported.

    `NOT-ANSWERED` is a documented tolerance for leaves that exist in the
    RDMO domain but that no question asks (register: other_research_output).
    """
    cost_rows = [r for r in rows if r["mapping_location"].startswith("dmp/cost[")]
    assert cost_rows, "no cost rows traced at all"
    bad = [r for r in cost_rows if r["status"] not in ("OK", "NOT-ANSWERED")]
    assert not bad, f"unexpected cost row statuses: {[(r['mapping_location'], r['status']) for r in bad]}"
    ok_costs = [r for r in cost_rows if r["status"] == "OK"]
    assert len(ok_costs) >= 18, f"expected the 18 catalog cost leaves OK, got {len(ok_costs)}"


def test_documented_tolerances_only(rows):
    """Non-OK statuses are the documented ones (register items / answer gaps)."""
    tolerated = {"OK", "PATH-MISSING-IN-CATALOG", "NOT-ANSWERED", "RESOLVED-EMPTY"}
    offenders = [r for r in rows if r["status"] not in tolerated]
    assert not offenders, f"undocumented row statuses: {[(r['mapping_location'], r['status']) for r in offenders]}"


def test_answered_but_not_exported_are_classified(document, ground_truth, rows):
    from rdmo_madmp_exporter.mapping import load_mapping
    from rdmo_madmp_exporter.traceability import export_gaps

    mapping = load_mapping()
    option_map_keys = {
        key
        for option_map in mapping.get("options", {}).values()
        if isinstance(option_map, dict)
        for key in option_map
    }
    gaps = export_gaps(document, ground_truth, rows, option_map_keys)
    # every gap must carry a classification note (triage input for Group 6)
    assert all(g.get("note") for g in gaps)


# ---------------------------------------------------------------------------
# structural conformance (same as test_live_rdmo)
# ---------------------------------------------------------------------------

def test_structural_checks(document):
    from rdmo_madmp_exporter.validation import structural_checks, summarize_checks

    summary = summarize_checks(structural_checks({"dmp": document}))
    assert summary["passed"] == summary["total"], (
        f"structural failures: {[c for c in structural_checks({'dmp': document}) if not c['ok']]}")


# ---------------------------------------------------------------------------
# optional: UI export byte-identity
# ---------------------------------------------------------------------------

def test_ui_export_identity_if_available(document):
    ui_file = os.environ.get("RDMO_UI_JSON")
    if not ui_file:
        pytest.skip("RDMO_UI_JSON not set — download a UI export to compare")
    ui_obj = json.loads(Path(ui_file).read_text(encoding="utf-8"))
    assert {"dmp": document} == ui_obj, (
        "UI export differs from the offline render — redeploy and re-download")
