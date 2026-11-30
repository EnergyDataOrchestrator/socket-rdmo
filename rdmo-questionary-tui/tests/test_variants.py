"""Unit tests for the questionary variant model (CF1-014-T01/T02)."""

from __future__ import annotations

import pytest

from rdmo_questionary_tui import variants


def test_all_variants_expected_keys():
    assert {v.key for v in variants.all_variants()} == {
        "oep", "kit", "dublin-core", "zenodo",
    }


def test_registered_variants_stable_order():
    assert [v.key for v in variants.all_variants()] == [
        "oep", "kit", "dublin-core", "zenodo",
    ]


@pytest.mark.parametrize(
    "key,label",
    [
        ("oep", "OEP Catalog"),
        ("kit", "KIT Publication Catalog"),
        ("dublin-core", "Dublin-Core Catalog"),
        ("zenodo", "Zenodo Deposit Catalog"),
    ],
)
def test_get_variant(key, label):
    assert variants.get_variant(key).label == label


def test_labels_do_not_use_the_internal_codename():
    for v in variants.all_variants():
        assert "pigeon" not in v.label.lower()
        assert "pigeon" not in v.description.lower()


def test_variant_catalog_and_section_uris():
    oep = variants.OEP
    assert oep.catalog_uris == ("https://kit.edu/terms/questions/catalog/pigeon",)
    assert "pigeon_dataset_description" in oep.section_uris[2]

    kit = variants.KIT
    assert kit.catalog_uris == ("https://kit.edu/terms/questions/catalog/pigeon_kit",)
    # KIT omits the Dataset Description section
    assert all("dataset_description" not in s for s in kit.section_uris)

    dc = variants.DUBLIN_CORE
    assert dc.catalog_uris == ("https://kit.edu/terms/questions/catalog/pigeon_dc",)
    assert "pigeon_dataset_description" in dc.section_uris[2]

    zenodo = variants.ZENODO
    assert zenodo.catalog_uris == (
        "https://kit.edu/terms/questions/catalog/pigeon_zenodo",
    )
    assert zenodo.section_uris[-1] == (
        "https://kit.edu/terms/questions/sections/pigeon_zenodo_deposit_record"
    )


def test_every_variant_import_set_is_the_shared_four():
    expected = [
        "attributes.xml",
        "options.xml",
        "sections.xml",
        "catalog.xml",
    ]
    for v in variants.all_variants():
        assert list(v.import_files) == expected


def test_xml_files_resolve_inside_the_variants_own_folder():
    for v in variants.all_variants():
        assert v.xml_dir.name == "xml"
        assert v.xml_dir.parent.name == v.key
        for path in v.xml_files():
            assert path.is_file(), f"{path} missing"


def test_each_variant_dir_is_self_contained():
    # standardized structure: schema/, xml/, rdmo_mapping.md per variant
    for v in variants.all_variants():
        root = v.xml_dir.parent
        assert (root / "schema").is_dir()
        assert (root / "rdmo_mapping.md").is_file()


def test_variants_are_frozen_and_shared_import_order_untouched():
    from dataclasses import FrozenInstanceError

    oep = variants.OEP
    with pytest.raises(FrozenInstanceError):
        oep.key = "nope"  # type: ignore[misc]
    assert list(variants._IMPORT_ORDER) == [  # not mutated by field defaulting
        "attributes.xml", "options.xml", "sections.xml", "catalog.xml",
    ]
