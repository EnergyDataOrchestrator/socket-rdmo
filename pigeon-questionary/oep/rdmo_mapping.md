# OEP variant — mapping to the RDMO domain

The **OEP variant** (catalog `https://kit.edu/terms/questions/catalog/pigeon`,
shown in RDMO as **“OEP Catalog”**) is the full questionary: it covers the
Publication Target, Instrument Identification, a repeatable **Dataset
Description** section whose answers feed an OEP / maDMP-style dataset
description, and the **OEP Metadata (Iron & Bronze)** section asking every
OEMetadata field badged **Iron** or **Bronze** (see `schema/README.md`).

## OEP Metadata (Iron & Bronze)

The **OEP Metadata** section mirrors the OEMetadata JSON schema
(`schema/schema.json`) for all Iron and Bronze badged fields. Attributes sit
under the parent `project/dataset/oep/…`; the questionset structure mirrors
the JSON arrays (repeatable questionsets), and structural 1:1 JSON objects
(`embargoPeriod`, `schema`, `projectContext`) are kept as attribute-path
segments while their leaves are asked directly.

### Page “Dataset”

| Question (askable) | RDMO attribute (answer sink) | Widget | Badge | OEMetadata path |
|---|---|---|---|---|
| What is the (technical) name of the dataset, e.g. model_draft? | `…/oep/name` | text | Iron | `name` |
| What is the human-readable title of the dataset? | `…/oep/title` | text | Bronze | `title` |
| Please describe the dataset. | `…/oep/description` | textarea | Bronze | `description` |
| Which OEP topic(s) does the dataset belong to? *(multi-value)* | `…/oep/topics` | text | Bronze | `topics[]` |
| Who is the publisher of the project context? | `…/oep/project_context/publisher` | text | Bronze | `projectContext.publisher` |

### Page “Contributors” — repeatable questionset `oep/contributors`

| Question | RDMO attribute | Badge | OEMetadata path |
|---|---|---|---|
| What is the name of this contributor? | `…/oep/contributors/title` | Bronze | `contributors[].title` |
| What is the organisation of this contributor? | `…/oep/contributors/organization` | Bronze | `contributors[].organization` |
| What is the identifier (e.g. ORCID) or path of this contributor? | `…/oep/contributors/path` | Bronze | `contributors[].path` |
| Which role(s) did this contributor have? *(multi-value)* | `…/oep/contributors/roles` | Bronze | `contributors[].roles[]` |
| When did this contribution happen? | `…/oep/contributors/date` | Bronze | `contributors[].date` |
| Which object did this contributor work on? | `…/oep/contributors/object` | Bronze | `contributors[].object` |
| Any comment on this contribution? | `…/oep/contributors/comment` | Bronze | `contributors[].comment` |

### Page “Dataset Licenses” — repeatable questionset `oep/dataset_licenses`

| Question | RDMO attribute | Badge | OEMetadata path |
|---|---|---|---|
| What is the SPDX identifier of this license? | `…/dataset_licenses/name` | Bronze | `datasetLicenses[].name` |
| What is the official name of this license? | `…/dataset_licenses/title` | Bronze | `datasetLicenses[].title` |
| What is the URL of the license text? *(url)* | `…/dataset_licenses/path` | Bronze | `datasetLicenses[].path` |
| Any special instruction on how to apply this license? | `…/dataset_licenses/instruction` | Bronze | `datasetLicenses[].instruction` |
| Who must be attributed under this license? | `…/dataset_licenses/attribution` | Bronze | `datasetLicenses[].attribution` |
| What is the copyright statement for this license? | `…/dataset_licenses/copyright_statement` | Bronze | `datasetLicenses[].copyrightStatement` |

### Page “Resources” — repeatable questionset `oep/resources`

Direct questions on each resource:

| Question | RDMO attribute | Badge | OEMetadata path |
|---|---|---|---|
| What is the (technical) name of this resource? | `…/oep/resources/name` | Iron | `resources[].name` |
| What is the path (e.g. file name) of this resource? | `…/oep/resources/path` | Bronze | `resources[].path` |
| When was this resource published? | `…/oep/resources/publication_date` | Bronze | `resources[].publicationDate` |
| When does the embargo period of this resource start? | `…/oep/resources/embargo_period/start` | Bronze | `resources[].embargoPeriod.start` |
| When does the embargo period of this resource end? | `…/oep/resources/embargo_period/end` | Bronze | `resources[].embargoPeriod.end` |
| Is the embargo period of this resource currently active? *(yes/no)* | `…/oep/resources/embargo_period/is_active` | Bronze | `resources[].embargoPeriod.isActive` |
| Which field(s) form the primary key of this resource? *(multi-value, required)* | `…/oep/resources/schema/primary_key` | Iron | `resources[].schema.primaryKey[]` |

Nested repeatable questionsets:

- **Sources** (`…/oep/resources/sources`): title, description, DOI (`path`),
  publication year, authors *(multi-value)* — Bronze
  (`resources[].sources[]`), plus a nested **Source Licenses** questionset
  (`…/sources/source_licenses/{name,title,path,instruction,attribution,
  copyright_statement}`, Bronze; `path` as url).
- **Resource Licenses** (`…/oep/resources/resource_licenses/{name,title,path,
  instruction,attribution,copyright_statement}`, Bronze; `path` as url).
- **Fields** (`…/oep/resources/schema/fields`): name, type *(both required)*
  and nullable *(yes/no, required)* — Iron (`resources[].schema.fields[]`).
- **Foreign Keys** (`…/oep/resources/schema/foreign_keys`): local field(s)
  *(multi-value, required)*, plus a nested **Reference** questionset
  (`…/foreign_keys/reference/{resource,fields}`, both required, `fields`
  multi-value) — Iron (`resources[].schema.foreignKeys[]`).

### Requiredness and honesty notes

- `is_optional=False` is used **only where the schema requires** a field:
  `schema.fields[].{name,type,nullable}`, `schema.primaryKey`,
  `foreignKeys[].fields`, `foreignKeys[].reference.{resource,fields}`.
  The schema’s top-level `required` is only `["resources"]`, so dataset
  `name`/`title`/`description` stay optional even though they are Iron/Bronze
  — an OEP upload in practice needs them, but the questionary follows the
  schema, not folklore.
- **Silver, Gold and Platinum badged fields are not asked** (spatial, temporal,
  subjects, languages, keywords, projectContext details, metaMetadata, …);
  documented as future work in `schema/README.md`.
- No enums exist in the schema for `topics`, `roles`, license `name` or field
  `type`, so they are free text; controlled option sets can be added when the
  OEP vocabularies are pinned.
- The badge tier counts used for this mapping are recorded in
  `schema/README.md` (Iron 14, Bronze 53, Silver 27, Gold 22, Platinum 22).

## How the questionary maps onto the RDMO domain

RDMO separates the **domain** (attribute tree that holds the answers) from the
**questionary** (catalog → sections → pages → questionsets/questions that ask
for the attributes). This variant installs both sides for its scope:

| Question (askable) | RDMO attribute (answer sink) | Widget | Options |
|---|---|---|---|
| On which platform do you plan to publish your data? | `project/dataset/publication/platform` | checkbox | `publication_platforms`: OEP, Zenodo (test), Internal |
| Which instrument do you plan to use to generate your data? | `project/dataset/instrument/pidinst` | textarea | — |
| What is the title of this distribution? | `project/dataset/distribution/title` | text | — |
| In which file format(s) is the data distributed? | `project/dataset/distribution/format` | checkbox | `data_formats`: CSV, JSON, XLSX, NetCDF, Parquet |
| What is the access URL of this distribution? | `project/dataset/distribution/access_url` | text (url) | — |

All URIs live under the internal namespace `https://kit.edu/terms/…`
(`project/dataset/…` inside the RDMO domain tree).

## Collection semantics

- The `distribution` attribute (`project/dataset/distribution`) is a
  **collection**: the Dataset Description section wires its three leaves into a
  repeatable (`is_collection`) questionset, so a dataset can declare any number
  of distributions (title / format / access URL each).
- The multi-valued questions (`publication/platform`, `distribution/format`)
  are checkboxes backed by the option sets imported from `xml/options.xml`.

## Standard catalog vs. extension attributes

- The **standard RDMO catalog** already supplies the dataset skeleton this
  variant builds on (`project/dataset/title`, `…/description`,
  `…/format`, `…/type`, `…/pids/...`, keywords, licensing, etc.). The variant
  does **not** redefine them.
- The variant **extends** the domain with the `publication/*`, `instrument/*`,
  `distribution/*` and (imported for downstream tooling) `column/*` attribute
  subtrees — the extra attributes are imported with the questionary
  (`xml/attributes.xml`) and are ready for the downstream EDO components
  (maDMP lightmodel, OEP LinkML map, publishing workflow).

## Structure of this folder

- `schema/` — the metadata schema this variant serves (see `schema/README.md`).
- `xml/attributes.xml → options.xml → sections.xml → catalog.xml` — the
  importable artifacts in hard dependency order (RDMO resolves references while
  importing; keep this order).
- `rdmo_mapping.md` — this file.
