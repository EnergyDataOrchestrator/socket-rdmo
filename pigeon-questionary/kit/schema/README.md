# KIT Publication variant — target schema

This questionary variant is developed for the **KIT publication workflow**; its
target schema is the **RADAR metadata schema** used by the RADAR data
publication service (KIT publications).

## Contents

- **`RadarElements.xsd`** — the RADAR metadata schema, version **9.3**
  (2026-06-11), © FIZ Karlsruhe, Apache License 2.0. It is aligned with the
  **DataCite Metadata Schema 4.7** and defines the record elements for a RADAR
  data publication: `identifier`, `title`, `creator`, `publisher`,
  `publicationYear`, `subjectArea`, `keywords`, `descriptions`, `rights`,
  `fundingReferences`, `geoLocations`, `relatedIdentifiers`, `dataSource(s)`,
  `dataProcessing`, `software`, `version` and more (see the revision-history
  comment at the top of the file).

## Honest caveats

- The schema **imports two dependencies**: `RadarTypes.xsd` (the controlled
  vocabulary types, namespace
  `http://radar-service.eu/schemas/descriptive/radar/v09/radar-types`) is
  **not in this repository yet**, and `dcterms.xsd` is imported from the
  remote RADAR URL. Validation against this XSD therefore needs the
  `RadarTypes.xsd` sibling added (or the import rewritten) first.
- The RADAR schema has **no `instrument` / `platform` elements**. The two
  workflow questions of the KIT variant (`publication/platform`,
  `instrument/pidinst`) capture workflow-routing and provenance (PIDINST
  instrument identifier); how they feed a RADAR record (e.g. via
  `dataSource`/`dataProcessing` or `relatedIdentifier`) is **open work**.
- The XSD defines **global elements only** — no root record element is encoded,
  so the set of *mandatory* fields asked by the RADAR Publication Record
  section is a documented interpretation of the element content models (see
  `../rdmo_mapping.md`).

## Next step

Add `RadarTypes.xsd` next to this file and turn the currently free-text
questions (`subjectArea`, `rights`, `resourceType`) into option sets, mirroring
how `identifierType` already maps to the `identifier_types` option set (DOI,
Handle). The attribute → RADAR-element mapping for the mandatory fields now
exists in `../rdmo_mapping.md`.
