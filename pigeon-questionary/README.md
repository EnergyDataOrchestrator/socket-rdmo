# EDO Questionary Variants (internal codename: Pigeon)

This component holds the EDO questionary variants that can be installed into a
running RDMO instance — via the `rdmo-questionary-tui` package
(`../rdmo-questionary-tui`) or `edo-infra install-pigeon-questionary`.

> **Naming note:** “Pigeon” is the internal project codename. Everything a user
> sees (catalog titles, TUI/CLI labels, documentation) uses the plain variant
> names **OEP**, **KIT Publication**, **Dublin-Core** and **Zenodo**. Only the
> RDMO URIs / keys and this folder name keep the internal codename for
> stability — existing instances already contain those URIs.

## Variants

| folder | RDMO catalog (title) | catalog URI | scope |
|---|---|---|---|
| `oep/` | OEP Catalog | `…/questions/catalog/pigeon` | full: Publication Target + Instrument Identification + repeatable Dataset Description (OEP/maDMP) + OEP Metadata (Iron & Bronze badged OEMetadata fields) |
| `kit/` | KIT Publication Catalog | `…/questions/catalog/pigeon_kit` | Publication Target + Instrument Identification + RADAR Publication Record (mandatory fields per RADAR 9.3) |
| `dublin-core/` | Dublin-Core Catalog | `…/questions/catalog/pigeon_dc` | same sections as OEP, grounded in the Simple Dublin-Core schema |
| `zenodo/` | Zenodo Deposit Catalog | `…/questions/catalog/pigeon_zenodo` | Publication Target + Instrument Identification + Zenodo Deposit Record (deposit metadata Zenodo requires + related material/funding) |

All URIs live under the internal namespace `https://kit.edu/terms`.

## Standardised folder structure

Every variant folder follows the same layout:

```
<variant>/
├── schema/            the metadata schema this variant is developed for
│                      (dublin-core: simpledc20021212.xsd; kit:
│                      RadarElements.xsd — RADAR/DataCite; oep: schema.json —
│                      the OEMetadata JSON schema with Iron/Bronze/Silver/Gold/
│                      Platinum quality badges; zenodo: curated extract of the
│                      Zenodo deposit metadata field table)
├── xml/               the importable questionary artifacts, in hard
│                      dependency order: attributes.xml → options.xml →
│                      sections.xml → catalog.xml
└── rdmo_mapping.md    how the questionary maps onto the RDMO domain
                       (sections → pages → questions → attributes)
```

## Shared layers — keep in sync

`attributes.xml` and `options.xml` were originally **identical copies** in all
variants (they define the `kit.edu/terms` domain/option extension used by
every variant; only the section wiring and catalog differ). This is no longer
true: the **kit** variant now carries its own additions — the `radar/*`
attribute subtree (RADAR Publication Record) and the `identifier_types` option
set — and its option-set titles are de-Pigeoned. The **zenodo** variant
carries the `publication/zenodo/*` attribute subtree and the six
`zenodo_*` option sets. OEP and Dublin-Core still
share identical copies of the original files. **Any change to the shared
primitive subtrees (publication, instrument, distribution, column, data
formats, platforms) must still be replicated to all variants**;
`test_xml_files_resolve_to_existing_sources` in the TUI package guards
existence; content drift is currently *not* automated — a consolidation/build
step is tracked as future work.

## Layers of a catalogue

Each questionary is assembled from four layers — **attributes** (domain),
**options** (answer choices), **sections/pages/questions** (the askable form)
and the **catalog** that ties them together:

```mermaid
graph TD
    CAT[Catalog]
    CAT --> S1[Section: Publication Target]
    CAT --> S2[Section: Instrument Identification]
    CAT --> S3[Section: Dataset Description - OEP / Dublin-Core only]
    CAT --> S4[Section: RADAR Publication Record - KIT only]
    CAT --> S5[Section: OEP Metadata Iron and Bronze - OEP only]
    CAT --> S6[Section: Zenodo Deposit Record - Zenodo only]

    S1 --> P1[Page: Target platform]
    S2 --> P2[Page: Instrument used]
    S3 --> P3[Page: Distribution]

    P1 --> Q1[Question: On which platform do you plan to publish your data?]
    P2 --> Q2[Question: Which instrument do you plan to use to generate your data?]
    P3 --> QS[QuestionSet: distribution - repeatable]
    QS --> Q3[Question: distribution title]
    QS --> Q4[Question: distribution format]
    QS --> Q5[Question: distribution access URL]

    Q1 -.-> A1[Attribute: .../dataset/publication/platform]
    Q2 -.-> A2[Attribute: .../dataset/instrument/pidinst]
    Q3 -.-> A3[Attribute: .../dataset/distribution/title]
    Q4 -.-> A4[Attribute: .../dataset/distribution/format]
    Q5 -.-> A5[Attribute: .../dataset/distribution/access_url]

    Q1 --> OS1[OptionSet: publication_platforms]
    OS1 --> O1[OEP]
    OS1 --> O2[Zenodo test]
    OS1 --> O3[Internal]

    Q4 --> OS2[OptionSet: data_formats]
    OS2 --> F1[text/csv]
    OS2 --> F2[application/json]
    OS2 --> F3[XLSX]
    OS2 --> F4[NetCDF]
    OS2 --> F5[Parquet]
```

Notes:

- The dashed `-.->` edges link a question to the **attribute** it records.
- The standard RDMO catalog already supplies the dataset skeleton
  (`dataset/title`, `dataset/description`, keywords, licensing, PIDs, …), so
  the variants do not redefine them — they extend the domain with
  `publication/*`, `instrument/*`, `distribution/*` (and, for downstream EDO
  tooling, `column/*`).

## Manual workflow (add/update on an instance)

See `workflow_add_update.md` for the manual import/verification sequence —
normally you use `rdmo-questionary-tui add <variant>` instead.
