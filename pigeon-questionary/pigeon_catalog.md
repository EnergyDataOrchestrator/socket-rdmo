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

    %% Page Layer
    S1 --> P1[Page: Target platform]
    S2 --> P2[Page: Instrument used]

    %% Question Layer
    P1 --> Q1[Question: On which platform do you plan to publish your data?]
    P2 --> Q2[Question: Which instrument do you plan to use to generate your data?]

    %% Attribute Layer: attributes asked by the questions
    Q1 -.-> A1[Attribute: .../dataset/publication/platform]
    Q2 -.-> A2[Attribute: .../dataset/instrument/pidinst]

    %% Option Layer: answer choices for the asked questions
    Q1 --> OS1[OptionSet: publication_platforms]
    OS1 --> O1[OEP]
    OS1 --> O2[Zenodo]
    OS1 --> O3[Internal]

    %% Domain extension: dataset-description distribution attributes
    %% (defined in the domain tree for the OEP/maDMP description;
    %%  not yet wired into a question/page - pending CF2-001-T03)
    D1[Attribute: .../dataset/distribution]
    D2[Attribute: .../distribution/title]
    D3[Attribute: .../distribution/format]
    D4[Attribute: .../distribution/access_url]
    D1 --- D2
    D1 --- D3
    D1 --- D4

    %% Option set for the distribution format
    OS2[OptionSet: data_formats]
    F1[text/csv]
    F2[application/json]
    F3[XLSX]
    F4[NetCDF]
    F5[Parquet]
    OS2 --- F1
    OS2 --- F2
    OS2 --- F3
    OS2 --- F4
    OS2 --- F5
    D3 -. format .-> OS2
```

Notes:

- The dashed `-.->` edges link a question to the **attribute** it records and a
  question to its **option set**.
- `publication_platforms` maps to the EDO target platforms (OEP, Zenodo sandbox,
  internal repository).
- `distribution/*` and `data_formats` extend the domain for the OEP /
  maDMP-lightmodel dataset description (added in CF2-001-S02). They are imported
  as domain/options; wiring them into askable questions is tracked in
  CF2-001-T03.
- The standard catalog already supplies `dataset/title`, `dataset/description`,
  `dataset/sensitive_data` and `dataset/pids/system`, so the Pigeon questionary
  does not redefine them.
