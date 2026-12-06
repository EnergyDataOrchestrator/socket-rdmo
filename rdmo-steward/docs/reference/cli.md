# CLI Reference — `rdmo-steward`

All commands at a glance. Global options go before the subcommand:

```sh
rdmo-steward [global options] <command> [arguments]
```

## Global options

| Option | Effect |
|---|---|
| `--version` | print the package version |
| `--rdmo-app <path>` | path to the RDMO instance (default: auto-detection, see `EDO_RDMO_APP`) |
| `--dry-run` | only show/evaluate, never execute (fake connection; never writes) |

## Commands

### list
Show the variants with install state. Requires the instance environment
(reads state, changes nothing).

### add &lt;variant&gt;…
Import one or more variants into RDMO — in the fixed order
`attributes → options → sections → catalog`. Variant keys: `oep`, `kit`,
`dublin-core`.

### remove &lt;variant&gt;…
Remove variant(s) from RDMO — **variant-exact** (deletes only the
artefacts of this variant).

### preview [variant]
Render the structure from the XML sources (Catalog → Sections → Pages →
Questions → Attributes/Options). Without an argument: all variants.
Read-only, no RDMO instance needed.

### drop-in [doi]
Drop a DOI into an installed catalog: fetch DataCite metadata,
**feasibility check** (is the drop-in feasible for this catalog?) and,
on a green light, project creation. Exit codes: 0 = created/feasible,
2 = not feasible, 1 = fetch/mapping/instance errors.

| Option | Effect |
|---|---|
| `doi` | the DOI (default: the project's default DOI) |
| `--catalog <key>` | target catalog (default: first installed; required with `--dry-run`) |
| `--doi-json <path>` | cached DataCite JSON (offline mode) |
| `--owner <name>` | project owner (default: `admin`) |
| `--force` | create the project even when its title already exists |
| `--xml-out <path>` | where to write the project XML export (default: `infrastructure/fixtures/rdmo/doi-<doi>.<variant>.project.xml`) |

With `--dry-run` **only** the feasibility is evaluated, never a project
created.

### transformations [-r root]…
List the linkml-map transformation specs the registry finds in the
declared roots. Read-only, **no RDMO instance needed**.

- `-r/--root <folder>` — additional scan root (repeatable; default:
  `schema/transformations` plus `EDO_TRANSFORMATIONS_ROOTS`).
- Broken specs appear loudly as `ERROR` lines (file + reason) — never
  silently.

### seed-project [--xml path] [--title text] [--owner name]
Ensure the shared seed project exists (idempotent, located by title);
the `--owner` receives the owner membership.

### exporters &lt;list|install|remove&gt; [key]
Manage the auto-detected `*-exporter` plugins (currently
`madmp-exporter`). `install`/`remove` require the key, e.g.:

```sh
rdmo-steward exporters list
rdmo-steward exporters install madmp-exporter
rdmo-steward exporters remove madmp-exporter
```

Both actions are idempotent and derive the state from the configuration
files (`config/settings/local.py`, `config/urls.py`) — never from the
running instance. **A running RDMO server needs a reload/restart
afterwards.**

### tui
Start the interactive [Textual](https://textual.textualize.io/)
interface (key map: [TUI Reference](tui.md)). With `--dry-run` against a
fake connection.

### model convert [input] [-o output] [--id id] [--name name]
Turn an RDMO attributes XML export into the LinkML schema of the
**standard RDMO domain** (pivot model, `schema/rdmo_model/`). No RDMO
instance needed. Exit codes: 1 = conversion error, 2 = input unreadable.

| Option | Effect |
|---|---|
| `input` | attributes XML export (default: `schema/rdmo_model/attributes.xml`) |
| `-o/--output <path>` | output path (default: `rdmo.linkml.yaml` next to the input) |
| `--id <uri>` | schema id (default: `https://w3id.org/edo/domains/rdmo`) |
| `--name <name>` | schema name (default: `rdmo-schema`) |

Attributes with children become classes; leaf attributes become
**generic top-level slots** shared by all classes with the same key
(see `rdmo_steward/rdmo_attributes_to_linkml.py` and the project
README).

### model tui [input] [-o output]
Interactive attribute-tree browser (Textual): tree on the left,
generated schema on the right, `o` open, `s` save, `q` quit.

## Environment variables

| Variable | Effect |
|---|---|
| `EDO_RDMO_APP` | override for the auto-detected RDMO instance |
| `EDO_TRANSFORMATIONS_ROOTS` | additional registry roots (`os.pathsep`-separated) |
| `EDO_SCHEMA_DIRS` | additional folders for schema discovery in the generate dialog (`os.pathsep`-separated) |
