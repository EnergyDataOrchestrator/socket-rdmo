"""Tests for the Transformation abstraction (CF2-012-T03-S02).

The bespoke interpreter must be a *zero behaviour change* wrapper: its
output equals a direct ``MaDMPRenderer.get_dmp()`` on the same provider.
Fed with the REAL answers of RDMO project #14 (shared fixture
``testing/rdmo/project-measurement-02/ground-truth-answers.json``), the
same way ``test_renderer.py`` does.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import rdmo_madmp_exporter
from rdmo_madmp_exporter.mapping import load_mapping
from rdmo_madmp_exporter.renderer import MaDMPRenderer
from rdmo_madmp_exporter.transformation import (
    BespokeTransformation,
    EngineNotAvailableError,
    Transformation,
    UnknownSectionError,
    UnknownSpecKindError,
    available_engines,
    detect_kind,
    from_file,
)
from conftest import GROUND_TRUTH, REPO_ROOT
from fakes import FakeExport

TESTS = Path(__file__).resolve().parent

#: The bundled bespoke mapping grammar (engine #1 spec).
BESPOKE_MAP = (Path(rdmo_madmp_exporter.__file__).parent
               / "transfo_spec" / "madmp-export.mapping.yaml")

#: The registry slice of the maDMP -> regimo mapping (a linkml-map spec).
COST_MAP = (REPO_ROOT / "schema" / "transformations" / "madmp__to__regimo"
            / "map.linkml-map.yaml")

#: A LinkML *schema* (not a transformation spec) — must be rejected loudly.
LINKML_SCHEMA = (REPO_ROOT / "schema" / "ontology" / "Models"
                 / "madmp-edo.yaml")


@pytest.fixture(scope="module")
def answers():
    return json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["answers"]


@pytest.fixture(scope="module")
def provider(answers):
    return FakeExport(answers)


def test_direct_renderer_parity(provider):
    """Zero behaviour change: interpreter output == direct get_dmp()."""
    mapping = load_mapping()
    direct = MaDMPRenderer(mapping, provider).get_dmp()
    via_engine = BespokeTransformation.from_mapping(mapping).transform(provider)
    assert via_engine == direct


def test_from_file_bundled_mapping(provider):
    engine = from_file(BESPOKE_MAP)
    assert isinstance(engine, BespokeTransformation)
    assert engine.engine == "bespoke"
    assert engine.transform(provider) == MaDMPRenderer(
        load_mapping(), provider).get_dmp()


def test_detect_kind_bespoke():
    assert detect_kind(BESPOKE_MAP) == "bespoke"


def test_detect_kind_linkml_map():
    assert COST_MAP.is_file(), "registry cost slice missing"
    assert detect_kind(COST_MAP) == "linkml-map"


def test_detect_kind_rejects_schema_and_garbage(tmp_path):
    with pytest.raises(UnknownSpecKindError):
        detect_kind(LINKML_SCHEMA)
    junk = tmp_path / "junk.yaml"
    junk.write_text("just: some\nother: file\n", encoding="utf-8")
    with pytest.raises(UnknownSpecKindError):
        detect_kind(junk)
    with pytest.raises(UnknownSpecKindError):
        detect_kind(tmp_path / "missing.yaml")


def test_linkml_map_engine_not_available_in_this_env():
    """The linkml-map engine registers in the OUTER env (S03) — here the
    factory must fail loudly, never silently guess."""
    assert COST_MAP.is_file(), "registry madmp__to__regimo slice missing"
    if "linkml-map" in available_engines():
        pytest.skip("linkml-map engine is installed in this env")
    with pytest.raises(EngineNotAvailableError):
        from_file(COST_MAP)


def test_available_engines_contains_bespoke():
    assert "bespoke" in available_engines()


def test_from_bundled(provider):
    """from_bundled() loads the packaged mapping — the explicit fallback
    engine the linkml-map interpreter uses (CF2-012-T03-S03)."""
    engine = BespokeTransformation.from_bundled()
    assert isinstance(engine, BespokeTransformation)
    assert engine.engine == "bespoke"
    assert engine.spec_path == BESPOKE_MAP
    assert engine.transform(provider) == MaDMPRenderer(
        load_mapping(), provider).get_dmp()


def test_sections_filter(provider):
    engine = BespokeTransformation.from_mapping(load_mapping())
    cost_only = engine.transform(provider, sections=["cost"])
    assert set(cost_only) == {"cost"}
    assert cost_only["cost"] == engine.transform(provider)["cost"]


def test_sections_unknown_is_loud(provider):
    engine = BespokeTransformation.from_mapping(load_mapping())
    with pytest.raises(UnknownSectionError):
        engine.transform(provider, sections=["cost", "no_such_section"])


def test_sections_metadata_superset_of_render(provider):
    """sections() lists what the grammar CAN produce; the render contains
    what THIS fixture produced (contributor/language may be absent when
    unanswered) — produced must never exceed producible."""
    engine = BespokeTransformation.from_mapping(load_mapping())
    full = engine.transform(provider)
    assert set(full) <= set(engine.sections())


def test_is_abstract():
    # deliberate instantiation of the ABC to prove it raises TypeError
    with pytest.raises(TypeError):
        Transformation()  # type: ignore[abstract]  # abstract base cannot be instantiated
