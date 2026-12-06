# TUI Reference — `rdmo-steward tui`

All screens and their key bindings. `escape` always goes back; keys are
shown in the footer of each screen.

## Main screen (variant list)

| Key | Action |
|---|---|
| `enter` | **Add** — install the selected variant into RDMO |
| `r` | **Remove** — variant-exact delete of the selected variant (confirmation dialog) |
| `p` | **Preview** — render the selected variant's structure from its XML sources (read-only) |
| `d` | **Drop-in DOI** — fetch DataCite metadata, run the feasibility check and, on green light, create the project |
| `t` | **Transformations** — open the transformation registry |
| `s` | **Seed project** — ensure the shared seed project exists (idempotent, by title) |
| `x` | **Exporters** — manage the detected `*-exporter` plugins |
| `F5` | **Refresh** — re-scan the install state |
| `q` | **Quit** |

## Preview screen

Scrollable rendering of **Catalog → Sections → Pages → Questions →
Attributes/Options**, built off the UI thread. `escape` / `q` back.

## Transforms screen

The transformation registry: valid linkml-map specs and — loudly — every
broken one (`ERROR` + reason).

| Key | Action |
|---|---|
| `g` | **Generate draft** — scaffold a new spec from a schema pair (never overwrites) |
| `e` | **Edit spec** — editor that validates before writing; an invalid spec never reaches disk |
| `p` | **Pattern catalogue** — browse the mapping patterns |
| `i` | **Inspect patterns** — every mapping step of the selected spec with its pattern provenance |
| `v` | **Preview schemas** — source schema (left) · target schema (right) · mapping steps (below) |

## Inspector screen (from `i`)

Review-by-pattern view of one spec's mapping steps.

| Key | Action |
|---|---|
| `1` | filter category 1 — Entity/Class patterns |
| `2` | filter category 2 — Property patterns |
| `3` | filter category 3 — Guard patterns |
| `4` | filter category 4 — Structural patterns |
| `u` | show **untagged** steps only (legacy drift cannot hide) |
| `a` | show all steps |
| `r` | **Re-edit** the selected step |
| `t` | **Tag** the selected step with a pattern |

## Transformation preview screen (from `v`)

Read-only side-by-side view: source schema outline (left), target
schema outline (right), the spec's class/slot derivation steps with
pattern provenance (below). A broken spec fails loudly in the steps pane
instead of half-rendering the schemas. `escape` back.

## Pattern interview (apply pattern)

Asks the pattern's questions (e.g. source/target class for a direct
class mapping — with selectable class lists, preselected when the
transformation already exists) and writes the corresponding linkml-map
fragment into the spec. `escape` cancels without writing.

## Exporters screen (from `x`)

| Key | Action |
|---|---|
| `enter` | **Install** the selected exporter into the RDMO instance |
| `r` | **Remove** — de-register the selected exporter (confirmation dialog) |
| `F5` | **Refresh** — re-scan the install state |

Both actions are idempotent and derive the state from the instance's
config files. **A running RDMO server needs a reload/restart afterwards.**

## Drop-in DOI screen (from `d`)

Enter a DOI, pick the target catalog, check the feasibility report and
create the project. The result report and the project XML export path
are shown in place.

## Confirmation dialog

`y` = Yes, `n` / `escape` = No.
