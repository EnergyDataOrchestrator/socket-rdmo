# rdmo-questionary

**FEAT-010 — Support the Datasteward Adapting RDMO** (epic CF1, user story
CF1-014).  A [Textual](https://textual.textualize.io/) terminal UI + CLI for
adding, removing and previewing the EDO *questionary variants* on a running
RDMO instance.  It replaces the ad-hoc
`components/socket-rdmo/pigeon-questionary/scripts/*.py` scripts, which have been
removed.

It lets a datasteward:

- **list** the three questionaries and whether each is installed,
- **preview** a questionary's structure (sections → pages → questions →
  attributes/options) before it touches RDMO,
- **add** a questionary to RDMO (imports its XML in hard dependency order),
- **remove** a questionary from RDMO (scoped delete, never touches unrelated
  data),
- **generate the standard RDMO domain** (the pivot layer,
  `schema/domains/rdmo/rdmo.linkml.yaml`) from an RDMO attributes XML export
  (`domain convert`, plus an interactive tree/preview/save TUI via
  `domain tui`) — the merged former `rdmo-domain` tool.

## The RDMO domain pivot (`domain convert` / `domain tui`)

The `domain` subcommands realise the pivot layer of the EDO domain layering
(`schema/ontology/README.md`):

```
questionary (RDMO questions/attributes)
    → RDMO standard domain      ← these subcommands
    → maDMP (RDA DMP standard)
    → regimo (the EDO interlingua)
```

Mapping (RDMO attribute tree → LinkML, in
`rdmo_questionary/rdmo_attributes_to_linkml.py`):

* Every attribute **with children** becomes a LinkML **class**
  (`research_field` → `ResearchField`).
* Every **leaf** attribute becomes a **generic top-level slot** keyed by
  the attribute key; every class containing that leaf references the same
  slot via its `slots:` list — RDMO reuses keys such as `identifier`,
  `title` or `name` across contexts and they share one property
  definition (default range `string`); the slot description lists all
  contexts sharing it.
* A child attribute that itself has children becomes a **class-level
  attribute** with `range:` pointing at the child's class — the tree
  structure is preserved.
* Class names never collide: two branch attributes with the same key are
  disambiguated by parent-key qualification (`identifier` →
  `OrganizationIdentifier`); same-key top-level branches fall back to a
  name derived from the full RDMO path. Nothing fails that RDMO allows.

```sh
# regenerate the pivot schema from the repository's attributes export
rdmo-questionary domain convert schema/domains/rdmo/attributes.xml \
    -o schema/domains/rdmo/rdmo.linkml.yaml

# interactive: browse the attribute tree, preview the generated schema,
# save it (o = open, s = save, q = quit)
rdmo-questionary domain tui schema/domains/rdmo/attributes.xml
```

Both run in the outer env only — no RDMO instance needed.

## Documentation

Diátaxis-strukturierte Dokumentation (auf Deutsch): **[`docs/index.md`](docs/index.md)** —
Tutorial „Erste Schritte“, CLI-Referenz, Architektur-Erklärung.

## Questionaries

Each variant is **self-contained** in its own folder under
`components/socket-rdmo/pigeon-questionary/<key>/`, with a standardised
structure: `schema/` (the metadata schema the variant is developed for),
`xml/` (the importable artifacts, in dependency order) and `rdmo_mapping.md`
(how the questionary maps onto the RDMO domain).  “Pigeon” is the internal
project codename — the labels below are what a datasteward sees:

| key | folder | label (in TUI / RDMO) | distinction |
|-----|--------|-----------------------|-------------|
| `oep`        | `oep/`        | OEP Catalog              | full catalog incl. repeatable **Dataset Description** (OEP/maDMP) |
| `kit`        | `kit/`        | KIT Publication Catalog  | Publication + Instrument sections only (no Dataset Description) |
| `dublin-core`| `dublin-core/`| Dublin-Core Catalog      | grounded in the Dublin-Core schema (`simpledc20021212.xsd`) |

The import order is fixed (`attributes → options → sections → catalog`) and
must stay intact — RDMO resolves references while importing.

## Exporter plugins

The TUI/CLI manages the RDMO **export plugins** that live next door: every
`*-exporter` folder under `components/socket-rdmo/` (src layout, with a
`pyproject.toml`) is auto-detected — currently `madmp-exporter`.  How an
exporter registers itself in RDMO is declared in its `pyproject.toml`:

```toml
[tool.edo-exporter]
plugin_key    = "madmp"                                # PROJECT_EXPORTS key
label         = "maDMP Export Plugin"
plugin_class  = "rdmo_madmp_exporter.rdmo.MaDMPExport"
url_prefix    = "madmp"                                # api/v1/<prefix>/
```

`install` does an editable `uv pip install` into the instance env, appends a
marked `PROJECT_EXPORTS += …` block to `config/settings/local.py`, wires the
`api/v1/<prefix>/` include into `config/urls.py` and verifies the plugin
inside the instance; `remove` de-registers exactly those lines (the package
stays in the env).  Both are idempotent and derive the install state from the
config files — never from the running instance's database.  A running RDMO
server needs a reload/restart after either action.

## Two-environment architecture

The only environment with Django + the RDMO models is the **RDMO instance env**
(`infrastructure/Servers/rdmo-app/env`).  This package is the **outer half** of
that split (see `rdmo_bridge.py`):

1. the CLI/TUI (outer env) decides what to do and hands a **stdlib-only script**
   to `RdmoConnection.run_python`,
2. that script runs inside `rdmo_app/env/bin/python` with
   `DJANGO_SETTINGS_MODULE=config.settings`, does `django.setup()` and executes
   the ORM operation.

The exact payloads live in `rdmo_questionary/orm_ops.py`.  For tests the
bridge is dependency-injected with `FakeRdmoConnection` so no live RDMO is
needed.  Where the instance lives is resolved from the repo layout, overridable
via `EDO_RDMO_APP` or `--rdmo-app`.

## Install

From the package directory (`components/socket-rdmo/rdmo-questionary`):

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[test]"
source .venv/bin/activate
```

This installs the `rdmo-questionary` console command.

## Usage

```sh
# ---- interactive TUI -----------------------------------------------
rdmo-questionary tui
#   Enter  add selected variant
#   r      remove selected variant (confirm dialog)
#   p      preview selected variant
#   d      drop a DOI into an installed catalog
#   s      seed the shared test project (idempotent, by title)
#   x      exporter management — install/de-register detected
#          *-exporter plugins
#   F5     refresh installed state
#   q      quit

# ---- one-shot CLI ---------------------------------------------------
rdmo-questionary --rdmo-app infrastructure/Servers/rdmo-app list
rdmo-questionary preview oep           # render structure from XML
rdmo-questionary add oep               # import into RDMO
rdmo-questionary remove dublin-core    # scoped delete from RDMO
rdmo-questionary seed-project          # ensure the shared seed project
                                           # exists (idempotent, by title)

# manage the detected *-exporter plugins (madmp-exporter, and any future
# components/socket-rdmo/*-exporter with a [tool.edo-exporter] table):
rdmo-questionary exporters list
rdmo-questionary exporters install madmp-exporter
rdmo-questionary exporters remove madmp-exporter

# inspect without executing:
rdmo-questionary --dry-run add oep
```

## Tests

```sh
# unit / mock tests — no RDMO needed
.venv/bin/python -m pytest -m "not live"

# optional live smoke test (read-only: inspects installed state only) —
# uses the RDMO instance env python so Django is available:
../infrastructure/Servers/rdmo-app/env/bin/python -m pytest \
    tests/test_live_rdmo.py -m live
```

## Project links

- Feature: `projecting_spaces/EDO/Features/FEAT-010` (local repo, not tracked here)
- Story: CF1-014 · Branch: `feat/rdmo-questionary-tui`
