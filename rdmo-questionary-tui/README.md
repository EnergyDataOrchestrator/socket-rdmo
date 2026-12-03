# rdmo-questionary-tui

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
  data).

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

The exact payloads live in `rdmo_questionary_tui/orm_ops.py`.  For tests the
bridge is dependency-injected with `FakeRdmoConnection` so no live RDMO is
needed.  Where the instance lives is resolved from the repo layout, overridable
via `EDO_RDMO_APP` or `--rdmo-app`.

## Install

From the package directory (`components/socket-rdmo/rdmo-questionary-tui`):

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[test]"
source .venv/bin/activate
```

This installs the `rdmo-questionary-tui` console command.

## Usage

```sh
# ---- interactive TUI -----------------------------------------------
rdmo-questionary-tui tui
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
rdmo-questionary-tui --rdmo-app infrastructure/Servers/rdmo-app list
rdmo-questionary-tui preview oep           # render structure from XML
rdmo-questionary-tui add oep               # import into RDMO
rdmo-questionary-tui remove dublin-core    # scoped delete from RDMO
rdmo-questionary-tui seed-project          # ensure the shared seed project
                                           # exists (idempotent, by title)

# manage the detected *-exporter plugins (madmp-exporter, and any future
# components/socket-rdmo/*-exporter with a [tool.edo-exporter] table):
rdmo-questionary-tui exporters list
rdmo-questionary-tui exporters install madmp-exporter
rdmo-questionary-tui exporters remove madmp-exporter

# inspect without executing:
rdmo-questionary-tui --dry-run add oep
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
