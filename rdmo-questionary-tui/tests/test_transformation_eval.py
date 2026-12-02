"""Tests for the headless evaluation harness (CF2-012-T03-S05).

Parity matrix + timing across engines/parameters over the shared seed
source — the library layer the CF2-013-T03-S02 compare screen renders.
All mock tests, no live RDMO, no Django; runnable from the parent .venv.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[2]

EXPORTER_TESTS = REPO_ROOT / "components" / "socket-rdmo" / "madmp-exporter" / "tests"
if str(EXPORTER_TESTS) not in sys.path:
    sys.path.insert(0, str(EXPORTER_TESTS))

from rdmo_madmp_exporter.transformation import (  # noqa: E402
    BespokeTransformation,
    TransformationError,
)

from rdmo_questionary_tui import cli  # noqa: E402
from rdmo_questionary_tui.transformation_eval import (  # noqa: E402
    EvalCase,
    EvalSource,
    EvalError,
    default_cases,
    evaluate,
    normalize,
    render_report,
)

GROUND_TRUTH = (REPO_ROOT / "testing" / "rdmo" / "project-measurement-02"
                / "ground-truth-answers.json")
COST_MAP = (REPO_ROOT / "schema" / "transformations" / "answers__to__madmp"
            / "map.linkml-map.yaml")
COST_DIR = COST_MAP.parent
BESPOKE_MAP = (REPO_ROOT / "components" / "socket-rdmo" / "madmp-exporter"
               / "src" / "rdmo_madmp_exporter" / "data"
               / "madmp-export.mapping.yaml")
LINKML_SCHEMA = (REPO_ROOT / "infrastructure" / "fuseki-proto" / "inputs"
                 / "linkml" / "05_P05_S05_madmp-schema.yaml")


@pytest.fixture(scope="module")
def answers() -> list[dict]:
    return json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["answers"]


@pytest.fixture(scope="module")
def hours_rows() -> list[dict]:
    """All 20 cost leaves answered '1500' with unit 'hours' — the raw-CV
    evaluation signal (HOU is not in the ISO 4217 CV)."""
    leaves = [spec["attribute"] for spec in
              BespokeTransformation.from_bundled().mapping["dmp"]["cost"]]
    return [{"attribute": attr, "set_prefix": "", "set_index": 0,
             "collection_index": 0, "text": "1500", "value": "1500",
             "unit": "hours", "option": None} for attr in leaves]


def _verdict(report, section: str) -> dict:
    matches = [p for p in report.parity if p["section"] == section]
    assert matches, f"no parity entry for {section!r}"
    return matches[0]


# ----------------------------------------------------------------------
# parity matrix (the generalised S01 comparison semantics)
# ----------------------------------------------------------------------

def test_parity_identical_bespoke_vs_linkml(answers):
    """The core evaluation: engine #1 vs engine #2 over the seed source —
    identical after CV-equivalent normalisation."""
    cases = default_cases([str(COST_MAP)], sections=["cost"])
    assert [c.label for c in cases] == [
        str(COST_MAP), "bespoke (bundled baseline)"]
    report = evaluate(cases, [EvalSource("seed", answers)], repeats=1)
    verdict = _verdict(report, "cost")
    assert verdict["verdict"] == "identical"
    assert verdict["detail"] == []


def test_parity_deviation_detail_when_engines_differ(answers, tmp_path):
    """A genuine mapping deviation is reported with path-level detail —
    simulated by a copy of the bundled bespoke mapping whose first cost
    leaf reads a non-existent attribute: the bespoke side emits its
    fallback for that row while the linkml side keeps the real value."""
    import yaml
    loaded = yaml.safe_load(BESPOKE_MAP.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    mapping = loaded
    mapping["dmp"]["cost"][0]["attribute"] = "project/costs/not/answered"
    tweaked = tmp_path / "madmp-export.mapping.yaml"
    tweaked.write_text(yaml.safe_dump(mapping), encoding="utf-8")
    cases = [EvalCase(label="linkml", spec=str(COST_MAP), sections=["cost"]),
             EvalCase(label="bespoke", spec=str(tweaked),
                      engine="bespoke", sections=["cost"])]
    report = evaluate(
        cases,
        [EvalSource("seed", answers)],
        repeats=1)
    entry = _verdict(report, "cost")
    assert entry["verdict"] == "deviation"
    assert entry["detail"], "deviation detail must be present"
    assert entry["detail"][0]["a"] != entry["detail"][0]["b"]


def test_currency_cv_equivalence_in_comparison(hours_rows):
    """CV-off linkml run keeps the raw HOU code, but the COMPARISON
    normalises CV-equivalently (S01 semantics): raw-in-CV <=> bespoke
    emitted it — so bespoke vs raw-linkml stays IDENTICAL for EUR/HOUR
    semantics while genuinely-out-of-CV codes vanish from both sides."""
    cases = [EvalCase(label="linkml-raw", spec=str(COST_MAP),
                      apply_currency_cv=False, sections=["cost"]),
             EvalCase(label="bespoke", spec=str(BESPOKE_MAP),
                      engine="bespoke", sections=["cost"])]
    report = evaluate(cases, [EvalSource("hours", hours_rows)], repeats=1)
    assert _verdict(report, "cost")["verdict"] == "identical"


def test_normalize_sorts_and_filters(hours_rows):
    doc = {"cost": [{"title": "b", "value": 1, "currency_code": "HOU"},
                    {"title": "a", "value": 2, "currency_code": "EUR"}]}
    out = normalize(doc, ["EUR"])
    assert [e["title"] for e in out["cost"]] == ["a", "b"]  # stable order
    assert out["cost"][0]["currency_code"] == "EUR"  # in CV: kept
    assert "currency_code" not in [e for e in out["cost"]
                                   if e["title"] == "b"][0]  # HOU: dropped


# ----------------------------------------------------------------------
# timings + report shape
# ----------------------------------------------------------------------

def test_timings_present_and_positive(answers):
    cases = default_cases([str(COST_MAP)], sections=["cost"])
    report = evaluate(cases, [EvalSource("seed", answers)], repeats=2)
    assert len(report.runs) == 2  # both cases
    for entry in report.runs:
        assert entry["seconds_min"] > 0
        assert entry["seconds_mean"] >= entry["seconds_min"]
        assert entry["repeats"] == 2
        assert entry["sections"] == ["cost"]
    assert {entry["engine"] for entry in report.runs} == {
        "linkml-map", "bespoke"}


def test_report_is_machine_readable(answers):
    cases = default_cases([str(COST_MAP)], sections=["cost"])
    report = evaluate(cases, [EvalSource("seed", answers)], repeats=1)
    round_trip = json.loads(report.to_json())
    assert round_trip["sources"] == ["seed"]
    assert len(round_trip["runs"]) == 2
    assert len(round_trip["parity"]) == 1


def test_render_report_human_readable(answers):
    cases = default_cases([str(COST_MAP)], sections=["cost"])
    report = evaluate(cases, [EvalSource("seed", answers)], repeats=1)
    text = render_report(report)
    assert "evaluation — 2 case(s) × 1 source(s)" in text
    assert "IDENTICAL" in text
    assert "parity: 1/1 section comparisons identical" in text


# ----------------------------------------------------------------------
# loud errors (misconfigured evaluation)
# ----------------------------------------------------------------------

def test_empty_cases_or_sources_is_loud(answers):
    with pytest.raises(EvalError):
        evaluate([], [EvalSource("seed", answers)])
    with pytest.raises(EvalError):
        evaluate([EvalCase(label="x", spec=str(COST_MAP))], [])


def test_bad_spec_is_loud():
    with pytest.raises(TransformationError):
        evaluate([EvalCase(label="schema", spec=str(LINKML_SCHEMA))],
                 [EvalSource("seed", [])])


# ----------------------------------------------------------------------
# CLI: transform-eval (thin wrapper — same API the compare screen calls)
# ----------------------------------------------------------------------

def test_cli_transform_eval_table(tmp_path, capsys, answers):
    source = tmp_path / "answers.json"
    source.write_text(json.dumps({"answers": answers}), encoding="utf-8")
    rc = cli.main(["transform-eval", str(COST_MAP), "--source", str(source),
                   "--sections", "cost", "--repeats", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "IDENTICAL" in out
    assert "bespoke (bundled baseline)" in out
    assert "parity: 1/1" in out


def test_cli_transform_eval_json(tmp_path, capsys, answers):
    source = tmp_path / "answers.json"
    source.write_text(json.dumps({"answers": answers}), encoding="utf-8")
    rc = cli.main(["transform-eval", str(COST_MAP), "--source", str(source),
                   "--sections", "cost", "--repeats", "1", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    parsed = json.loads(out)
    assert parsed["sources"] == ["seed"]
    assert parsed["parity"][0]["verdict"] == "identical"


def test_cli_transform_eval_loud_error(tmp_path, capsys):
    source = tmp_path / "answers.json"
    source.write_text(json.dumps({"answers": []}), encoding="utf-8")
    rc = cli.main(["transform-eval", str(LINKML_SCHEMA),
                   "--source", str(source)])
    out = capsys.readouterr().out
    assert rc != 0
    assert out.startswith("ERROR:")
