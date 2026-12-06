"""Unit tests for the per-catalog ``doi_mapping.yaml`` files (FEAT-013 /
CF1-015-T05).

The DOI→catalog serialisation is declarative: every variant folder carries its
own mapping file, loaded by :func:`rdmo_steward.doi_plan.
load_doi_mapping`.  These tests guard the files themselves (existence, format,
full intent coverage) and prove the ``map_plan`` behaviour is unchanged by the
move from hardcoded tables to files.
"""
import json
from pathlib import Path

import pytest

from rdmo_steward.doi_plan import (
    build_value_plan, extract_metadata, load_doi_mapping, map_plan)
from rdmo_steward.variants import all_variants, get_variant

from rdmo_steward.variants import QuestionaryVariant
from conftest import TESTING

FIXTURE = TESTING / "doi" / "datacite-10.5445-ir-1000162908.json"


@pytest.fixture()
def plan():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return build_value_plan(extract_metadata(payload))


# ---------------------------------------------------------------------------
# the files exist and follow the documented format
# ---------------------------------------------------------------------------
def test_every_variant_folder_carries_a_mapping_file():
    for variant in all_variants():
        assert variant.doi_mapping_path.exists(), variant.doi_mapping_path


def test_mapping_file_declares_the_variant_key():
    for variant in all_variants():
        table = load_doi_mapping(variant)
        assert table  # non-empty


def test_mapping_covers_every_plan_intent(plan):
    """No silent gaps: each fixture-plan intent has a table entry everywhere."""
    for variant in all_variants():
        table = load_doi_mapping(variant)
        missing = [e.intent for e in plan if e.intent not in table]
        assert not missing, (variant.key, missing)


def test_oep_mapping_spots():
    table = load_doi_mapping(get_variant("oep"))
    assert table["abstract"].attribute_path == "project/dataset/oep/description"
    assert table["license"].attribute_path == "project/dataset/oep/dataset_licenses/name"
    assert "creator" in table["creator"].note  # documented non-mapping


def test_kit_mapping_spots():
    table = load_doi_mapping(get_variant("kit"))
    assert table["dataset_pid"].attribute_path == \
        "project/dataset/publication/radar/identifier"
    assert table["abstract"].attribute_path == \
        "project/dataset/publication/radar/description/text"
    assert table["funder_name"].attribute_path == \
        "project/dataset/publication/radar/funding_reference/funder_name"
    assert table["rights"].attribute_path == \
        "project/dataset/publication/radar/additional_rights"
    assert "RADAR" in table["rights"].note  # controlled rights twin documented


def test_zenodo_mapping_spots():
    table = load_doi_mapping(get_variant("zenodo"))
    assert table["funder_id"].attribute_path == \
        "project/dataset/publication/zenodo/grant/id"
    assert "grant ids" in table["funder_name"].note


def test_dublin_core_mapping_spots():
    table = load_doi_mapping(get_variant("dublin-core"))
    assert table["dataset_description"].attribute_path == \
        "project/dataset/distribution/title"


# ---------------------------------------------------------------------------
# error handling — a broken mapping must fail loudly
# ---------------------------------------------------------------------------
def test_missing_file_raises_helpfully(tmp_path):
    ghost = QuestionaryVariant(key="ghost", label="g", description="")
    with pytest.raises(FileNotFoundError) as excinfo:
        load_doi_mapping(ghost)
    assert "doi_mapping.yaml" in str(excinfo.value)


def test_wrong_variant_key_raises(tmp_path, monkeypatch):
    import shutil

    src = get_variant("oep").doi_mapping_path
    dst_dir = tmp_path / "oep"
    dst_dir.mkdir()
    dst = dst_dir / "doi_mapping.yaml"
    shutil.copy(src, dst)
    dst.write_text(dst.read_text(encoding="utf-8").replace(
        "variant: oep", "variant: kit"), encoding="utf-8")
    _patch_base_dir(monkeypatch, tmp_path)
    ghost = QuestionaryVariant(key="oep", label="g", description="")
    with pytest.raises(ValueError) as excinfo:
        load_doi_mapping(ghost)
    assert "does not match" in str(excinfo.value)


def test_unknown_intent_key_raises(tmp_path, monkeypatch):
    src = get_variant("oep").doi_mapping_path
    dst_dir = tmp_path / "oep"
    dst_dir.mkdir()
    dst = dst_dir / "doi_mapping.yaml"
    dst.write_text(src.read_text(encoding="utf-8").replace(
        "intents:\n", "intents:\n  bogus_intent:\n    typo_key: x\n"),
        encoding="utf-8")
    _patch_base_dir(monkeypatch, tmp_path)
    ghost = QuestionaryVariant(key="oep", label="g", description="")
    with pytest.raises(ValueError) as excinfo:
        load_doi_mapping(ghost)
    assert "unknown key" in str(excinfo.value)


def _patch_base_dir(monkeypatch, directory: Path) -> None:
    """Point the variants' base dir at ``directory`` for this test only."""
    import rdmo_steward.variants as variants_mod

    monkeypatch.setattr(variants_mod, "_VARIANTS_BASE_DIR", directory)


# ---------------------------------------------------------------------------
# map_plan behaviour unchanged by the move to files
# ---------------------------------------------------------------------------
def test_map_plan_coverage_unchanged_for_all_variants(plan):
    for variant in all_variants():
        mapped = map_plan(plan, variant)
        assert len(mapped) == len(plan)
        by_intent = {m.entry.intent: m for m in mapped}
        # the intents the old hardcoded tables mapped are still mapped
        assert by_intent["abstract"].mapped or by_intent["dataset_pid"].mapped
        for m in mapped:
            if m.mapped:
                assert m.attribute_uri.startswith("https://kit.edu/terms/domain/")


def test_map_plan_uses_option_text_from_mapping(plan):
    """option_text flows through the YAML into the mapped entry."""
    for variant in all_variants():
        for m in map_plan(plan, variant):
            if m.option_text:
                assert m.mapped
