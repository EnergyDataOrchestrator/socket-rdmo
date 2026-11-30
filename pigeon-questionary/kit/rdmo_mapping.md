# KIT Publication variant — mapping to the RDMO domain

The **KIT variant** (catalog `https://kit.edu/terms/questions/catalog/pigeon_kit`,
shown in RDMO as **“KIT Publication Catalog”**) asks for what a KIT data
publication needs: the publication-focused **Publication Target** and
**Instrument Identification** sections, plus the **RADAR Publication Record**
section asking the **mandatory fields of a RADAR data-publication record**
(derived from `schema/RadarElements.xsd`, RADAR 9.3 / DataCite 4.7-aligned).
It does *not* include the OEP/maDMP Dataset Description section — use the OEP
or Dublin-Core variant for a full dataset description.

## How the questionary maps onto the RDMO domain

| Question (askable) | RDMO attribute (answer sink) | Widget | Options |
|---|---|---|---|
| On which platform do you plan to publish your data? | `project/dataset/publication/platform` | checkbox | `publication_platforms`: OEP, Zenodo (test), Internal |
| Which instrument do you plan to use to generate your data? | `project/dataset/instrument/pidinst` | textarea | — |

All URIs live under the internal namespace `https://kit.edu/terms/…`.

## RADAR Publication Record (mandatory fields)

All RADAR attributes sit under the parent
`project/dataset/publication/radar/…`; the section has two pages:

### Page “Publication”

| Question (askable) | RDMO attribute (answer sink) | Widget | Options | RADAR element |
|---|---|---|---|---|
| What is the identifier of the publication (e.g. the DOI or Handle)? | `…/radar/identifier` | text | — | `identifier` (mandatory, with `identifierType`) |
| What type is the identifier of the publication? | `…/radar/identifier_type` | dropdown | `identifier_types`: DOI, Handle | `identifier/@identifierType` |
| What is the title of the publication? | `…/radar/title` | text | — | `title` |
| *(repeatable) What is the name of this creator? (family name, given name)* | `…/radar/creator/name` | text | — | `creators/creator/creatorName` (format “family name, given name”) |
| *(repeatable) What is the name identifier of this creator (e.g. ORCID)?* | `…/radar/creator/name_identifier` | text | — | `creators/creator/nameIdentifier` |
| *(repeatable) What is the affiliation of this creator?* | `…/radar/creator/affiliation` | text | — | `creators/creator/creatorAffiliation` |
| Who is the publisher of the publication? | `…/radar/publisher` | text | — | `publishers/publisher` |
| In which year was the publication published? (YYYY) | `…/radar/publication_year` | text | — | `publicationYear` |

The creator questions live in a **repeatable (`is_collection=True`) questionset**
on the `…/radar/creator` attribute, mirroring the OEP/Dublin-Core
`distribution` pattern: RADAR allows multiple creators, and inside the set the
questions are themselves collection-valued.

### Page “Data Resource”

| Question (askable) | RDMO attribute (answer sink) | Widget | Options | RADAR element |
|---|---|---|---|---|
| Which subject area does the data resource belong to? | `…/radar/subject_area` | text | — | `subjectAreas/subjectArea` (`controlledSubjectAreaName`) |
| What is the name of the data resource being published? | `…/radar/resource` | text | — | `resource` (element) |
| What is the type of the data resource (e.g. dataset)? | `…/radar/resource_type` | text | — | `resource/@resourceType` (required attribute) |
| Under which rights (licence) is the data resource published? | `…/radar/controlled_rights` | text | — | `rights/controlledRights` |

## Documented interpretation of “mandatory”

The XSD defines **global elements only** — it does *not* encode a root record
element or its composition, so the mandatory set below is a **documented
interpretation** derived from the content models of the elements (minOccurs /
notNull in `RadarElements.xsd`):

- `identifier` (with the **required** `identifierType` attribute),
  `title`, `creators → creator ≥1` (`creatorName`), `publishers → publisher ≥1`,
  `publicationYear`, `subjectAreas → subjectArea ≥1`, `resource` (with the
  **required** `resourceType` attribute), `rights → controlledRights`.
- **Deliberately not asked** (optional or conditional in RADAR): `dataSources`
  (`dataSourceDetail` is required only *if* a `dataSource` is present),
  `descriptions`, `keywords`, `contributors`, `alternateIdentifiers`,
  `relatedIdentifiers`, `geoLocations`, `processing`, `relatedInformations`,
  `fundingReferences`, `productionYear`, `version`.
- **Free text pending controlled vocabularies:** the controlled value lists for
  `subjectArea`, `rights` and `resourceType` live in `RadarTypes.xsd`, which is
  **not in this repository yet** (see `schema/README.md`). Those questions are
  therefore free text for now; only `identifierType` is an option set, because
  the XSD’s own documentation states “In RADAR Handles and DOIs are used as
  identifiers”.

## What this variant does *not* install

- The **Dataset Description** section (the repeatable `distribution/*`
  questionset) is absent — use the OEP or Dublin-Core variant when a full
  dataset description is needed.
- The `xml/attributes.xml` and `xml/options.xml` of the **kit** variant are **no
  longer identical copies** of the OEP/Dublin-Core ones: kit carries the extra
  `radar/*` attribute subtree and the `identifier_types` option set (plus
  de-Pigeoned option-set titles). See the repository README.

## Collection semantics

- The `publication/platform` question is multi-select via checkbox and is an
  EDO-internal routing attribute for the publishing workflow (FEAT-007), not a
  publication metadata field.
- The `creator` questionset is `is_collection=True` (repeatable per RADAR);
  its questions are collection-valued inside the set. All other RADAR
  questions are single-valued.

## Structure of this folder

- `schema/` — the RADAR metadata schema (`RadarElements.xsd`, DataCite-aligned;
  see `schema/README.md` for the honest caveats: `RadarTypes.xsd` dependency
  missing, and no instrument/platform elements yet).
- `xml/attributes.xml → options.xml → sections.xml → catalog.xml` — the
  importable artifacts in hard dependency order (RDMO resolves references while
  importing; keep this order).
- `rdmo_mapping.md` — this file.
