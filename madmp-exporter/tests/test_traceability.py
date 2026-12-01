"""Traceability-matrix tests against the RDMO mock (no RDMO needed).

The matrix logic lives in `rdmo_madmp_exporter.traceability`; these tests
prove the row-status precedence and the gap classification with injected
fakes for catalog/answer access. The live counterpart
(`test_live_trace.py`) wires the real RDMO models in.
"""

import json
from dataclasses import dataclass, field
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
from fakes import FakeExport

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


class FakeTraceExport:
    """Just enough surface for trace_matrix: .project + resolve/resolve_option.

    Like the real adapter (`MaDMPExportMixin`), resolve/resolve_option delegate
    to a `MaDMPRenderer` over the FakeExport provider — this is what makes the
    named option maps (e.g. `license_ref_options`) resolve identically to the
    live run.
    """

    def __init__(self, answers):
        self.project = object()
        self.provider = FakeExport(answers)
        self._renderer = MaDMPRenderer(load_mapping(), self.provider)

    def resolve(self, spec, set_index=0):
        return self._renderer.resolve(spec, set_index=set_index)

    def resolve_option(self, spec, set_index=0):
        return self._renderer.resolve_option(spec, set_index=set_index)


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
        {"attribute": "project/coordination/name", "set_index": 0,
         "text": "someone@example.org", "option": None},
        {"attribute": "project/dataset/sharing/conditions", "set_index": 0,
         "text": "CC-BY-4.0", "option": "cc_by_4"},
    ]}
    gaps = export_gaps(dmp, ground_truth, rows, option_map_keys)
    by_attribute = {g["attribute"]: g for g in gaps}
    assert "no mapping spec" in by_attribute["project/coordination/name"]["note"]
    gap = by_attribute["project/dataset/sharing/conditions"]
    assert gap["note"].startswith("MAPPED-BUT-MISSING-IN-OUTPUT")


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
