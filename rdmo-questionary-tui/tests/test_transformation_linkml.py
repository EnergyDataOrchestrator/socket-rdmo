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


def test_sections_declare_full_bespoke_coverage(cost_engine):
    """CF2-013-T01-S02: every bespoke section is derivable from the map —
    the linkml-map engine needs NO bespoke fallback for this spec."""
    sections = cost_engine.sections()
    assert set(sections) == set(BespokeTransformation.from_bundled().sections())
    assert cost_engine.derivable_sections() == set(
        BespokeTransformation.from_bundled().sections())
    assert "cost" in sections and "title" in sections and "dataset" in sections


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
    assert report["sections"]["title"] == "linkml-map"  # DmpHeader (S02)
    # same project object on both sides: the render wraps the rows list in
    # RowsExport (its _FakeProject), so the reference render must use it too
    rows_provider = RowsExport(answers)
    bespoke_title = from_file(BESPOKE_MAP).transform(
        FakeExport(answers, project=rows_provider.project),
        sections=["title"])["title"]
    assert report["document"]["title"] == bespoke_title


def test_transform_report_fallback_attribution(answers, cost_engine,
                                                monkeypatch):
    """A section the spec cannot derive is attributed to the bespoke
    fallback (the explicit, never-silent fallback path)."""
    monkeypatch.setattr(cost_engine, "derivable_sections", lambda: {"cost"})
    report = cost_engine.transform_report(answers, sections=["title"])
    assert report["sections"]["title"] == "bespoke (fallback)"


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


# ----------------------------------------------------------------------
# full-document parity (CF2-013-T01-S02)
# ----------------------------------------------------------------------


def _row(attribute, text=None, value=None, option=None, set_index=0,
         collection_index=0):
    return {"attribute": attribute, "set_prefix": "", "set_index": set_index,
            "collection_index": collection_index, "text": text,
            "value": value, "unit": None, "option": option}


#: every dataset field the seed leaves unanswered, answered synthetically
#: (same enrichment as schema/transformations/.../verify_dataset_fields.py)
SYNTHETIC_ROWS = [
    _row("project/dataset/quality_assurance",
         "- automated plausibility checks\n- manual spot checks"),
    _row("project/dataset/dataset_identifier", "10.5445/IR/1000162908"),
    _row("project/dataset/pids/system", None, option="pid_types/123"),
    _row("project/dataset/data_publication_date", "2023-03-13"),
    _row("project/research_question/keywords", "photovoltaics"),
    _row("project/research_question/keywords", "active power", set_index=0,
         collection_index=1),
    _row("project/dataset/language", None, option="lang_options/de"),
    _row("project/dataset/sensitive_data/personal_data_yesno/yesno", "0"),
    _row("project/dataset/sensitive_data/personal_data/bdsg_3_9", "1"),
    _row("project/dataset/preservation/purpose", None,
         value="Long-term archiving at KIT", collection_index=0),
    _row("project/dataset/preservation/purpose", None,
         value="Reuse by third parties", collection_index=1),
    _row("project/dataset/preservation/access_authentication",
         "Credentials required"),
    _row("project/dataset/type", "Experimental data"),
    _row("project/dataset/metadata/standards", "DataCite",
         collection_index=0),
    _row("project/dataset/metadata/standards", "ISO 8601",
         collection_index=1),
]


def _flatten_bespoke_license(doc: dict) -> None:
    """The EDO subset flattens the bespoke nested ``license`` list into
    ``license_ref`` / ``license_start_date`` on the distribution (documented
    wire-form difference) — normalise the bespoke side IN PLACE before
    comparing."""
    for dataset in doc.get("dataset", []):
        for distribution in dataset.get("distribution", []):
            license = distribution.pop("license", None)
            if license:
                first = (license or [{}])[0]
                distribution["license_ref"] = first.get("license_ref")
                distribution["license_start_date"] = first.get("start_date")


def _norm(doc: dict) -> dict:
    """JSON round-trip (dates → ISO strings) so both engines' documents are
    comparable structurally."""
    return json.loads(json.dumps(doc, default=str))


def _parity(bespoke_doc: dict, linkml_doc: dict) -> list[str]:
    problems = []
    bespoke, linkml = _norm(bespoke_doc), _norm(linkml_doc)
    _flatten_bespoke_license(bespoke)
    # cost ORDER is engine-dependent (bespoke follows the mapping spec
    # order, linkml follows row order) — compare by title, as the cost
    # parity tests do
    bespoke["cost"] = sorted(bespoke.get("cost", []),
                             key=lambda c: c["title"])
    linkml["cost"] = sorted(linkml.get("cost", []),
                            key=lambda c: c["title"])
    for key in sorted(set(bespoke) | set(linkml)):
        b, l = bespoke.get(key), linkml.get(key)
        if b != l:
            problems.append(f"{key}: bespoke!={b!r} linkml!={l!r}")
    return problems


def _engines(answers: list[dict]):
    """Both engines over the SAME source: the linkml engine binds the rows
    (RowsExport's _FakeProject), the bespoke render uses the SAME project
    object so templates/created/modified/dmp_id are comparable."""
    rows_provider = RowsExport(answers)
    bespoke = from_file(BESPOKE_MAP).transform(
        FakeExport(answers, project=rows_provider.project))
    linkml = LinkmlMapTransformation.from_spec(COST_MAP).transform(answers)
    return bespoke, linkml


def test_full_document_parity_enriched(answers, cost_engine):
    """The linkml engine (derivation assembly) must reproduce the FULL
    bespoke get_dmp document on the enriched seed."""
    rows = answers + SYNTHETIC_ROWS
    bespoke, linkml = _engines(rows)
    problems = _parity(bespoke, linkml)
    assert not problems, "\n" + "\n".join(problems)


def test_full_document_parity_seed_only(answers, cost_engine):
    """Seed-only regression: ground truth alone, no synthetic help."""
    bespoke, linkml = _engines(answers)
    problems = _parity(bespoke, linkml)
    assert not problems, "\n" + "\n".join(problems)


def test_full_document_structural_checks(answers, cost_engine):
    """The assembled document conforms to the maDMP lightmodel shape
    (structural_checks from the exporter's validation.py)."""
    from rdmo_madmp_exporter.validation import structural_checks
    rows = answers + SYNTHETIC_ROWS
    _, linkml = _engines(rows)
    checks = structural_checks({"dmp": linkml})
    failed = [c for c in checks if not c["ok"]]
    assert not failed, f"structural checks failed: {failed}"
