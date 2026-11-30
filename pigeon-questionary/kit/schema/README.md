# KIT Publication variant — target schema

This questionary variant is developed for the **KIT publication workflow**: a
researcher states *where* (target platform) the data will be published and
*which instrument* generated it, so the publication and provenance metadata of
a KIT data publication is captured.

## Status (honest)

- There is **no KIT publication metadata XSD in this repository yet**. The
  grounding is currently defined by the attribute set itself (see
  `../xml/attributes.xml` and `../rdmo_mapping.md`): the
  `publication/platform` and `instrument/pidinst` attributes.
- `instrument/pidinst` follows the **PIDINST** identifier scheme for
  measurement instruments; `publication/platform` is EDO-internal routing
  (OEP / Zenodo / internal repository) for the publishing workflow (FEAT-007).

## Next step

If the KIT publication metadata is later standardised (e.g. as a profile of
DataCite or a KIT-specific schema), add that schema definition here so this
folder becomes the single anchor for the KIT variant.
