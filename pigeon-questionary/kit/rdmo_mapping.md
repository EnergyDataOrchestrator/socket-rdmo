# KIT Publication variant — mapping to the RDMO domain

The **KIT variant** (catalog `https://kit.edu/terms/questions/catalog/pigeon_kit`,
shown in RDMO as **“KIT Publication Catalog”**) is the publication-focused
subset of the questionary: it covers **Publication Target** and **Instrument
Identification**, but not the OEP/maDMP Dataset Description section. Its target
schema is the **RADAR metadata schema** (see `schema/README.md`).

## How the questionary maps onto the RDMO domain

| Question (askable) | RDMO attribute (answer sink) | Widget | Options |
|---|---|---|---|
| On which platform do you plan to publish your data? | `project/dataset/publication/platform` | checkbox | `publication_platforms`: OEP, Zenodo (test), Internal |
| Which instrument do you plan to use to generate your data? | `project/dataset/instrument/pidinst` | textarea | — |

All URIs live under the internal namespace `https://kit.edu/terms/…`.

## What this variant does *not* install

- The **Dataset Description** section (the repeatable `distribution/*`
  questionset) is absent — use the OEP or Dublin-Core variant when a full
  dataset description is needed.
- `xml/attributes.xml` and `xml/options.xml` are shared with the other variants
  and therefore still import the full attribute/option set (including
  `distribution/*` and `column/*`); only the **questionary** (sections +
  catalog) is restricted to the publication scope. Keep these shared files in
  sync across the three variants (see the repository README).

## Collection semantics

- Both questions are single-valued (`is_collection=False` pages); the
  `publication/platform` question is multi-select via checkbox.
- `publication/platform` is an EDO-internal routing attribute for the
  publishing workflow (FEAT-007), not a publication metadata field.

## Structure of this folder

- `schema/` — the RADAR metadata schema (`RadarElements.xsd`, DataCite-aligned;
  see `schema/README.md` for the honest caveats: `RadarTypes.xsd` dependency
  missing, and no instrument/platform elements yet).
- `xml/attributes.xml → options.xml → sections.xml → catalog.xml` — the
  importable artifacts in hard dependency order (RDMO resolves references while
  importing; keep this order).
- `rdmo_mapping.md` — this file.
