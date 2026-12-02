"""Tests for runtime engine selection + parametrisation (CF2-012-T03-S04).

``transformation_run`` is the TUI-callable surface: one factory dispatch
(``resolve_engine``), one parameter object carried identically through both
engines (``EngineParams``), loud errors everywhere.  All mock tests — no
live RDMO, no Django.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[2]

# FakeExport (the canonical bespoke provider mock) lives in the exporter's
# tests — reuse it (same drift guard as the S03 test module).
EXPORTER_TESTS = REPO_ROOT / "components" / "socket-rdmo" / "madmp-exporter" / "tests"
if str(EXPORTER_TESTS) not in sys.path:
    sys.path.insert(0, str(EXPORTER_TESTS))

from fakes import FakeExport  # noqa: E402
import rdmo_madmp_exporter.transformation as exporter_transformation  # noqa: E402
from rdmo_madmp_exporter.transformation import (  # noqa: E402
    BespokeTransformation,
    EngineNotAvailableError,
    TransformationError,
)

from rdmo_questionary_tui import cli  # noqa: E402
from rdmo_questionary_tui.transformation_linkml import (  # noqa: E402
    LinkmlMapTransformation,
)
from rdmo_questionary_tui.transformation_run import (  # noqa: E402
    EngineParams,
    EngineSpecMismatchError,
    SpecNotFoundError,
    resolve_engine,
    resolve_spec,
    run,
    run_report,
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
def euro_rows() -> list[dict]:
    """All 20 audited cost leaves answered '1500' with unit 'Euro'."""
    leaves = [spec["attribute"] for spec in
              BespokeTransformation.from_bundled().mapping["dmp"]["cost"]]
    return [{"attribute": attr, "set_prefix": "", "set_index": 0,
             "collection_index": 0, "text": "1500", "value": "1500",
             "unit": "Euro", "option": None} for attr in leaves]


def _by_title(cost: list[dict]) -> list[dict]:
    return sorted(cost, key=lambda c: c["title"])


# ----------------------------------------------------------------------
# engine resolution: one factory dispatch call site
# ----------------------------------------------------------------------

def test_resolve_engine_auto_sniffs_spec():
    assert isinstance(resolve_engine(COST_MAP, "auto"), LinkmlMapTransformation)
    assert isinstance(resolve_engine(BESPOKE_MAP, "auto"), BespokeTransformation)


def test_resolve_engine_explicit_match():
    assert isinstance(resolve_engine(COST_MAP, "linkml-map"),
                      LinkmlMapTransformation)
    assert isinstance(resolve_engine(BESPOKE_MAP, "bespoke"),
                      BespokeTransformation)


def test_resolve_engine_mismatch_is_loud():
    with pytest.raises(EngineSpecMismatchError):
        resolve_engine(COST_MAP, "bespoke")  # linkml spec, bespoke requested
    with pytest.raises(EngineSpecMismatchError):
        resolve_engine(BESPOKE_MAP, "linkml-map")  # bespoke spec, linkml requested


def test_resolve_engine_unavailable_is_loud(monkeypatch):
    """linkml-map requested in an env without it (RDMO env simulation)."""
    monkeypatch.delitem(exporter_transformation._ENGINE_FACTORIES,
                        "linkml-map")
    with pytest.raises(EngineNotAvailableError):
        resolve_engine(COST_MAP, "linkml-map")


def test_resolve_engine_rejects_schema_and_missing(tmp_path):
    with pytest.raises(TransformationError):
        resolve_engine(LINKML_SCHEMA, "auto")  # a schema is not a spec
    with pytest.raises(TransformationError):
        resolve_engine(tmp_path / "missing.yaml", "auto")


# ----------------------------------------------------------------------
# parametrisation carries identically through both engines
# ----------------------------------------------------------------------

def test_params_sections_subset_both_engines(answers):
    linkml_doc = run(COST_MAP, answers,
                     EngineParams(engine="linkml-map", sections=["cost"]))
    bespoke_doc = run(BESPOKE_MAP, answers,
                      EngineParams(engine="bespoke", sections=["cost"]))
    assert set(linkml_doc) == {"cost"} and set(bespoke_doc) == {"cost"}
    assert (_by_title(linkml_doc["cost"]) == _by_title(bespoke_doc["cost"]))


def test_params_currency_cv_on_makes_engines_identical(euro_rows):
    """Default (apply_currency_cv=True): the driver applies the same ISO 4217
    filter the bespoke engine applies natively → identical documents."""
    linkml_doc = run(COST_MAP, euro_rows,
                     EngineParams(engine="linkml-map"))
    bespoke_doc = run(BESPOKE_MAP, euro_rows, EngineParams(engine="bespoke"))
    assert _by_title(linkml_doc["cost"]) == _by_title(bespoke_doc["cost"])


def test_params_currency_cv_off_is_the_evaluation_signal(euro_rows):
    """apply_currency_cv=False keeps the RAW linkml code — the visible
    difference between the engines (the S03 documented capability)."""
    doc = run(COST_MAP, euro_rows,
              EngineParams(engine="linkml-map", apply_currency_cv=False))
    entry = next(c for c in doc["cost"]
                 if c["title"] == "Personal costs for data creation")
    assert entry["currency_code"] == "EUR"  # Euro: raw == CV, unaffected
    rows = [dict(r, unit="hours") for r in euro_rows]
    doc = run(COST_MAP, rows,
              EngineParams(engine="linkml-map", apply_currency_cv=False))
    entry = next(c for c in doc["cost"]
                 if c["title"] == "Personal costs for data creation")
    assert entry["currency_code"] == "HOU"  # raw, CV NOT applied
    bespoke_entry = next(c for c in run(
        BESPOKE_MAP, rows, EngineParams(engine="bespoke"))["cost"]
        if c["title"] == "Personal costs for data creation")
    assert "currency_code" not in bespoke_entry


def test_rows_source_wrapped_for_bespoke_engine(answers):
    """A plain rows list is accepted for BOTH engines (RowsExport bridge)."""
    doc = run(BESPOKE_MAP, answers,
              EngineParams(engine="bespoke", sections=["title"]))
    assert doc["title"].startswith("maDMP for ")


def test_bad_source_is_loud():
    with pytest.raises(TransformationError):
        run(COST_MAP, "not an answer source", EngineParams(engine="auto"))


# ----------------------------------------------------------------------
# report + registry-key resolution (the TUI/CLI surface)
# ----------------------------------------------------------------------

def test_run_report_metadata(answers):
    report = run_report(COST_MAP, answers,
                        EngineParams(engine="linkml-map",
                                     sections=["cost", "title"]))
    assert report["engine"] == "linkml-map"
    assert report["sections"]["cost"] == "linkml-map"
    assert report["sections"]["title"] == "bespoke (fallback)"
    assert report["params"]["apply_currency_cv"] is True
    assert report["params"]["sections"] == ["cost", "title"]


def test_resolve_spec_by_registry_key():
    assert resolve_spec("answers__to__madmp", [COST_DIR]) == COST_MAP


def test_resolve_spec_unknown_key_is_loud(tmp_path):
    with pytest.raises(SpecNotFoundError):
        resolve_spec("no_such_trafo", [tmp_path])
    with pytest.raises(SpecNotFoundError):
        resolve_spec(tmp_path / "missing.yaml", [tmp_path])


# ----------------------------------------------------------------------
# CLI: transform-run (thin wrapper — same API the TUI screens call)
# ----------------------------------------------------------------------

def test_cli_transform_run_linkml(tmp_path, capsys, euro_rows):
    source = tmp_path / "answers.json"
    source.write_text(json.dumps({"answers": euro_rows}), encoding="utf-8")
    rc = cli.main(["transform-run", str(COST_MAP), "--source", str(source),
                   "--engine", "linkml-map", "--sections", "cost"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "engine: linkml-map" in out
    assert "'apply_currency_cv': True" in out
    assert "Personal costs for data creation" in out


def test_cli_transform_run_registry_key_and_raw_cv(tmp_path, capsys, euro_rows):
    source = tmp_path / "answers.json"
    rows = [dict(r, unit="hours") for r in euro_rows]
    source.write_text(json.dumps({"answers": rows}), encoding="utf-8")
    rc = cli.main(["transform-run", "answers__to__madmp",
                   "--source", str(source), "--root", str(COST_DIR),
                   "--engine", "linkml-map", "--sections", "cost",
                   "--no-currency-cv"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "HOU" in out  # raw linkml output (evaluation signal)


def test_cli_transform_run_loud_error(tmp_path, capsys):
    source = tmp_path / "answers.json"
    source.write_text(json.dumps({"answers": []}), encoding="utf-8")
    rc = cli.main(["transform-run", "no_such_trafo", "--source", str(source)])
    out = capsys.readouterr().out
    assert rc != 0
    assert out.startswith("ERROR:")
