"""Tests for the linkml-map transformation engine (CF2-012-T03-S03).

The engine #2 interpreter must produce, for the cost section, the SAME
document as the bespoke engine (engine #1) on the shared ground truth —
the parity semantics of
``schema/transformations/answers__to__madmp/verify_cost.py``, expressed as
pytest. Additionally: engine registration, per-section attribution
(``transform_report``), the explicit bespoke fallback, and loud errors.

Outer env only: linkml-map is not a dependency of the RDMO env.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[2]

# FakeExport (the canonical bespoke provider mock) lives in the exporter's
# tests — reuse it instead of re-implementing it (drift guard between the
# TUI RowsExport bridge and the exporter fake).
EXPORTER_TESTS = REPO_ROOT / "components" / "socket-rdmo" / "madmp-exporter" / "tests"
if str(EXPORTER_TESTS) not in sys.path:
    sys.path.insert(0, str(EXPORTER_TESTS))

from fakes import FakeExport  # type: ignore[import-not-found]  # noqa: E402
from rdmo_madmp_exporter.transformation import (  # noqa: E402
    BespokeTransformation,
    TransformationError,
    available_engines,
    from_file,
)

# importing registers the "linkml-map" engine into the shared registry
import rdmo_questionary_tui.transformation_linkml  # noqa: E402,F401
from rdmo_questionary_tui.transformation_linkml import (  # noqa: E402
    LinkmlMapTransformation,
    RowsExport,
)

GROUND_TRUTH = (REPO_ROOT / "testing" / "rdmo" / "project-measurement-02"
                / "ground-truth-answers.json")
COST_MAP = (REPO_ROOT / "schema" / "transformations" / "answers__to__madmp"
            / "map.linkml-map.yaml")
BESPOKE_MAP = (REPO_ROOT / "components" / "socket-rdmo" / "madmp-exporter"
               / "src" / "rdmo_madmp_exporter" / "data"
               / "madmp-export.mapping.yaml")
#: A LinkML *schema* (not a transformation spec) — must be rejected loudly.
LINKML_SCHEMA = (REPO_ROOT / "infrastructure" / "fuseki-proto" / "inputs"
                 / "linkml" / "05_P05_S05_madmp-schema.yaml")


@pytest.fixture(scope="module")
def answers() -> list[dict]:
    return json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["answers"]


@pytest.fixture(scope="module")
def cost_engine() -> LinkmlMapTransformation:
    return LinkmlMapTransformation.from_spec(COST_MAP)


def _by_title(cost: list[dict]) -> list[dict]:
    return sorted(cost, key=lambda c: c["title"])


# ----------------------------------------------------------------------
# engine registration / dispatch
# ----------------------------------------------------------------------

def test_engines_registered():
    assert "bespoke" in available_engines()
    assert "linkml-map" in available_engines()


def test_from_file_dispatches_linkml_map(cost_engine):
    assert from_file(COST_MAP) is not cost_engine  # fresh instance
    assert isinstance(from_file(COST_MAP), LinkmlMapTransformation)
    assert cost_engine.engine == "linkml-map"


def test_sections_declare_cost_and_bespoke_fallback(cost_engine):
    sections = cost_engine.sections()
    assert "cost" in sections  # linkml-map derivation (SECTION_CAPABILITIES)
    assert "title" in sections  # covered by the explicit bespoke fallback


# ----------------------------------------------------------------------
# parity: linkml-map cost == bespoke cost (verify_cost.py semantics)
# ----------------------------------------------------------------------

def test_cost_parity_ground_truth(answers, cost_engine):
    """All ground-truth rows through the linkml engine vs the bespoke
    engine over the same answers (FakeExport provider)."""
    linkml_doc = cost_engine.transform(answers, sections=["cost"])
    bespoke_doc = from_file(BESPOKE_MAP).transform(
        FakeExport(answers), sections=["cost"])
    assert len(linkml_doc["cost"]) == 18  # 18 answered cost rows
    assert _by_title(linkml_doc["cost"]) == _by_title(bespoke_doc["cost"])


def test_cost_parity_synthetic_units(cost_engine):
    """All 20 audited leaves answered '1500' with unit 'Euro' — exercises
    value coercion, description and currency_code. The leaves (incl. the
    two unanswered in the ground-truth dump) come from the bundled
    mapping's cost specs."""
    leaves = [spec["attribute"] for spec in
              BespokeTransformation.from_bundled().mapping["dmp"]["cost"]]
    rows = [{"attribute": attr, "set_prefix": "", "set_index": 0,
             "collection_index": 0, "text": "1500", "value": "1500",
             "unit": "Euro", "option": None} for attr in leaves]
    linkml_doc = cost_engine.transform(rows, sections=["cost"])
    bespoke_doc = from_file(BESPOKE_MAP).transform(
        FakeExport(rows), sections=["cost"])
    assert len(leaves) == 20
    assert len(linkml_doc["cost"]) == 20  # all 20 audited leaves answered
    assert _by_title(linkml_doc["cost"]) == _by_title(bespoke_doc["cost"])
    entry = next(c for c in linkml_doc["cost"]
                 if c["title"] == "Personal costs for data creation")
    assert entry["value"] == 1500 and isinstance(entry["value"], int)
    assert entry["description"] == "Personal costs for data creation in Euro"
    assert entry["currency_code"] == "EUR"


def test_currency_cv_membership_is_a_driver_concern(cost_engine):
    """Documented engine capability: linkml-map emits the RAW first-3
    uppercase of the unit; the bespoke engine applies the ISO 4217 CV.
    'HOU' is not in the CV, so the bespoke side omits the key while the
    linkml side carries the raw code — the DRIVER filters (until the
    options section migrates, CF2-012-T03-S02)."""
    leaves = [spec["attribute"] for spec in
              BespokeTransformation.from_bundled().mapping["dmp"]["cost"]]
    rows = [{"attribute": attr, "set_prefix": "", "set_index": 0,
             "collection_index": 0, "text": "42", "value": "42",
             "unit": "hours", "option": None} for attr in leaves]
    linkml_doc = cost_engine.transform(rows, sections=["cost"])
    bespoke_doc = from_file(BESPOKE_MAP).transform(
        FakeExport(rows), sections=["cost"])
    linkml_entry = next(c for c in linkml_doc["cost"]
                        if c["title"] == "Personal costs for data creation")
    bespoke_entry = next(c for c in bespoke_doc["cost"]
                         if c["title"] == "Personal costs for data creation")
    assert linkml_entry["currency_code"] == "HOU"
    assert "currency_code" not in bespoke_entry


def test_unanswered_and_noncost_rows_are_filtered(cost_engine):
    rows = [
        # unanswered cost leaf -> no entry (bespoke get_cost returns None)
        {"attribute": "project/costs/creation/personnel", "set_prefix": "",
         "set_index": 0, "collection_index": 0, "text": None, "value": None,
         "unit": None, "option": None},
        # answered non-cost row -> never becomes a cost entry (bespoke
        # never calls get_cost for it; linkml title derivation -> None)
        {"attribute": "project/dataset/id", "set_prefix": "",
         "set_index": 0, "collection_index": 0, "text": "1", "value": "1",
         "unit": None, "option": None},
    ]
    assert cost_engine.transform(rows, sections=["cost"]) == {}


# ----------------------------------------------------------------------
# explicit bespoke fallback + per-section attribution
# ----------------------------------------------------------------------

def test_transform_report_attribution(answers, cost_engine):
    report = cost_engine.transform_report(answers, sections=["cost", "title"])
    assert report["engine"] == "linkml-map"
    assert report["sections"]["cost"] == "linkml-map"
    assert report["sections"]["title"] == "bespoke (fallback)"
    # same project object on both sides: the fallback wraps the rows list in
    # RowsExport (its _FakeProject), so the reference render must use it too
    rows_provider = RowsExport(answers)
    bespoke_title = from_file(BESPOKE_MAP).transform(
        FakeExport(answers, project=rows_provider.project),
        sections=["title"])["title"]
    assert report["document"]["title"] == bespoke_title


def test_fallback_wraps_rows_only_source(answers, cost_engine):
    """A plain rows list (no get_text provider surface) is wrapped in
    RowsExport so the bespoke fallback can run over the same source."""
    doc = cost_engine.transform(answers, sections=["title"])
    rows_provider = RowsExport(answers)
    bespoke_doc = from_file(BESPOKE_MAP).transform(
        FakeExport(answers, project=rows_provider.project),
        sections=["title"])
    assert doc["title"] == bespoke_doc["title"]


# ----------------------------------------------------------------------
# loud errors (never silent guesses)
# ----------------------------------------------------------------------

def test_from_spec_rejects_missing_and_schema(tmp_path):
    with pytest.raises(TransformationError):
        LinkmlMapTransformation.from_spec(tmp_path / "missing.yaml")
    # a LinkML schema (classes) is not a transformation spec
    with pytest.raises(TransformationError):
        LinkmlMapTransformation.from_spec(LINKML_SCHEMA)


def test_source_contract_is_loud(cost_engine):
    with pytest.raises(TransformationError):
        cost_engine.transform("not an answer source", sections=["cost"])
