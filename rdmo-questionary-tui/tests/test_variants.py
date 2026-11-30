"""Unit tests for the questionary variant model (CF1-014-T01/T02)."""

from __future__ import annotations

import pytest

from rdmo_questionary_tui import variants


def test_all_variants_expected_keys():
    assert {v.key for v in variants.all_variants()} == {
        "oep", "kit", "dublin-core",
    }


def test_registered_variants_stable_order():
    assert [v.key for v in variants.all_variants()] == [
        "oep", "kit", "dublin-core",
    ]


@pytest.mark.parametrize(
    "key,label",
    [
        ("oep", "Pigeon: OEP Catalog"),
        ("kit", "Pigeon: KIT Publication Catalog"),
        ("dublin-core", "Pigeon: Dublin-Core Catalog"),
    ],
)
def test_get_variant(key, label):
    assert variants.get_variant(key).label == label


def test_variant_catalog_and_section_uris():
    oep = variants.OEP
    assert oep.catalog_uris == ("https://kit.edu/terms/questions/catalog/pigeon",)
    assert "pigeon_dataset_description" in oep.section_uris[2]

    kit = variants.KIT
    assert kit.catalog_uris == ("https://kit.edu/terms/questions/catalog/pigeon_kit",)
    # KIT omits the Dataset Description section
    assert all("dataset_description" not in s for s in kit.section_uris)


def test_every_variant_import_set_is_the_shared_four():
    expected = [
        "pigeon_attributes.xml",
        "pigeon_options.xml",
        "pigeon_sections.xml",
        "pigeon_catalog.xml",
    ]
    for v in variants.all_variants():
        assert list(v.import_files) == expected


def test_xml_files_resolve_to_existing_sources():
    for v in variants.all_variants():
        for path in v.xml_files():
            assert path.is_file(), f"{path} missing"


def test_variants_are_frozen_and_shared_import_order_untouched():
    from dataclasses import FrozenInstanceError

    oep = variants.OEP
    with pytest.raises(FrozenInstanceError):
        oep.key = "nope"  # type: ignore[misc]
    assert list(variants._IMPORT_ORDER) == [  # not mutated by field defaulting
        "pigeon_attributes.xml", "pigeon_options.xml",
        "pigeon_sections.xml", "pigeon_catalog.xml",
    ]
