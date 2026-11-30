# Zenodo Deposit Catalog — mapping to the RDMO domain

The Zenodo variant is grounded in the **Zenodo deposit metadata** documented
at <https://developers.zenodo.org/#representations> (see
[`schema/README.md`](schema/README.md) for provenance and
[`schema/deposit_metadata.md`](schema/deposit_metadata.md) for the curated
extract).  All attributes live under
`https://kit.edu/terms/domain/project/dataset/publication/zenodo/…`, sibling
of the RADAR subtree used by the KIT variant.

The catalog is `https://kit.edu/terms/questions/catalog/pigeon_zenodo`
(“Zenodo Deposit Catalog”) with the shared sections *Publication Target* and
*Instrument Identification* plus the variant-owned section
**Zenodo Deposit Record** (`sections/pigeon_zenodo_deposit_record`).

## Zenodo Deposit Record — pages and questions

| Page | Question | attribute (`…/publication/zenodo/`) | Widget | Zenodo field |
| --- | --- | --- | --- | --- |
| Deposit Type | What is the upload type … (required) | `upload_type` | select | `upload_type` (required) |
| Deposit Type | If this deposit is a publication, what is its publication type? | `publication_type` | select | `publication_type` (if publication) |
| Deposit Type | If this deposit is an image, what is its image type? | `image_type` | select | `image_type` (if image) |
| Description | What is the title … (required) | `title` | text | `title` (required) |
| Description | What is the publication date … (required) | `publication_date` | text | `publication_date` (required) |
| Description | Please describe (abstract of) this deposit. (required) | `description` | textarea | `description` (required) |
| Description | Which free-form keywords describe this deposit? (comma-separated) | `keywords` | text | `keywords[]` |
| Description | Did a publisher already assign a DOI …? | `doi` | text | `doi` |
| Description | What is the version …? | `version` | text | `version` |
| Description | What is the main language …? | `language` | text | `language` |
| Creators (collection `creator`) | What is the name of this creator? (required) | `creator/name` | text | `creators[].name` (required) |
| Creators | What is the affiliation of this creator? | `creator/affiliation` | text | `creators[].affiliation` |
| Creators | What is the ORCID of this creator? | `creator/orcid` | text | `creators[].orcid` |
| Access & License | What is the access right …? (required) | `access_right` | select | `access_right` (required) |
| Access & License | Which license applies …? (required for open/embargoed) | `license` | text | `license` (conditional) |
| Access & License | When will the deposited files be made publicly available? (required for embargoed) | `embargo_date` | text | `embargo_date` (conditional) |
| Access & License | Under which conditions do you grant access …? (required for restricted) | `access_conditions` | textarea | `access_conditions` (conditional) |
| Related Material (collection `related_identifier`) | What is the persistent identifier …? (required) | `related_identifier/identifier` | text | `related_identifiers[].identifier` |
| Related Material | How is this deposit related to the resource? (required) | `related_identifier/relation` | select | `related_identifiers[].relation` |
| Related Material | What is the resource type of the related resource? | `related_identifier/resource_type` | text | `related_identifiers[].resource_type` |
| Related Material (collection `contributor`) | What is the name of this contributor? (required) | `contributor/name` | text | `contributors[].name` |
| Related Material | What is the role of this contributor? | `contributor/type` | select | `contributors[].type` |
| Related Material | What is the affiliation of this contributor? | `contributor/affiliation` | text | `contributors[].affiliation` |
| Communities & Funding (collection `grant`) | What is the grant ID? (required) | `grant/id` | text | `grants[].id` |
| Communities & Funding (collection `community`) | What is the identifier of the Zenodo community? (required) | `community/identifier` | text | `communities[].identifier` |

## Controlled vocabularies (optionsets)

| Optionset | Values | Zenodo field |
| --- | --- | --- |
| `zenodo_upload_types` | 10 (publication … other) | `upload_type` |
| `zenodo_publication_types` | 18 (annotationcollection … other) | `publication_type` |
| `zenodo_image_types` | 6 (figure … other) | `image_type` |
| `zenodo_access_rights` | 4 (open, embargoed, restricted, closed) | `access_right` |
| `zenodo_relations` | 32 (isCitedBy … obsoletes) | `related_identifiers[].relation` |
| `zenodo_contributor_types` | 21 (ContactPerson … Other) | `contributors[].type` |

## Deviations / notes

* **Conditional requiredness** (license / embargo date / access conditions)
  is stated in the question texts; RDMO has no conditional requiredness.
* `creators[].gnd` not asked (region-specific).
* `keywords` collapsed to one comma-separated text question (Zenodo expects a
  string array).
* Fields deliberately not asked — see `schema/README.md` (“What was used”).
* Publication date is a plain text question (project convention; the
  `date` widget semantics were not verified).
