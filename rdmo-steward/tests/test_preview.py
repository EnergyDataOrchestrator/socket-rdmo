"""Unit tests for the source-XML preview renderer (CF1-014-T03-S02).

These run against the real variant XMLs in ``schema/source_models/pigeon/variants``
(no RDMO needed) — they assert structural facts about the parsed OEP questionary.
"""

from __future__ import annotations

from rdmo_steward import preview, variants

XML = variants.OEP.xml_dir


def test_oep_preview_has_one_catalog():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    assert len(cats) == 1
    assert cats[0]["uri"] == "https://kit.edu/terms/questions/catalog/pigeon"


def test_oep_preview_section_titles():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    sections = cats[0]["sections"]
    titles = [s["title"] for s in sections]
    assert titles == [
        "Publication Target",
        "Instrument Identification",
        "Dataset Description",
        "OEP Metadata",
    ]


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


def test_oep_metadata_section_pages_and_questions():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    titles = [s["title"] for s in cats[0]["sections"]]
    assert titles[-1] == "OEP Metadata"
    oep_meta = cats[0]["sections"][3]
    assert [p["title"] for p in oep_meta["pages"]] == [
        "Dataset",
        "Contributors",
        "Dataset Licenses",
        "Resources",
        "Context & Coverage",
        "Project Context",
        "Energy Modules",
    ]

    dataset = oep_meta["pages"][0]
    q_uris = {q["uri"].rsplit("/", 1)[-1] for q in dataset["questions"]}
    assert q_uris == {
        "pigeon_oep_name",
        "pigeon_oep_title",
        "pigeon_oep_description",
        "pigeon_oep_topics",
        "pigeon_oep_publisher",
    }

    context = oep_meta["pages"][4]
    ctx_uris = {q["uri"].rsplit("/", 1)[-1] for q in context["questions"]}
    assert "pigeon_oep_path" in ctx_uris
    assert "pigeon_oep_databus_id" in ctx_uris
    assert "pigeon_oep_spatial_coverage_name" in ctx_uris
    assert "pigeon_oep_reference_date" in ctx_uris

    project = oep_meta["pages"][5]
    assert project["questions"], "project context page has questions"

    modules = oep_meta["pages"][6]
    module_sets = {
        qs["attribute"].rsplit("/", 1)[-1] for qs in modules["questionsets"]
    }
    assert {
        "demand_sectors",
        "storage_technologies",
        "module_measurement_data",
        "module_data_transformation_software",
    } <= module_sets


def test_oep_metadata_collection_questionsets():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    oep_meta = cats[0]["sections"][3]

    contributors = oep_meta["pages"][1]["questionsets"][0]
    assert contributors["is_collection"] is True
    assert contributors["attribute"] == (
        "https://kit.edu/terms/domain/project/dataset/oep/contributors"
    )
    assert len(contributors["questions"]) == 7

    licenses = oep_meta["pages"][2]["questionsets"][0]
    assert licenses["is_collection"] is True
    assert len(licenses["questions"]) == 6

    resource = oep_meta["pages"][3]["questionsets"][0]
    assert resource["is_collection"] is True
    # 28 direct questions (name, path, dates, embargo, spatial/temporal
    # coverage, dialect, primary key, ...) + 6 nested questionsets
    assert len(resource["questions"]) == 28
    nested = {qs["attribute"].rsplit("/", 1)[-1] for qs in resource["questionsets"]}
    assert nested == {
        "sources",
        "resource_licenses",
        "fields",
        "foreign_keys",
        "subject",
        "timeseries",
    }


def test_oep_metadata_iron_fields_required_in_schema_block():
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    oep_meta = cats[0]["sections"][3]
    resource = oep_meta["pages"][3]["questionsets"][0]
    # primary key is schema-required -> is_optional False
    pk = next(
        q
        for q in resource["questions"]
        if q["uri"].endswith("pigeon_oep_resource_primary_key")
    )
    assert pk.get("is_optional") is False


def test_oep_metadata_skos_mapping_relation_optionset():
    """isAbout/valueReference mappingRelation questions resolve the SKOS enum."""
    cats = preview.preview_variant(XML, variants.OEP.catalog_uris)
    oep_meta = cats[0]["sections"][3]
    resource = oep_meta["pages"][3]["questionsets"][0]
    fields = next(
        qs for qs in resource["questionsets"]
        if qs["attribute"].endswith("/fields")
    )
    is_about = next(
        qs for qs in fields["questionsets"]
        if qs["attribute"].endswith("/is_about")
    )
    (mapping_q,) = [
        q for q in is_about["questions"]
        if q["uri"].endswith("pigeon_oep_resources_schema_fields_is_about_mapping_relation")
    ]
    assert "skos:exactMatch" in mapping_q["options"]
    assert "skos:relatedMatch" in mapping_q["options"]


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


def test_kit_radar_section_covers_full_radar_record():
    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    radar = cats[0]["sections"][2]
    assert [p["title"] for p in radar["pages"]] == [
        "Publication",
        "Data Resource",
        "People & Contributions",
        "Descriptions & Keywords",
        "Related Resources & Geolocation",
        "Software, Processing & Funding",
    ]

    publication, resource = radar["pages"][:2]

    # publication page: 8 standalone questions + creator and additional-title sets
    q_uris = {q["uri"].rsplit("/", 1)[-1] for q in publication["questions"]}
    assert q_uris == {
        "pigeon_kit_radar_identifier",
        "pigeon_kit_radar_identifier_type",
        "pigeon_kit_radar_title",
        "pigeon_kit_radar_publisher",
        "pigeon_kit_radar_publication_year",
        "pigeon_kit_radar_production_year",
        "pigeon_kit_radar_version",
        "pigeon_kit_radar_language",
    }
    pub_sets = {qs["uri"].rsplit("/", 1)[-1]: qs for qs in publication["questionsets"]}
    assert set(pub_sets) == {
        "pigeon_kit_creator_set",
        "pigeon_kit_additional_title_set",
    }
    assert pub_sets["pigeon_kit_creator_set"]["is_collection"] is True
    assert pub_sets["pigeon_kit_creator_set"]["attribute"] == (
        "https://kit.edu/terms/domain/project/dataset/publication/radar/creator"
    )
    creator_uris = {
        q["uri"].rsplit("/", 1)[-1]
        for q in pub_sets["pigeon_kit_creator_set"]["questions"]
    }
    assert creator_uris == {
        "pigeon_kit_radar_creator_name",
        "pigeon_kit_radar_creator_name_identifier",
        "pigeon_kit_radar_creator_name_identifier_scheme",
        "pigeon_kit_radar_creator_affiliation",
    }

    # resource page: resource, resource type, rights twins, data source
    # + subject area and rights holder sets
    r_uris = {q["uri"].rsplit("/", 1)[-1] for q in resource["questions"]}
    assert r_uris == {
        "pigeon_kit_radar_resource",
        "pigeon_kit_radar_resource_type",
        "pigeon_kit_radar_controlled_rights",
        "pigeon_kit_radar_additional_rights",
        "pigeon_kit_radar_data_source",
    }
    res_sets = {qs["uri"].rsplit("/", 1)[-1] for qs in resource["questionsets"]}
    assert res_sets == {
        "pigeon_kit_subject_area_set",
        "pigeon_kit_rights_holder_set",
    }


def test_kit_radar_controlled_vocabularies_resolve():
    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    radar = cats[0]["sections"][2]
    questions = [
        q for page in radar["pages"] for q in page["questions"]
    ] + [
        q for page in radar["pages"] for qs in page["questionsets"]
        for q in qs["questions"]
    ]
    by_uri = {q["uri"].rsplit("/", 1)[-1]: q for q in questions}
    resource_type = by_uri["pigeon_kit_radar_resource_type"]
    assert resource_type["widget_type"] == "select"
    assert "Dataset" in resource_type["options"]
    rights = by_uri["pigeon_kit_radar_controlled_rights"]
    assert rights["widget_type"] == "select"
    assert "CC BY 4.0 Attribution" in rights["options"]
    subject = by_uri["pigeon_kit_radar_subject_area_controlled"]
    assert "Engineering" in subject["options"]
    language = by_uri["pigeon_kit_radar_language"]
    assert language["widget_type"] == "select"
    assert len(language["options"]) == 185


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
    assert "DOI" in ident_type["options"]
    assert "Handle" in ident_type["options"]
    assert "RADAR" in ident_type["options"]


def test_kit_render_is_json_serialisable():
    import json

    cats = preview.preview_variant(KIT_XML, variants.KIT.catalog_uris)
    json.dumps(cats)  # must not raise


ZENODO_XML = variants.ZENODO.xml_dir


def test_zenodo_preview_has_three_sections():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    assert len(cats) == 1
    assert cats[0]["uri"] == "https://kit.edu/terms/questions/catalog/pigeon_zenodo"
    titles = [s["title"] for s in cats[0]["sections"]]
    assert titles == [
        "Publication Target",
        "Instrument Identification",
        "Zenodo Deposit Record",
    ]


def test_zenodo_deposit_record_pages():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    record = cats[0]["sections"][2]
    assert [p["title"] for p in record["pages"]] == [
        "Deposit Type",
        "Description",
        "Creators",
        "Access & License",
        "Related Material",
        "Communities & Funding",
        "Journal Publication",
        "Conference Publication",
        "Book, Report & Part-of",
        "Thesis",
        "Subjects, Dates & Locations",
        "Notes, Method & References",
    ]


def test_zenodo_required_questions_are_marked():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    record = cats[0]["sections"][2]
    required = {
        q["uri"].rsplit("/", 1)[-1]
        for page in record["pages"]
        for q in page["questions"]
        if q.get("is_optional") is False
    }
    # Zenodo's per-deposit required fields
    assert required == {
        "pigeon_zenodo_upload_type",
        "pigeon_zenodo_title",
        "pigeon_zenodo_publication_date",
        "pigeon_zenodo_description",
        "pigeon_zenodo_access_right",
    }


def test_zenodo_creator_collection_questionset():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    record = cats[0]["sections"][2]
    creators = record["pages"][2]
    (qs,) = creators["questionsets"]
    assert qs["is_collection"] is True
    assert qs["attribute"] == (
        "https://kit.edu/terms/domain/project/dataset/publication/zenodo/creator"
    )
    names = {q["uri"].rsplit("/", 1)[-1] for q in qs["questions"]}
    assert names == {
        "pigeon_zenodo_creator_name",
        "pigeon_zenodo_creator_affiliation",
        "pigeon_zenodo_creator_orcid",
    }
    # Zenodo requires at least one creator -> the name question is required
    name = next(q for q in qs["questions"] if q["uri"].endswith("creator_name"))
    assert name["is_optional"] is False


def test_zenodo_access_right_resolves_options():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    record = cats[0]["sections"][2]
    access = record["pages"][3]
    (q,) = access["questions"][:1]
    assert q["uri"].endswith("pigeon_zenodo_access_right")
    assert q["widget_type"] == "select"
    assert q["options"] == ["Open Access", "Embargoed Access", "Restricted Access", "Closed Access"]


def test_zenodo_related_material_has_two_collections():
    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    record = cats[0]["sections"][2]
    related = record["pages"][4]
    attrs = {qs["attribute"].rsplit("/", 1)[-1] for qs in related["questionsets"]}
    assert attrs == {"related_identifier", "contributor"}
    (rel_qs,) = [qs for qs in related["questionsets"] if qs["attribute"].endswith("/related_identifier")]
    relation = next(q for q in rel_qs["questions"] if q["uri"].endswith("relation"))
    assert relation["widget_type"] == "select"
    assert "isCitedBy" in relation["options"] and "obsoletes" in relation["options"]


def test_zenodo_render_is_json_serialisable():
    import json

    cats = preview.preview_variant(ZENODO_XML, variants.ZENODO.catalog_uris)
    json.dumps(cats)  # must not raise
