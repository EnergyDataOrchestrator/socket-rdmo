"""Traceability-matrix tests against the RDMO mock (no RDMO needed).

The matrix logic lives in `rdmo_madmp_exporter.traceability`; these tests
prove the row-status precedence and the gap classification with injected
fakes for catalog/answer access. The live counterpart
(`test_live_trace.py`) wires the real RDMO models in.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import GROUND_TRUTH
from rdmo_madmp_exporter.mapping import load_mapping
from rdmo_madmp_exporter.renderer import MaDMPRenderer
from rdmo_madmp_exporter.traceability import (
    export_gaps,
    iter_leaf_specs,
    summarize_rows,
    trace_matrix,
)
from fakes import FakeExport, FakeTraceExport

TESTS = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def answers():
    data = json.loads(
        GROUND_TRUTH.read_text(encoding="utf-8"))
    return data["answers"]


@pytest.fixture(scope="module")
def dmp(answers):
    renderer = MaDMPRenderer(load_mapping(), FakeExport(answers))
    return renderer.get_dmp()


@dataclass
class FakeOption:
    uri_path: str | None = None


@dataclass
class FakeValue:
    text: str | None = None
    option: FakeOption | None = None


class FakeCatalog:
    """Injectable stand-ins for the RDMO model access."""

    def __init__(self, known_paths, values_by_path):
        self.known_paths = set(known_paths)
        self.values_by_path = values_by_path

    def attribute_exists(self, path):
        return path in self.known_paths

    def answered_values(self, project, path):
        return self.values_by_path.get(path, [])


@pytest.fixture
def catalog(answers):
    values_by_path = {}
    for row in answers:
        if row.get("text"):
            values_by_path.setdefault(row["attribute"], []).append(
                FakeValue(text=row["text"],
                          option=FakeOption(uri_path=row.get("option"))))
    known_paths = {row["attribute"] for row in answers}
    return FakeCatalog(known_paths, values_by_path)


# ---------------------------------------------------------------------------
# iter_leaf_specs
# ---------------------------------------------------------------------------

def test_iter_leaf_specs_finds_lookup_leaves():
    node = {"a": {"attribute": "x"}, "b": [{"attribute": "y"}, {"fixed": "z"}]}
    locations = [loc for loc, _ in iter_leaf_specs(node)]
    assert locations == ["mapping/a", "mapping/b[0]"]


def test_iter_leaf_specs_base_attribute_is_a_leaf():
    node = {"contact": {"base_attribute": "project/data_management",
                        "name_suffix": "name"}}
    leaves = list(iter_leaf_specs(node))
    assert len(leaves) == 1
    assert leaves[0][0] == "mapping/contact"


# ---------------------------------------------------------------------------
# trace_matrix
# ---------------------------------------------------------------------------

def test_trace_matrix_answers_resolve_into_output(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    rows = trace_matrix(export, dmp, load_mapping(),
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    counts = summarize_rows(rows)
    assert len(rows) > 40
    # no real regressions: everything that is answered resolves into the output
    assert counts.get("NOT-IN-OUTPUT", 0) == 0
    assert counts.get("OK", 0) > 0


def test_status_precedence_missing_catalog_beats_unanswered(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    mapping = {"dmp": {"cost": [{"title": "Ghost", "attribute": "no/such/path"}]}}
    rows = trace_matrix(export, dmp, mapping,
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    row = next(r for r in rows if r["mapping_location"].startswith("dmp/cost[0]"))
    assert row["status"] == "PATH-MISSING-IN-CATALOG"
    assert row["in_catalog"] is False


def test_status_precedence_unanswered_beats_resolved_empty(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    mapping = {"dmp": {"cost": [{"title": "Empty", "attribute": "project/unanswered"}]}}
    known = set(catalog.known_paths) | {"project/unanswered"}
    rows = trace_matrix(export, dmp, mapping,
                        attribute_exists=lambda p: p in known,
                        answered_values=catalog.answered_values)
    row = next(r for r in rows if r["mapping_location"].startswith("dmp/cost[0]"))
    assert row["status"] == "NOT-ANSWERED"


def test_status_not_in_output_is_a_regression(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    # an answered attribute that the (minimal) render does not contain
    mapping = {"dmp": {"cost": [{"title": "Ghost", "attribute": "project/research_question/title"}]}}
    rows = trace_matrix(export, {}, mapping,
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    row = next(r for r in rows if r["mapping_location"].startswith("dmp/cost[0]"))
    assert row["status"] == "NOT-IN-OUTPUT"
    assert row["in_output"] is False


def test_boolean_resolution_compares_yes_no_form(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    # personal_data is a checkbox in the catalog; the renderer emits "yes"/"no"
    mapping = {"dataset": {"fields": {"personal_data": {"attribute": "project/dataset/personal_data"}}}}
    rows = trace_matrix(export, dmp, mapping,
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    statuses = [r["status"] for r in rows]
    assert "NOT-IN-OUTPUT" not in statuses


# ---------------------------------------------------------------------------
# export_gaps
# ---------------------------------------------------------------------------

def test_export_gaps_classifies_mapped_vs_unmapped(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    mapping = load_mapping()
    rows = trace_matrix(export, dmp, mapping,
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    option_map_keys = {
        key
        for option_map in mapping.get("options", {}).values()
        if isinstance(option_map, dict)
        for key in option_map
    }
    ground_truth = {"answers": [
        # CF1-009-T05 (register #24): the contact person spec falls back to
        # project/coordination/name, so the answer is traced (and exported as
        # dmp/contact.name) — it is NOT a candidate gap anymore
        {"attribute": "project/coordination/name", "set_index": 0,
         "text": "someone@example.org", "option": None},
        {"attribute": "project/dataset/sharing/conditions", "set_index": 0,
         "text": "CC-BY-4.0", "option": "cc_by_4"},
        # an attribute that is neither mapped nor traced
        {"attribute": "project/dataset/some/other_question", "set_index": 0,
         "text": "unmapped value", "option": None},
    ]}
    gaps = export_gaps(dmp, ground_truth, rows, option_map_keys)
    by_attribute = {g["attribute"]: g for g in gaps}
    assert "project/coordination/name" not in by_attribute
    gap = by_attribute["project/dataset/sharing/conditions"]
    assert gap["note"].startswith("MAPPED-BUT-MISSING-IN-OUTPUT")
    assert "no mapping spec" in by_attribute["project/dataset/some/other_question"]["note"]


def test_export_gaps_skips_exported_and_empty_answers(answers, dmp, catalog):
    export = FakeTraceExport(answers)
    rows = trace_matrix(export, dmp, load_mapping(),
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    ground_truth = {"answers": [
        {"attribute": "project/title", "set_index": 0, "text": None, "option": None},
    ]}
    gaps = export_gaps(dmp, ground_truth, rows)
    assert gaps == []


# ---------------------------------------------------------------------------
# render_report
# ---------------------------------------------------------------------------

def test_render_report_contains_all_sections(answers, dmp, catalog):
    from rdmo_madmp_exporter.traceability import render_report
    from rdmo_madmp_exporter.validation import structural_checks

    export = FakeTraceExport(answers)
    mapping = load_mapping()
    rows = trace_matrix(export, dmp, mapping,
                        attribute_exists=catalog.attribute_exists,
                        answered_values=catalog.answered_values)
    option_map_keys = {
        key
        for option_map in mapping.get("options", {}).values()
        if isinstance(option_map, dict)
        for key in option_map
    }
    gaps = export_gaps(dmp, {"answers": answers}, rows, option_map_keys)

    report = render_report(
        run_stamp="2026-12-02T00:00:00+00:00", project_id=14,
        project_title="Measurement_02", rows=rows, gaps=gaps,
        checks=structural_checks({"dmp": dmp}), ui_identity="IDENTICAL")

    assert report.startswith("# maDMP export validation report — project 14")
    assert "## Summary" in report
    assert "## Traceability matrix" in report
    assert "## Answered but not exported" in report
    assert "## Structural checks" in report
    assert "UI export vs. offline render: IDENTICAL" in report
    assert f"answered-but-not-exported values: {len(gaps)}" in report
    # every trace row appears as a table row with its status
    for r in rows[:5]:
        assert f"`{r['mapping_location']}`" in report
        assert f"**{r['status']}**" in report
    # table integrity: one matrix row per trace row, one gap row per gap
    matrix_rows = [line for line in report.splitlines()
                   if line.startswith("| `dmp/") or line.startswith("| `dataset/")
                   or line.startswith("| `mapping/")]
    assert len(matrix_rows) >= len(rows)
    gap_rows = [line for line in report.splitlines()
                if line.startswith("| `project/")]
    assert len(gap_rows) == len(gaps)
