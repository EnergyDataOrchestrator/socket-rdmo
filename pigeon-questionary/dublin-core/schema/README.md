# Dublin-Core variant — target schema

This questionary variant is grounded in the **Simple Dublin Core** element set.

## Contents

- **`simpledc20021212.xsd`** — the XML Schema definition of the Simple Dublin
  Core metadata record (the 15 `dc:` elements) that the export is validated
  against.
- **`dublin_core_mapping.yaml`** — the machine-usable mapping from the RDMO
  attributes (standard `rdmo:` terms + the internal `kit.edu/terms` extension)
  onto the 15 Dublin-Core elements, including the documented unmapped
  attributes. Every attribute URI in it was verified against the live RDMO
  instance.

See `../rdmo_mapping.md` for the human-readable summary of the mapping.
