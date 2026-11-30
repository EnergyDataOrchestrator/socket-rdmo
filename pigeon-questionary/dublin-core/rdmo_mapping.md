# Dublin-Core variant — mapping to the RDMO domain

The **Dublin-Core variant** (catalog
`https://kit.edu/terms/questions/catalog/pigeon_dc`, shown in RDMO as
**“Dublin-Core Catalog”**) is grounded in the **Dublin Core** element set
(`schema/simpledc20021212.xsd`): it asks the same questions as the OEP variant,
but its answers are meant to be exported as a Simple Dublin-Core description.

## How the questionary maps onto the RDMO domain

| Question (askable) | RDMO attribute (answer sink) | Widget | Options |
|---|---|---|---|
| On which platform do you plan to publish your data? | `project/dataset/publication/platform` | checkbox | `publication_platforms`: OEP, Zenodo (test), Internal |
| Which instrument do you plan to use to generate your data? | `project/dataset/instrument/pidinst` | textarea | — |
| What is the title of this distribution? | `project/dataset/distribution/title` | text | — |
| In which file format(s) is the data distributed? | `project/dataset/distribution/format` | checkbox | `data_formats`: CSV, JSON, XLSX, NetCDF, Parquet |
| What is the access URL of this distribution? | `project/dataset/distribution/access_url` | text (url) | — |

All URIs live under the internal namespace `https://kit.edu/terms/…`.

## Dublin-Core grounding

The element-level mapping from these (plus the standard RDMO) attributes onto
the 15 Simple Dublin-Core elements is documented in the machine-usable
companion **`dublin_core_mapping.yaml`** (next to the XSD in `schema/`):

- populated directly: `dc:title`, `dc:subject`, `dc:description`, `dc:type`,
  `dc:format`, `dc:identifier`, `dc:source`, `dc:rights`
- empty or derived at export time: `dc:creator`, `dc:publisher`,
  `dc:contributor`, `dc:date`, `dc:language`, `dc:relation`, `dc:coverage`
- deliberately unmapped: `publication/platform` (EDO-internal routing),
  `column/*` (maDMP-lightmodel / LinkML carriers) and the `distribution`
  collection parent (only its leaves are exported).

Multi-valued answers (distributions, formats, keywords, PIDs) export as
repeated Dublin-Core elements.

## Standard catalog vs. extension attributes

- The **standard RDMO catalog** supplies the description skeleton (title,
  description, format, type, PIDs, keywords, rights, …) that fills most of the
  15 elements; this variant only asks what the standard catalog does not.
- `xml/attributes.xml` and `xml/options.xml` are shared with the other variants
  and import the full `kit.edu/terms` extension set; keep them in sync (see the
  repository README).

## Structure of this folder

- `schema/` — `simpledc20021212.xsd` (the Dublin Core schema this variant is
  grounded in) + `dublin_core_mapping.yaml` (attribute → element mapping).
- `xml/attributes.xml → options.xml → sections.xml → catalog.xml` — the
  importable artifacts in hard dependency order (RDMO resolves references while
  importing; keep this order).
- `rdmo_mapping.md` — this file.
