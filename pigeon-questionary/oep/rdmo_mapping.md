# OEP variant — mapping to the RDMO domain

The **OEP variant** (catalog `https://kit.edu/terms/questions/catalog/pigeon`,
shown in RDMO as **“OEP Catalog”**) is the full questionary: it covers the
Publication Target, Instrument Identification and a repeatable **Dataset
Description** section whose answers feed an OEP / maDMP-style dataset
description.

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
