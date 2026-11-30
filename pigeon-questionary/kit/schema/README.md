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
  questions of the KIT variant (`publication/platform`, `instrument/pidinst`)
  capture workflow-routing and provenance (PIDINST instrument identifier);
  how they feed a RADAR record (e.g. via `dataSource`/`dataProcessing` or
  `relatedIdentifier`) is **open work** — an attribute → RADAR-element mapping
  (like the Dublin-Core variant's `dublin_core_mapping.yaml`) does not exist
  yet.

## Next step

Add `RadarTypes.xsd` next to this file and write the KIT variant's
attribute → RADAR-element mapping (machine-usable, next to the XSD), mirroring
the Dublin-Core variant's approach.
