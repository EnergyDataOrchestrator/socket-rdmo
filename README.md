# socket-rdmo

The **RDMO-facing components** of the EDO/Regimo ecosystem — everything that
connects the Energy Data Orchestrator to **RDMO** (Research Data Management
Organiser). Each subfolder is its own package with its own README:

| folder | what it is |
|---|---|
| [`rdmo-questionary/`](rdmo-questionary/) | The **datasteward tool** (FEAT-010 / card CF1-014): Textual TUI + CLI to manage the EDO questionary variants on a running RDMO instance — list/add/remove/preview, DOI drop-in with feasibility check, exporter-plugin management, seed project. Also hosts the linkml-map **transformation registry + engines** (FEAT-015), the **round-trip RO-Crates** (FEAT-018) and the generation of the **standard RDMO domain** pivot schema (`rdmo-questionary domain convert|tui`). Diátaxis docs: `rdmo-questionary/docs/`. |
| [`madmp-exporter/`](madmp-exporter/) | The mapping-driven **maDMP export plugin for RDMO**: renders a project (including snapshots) as a machine-actionable DMP (RDA common standard shape) straight from the answers. Design principle: *intelligence in YAML, generic driver* — all catalog intelligence lives in a declarative mapping spec. |
| [`pigeon-questionary/`](pigeon-questionary/) | The **questionary variants themselves** (OEP, KIT Publication, Dublin-Core, Zenodo; "Pigeon" is the internal codename): per variant a `schema/`, the importable `xml/` artifacts in fixed dependency order (`attributes → options → sections → catalog`) and the `rdmo_mapping.md` that documents the mapping onto the RDMO domain. |

## Role in the EDO pipeline

1. The variants in `pigeon-questionary/` are installed into RDMO **via**
   `rdmo-questionary` (TUI/CLI, or `edo-infra install-pigeon-questionary`).
2. Answers flow back out as a **maDMP** through `madmp-exporter` (inside
   RDMO) and the declarative transformations under
   `<edo>/schema/transformations/` (outer env, linkml-map).
3. The **standard RDMO domain** pivot schema lives at
   `<edo>/schema/domains/rdmo/rdmo.linkml.yaml`, generated from an RDMO
   attributes export by `rdmo-questionary domain convert` — the first rung
   of the layering questionary → RDMO → maDMP → regimo (see
   `<edo>/schema/ontology/README.md`).

Verification events (round-trip crates) are announced on the EDO databus
when `KAFKA_BOOTSTRAP_SERVERS` is configured — otherwise every CLI command
stays a pure offline tool.

## Tests

Each package carries its own suite (`uv run pytest -q` from the package
folder, or from the EDO root's shared workspace env). Live tests against a
real RDMO instance are marked `live` and auto-skip without one.
