# rdmo-steward — Documentation

This package is the data-curation tool of the EDO project: a
[Textual](https://textual.textualize.io/) terminal UI **and** a CLI for
managing the EDO questionnaire variants (OEP, KIT, Dublin-Core), the
`*-exporter` plugins and the transformations on a running RDMO instance —
plus the RDMO→LinkML domain pivot (`model convert` / `model tui`).

The documentation follows the [Diátaxis framework](https://diataxis.fr/) —
four document types for four reading intents:

| I want to … | Document | Type |
|---|---|---|
| **learn** the tool from scratch | [Getting Started (Tutorial)](tutorials/getting-started.md) | Tutorial |
| **solve a specific problem** (questionnaire / exporter / project / transformation) | How-to guides *(follow — not yet written)* | How-to |
| **look up** commands, flags, keys | [CLI Reference](reference/cli.md) · [TUI Reference](reference/tui.md) | Reference |
| **understand** how the package is built and why | [Architecture](explanation/architecture.md) | Explanation |

## Quick start

```sh
# from the repository root, in the outer environment:
rdmo-steward tui          # interactive TUI
rdmo-steward --help       # all commands
rdmo-steward list         # variants + install state
```

## Current state of this documentation

**Starter set** (this state): index · Getting-Started tutorial ·
CLI reference · TUI reference · architecture explanation.

**Planned:** how-to guides (managing questionnaires, installing
exporters, running/evaluating transformations, creating projects via
DOI).
