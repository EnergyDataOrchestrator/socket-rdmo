# OEP variant — target schema

This questionary variant is developed for the **Open Energy Platform (OEP)**
dataset description: the answers gathered here are meant to be transformed into
an OEP-suitable, machine-readable dataset description.

## Contents

- **`schema.json`** — the **OEMetadata JSON Schema** (JSON Schema draft
  2020-12), dropped here by the user on 2026-11-30. Its `$id` points to
  `https://raw.githubusercontent.com/OpenEnergyPlatform/oemetadata/production/oemetadata/latest/schema.json`
  (OpenEnergyPlatform / oemetadata, production branch). It defines the full
  OEMetadata record: `@context`, `@id`, `name`, `title`, `description`,
  `topics`, `languages`, `version`, `subject`, `keywords`, `projectContext`,
  `contributors`, `datasetLicenses`, `review`, `resources` (with `spatial`,
  `temporal`, `sources`, `licenses`, `embargoPeriod`, `schema` with
  fields/primaryKey/foreignKeys, `dialect`) and `metaMetadata`.

## Metadata-quality badges (information used for the questionary)

Every property in the schema carries a **`badge`** annotation
(“A badge of either Iron, Bronze, Silver, Gold or Platinum is used to label the
quality of the metadata”). Counts in this file (as parsed on 2026-11-30):

| Badge | badged schema nodes | meaning for the questionary |
|---|---|---|
| **Iron** | 14 | minimum data-table structure: dataset `name`, `resources` (name, `schema.fields` name/type/nullable, `primaryKey`, `foreignKeys` incl. reference) |
| **Bronze** | 53 | descriptive metadata: `title`, `description`, `topics`, `contributors`, `datasetLicenses`, `projectContext.publisher`, `resources` path/publicationDate/`embargoPeriod`/`sources`/`resourceLicenses` |
| Silver | 27 | not asked yet — future work |
| Gold | 22 | not asked yet — future work |
| Platinum | 22 | not asked yet — future work |

The **OEP Metadata (Iron & Bronze)** section of the questionary
(`../xml/sections.xml`, attributes under `…/domain/project/dataset/oep/…`)
asks exactly the Iron and Bronze badged fields; the questionset structure
mirrors the JSON arrays (contributors, licenses, resources, sources, fields,
foreign keys). `is_optional=False` is used **only where the schema itself
requires** a field (`schema.fields[].{name,type,nullable}`, `primaryKey`,
`foreignKeys[].fields`, `foreignKeys[].reference.{resource,fields}`); all other
Iron/Bronze fields are optional per the schema (top-level `required` is only
`["resources"]`). The full field-by-field mapping lives in
`../rdmo_mapping.md`.

## Honest caveats

- No enums: the schema does **not** constrain `topics`, contributor `roles`,
  license `name` or field `type` with enums (only examples), so the questionary
  asks them as free text. If the OEP later publishes controlled vocabularies,
  these should become RDMO option sets.
- Dates (`publicationDate`, `embargoPeriod.start/end`, `contributors.date`) are
  plain text questions; a date widget can be introduced when the export format
  is fixed (FEAT-008).
- The schema has **no instrument/platform elements** — the Publication Target
  and Instrument Identification sections stay EDO-internal (routing/provenance),
  as documented in `../rdmo_mapping.md`.
- `$id` says `latest`; pin the exact OEMetadata version when the export mapping
  (FEAT-008) is written.

## Next step

When the OEP LinkML map (FEAT-008) is written, extend this folder with the
mapping so it stays the single anchor for the OEP variant; then decide whether
the Silver/Gold/Platinum badged fields (spatial, temporal, subjects, languages,
keywords, projectContext details, …) should be asked too.
