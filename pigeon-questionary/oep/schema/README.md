# OEP variant — target schema

This questionary variant is developed for the **Open Energy Platform (OEP)**
dataset description: the answers gathered here are meant to be transformed into
an OEP-suitable, machine-readable dataset description.

## Status (honest)

- There is **no OEP XSD in this repository yet**. Unlike the Dublin-Core
  variant (which is grounded in `../dublin-core/schema/simpledc20021212.xsd`),
  the OEP grounding is currently defined *by the attribute set itself* (see
  `../xml/attributes.xml` and `../rdmo_mapping.md`).
- The downstream carriers for an OEP description are the **maDMP-lightmodel**
  (CF2-002) and the **OEP LinkML map** (FEAT-008). The `distribution/*`
  attributes exist so that the OEP export can populate an OEP dataset entry
  (title, file formats, access URL per distribution).
- `publication/platform` is an EDO-internal routing attribute: it drives which
  target platform the publishing workflow (FEAT-007) uses; it is not part of an
  OEP metadata description itself.

## Next step

When the OEP LinkML map (FEAT-008) is written, place or reference the schema
here so this folder becomes the single anchor for the OEP variant.
