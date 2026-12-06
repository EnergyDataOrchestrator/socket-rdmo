# Changelog

All notable changes to `socket-rdmo` are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/); versioning: SemVer.

## [Unreleased]

### Added
- **KIT Catalog covers the full RADAR 9.3 metadata record:** the RADAR Publication Record section grew from 2 pages / 11 mandatory questions to 6 pages (Publication, Data Resource, People & Contributions, Descriptions & Keywords, Related Resources & Geolocation, Software, Processing & Funding) with 56 questions in 12 repeatable record sets — additional titles, subject areas, rights holders, contributors, descriptions, keywords, alternate/related identifiers, geolocations (country/region/point/box), software, related information and funding references. All controlled vocabularies are grounded in the official `RadarTypes.xsd` (v9.3, vendored under `kit/schema/`): 19 resource types, 22 rights statements, 32 subject areas, 21 contributor types, 24 identifier types, 38 relation types, 185 ISO 639-3 languages, and the DOI/Handle/RADAR identifier-type select. The identifier question now also offers the RADAR type.

### Changed
- KIT `doi_mapping.yaml` remapped to the extended record: the DataCite abstract lands in `radar/description/text` (descriptionType must be set to "Abstract" manually), rights land in `radar/additional_rights` (the controlled twin stays open — the engine emits text payloads, so controlled selects are deliberately left open to avoid option-less values), funder name/identifier land in `radar/funding_reference`.

### Tests
- Preview tests rewritten for the 6-page RADAR record (page/question/questionset structure, RADAR identifier type, controlled-vocabulary option resolution) and doi-mapping spot checks extended to the new attribute paths.

### Fixed
- **TUI: Enter did nothing on the variant table.** Textual 8's `DataTable` defaults to `cursor_type="cell"`, so Enter posted `CellSelected` (never `RowSelected`) while the app-level `enter` binding was shadowed by the focused table — the documented "Enter: add" key silently did nothing. The variant table now uses `cursor_type="row"`; regression test presses Enter in a headless app.

### Added
- **OEP Catalog covers the full badged OEMetadata field set:**** the OEP Metadata section now asks, beyond the Iron/Bronze fields, every Silver/Gold/Platinum and energy-system **Module** tier field of the dropped OEMetadata schema — dataset context/coverage (path, databusId, @context, spatialCoverage, referenceDate, version, image, languages, keywords, ontology subjects), the Gold `projectContext` block (title/homepage/documentation/sourceCode/publisherLogo/contact/fundingAgency/fundingAgencyLogo/grantNo), resource-level title/description/type/format/encoding/topics/keywords, temporal referenceDate + timeseries, spatial location/extent, CSV dialect, resource subjects, and the `moduleEnergySystems`/`moduleMeasurementData`/`moduleDataTransformationSoftware` extensions. New `oep_skos_mapping_relations` option set backs the `isAbout`/`valueReference` SKOS mappingRelation questions. Fixed during the work: the generator had emitted a trailing-slash `…/oep/` attribute as parent (silently skipped by the RDMO import, orphaning 15 top-level attributes) and 40 question references without definitions — the live roundtrip test (`test_live_rdmo.py`) now passes with all 133 kit.edu questions attribute-bound.
- **Class selection in the pattern interviews (CF3-001-T02 follow-up):** class-name fields render as selectable lists fed by the spec's schemas — source fields list the SOURCE schema's classes, target fields the TARGET schema's (slot/mandatory counts in the labels); slot-level patterns list only the spec's DERIVED classes (their fragment lands inside an existing derivation). The target class is PRESELECTED when the spec already derives the chosen source class (marked "already derived" — applying to it is refused loudly); switching the source clears a stale preselect.
- **Pattern-driven edit screens (CF3-001-T02):** every Pattern Catalogue identifier has a defined interview (`pattern_interview.py`: required + optional inputs, per-pattern prompts) and the answers are emitted as a linkml-map spec fragment tagged with the pattern identifier (YAML comment + derivation description, provenance for the review-by-pattern view). The `PatternInterviewScreen` (from the picker, on the highlighted registry spec) previews the fragment — Reject keeps the spec untouched (undoable in the session), Save writes and re-validates loudly (file + reason; previous content restored on failure).
- Value-driven pattern inputs: `literal-to-node-promotion` collects the value→target lookup table; `default-injection` prefills schema-derived defaults from the target schema's mandatory attributes (`required: true`), and its defaults are validated against those slots.
- In-place answer validation against the spec's source/target schemas (referenced classes/slots must exist) — loud, never silent.

### Tests
- Preview tests extended for the full OEP field set: section title, the three new pages (Context & Coverage, Project Context, Energy Modules), 28 direct resource questions with the subject/timeseries nested sets, and the SKOS mappingRelation option resolution.
- 19 pure-logic tests (interviews for all 14 identifiers, table/lines parsing, schema-index + mandatory-slot derivation, fragment emission/insertion, apply round-trip with restore) + 6 headless TUI tests (field rendering, apply/reject/save flow, loud empty-apply, picker→interview wiring).

### Added
- **Zenodo Deposit Catalog covers the full documented deposit-metadata field set:** the questionary now asks, beyond the required fields, journal (title/volume/issue/pages), conference (title/acronym/dates/place/url/session/part), imprint (publisher/place/ISBN), part-of (title/pages), thesis (university + supervisors), subjects, locations (place/lat/lon), dates (start/end/type), method, references, notes and the prereserved DOI. Keywords became a repeatable collection question (one keyword per entry — multiple keywords no longer collapse into a single value during DOI drop-in); new optional `prereserve_doi` yes/no question on the Description page.
- `announce_verification` in `rdmo_questionary.roundtrip_crate`: folds a verified crate's `parity.json` into a `TransformationVerified` event and publishes it on the bus (best-effort, never raises) — the DDD-audit gap where the event was declared but never published.
- `crate-verify` publishes the announcement after writing `verification.json`; opt-in via the `KAFKA_BOOTSTRAP_SERVERS` environment variable.

### Changed
- **TUI: inline preview on the main screen.** The variant table now sits next to a live preview pane that shows the selected variant's structure (sections → pages → questionsets → questions, parsed from the source XML in a worker). It follows the table cursor; `p` still opens the full-screen preview. The status bar labels the full-screen view "full preview".
- The transformation board folds crate recipes through the `RoundTripRecord` value object (regimo-core), so the key convention is enforced before a record reaches the `Transformation` aggregate.
- `socket_wiring.DMP_TOPIC` is resolved from the notification registry (the SSOT for *what* is being moved) instead of being hardcoded.

### Tests
- Transformation-board coverage for the verification announcements (event folding, opt-in gating, failure tolerance).

## [0.4.3] - 2026-12-04

DDD refactoring merge (`refactor/ddd` → `main`, Phases 0–3) + Phase 1 language alignment.

### Changed
- **BREAKING (layout):** component directory `rdmo-questionary-tui` renamed to `rdmo-questionary`; distribution renamed to `rdmo-questionary`. Command convention: one distribution = one component = one command — the primary command is now `rdmo-questionary`, the TUI is the `tui` subcommand. The legacy `rdmo-questionary-tui` console command remains as a deprecated alias until the next release.
- DDD Phase 1 language alignment: exporter documentation and the Dublin-Core mapping notes now reference the canonical `madmp-edo.yaml` subset (`schema/ontology/Models/`) instead of `madmp-lightmodel.yaml`; the bus `schema_id` is `madmp-edo` (declared in regimo-core).

### Added
- ACL boundary guard (`test_acl_boundary.py`, 27 AST checks) keeping the RDMO Django ORM behind `rdmo_bridge.py`.
- Transformation board folding round-trip crate evidence into `Transformation` aggregates; crate verification persists `provenance/verification.json`.

## [0.4.2] - 2026-12-04

REL-004 patch cut `v0.4.2`: the round-trip RO-Crate workbench gets a composer, and schema discovery becomes CWD-independent.

### Added
- Choice-driven round-trip crate composer in the TUI (binding `n`): pick transformation, seed and destination (vault or custom path) by selection, with live preview, run, crate browser (`b`) and a copyable result (`c`, system clipboard with OSC52 fallback).
- Round-trip crates are zipped next to the crate directory; the CLI reports the zip path.

### Changed
- Transformation/seed discovery is anchored at the monorepo root (works from any CWD; `EDO_*` env extras preserved).
- Tests and mapping specs reference the canonical `schema/ontology/Models/madmp-edo.yaml`.

## [0.4.0] - 2026-12-03

R2 Admin & Export (REL-004): the transformation abstraction matures and the TUI becomes a full authoring and round-trip workbench.

### Added
- Transformation abstraction ([[CF2-012]]): abstract base plus the bespoke interpreter engine and the `LinkmlMapTransformation` (linkml-map) engine; packaged mapping fallback via `BespokeTransformation.from_bundled` (PR #5).
- Runtime engine selection and parametrisation — `transform-run` — and the headless evaluation harness — `transform-eval` ([[CF2-012]]-T03) (PR #5).
- Transformation registry with TUI and CLI exposure ([[FEAT-015]] / [[CF2-012]]-T01/T02) (PR #5).
- Full-document linkml adapter: generate and edit screens for transformations, with RO-Crate packaging of the mapping artefacts (PR #7).
- Round-trip RO-Crates ([[CF2-014]]): `execute_roundtrip` / `write_crate` / `read_crate` / `verify_crate` with the `roundtrip-crate` and `crate-verify` CLI commands, plus the `CrateBrowserScreen` in the TUI (app key `c`, verify `v`) (PR #7).

### Changed
- Type hygiene — pyright errors resolved with no behaviour change (PR #5).

## [0.2.1] - 2026-12-02

CF1-009 maDMP Restabbildung: gap-register decisions T01–T04 (tagged `v0.2.1`, PR #6).

### Changed
- maDMP Restabbildung aligned with the gap-register decisions T01–T04 ([[CF1-009]]).

## [0.2.0] - 2026-12-02

R1 Foundation (REL-003): the questionary toolchain plus the DOI drop-in.

### Added
- `rdmo-questionary-tui` package (src layout): Textual TUI and CLI to preview, add and remove RDMO questionary variants on a running RDMO instance (`list`, `preview`, `add`, `remove`, `tui`, `--rdmo-app`, `--dry-run`).
- Per-variant questionary definitions under `pigeon-questionary/<variant>/` with a standardised structure: `schema/` (XSD/JSON defining the publication schema), `xml/` (RDMO import artifacts), `rdmo_mapping.md` (mapping to the RDMO domain), `doi_mapping.yaml` (declarative DOI→attribute mapping per catalog). Variants: **OEP** (with Iron/Bronze questions), **KIT/RADAR** (mandatory RADAR publication fields), **Dublin-Core**, **Zenodo** (deposit metadata).
- DOI drop-in ([[FEAT-013]]): resolve a DOI, evaluate drop-in feasibility per installed catalog (verdict incl. the 0-writable rule), create the project and its answers from a declarative `doi_mapping.yaml`; wired into the TUI and CLI.
- Zenodo Deposit Catalog questionary asking the Zenodo deposit metadata.
- Live add→remove round-trip smoke tests (marker `live`); unit suite green with `pytest -m "not live"`.

### Changed
- Variant labels de-Pigeoned for users (Pigeon remains the internal project name).

## [0.1.0] - 2026-11-23

First release — the mapping-driven maDMP export plugin for RDMO.

### Added
- `rdmo-madmp-exporter` package (src layout): generic renderer driven by a bundled YAML mapping spec (`renderer.py`), mapping loader, structural validation, thin RDMO adapter (`rdmo.py`, lazy binding, PEP 562) installed into the RDMO instance as a one-line shim.
- maDMP export exposed over the RDMO HTTP API (`/api/v1/madmp/projects/{pk}/`) and as a project export button.
- Extract kinds beyond plain answers: `value_list` (checkbox joins), `items_list` (dash-list textareas), `generated:` (deterministic `dmp_id` urn:uuid minting), `fixed:`.
- Candidate-list contact fallback: the contact spec accepts several base attributes (`project/data_management`, then `project/coordination`) and uses the first that answers — projects created from a DOI carry a contact without data churn.
- `dmp/funding` export from the RDMO funder answers.
- Two-tier tests: mock tier (53 passed, no RDMO needed) and live tier (real RDMO in the loop, marker `live`).
