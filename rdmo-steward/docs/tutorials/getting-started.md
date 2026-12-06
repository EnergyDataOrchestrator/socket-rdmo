# Tutorial: Getting Started with rdmo-steward

> **Learning goal:** You start the TUI against a running RDMO instance,
> check the install state, look at a questionnaire **before** installing
> it, install the OEP variant, verify the result in RDMO — and clean up
> again. Duration: about 10 minutes.
>
> **Prerequisites:** A running local RDMO instance under
> `infrastructure/Servers/rdmo-app` (with its `env/` virtualenv) and the
> package installed in the outer environment (see
> [Architecture](../explanation/architecture.md)). Admin access to the
> RDMO web interface for cross-checking.

---

## Step 1 — Check the instance and start the TUI

First check that the instance is found:

```sh
cd <repo-root>
rdmo-steward list
```

Expected output (roughly):

```
RDMO instance: <repo-root>/infrastructure/Servers/rdmo-app
- oep         Pigeon: OEP Catalog              INSTALLED | not installed
- kit         Pigeon: KIT Publication Catalog  …
- dublin-core Pigeon: Dublin-Core Catalog      …
```

If the instance is not found automatically, pass
`--rdmo-app infrastructure/Servers/rdmo-app` (details:
[CLI Reference](../reference/cli.md)).

Then start the interactive interface:

```sh
rdmo-steward tui
```

## Step 2 — Get to know the TUI

You see the variant list. The most important keys:

| Key | Action |
|---|---|
| `p` | **Preview** of the selected variant (reads only the XML sources) |
| `enter` | **install** the selected variant |
| `r` | **remove** the selected variant (with confirmation dialog) |
| `d` | drop a DOI into an installed catalog |
| `t` | transformation registry (linkml-map specs) |
| `s` | create the shared seed project (idempotent) |
| `x` | exporter management |
| `F5` | refresh the install state |
| `q` | quit |

The full key map of every screen: [TUI Reference](../reference/tui.md).

## Step 3 — Look before touching (Preview)

Press **`p`** on the `oep` variant. You get the structure
**Catalog → Sections → Pages → Questions → Attributes/Options**,
rendered from the XML sources — **without** touching anything in RDMO.
This lets you verify what will happen before the installation.

Leave the preview with `escape`.

## Step 4 — Install OEP

Select `oep` and press **`enter`**. The package imports the XML
artefacts in the fixed order
(`attributes → options → sections → catalog`) into the RDMO instance and
reports the result. With `F5` you refresh the install state — `oep`
should now appear as installed.

## Step 5 — Cross-check the result in RDMO

Open the RDMO web interface (e.g. `http://127.0.0.1:8000`) as admin:
under **Administration → Questionnaires** you now find the **OEP
Catalog** with its sections (Publication Target, Instrument
Identification, Dataset Description).

## Step 6 — Clean up (variant-exact removal)

Back in the TUI: `r` on `oep` → confirm with **Yes**. Removal is
**variant-exact**: it deletes exactly the artefacts of this variant and
never foreign data. Verify in RDMO that the catalog is gone.

---

## What you have learned

- `list` shows the state; the TUI is the interactive shell of the same
  machinery.
- **Preview before installation** — nothing happens unannounced.
- Installation follows a fixed import order; removal is variant-exact.

## Next steps

- Drop a DOI into an installed catalog: key `d` (command:
  [`drop-in` in the CLI Reference](../reference/cli.md)).
- Manage exporter plugins: key `x` or the `exporters` command.
- View transformations: key `t` or `transformations` — background:
  [Architecture](../explanation/architecture.md).
- Map a transformation by pattern: inside the transformations screen, `p`
  (pattern catalogue), `i` (inspector), `v` (schema preview).

> **Try it safely without an instance:** `rdmo-steward --dry-run …`
> shows what would happen without executing it (`tui --dry-run` uses a
> fake connection).
