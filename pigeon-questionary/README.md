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
├── doi_mapping.yaml   how a DOI record is serialised into this catalog's
│                      answers (DOI drop-in, FEAT-013 — see below)
└── rdmo_mapping.md    how the questionary maps onto the RDMO domain
                       (sections → pages → questions → attributes)
```

## DOI drop-in mapping (`doi_mapping.yaml`)

The DOI drop-in ([[FEAT-013]]) serialises a DOI's DataCite metadata into the
answers of **one specific catalog**. That serialisation is **declarative and
catalog-agnostic**: every variant folder carries its own `doi_mapping.yaml`,
and `rdmo_questionary_tui.doi_plan` loads the table from the file — adding a
catalog's DOI capability is adding one file, not touching Python.

Structure (all four files follow it):

```yaml
variant: zenodo                                  # the stable variant key
schema: schema/deposit_metadata.md               # the grounding schema file
prefix: https://kit.edu/terms/domain/            # shared EDO domain namespace
intents:
  creator:                                       # intent → attribute path
    attribute: project/dataset/publication/zenodo/creator/name
  license:
    attribute: project/dataset/publication/zenodo/license
  publisher:                                     # intent → explicit non-mapping
    note: no publisher question in this catalog — stays open
```

Rules:

- **Intents** are the catalog-agnostic concepts the DOI plan is built from
  (`rdmo_questionary_tui.doi_plan.build_value_plan`):
  `creator`, `abstract`, `keyword`, `publication_year`, `publisher`,
  `language`, `resource_type`, `rights`, `landing_page`, `funder_name`,
  `funder_id`, `dataset_description`, `dataset_pid`, `license`,
  `dataset_repository`.
- Every mapping file must cover **all** intents — either with an `attribute`
  (path relative to `prefix`, grounded in the variant's `xml/attributes.xml`;
  optional `option_text` when the answer is an option the catalog offers) or
  with a `note` explaining why the intent stays open (**no fabricated
  answers**, CF1-013).
- `map_plan` resolves unknown/absent intents as unmapped and the feasibility
  evaluation reports them — nothing is dropped silently.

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
