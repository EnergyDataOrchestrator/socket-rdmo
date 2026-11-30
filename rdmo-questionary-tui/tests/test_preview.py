"""Unit tests for the source-XML preview renderer (CF1-014-T03-S02).

These run against the real Pigeon XMLs in ``../pigeon-questionary`` (no RDMO
needed) — they assert structural facts about the parsed OEP questionary.
"""

from __future__ import annotations

from pathlib import Path

from rdmo_questionary_tui import preview, variants

XML = Path(__file__).resolve().parents[2] / "pigeon-questionary"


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
