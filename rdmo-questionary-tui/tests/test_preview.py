"""Unit tests for the source-XML preview renderer (CF1-014-T03-S02).

These run against the real variant XMLs in ``../pigeon-questionary`` (no RDMO
needed) — they assert structural facts about the parsed OEP questionary.
"""

from __future__ import annotations

from rdmo_questionary_tui import preview, variants

XML = variants.OEP.xml_dir


def test_oep_preview_has_one_catalog():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    assert len(cats) == 1
    assert cats[0]["uri"] == "https://kit.edu/terms/questions/catalog/pigeon"


def test_oep_preview_section_titles():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    sections = cats[0]["sections"]
    titles = [s["title"] for s in sections]
    assert titles == ["Publication Target", "Instrument Identification", "Dataset Description"]


def test_oep_preview_collection_questionset_and_options():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    dataset = cats[0]["sections"][2]
    page = dataset["pages"][0]
    assert page["title"] == "Distribution"
    (qs,) = page["questionsets"]
    assert qs["is_collection"] is True
    assert qs["attribute"] == "https://kit.edu/terms/domain/project/dataset/distribution"
    titles = {q["uri"].rsplit("/", 1)[-1] for q in qs["questions"]}
    assert titles == {
        "pigeon_distribution_title",
        "pigeon_distribution_format",
        "pigeon_distribution_access_url",
    }
    # format checkbox resolves its options from the shared options XML
    fmt = next(q for q in qs["questions"] if q["uri"].endswith("pigeon_distribution_format"))
    assert "CSV" in fmt["options"] and "Parquet" in fmt["options"]


def test_oep_preview_platform_question_option_count():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    pub = cats[0]["sections"][0]
    (q,) = pub["pages"][0]["questions"]
    assert q["widget_type"] == "checkbox"
    assert len(q["options"]) >= 2
    assert q["attribute"].endswith("publication/platform")


def test_unknown_catalog_falls_back_to_uri():
    cats = preview.preview_variant(XML, ("https://kit.edu/terms/questions/catalog/nope",))
    assert cats[0]["title"] == "https://kit.edu/terms/questions/catalog/nope"


def test_render_is_json_serialisable():
    import json

    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    json.dumps(cats)  # must not raise


KIT_XML = variants.KIT.xml_dir


def test_kit_preview_has_three_sections():
    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    assert len(cats) == 1
    assert cats[0]["uri"] == "https://kit.edu/terms/questions/catalog/pigeon_kit"
    titles = [s["title"] for s in cats[0]["sections"]]
    assert titles == [
        "Publication Target",
        "Instrument Identification",
        "RADAR Publication Record",
    ]


def test_kit_radar_section_has_two_pages_and_expected_questions():
    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    radar = cats[0]["sections"][2]
    assert [p["title"] for p in radar["pages"]] == ["Publication", "Data Resource"]

    publication, resource = radar["pages"]

    # publication page: 5 standalone questions + the repeatable creator set
    q_uris = {q["uri"].rsplit("/", 1)[-1] for q in publication["questions"]}
    assert q_uris == {
        "pigeon_kit_radar_identifier",
        "pigeon_kit_radar_identifier_type",
        "pigeon_kit_radar_title",
        "pigeon_kit_radar_publisher",
        "pigeon_kit_radar_publication_year",
    }
    (qs,) = publication["questionsets"]
    assert qs["is_collection"] is True
    assert qs["attribute"] == (
        "https://kit.edu/terms/domain/project/dataset/publication/radar/creator"
    )
    creator_uris = {q["uri"].rsplit("/", 1)[-1] for q in qs["questions"]}
    assert creator_uris == {
        "pigeon_kit_radar_creator_name",
        "pigeon_kit_radar_creator_name_identifier",
        "pigeon_kit_radar_creator_affiliation",
    }

    # resource page: subject area, resource, resource type, rights
    r_uris = {q["uri"].rsplit("/", 1)[-1] for q in resource["questions"]}
    assert r_uris == {
        "pigeon_kit_radar_subject_area",
        "pigeon_kit_radar_resource",
        "pigeon_kit_radar_resource_type",
        "pigeon_kit_radar_controlled_rights",
    }


def test_kit_identifier_type_resolves_doi_and_handle():
    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    radar = cats[0]["sections"][2]
    publication = radar["pages"][0]
    ident_type = next(
        q
        for q in publication["questions"]
        if q["uri"].endswith("pigeon_kit_radar_identifier_type")
    )
    assert ident_type["widget_type"] == "select"
    assert "DOI" in ident_type["options"] and "Handle" in ident_type["options"]


def test_kit_render_is_json_serialisable():
    import json

    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    json.dumps(cats)  # must not raise
