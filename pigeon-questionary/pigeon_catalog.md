# Layers of a catalogue

The Pigeon questionary is assembled from four layers — attributes (domain),
options (answer choices), sections/pages/questions (the askable form) and the
catalog that ties them together.

```mermaid
graph TD
    %% Catalog Layer
    CAT[Catalog: Pigeon questionary]

    %% Section Layer
    CAT --> S1[Section: Publication Target]
    CAT --> S2[Section: Instrument Identification]
    CAT --> S3[Section: Dataset Description]

    %% Page Layer
    S1 --> P1[Page: Target platform]
    S2 --> P2[Page: Instrument used]
    S3 --> P3[Page: Distribution]

    %% Question Layer
    P1 --> Q1[Question: On which platform do you plan to publish your data?]
    P2 --> Q2[Question: Which instrument do you plan to use to generate your data?]
    P3 --> QS[QuestionSet: distribution fd]
    QS --> Q3[Question: distribution title]
    QS --> Q4[Question: distribution format]
    QS --> Q5[Question: distribution access URL]

    %% Attribute Layer: attributes asked by the questions
    Q1 -.-> A1[Attribute: .../dataset/publication/platform]
    Q2 -.-> A2[Attribute: .../dataset/instrument/pidinst]
    Q3 -.-> A3[Attribute: .../dataset/distribution/title]
    Q4 -.-> A4[Attribute: .../dataset/distribution/format]
    Q5 -.-> A5[Attribute: .../dataset/distribution/access_url]

    %% Option Layer: answer choices for the asked questions
    Q1 --> OS1[OptionSet: publication_platforms]
    OS1 --> O1[OEP]
    OS1 --> O2[Zenodo]
    OS1 --> O3[Internal]

    Q4 --> OS2[OptionSet: data_formats]
    OS2 --> F1[text/csv]
    OS2 --> F2[application/json]
    OS2 --> F3[XLSX]
    OS2 --> F4[NetCDF]
    OS2 --> F5[Parquet]
```

Notes:

- The dashed `-.->` edges link a question to the **attribute** it records and a
  question to its **option set**.
- `publication_platforms` maps to the EDO target platforms (OEP, Zenodo sandbox,
  internal repository).
- `distribution/*` and `data_formats` extend the domain for the OEP /
  maDMP-lightmodel dataset description (added in CF2-001-S02). They are imported
  as domain/options and wired into the askable **Dataset Description** section as
  a repeatable (`is_collection`) `distribution` questionset in CF2-001-T03.
- The standard catalog already supplies `dataset/title`, `dataset/description`,
  `dataset/sensitive_data` and `dataset/pids/system`, so the Pigeon questionary
  does not redefine them.
