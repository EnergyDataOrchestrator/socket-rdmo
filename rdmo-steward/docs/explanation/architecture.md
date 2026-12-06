# Architecture — how rdmo-steward is built and why

This document explains the **decisions** behind the package: the
two-environment bridge, the registry convention, the principle of loud
errors, the two-engine world of transformations, and the RDMO→LinkML
domain pivot.

## The basic problem: two separate Python worlds

RDMO is Django. The RDMO models (`rdmo.projects.*`, questionnaires,
options, …) exist **only** inside the environment of the RDMO instance
(`infrastructure/Servers/rdmo-app/env`). The TUI package deliberately
lives **outside** that environment — in the "outer" environment of the
repository. Direct ORM imports would be impossible there (or would blow
up the package's dependency world).

The solution is a **two-phase bridge** (`rdmo_bridge.py`):

```
┌─ outer environment ────────────────────────────────┐
│ CLI / TUI                                          │
│   decides WHAT and builds a stdlib-only script     │
└──────────────────────┬─────────────────────────────┘
                       │ RdmoConnection.run_python(script)
                       ▼
┌─ RDMO instance environment ────────────────────────┐
│ rdmo_app/env/bin/python                            │
│   DJANGO_SETTINGS_MODULE=config.settings           │
│   django.setup() → ORM operation → result on       │
│   stdout (structured)                              │
└────────────────────────────────────────────────────┘
```

The exact child-process payloads live in `orm_ops.py`. Two consequences:

1. **Testability by injection:** `FakeRdmoConnection` replaces the
   connection per call — the entire logic is unit-testable without a
   running RDMO.
2. **One instance location, many tools:** the instance is resolved from
   the repository layout (`EDO_RDMO_APP` →
   `infrastructure/Servers/rdmo-app` → …) and can be overridden with
   `--rdmo-app`. The same pattern is used by `edo_infra`.

## Questionnaire variants: self-contained folders, fixed order

Each variant (`oep`, `kit`, `dublin-core`, `zenodo`) lives in its own folder
under `schema/source_models/pigeon/variants/<key>/` (the declarative source layer;
this package only carries the install/remove **code**) with a uniform
structure: `schema/` (the metadata schema the questionnaire was built
for), `xml/` (the importable artefacts) and `rdmo_mapping.md` (the
mapping onto the RDMO domain). "Pigeon" is the internal project codename
— users only see the labels (OEP Catalog, KIT Publication Catalog,
Dublin-Core Catalog, Zenodo Deposit Catalog).

Import follows the fixed order `attributes → options → sections →
catalog`, because RDMO resolves references at import time. Removal is
**variant-exact**: it deletes exactly the artefacts of that variant —
never foreign data. Together this makes the variants interchangeable and
the operations idempotent.

## Exporter plugins: convention instead of configuration

Every `*-exporter` folder under `components/socket-rdmo/` (src layout
with `pyproject.toml`) is discovered automatically. How an exporter
registers itself in RDMO it declares **itself** in its `pyproject.toml`
(`[tool.edo-exporter]`: `plugin_key`, `label`, `plugin_class`,
`url_prefix`). The TUI/CLI code knows no exporter in detail — it only
executes the declared steps (editable install into the instance
environment, marked blocks in `config/settings/local.py` and
`config/urls.py`, verification inside the instance). The install state is
derived from the **configuration files**, never from the running
instance — this keeps `install`/`remove` idempotent.

## Transformations: registry convention instead of a registry database

Since FEAT-015 the EDO paradigm applies: every transformation is
**fully described by a linkml-map specification**; the executing engines
are generic drivers. A new transformation is "installed" by placing a
folder into the canonical tree structure — without any code change:

```
schema/transformations/
  <source>__to__<target>/
    map.linkml-map.yaml     # THE specification — all mapping logic
    README.md               # provenance: cards, engine, verification
```

The registry (`transform_registry.py`) discovers specs **by
convention**: valid specs become `TransformSpec` records; anything that
looks like a spec but does not validate is reported **loudly** as a
`SpecError` (file + reason). Nothing is silently skipped.

The current canonical tree carries the declarative layering of the
domain (`schema/ontology/README.md`): pigeon (the canonical
questionnaire) → RDMO standard domain → machine-actionable DMP → the
regimo interlingua:

- `pigeon__to__rdmo` (reserved)
- `pigeon__to__madmp`
- `madmp__to__regimo`

The former `answers__to__madmp` harness was retired in the schema
restructure — its bespoke-mapping knowledge did not live in linkml /
linkml-map files and therefore had no place in the declarative tree.

### Declarative transformations, generic engines

All mapping intelligence lives in the specs
(`schema/transformations/`, paradigm FEAT-015); the executing engines
are *generic drivers* — they read whatever map they are given and need
no code change when a source, target or mapping is added. The former
dual-engine harness (bespoke answers→maDMP vs. linkml-map, with
`transform-run` / `transform-eval` / round-trip RO-Crates) was retired
with the bespoke `answers__to__madmp` spec: its knowledge now belongs
inside the declarative maps of the chain
pigeon → RDMO → maDMP → regimo. The in-RDMO **maDMP exporter**
(`madmp-exporter`) remains the rendering side inside the RDMO
instance.

### Generate + Edit + Map in the TUI

The transformations screen (`t`) lists the registry; `g` scaffolds a draft
from a schema pair (`transform_scaffold.py` — starter derivation,
provenance README, never overwrites); `e` opens an editor that
validates **before writing** on save: an invalid spec never reaches the
disk — the content is restored on failed validation and the reason is
reported loudly.

Since CF3-001 the screen is also the entry point into the
data-steward's mapping procedure:

- `p` opens the **pattern catalogue** (`pattern_catalogue.py`,
  `schema/transformations/patterns.md`) and `i` the **inspector**,
  which lists every mapping step of a spec with its pattern provenance
  — untagged steps are surfaced loudly, so legacy drift cannot hide.
- From the inspector or the catalogue, `apply pattern` runs the
  **pattern interview** (`pattern_interview.py`), which asks the
  steward the pattern's questions and emits the corresponding
  linkml-map fragment.
- `v` opens the **transformation preview**
  (`PreviewTransformationScreen`): the source schema outline on the
  left, the target schema outline on the right, the spec's derivation
  steps below — all three documents built off the UI thread in a
  worker.

## The RDMO→LinkML domain pivot

`model convert` (and its TUI, `model tui`) turns the upstream RDMO
attribute export (`schema/rdmo_model/attributes.xml`) into a LinkML
schema (`rdmo.linkml.yaml`). The pivot is deliberately **not flat**:
attribute keys that repeat across the RDMO tree (e.g. `identifier`,
`name`, `title`) become **generic slots** shared by many classes, so
different classes can carry the same property name without collisions.
Class-name collisions are resolved by qualifying with the parent key.
The result is the LinkML face of the RDMO standard domain that the
`pigeon__to__rdmo` transformation targets.

## The overarching principle: loud errors

Errors are never silently swallowed: non-existent registry roots,
broken specs, failed scaffolds, rejected saves — everything appears with
file + reason directly in the interface. This is deliberately opposite
to "best effort silently" scripts and is the precondition for curators
being able to understand the state at any time.

## Test strategy

- **Unit/mock tests** (`pytest -m "not live"`): over 350 tests, entirely
  without RDMO — thanks to `FakeRdmoConnection` and headless Textual
  tests (`run_test`). A known, deliberate subset still exercises the
  retired bespoke maDMP machinery and awaits removal.
- **Live smoke** (optional, read-only): runs inside the instance
  environment, checks only the install state.
