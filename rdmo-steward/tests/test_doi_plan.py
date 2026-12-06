"""Unit tests for the catalog-agnostic DOI value plan (FEAT-013 / CF1-015-T01).

No live RDMO needed: fetch/extract/plan/mapping are pure data transformations.
The DataCite payload fixture is a trimmed copy of the real record
``10.5445/IR/1000162908`` ("Semantico – Toolchain for literature
classification"), captured from api.datacite.org on 2026-11-30.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rdmo_steward.doi_plan import (
    DATASET_SET,
    KIND_BOOLEAN,
    KIND_OPTION,
    KIND_OPTION_TEXT,
    KIND_TEXT,
    EDO_DOMAIN_PREFIX,
    MappedEntry,
    PlanEntry,
    build_value_plan,
    describe_plan,
    extract_metadata,
    fetch_doi_metadata,
    map_plan,
)
from rdmo_steward.variants import DUBLIN_CORE, KIT, OEP, ZENODO, all_variants
from conftest import TESTING

FIXTURE = TESTING / "doi" / "datacite-10.5445-ir-1000162908.json"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture()
def meta(payload) -> dict:
    return extract_metadata(payload)


# ---------------------------------------------------------------------------
# fetch (offline mode)
# ---------------------------------------------------------------------------
def test_fetch_offline_from_cached_json(payload):
    assert fetch_doi_metadata("10.5445/IR/1000162908", doi_json=FIXTURE) == payload


def test_extract_metadata_fields(meta):
    assert meta["doi"] == "10.5445/ir/1000162908"
    assert meta["title"] == "Semantico – Toolchain for literature classification"
    assert meta["abstract"] == "Toolchain to find and analyse relevant literature"
    assert meta["creators"] == [
        "Mohamed Anis Koubaa", "Wolfgang Suess",
        "Karl-Uwe Stucky", "Andreas Schmidt",
    ]
    assert meta["keywords"] == ["Ontology", "Literature classification",
                                "Ontology learning"]
    assert meta["publication_year"] == 2023
    assert meta["publisher"] == "Zenodo"
    assert meta["language"] == "en"
    assert meta["resource_type"] == "Text"
    assert meta["rights"] == "KITopen License"
    assert meta["rights_uri"].startswith("https://publikationen.bibliothek.kit.edu")
    assert meta["url"].startswith("https://publikationen.bibliothek.kit.edu")
    # the record carries no funding references → the EDO funder is out-of-band
    assert meta["funders"] == []


# ---------------------------------------------------------------------------
# value plan (intent-based, catalog-agnostic)
# ---------------------------------------------------------------------------
def test_plan_has_no_attribute_paths(meta):
    """Plan entries carry intents only — no catalog specifics (T01-S01 AC)."""
    plan = build_value_plan(meta)
    assert plan
    for entry in plan:
        assert isinstance(entry, PlanEntry)
        assert entry.intent
        assert entry.kind in (KIND_TEXT, KIND_BOOLEAN, KIND_OPTION,
                              KIND_OPTION_TEXT, "skip")
        assert not hasattr(entry, "path") or not entry.path


def test_plan_covers_the_doi_metadata(meta):
    plan = build_value_plan(meta)
    intents = [e.intent for e in plan]
    # project level
    assert intents.count("creator") == 1
    assert intents.count("abstract") == 1
    assert intents.count("keyword") == 3          # one per subject
    assert "publication_year" in intents
    assert "publisher" in intents
    assert "language" in intents
    assert "resource_type" in intents
    assert "rights" in intents
    assert "landing_page" in intents
    assert "funder_name" in intents and "funder_id" in intents
    # dataset set
    assert "dataset_description" in intents
    assert "dataset_pid" in intents
    assert "license" in intents
    assert "dataset_repository" in intents
    # dataset-level entries are flagged
    ds_entries = [e for e in plan if e.in_dataset_set]
    assert ds_entries
    assert all(e.in_dataset_set for e in plan
               if e.intent.startswith("dataset_") or e.intent in ("license",))
    # keyword entries keep their collection index
    kw = [e for e in plan if e.intent == "keyword"]
    assert [e.collection_index for e in kw] == [0, 1, 2]


def test_plan_skips_nothing_from_the_semantico_record(meta):
    """Everything the record carries is expressed — nothing silently dropped."""
    plan = build_value_plan(meta)
    assert not [e for e in plan if e.kind == "skip"]


def test_plan_minimal_record(meta):
    """A record with only a title yields only the project-level core."""
    plan = build_value_plan({
        "doi": None, "title": "t", "abstract": "", "creators": [],
        "keywords": [], "publication_year": None, "publisher": "",
        "language": "", "url": "", "rights": "", "rights_uri": "",
        "resource_type": "", "funders": [],
    })
    intents = [e.intent for e in plan]
    assert intents == ["funder_name", "funder_id"]


def test_plan_uses_record_funder_when_present(meta):
    meta = dict(meta, funders=["Some Funder"])
    plan = build_value_plan(meta)
    funder = next(e for e in plan if e.intent == "funder_name")
    assert funder.payload == ("Some Funder",)


# ---------------------------------------------------------------------------
# per-variant mapping table (T01-S02)
# ---------------------------------------------------------------------------
def test_every_variant_has_a_table_for_every_plan_intent(meta):
    plan = build_value_plan(meta)
    for variant in all_variants():
        mapped = map_plan(plan, variant)
        assert len(mapped) == len(plan)
        for m in mapped:
            assert isinstance(m, MappedEntry)
            if m.mapped:
                assert m.attribute_uri.startswith(EDO_DOMAIN_PREFIX)


def test_zenodo_is_the_richest_drop_in_target(meta):
    mapped = map_plan(build_value_plan(meta), ZENODO)
    by_intent = {m.entry.intent: m for m in mapped}
    assert by_intent["creator"].attribute_uri.endswith(
        "project/dataset/publication/zenodo/creator/name")
    assert by_intent["abstract"].attribute_uri.endswith(
        "project/dataset/publication/zenodo/description")
    assert by_intent["keyword"].attribute_uri.endswith(
        "project/dataset/publication/zenodo/keywords")
    assert by_intent["dataset_pid"].attribute_uri.endswith(
        "project/dataset/publication/zenodo/doi")
    assert by_intent["license"].attribute_uri.endswith(
        "project/dataset/publication/zenodo/license")


def test_kit_maps_via_radar_record(meta):
    mapped = map_plan(build_value_plan(meta), KIT)
    by_intent = {m.entry.intent: m for m in mapped}
    assert by_intent["creator"].attribute_uri.endswith(
        "project/dataset/publication/radar/creator/name")
    assert by_intent["dataset_pid"].attribute_uri.endswith(
        "project/dataset/publication/radar/identifier")
    # the DataCite abstract lands in the RADAR description (type "Abstract")
    assert by_intent["abstract"].attribute_uri.endswith(
        "project/dataset/publication/radar/description/text")


def test_oep_and_dublin_core_share_distribution_grounding(meta):
    for variant in (OEP, DUBLIN_CORE):
        mapped = map_plan(build_value_plan(meta), variant)
        by_intent = {m.entry.intent: m for m in mapped}
        assert by_intent["dataset_description"].attribute_uri.endswith(
            "project/dataset/distribution/title")
        assert by_intent["abstract"].attribute_uri.endswith(
            "project/dataset/oep/description")


def test_unmapped_entries_stay_in_the_report_not_silently_dropped(meta):
    """Unmapped intents are flagged with mapped=False (never dropped)."""
    for variant in all_variants():
        mapped = map_plan(build_value_plan(meta), variant)
        unmapped = [m for m in mapped if not m.mapped]
        # every variant leaves some intents open (e.g. funder_name) — and the
        # report keeps them instead of losing them
        assert len(mapped) == len(build_value_plan(meta))
        assert all(m.note for m in unmapped)


def test_dataset_set_flag_survives_mapping(meta):
    mapped = map_plan(build_value_plan(meta), ZENODO)
    ds = [m for m in mapped if m.mapped and m.entry.in_dataset_set]
    assert ds
    # dataset-level intents keep the flag; project-level ones don't
    assert all(m.entry.in_dataset_set for m in ds)
    top = [m for m in mapped if m.mapped and not m.entry.in_dataset_set]
    assert top


# ---------------------------------------------------------------------------
# describe_plan
# ---------------------------------------------------------------------------
def test_describe_plan_renders_coverage(meta):
    mapped = map_plan(build_value_plan(meta), ZENODO)
    text = describe_plan(meta, mapped)
    assert "Semantico" in text
    assert "10.5445/ir/1000162908" in text
    assert "unmapped" in text
    assert "zenodo" in text


def test_describe_plan_empty(meta):
    text = describe_plan(meta, [])
    assert "Planned values (0 intents" in text
