# Zenodo Deposit Metadata — grounding of the Zenodo variant

## Provenance

* **Source:** Zenodo REST API documentation — *Deposit metadata* table,
  <https://developers.zenodo.org/#representations> (section “Deposit
  metadata”).
* **Fetched:** 2026-11-30 (rendered page fetched as Markdown; the curated
  extract below is stored in [`deposit_metadata.md`](deposit_metadata.md)).
* **Schema nature:** Zenodo does not publish a downloadable JSON Schema for
  deposit metadata on the developers page; the *Deposit metadata* table **is**
  the normative field definition.  The page mentions a “legacy deposit JSON
  Schema” only for `.zenodo.json` validation, without a stable download URL,
  so we ground the questionary on the documented field table instead.
* **Version note:** the table documents the classic Zenodo (Invenio v2 style)
  deposit API.  Zenodo has been migrating to InvenioRDM; field names may
  change there.  When that happens, revisit `rdmo_mapping.md`.

## What was used

| Used from the source | Where it lands in the questionary |
| --- | --- |
| Required fields: `upload_type`, `publication_date`, `title`, `creators[]`, `description`, `access_right` | questions with `is_optional=false` |
| Conditionally required: `publication_type` (if publication), `image_type` (if image), `license` (if open/embargoed), `embargo_date` (if embargoed), `access_conditions` (if restricted) | optional questions whose *help text* states the condition (RDMO cannot express conditional requiredness) |
| Controlled vocabularies: `upload_type` (10), `publication_type` (18), `image_type` (6), `access_right` (4), `related_identifiers[].relation` (32), `contributors[].type` (21, DataCite contributor types) | RDMO optionsets `zenodo_*` in `xml/options.xml` |
| Optional fields: `doi`, `keywords`, `version`, `language` | optional questions on the Description page |
| Collections: `creators`, `related_identifiers`, `contributors`, `grants`, `communities` | repeatable (collection) questionsets |

Fields **not** asked (documented future work): `notes`, `references`,
`subjects`, `journal_*`, `conference_*`, `imprint_*`, `partof_*`,
`thesis_*`, `locations`, `dates`, `method`, `prereserve_doi`.

## Honest caveats

* **No formal schema file:** unlike the OEP variant (`schema.json`) and the
  KIT variant (`RadarElements.xsd`), there is no machine-readable schema in
  this folder — only the curated extract of the documented field table.
* **Conditional requiredness** (license/embargo_date/access_conditions) is
  carried in the question help texts, not enforced.
* `keywords` is an *array of strings* in Zenodo; the questionary asks a single
  comma-separated text question.
* Dates are plain `text` questions (documented convention of this project;
  the `date` widget semantics were not verified against this RDMO version).
* License IDs are free text (SPDX id); Zenodo validates them against
  `/api/licenses` at deposit time, which RDMO cannot pre-validate.
