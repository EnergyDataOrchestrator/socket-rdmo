"""DOI → RDMO project value plan, catalog-agnostic (FEAT-013 / CF1-015-T01).

Ported from ``infrastructure/edo_infra/src/edo_infra/doi_project.py`` (the
proven ``create-project-from-doi`` flow, CF2-001-T05-S02), with one structural
change: the plan is **intent-based** instead of hardcoding the RDMO standard
questionary's attribute paths.

* :func:`fetch_doi_metadata` — DataCite API fetch (or cached JSON for offline
  mode / tests).
* :func:`extract_metadata` — the fields we can answer from a DataCite record.
* :func:`build_value_plan` — entries of ``{"intent", "kind", "payload",
  "collection_index"}``; *no* attribute paths.  ``kind`` mirrors the proven
  flow: ``"text" | "boolean" ("1"/"0") | "option" (option_text) |
  "option+text" (option_text, additional text) | "skip"``.
* :func:`map_plan` — the **per-variant mapping table** ([[CF1-015-T01-S02]]):
  resolves each intent against a :class:`~rdmo_questionary_tui.variants.
  QuestionaryVariant`'s attribute paths / option texts.  Intents a variant
  cannot express come back marked ``"unmapped"`` (never silently dropped) —
  they surface in the feasibility report (CF1-015-T02).

Like the source flow, no values are fabricated: metadata the DOI does not
carry stays open (the only out-of-band additions are the EDO funder constants
and clearly-marked inferences — both carried over from ``doi_project.py``).

This module is stdlib-only and Django-free: plan building and mapping are pure
data transformations, unit-testable without a live RDMO.  The ORM-side
resolution (attribute/question/option lookup in the *instance*) is the job of
CF1-015-T02 and runs as a bridge payload in the instance env.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .variants import QuestionaryVariant

DATACITE_API = "https://api.datacite.org/dois/"
DEFAULT_DOI = "10.5445/IR/1000162908"

#: funder added out-of-band — the DOI record carries no funding info
#: (carried over from ``doi_project.py`` / CF1-013 "no fabricated answers").
FUNDER_NAME = "Helmholtz Metadata Collaboration"
FUNDER_ID = "https://helmholtz-metadaten.de/about-hmc"

#: attribute-path namespace shared by every EDO variant
EDO_DOMAIN_PREFIX = "https://kit.edu/terms/domain/"


# ---------------------------------------------------------------------------
# DOI fetch + metadata extraction (ported from doi_project.py)
# ---------------------------------------------------------------------------
def fetch_doi_metadata(doi: str, doi_json: str | Path | None = None) -> dict:
    """Return the DataCite payload for ``doi``.

    ``doi_json`` (a path to a cached DataCite JSON) replaces the API call —
    offline mode for tests and air-gapped runs.
    """
    if doi_json:
        return json.loads(Path(doi_json).read_text(encoding="utf-8"))
    url = DATACITE_API + urllib.parse.quote(doi, safe="")
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def extract_metadata(payload: dict) -> dict:
    """Pull the fields EDO can answer from a DataCite payload."""
    attrs = payload.get("data", {}).get("attributes", {})

    creators = [
        f"{c.get('givenName', '')} {c.get('familyName', '')}".strip()
        for c in attrs.get("creators", [])
    ]
    keywords = [s.get("subject") for s in attrs.get("subjects", []) if s.get("subject")]
    rights = (attrs.get("rightsList") or [{}])[0]
    descriptions = attrs.get("descriptions") or []
    abstract = next((d.get("description") for d in descriptions
                     if d.get("descriptionType") == "Abstract"),
                    descriptions[0].get("description") if descriptions else "")
    funding = attrs.get("fundingReferences") or []

    return {
        "doi": attrs.get("doi"),
        "title": (attrs.get("titles") or [{}])[0].get("title", ""),
        "abstract": abstract or "",
        "creators": creators,
        "keywords": keywords,
        "publication_year": attrs.get("publicationYear"),
        "publisher": attrs.get("publisher") if isinstance(attrs.get("publisher"), str) else "",
        "language": attrs.get("language") or "",
        "url": attrs.get("url") or "",
        "rights": rights.get("rights") or "",
        "rights_uri": rights.get("rightsUri") or "",
        "resource_type": (attrs.get("types") or {}).get("resourceTypeGeneral") or "",
        "funders": [f.get("funderName", "") for f in funding if f.get("funderName")],
    }


# ---------------------------------------------------------------------------
# Intent-based value plan
# ---------------------------------------------------------------------------
#: plan-entry kinds (mirrors ``doi_project.py``)
KIND_TEXT = "text"
KIND_BOOLEAN = "boolean"
KIND_OPTION = "option"
KIND_OPTION_TEXT = "option+text"
KIND_SKIP = "skip"          # entry deliberately not filled (recorded for report)

#: the dataset "set" marker — in the EDO variants the dataset set is the
#: ``project/dataset`` collection page (attribute ``…/dataset``)
DATASET_SET = "dataset"


@dataclass(frozen=True)
class PlanEntry:
    """One value the DOI flow wants to set — *without* catalog specifics."""

    intent: str
    kind: str
    #: ``[text]`` for text/boolean, ``[option_text]`` or
    #: ``[option_text, additional_text]`` for option kinds
    payload: tuple = ()
    #: index inside a repeatable (collection) question, for e.g. keywords
    collection_index: int = 0
    #: whether the value lives inside the dataset set (``project/dataset``)
    in_dataset_set: bool = False
    #: human explanation of why this entry is ``KIND_SKIP``
    note: str = ""


def build_value_plan(meta: dict) -> list[PlanEntry]:
    """Map DOI metadata onto *intents* (catalog-agnostic, no attribute paths).

    Everything the DOI carries is expressed; what a concrete catalog can take
    is decided later by :func:`map_plan` + the feasibility resolution.
    """
    plan: list[PlanEntry] = []

    # ---- project level ------------------------------------------------------
    if meta["creators"]:
        plan.append(PlanEntry("creator", KIND_TEXT, (meta["creators"][0],)))
    if meta["abstract"]:
        plan.append(PlanEntry("abstract", KIND_TEXT, (meta["abstract"],)))
    for i, kw in enumerate(meta["keywords"]):
        plan.append(PlanEntry("keyword", KIND_TEXT, (kw,), collection_index=i))
    if meta["publication_year"]:
        plan.append(PlanEntry("publication_year", KIND_TEXT,
                              (str(meta["publication_year"]),)))
    if meta["publisher"]:
        plan.append(PlanEntry("publisher", KIND_TEXT, (meta["publisher"],)))
    if meta["language"]:
        plan.append(PlanEntry("language", KIND_TEXT, (meta["language"],)))
    if meta["resource_type"]:
        plan.append(PlanEntry("resource_type", KIND_TEXT, (meta["resource_type"],)))
    if meta["rights"]:
        plan.append(PlanEntry("rights", KIND_TEXT, (meta["rights"],)))
    if meta["url"]:
        plan.append(PlanEntry("landing_page", KIND_TEXT, (meta["url"],)))

    # funder: prefer the record's funding references, else the EDO funder
    funder = meta["funders"][0] if meta["funders"] else FUNDER_NAME
    plan.append(PlanEntry("funder_name", KIND_TEXT, (funder,)))
    plan.append(PlanEntry("funder_id", KIND_TEXT, (FUNDER_ID,)))

    # ---- dataset set --------------------------------------------------------
    if meta["abstract"]:
        plan.append(PlanEntry(
            "dataset_description", KIND_TEXT,
            (f"{meta['abstract']} ({meta['resource_type']}, published via "
             f"{meta['publisher']}, {meta['publication_year']}).",),
            in_dataset_set=True))
    if meta["doi"]:
        plan.append(PlanEntry("dataset_pid", KIND_TEXT,
                              (f"https://doi.org/{meta['doi']}",),
                              in_dataset_set=True))
    if meta["rights"]:
        plan.append(PlanEntry(
            "license", KIND_TEXT, (meta["rights"],), in_dataset_set=True))
    if meta["publisher"]:
        plan.append(PlanEntry("dataset_repository", KIND_TEXT,
                              (meta["publisher"],), in_dataset_set=True))

    return plan


# ---------------------------------------------------------------------------
# Per-variant mapping table (CF1-015-T01-S02)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class IntentMapping:
    """How one intent is expressed in one variant's catalog.

    ``attribute_path`` is the path under the shared EDO domain namespace
    (e.g. ``project/dataset/publication/zenodo/title`` — derived from the
    attribute URI ``https://kit.edu/terms/domain/<path>``).  ``option_text``
    (optional) is the option the variant's question offers for this intent.
    An empty mapping (``attribute_path=""``) marks the intent as **not
    expressible** in this variant — it shows up as unmapped in the
    feasibility report instead of being silently dropped.
    """

    attribute_path: str = ""
    option_text: str = ""
    note: str = ""


#: per-variant mapping tables.  Grounded in the actual attribute URIs of each
#: variant's ``xml/attributes.xml`` (verified 2026-11-30; see each variant's
#: ``rdmo_mapping.md``).  Attribute paths are relative to
#: ``https://kit.edu/terms/domain/``.
VARIANT_MAPPINGS: dict[str, dict[str, IntentMapping]] = {
    # -- OEP: distribution-centred; no project-level title/creator attributes
    #    in the questionary — creators/abstract land via the OEP metadata and
    #    distribution blocks that do exist.
    "oep": {
        "creator": IntentMapping(
            note="no project-level creator attribute in the OEP catalog; "
                 "creators are visible via the OEP metadata section"),
        "abstract": IntentMapping("project/dataset/oep/description"),
        "keyword": IntentMapping("project/dataset/oep/topics"),
        "publication_year": IntentMapping(
            "project/dataset/oep/resources/publication_date",
            note="year only; the attribute expects a publication date"),
        "publisher": IntentMapping("project/dataset/oep/project_context/publisher"),
        "language": IntentMapping(),
        "resource_type": IntentMapping(),
        "rights": IntentMapping(),
        "landing_page": IntentMapping("project/dataset/distribution/access_url"),
        "funder_name": IntentMapping(),
        "funder_id": IntentMapping(),
        "dataset_description": IntentMapping("project/dataset/distribution/title"),
        "dataset_pid": IntentMapping(
            note="OEP asks no distribution PID; the DOI lands on the project"),
        "license": IntentMapping("project/dataset/oep/dataset_licenses/name"),
        "dataset_repository": IntentMapping(),
    },
    # -- KIT: RADAR publication record — the publication-centred variant.
    "kit": {
        "creator": IntentMapping("project/dataset/publication/radar/creator/name"),
        "abstract": IntentMapping(),
        "keyword": IntentMapping("project/dataset/publication/radar/subject_area"),
        "publication_year": IntentMapping(
            "project/dataset/publication/radar/publication_year"),
        "publisher": IntentMapping("project/dataset/publication/radar/publisher"),
        "language": IntentMapping(),
        "resource_type": IntentMapping(
            "project/dataset/publication/radar/resource_type"),
        "rights": IntentMapping(
            "project/dataset/publication/radar/controlled_rights"),
        "landing_page": IntentMapping(),
        "funder_name": IntentMapping(),
        "funder_id": IntentMapping(),
        "dataset_description": IntentMapping(
            "project/dataset/publication/radar/title",
            note="RADAR asks the resource title — the dataset description "
                 "text is truncated to it"),
        "dataset_pid": IntentMapping("project/dataset/publication/radar/identifier"),
        "license": IntentMapping(
            note="RADAR expresses rights via controlled_rights (mapped from "
                 "the 'rights' intent)"),
        "dataset_repository": IntentMapping(),
    },
    # -- Dublin-Core: same shared sections as OEP (publication target,
    #    instruments, dataset description); element-level DC fields are asked
    #    through the shared attributes.
    "dublin-core": {
        "creator": IntentMapping(
            note="no project-level creator attribute in the DC catalog"),
        "abstract": IntentMapping("project/dataset/oep/description"),
        "keyword": IntentMapping("project/dataset/oep/topics"),
        "publication_year": IntentMapping(),
        "publisher": IntentMapping("project/dataset/oep/project_context/publisher"),
        "language": IntentMapping(),
        "resource_type": IntentMapping(),
        "rights": IntentMapping(),
        "landing_page": IntentMapping("project/dataset/distribution/access_url"),
        "funder_name": IntentMapping(),
        "funder_id": IntentMapping(),
        "dataset_description": IntentMapping("project/dataset/distribution/title"),
        "dataset_pid": IntentMapping(
            note="DC catalog asks no distribution PID"),
        "license": IntentMapping("project/dataset/oep/dataset_licenses/name"),
        "dataset_repository": IntentMapping(),
    },
    # -- Zenodo: deposit-centred — the richest DOI drop-in target.
    "zenodo": {
        "creator": IntentMapping("project/dataset/publication/zenodo/creator/name"),
        "abstract": IntentMapping("project/dataset/publication/zenodo/description"),
        "keyword": IntentMapping("project/dataset/publication/zenodo/keywords"),
        "publication_year": IntentMapping(
            "project/dataset/publication/zenodo/publication_date",
            note="year only; the attribute expects a publication date"),
        "publisher": IntentMapping(),
        "language": IntentMapping("project/dataset/publication/zenodo/language"),
        "resource_type": IntentMapping(),
        "rights": IntentMapping(),
        "landing_page": IntentMapping(
            "project/dataset/publication/zenodo/related_identifier/identifier"),
        "funder_name": IntentMapping(
            note="Zenodo asks grant ids, not funder names"),
        "funder_id": IntentMapping("project/dataset/publication/zenodo/grant/id"),
        "dataset_description": IntentMapping(
            "project/dataset/publication/zenodo/title",
            note="Zenodo deposit title — description text is truncated to it"),
        "dataset_pid": IntentMapping("project/dataset/publication/zenodo/doi"),
        "license": IntentMapping("project/dataset/publication/zenodo/license"),
        "dataset_repository": IntentMapping(),
    },
}


@dataclass
class MappedEntry:
    """A plan entry resolved against one variant's mapping table."""

    entry: PlanEntry
    variant_key: str
    #: absolute attribute URI when mapped, "" when unmapped
    attribute_uri: str = ""
    #: option text to resolve against the question's option set ("" = none)
    option_text: str = ""
    note: str = ""

    @property
    def mapped(self) -> bool:
        return bool(self.attribute_uri)


def map_plan(plan: list[PlanEntry], variant: QuestionaryVariant) -> list[MappedEntry]:
    """Resolve each plan entry against ``variant``'s mapping table.

    Unmapped entries stay in the list with ``mapped=False`` — the feasibility
    evaluation (CF1-015-T02) reports them; nothing is dropped silently.
    """
    table = VARIANT_MAPPINGS[variant.key]
    mapped: list[MappedEntry] = []
    for entry in plan:
        intent_map = table.get(entry.intent, IntentMapping())
        uri = (EDO_DOMAIN_PREFIX + intent_map.attribute_path
               if intent_map.attribute_path else "")
        note = intent_map.note or entry.note
        if not uri and not note:
            note = f"'{entry.intent}' is not expressible in the " \
                   f"'{variant.key}' catalog"
        mapped.append(MappedEntry(
            entry=entry,
            variant_key=variant.key,
            attribute_uri=uri,
            option_text=intent_map.option_text,
            note=note,
        ))
    return mapped


def describe_plan(meta: dict, mapped: list[MappedEntry]) -> str:
    """Human-readable plan + coverage summary (for CLI dry-run and the TUI)."""
    mappable = [m for m in mapped if m.mapped]
    unmapped = [m for m in mapped if not m.mapped]
    lines = [
        f"title       : {meta['title']}",
        f"doi         : {meta['doi']}",
        f"abstract    : {meta['abstract']}",
        f"creators    : {'; '.join(meta['creators'])}",
        f"keywords    : {', '.join(meta['keywords'])}",
        f"publisher   : {meta['publisher']} ({meta['publication_year']}, "
        f"{meta['resource_type']})",
        f"rights      : {meta['rights']} ({meta['rights_uri']})",
        f"url         : {meta['url']}",
        "",
        f"Planned values ({len(mapped)} intents, {len(mappable)} mapped to "
        f"'{mapped[0].variant_key if mapped else '?'}', {len(unmapped)} unmapped):",
    ]
    for m in mapped:
        detail = m.entry.payload if m.entry.kind in (KIND_TEXT, KIND_BOOLEAN) \
            else (m.entry.payload[0] if m.entry.payload else "")
        marker = "  + " if m.mapped else "  - "
        lines.append(f"{marker}[{m.entry.intent}] {m.attribute_uri or '(unmapped)'}"
                     f" -> {m.entry.kind}: {detail}"
                     + (f"  (note: {m.note})" if m.note else ""))
    return "\n".join(lines)
