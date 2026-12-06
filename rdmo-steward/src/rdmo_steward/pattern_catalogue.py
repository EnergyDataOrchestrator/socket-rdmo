"""Pattern Catalogue as structured data (CF3-001-T01-S01).

The fourteen mapping patterns of ``schema/transformations/patterns.md``
(§ *Pattern Catalogue (Identifiers used by the interactive CLI)*) are the
decision vocabulary the mapping TUI guides the data steward with
([[CF3-001-mapping-procedure]]). This module is the catalogue's *source of
truth in code*: it parses the markdown table (plus the per-pattern notes)
loudly — a drifted or malformed catalogue is an error, never a silent
default — and exposes it as :class:`PatternSpec` records.

The markdown stays the authored document (the TUI must show what the data
steward reads); a sync test pins the two together
(``tests/test_pattern_catalogue.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: Relative location of the authored catalogue inside the monorepo.
PATTERNS_DOC = Path("schema/transformations") / "patterns.md"

#: The catalogue's heading (the table below it is the catalogue).
CATALOGUE_HEADING = "Pattern Catalogue (Identifiers used by the interactive CLI)"

#: The four pattern categories of the catalogue, in document order.
CATEGORIES: tuple[str, ...] = (
    "Entity/Class-Level",
    "Property-Level",
    "Conditional / Guard-Based",
    "Structural Reconstruction",
)


class PatternCatalogueError(ValueError):
    """Raised for a malformed or drifted Pattern Catalogue."""


@dataclass(frozen=True)
class PatternSpec:
    """One catalogue pattern: identifier, human name, category, guidance."""

    identifier: str          # e.g. "literal-to-node-promotion"
    name: str                # e.g. "Literal-to-Node Promotion (Value-Driven Selection)"
    category: str            # one of :data:`CATEGORIES`
    note: str = ""           # per-pattern guidance from the notes section


def _monorepo_root() -> Path | None:
    """The monorepo root (the dir containing schema/transformations), found
    by walking up from this file — CWD-independent, like the transformation
    registry's discovery."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "schema" / "transformations").is_dir():
            return parent
    return None


def default_patterns_path() -> Path:
    """Path of the authored catalogue, anchored at the monorepo root when
    the CWD-relative location does not exist (TUI may start anywhere)."""
    if PATTERNS_DOC.is_file():
        return PATTERNS_DOC
    anchor = _monorepo_root()
    if anchor is not None:
        return anchor / PATTERNS_DOC
    return PATTERNS_DOC


def parse_catalogue(markdown: str) -> list[PatternSpec]:
    """Parse the catalogue table (and the notes section) out of the markdown.

    Loud: no catalogue heading, malformed table rows, unknown categories,
    duplicate identifiers or unknown note targets are
    :class:`PatternCatalogueError` — the TUI never renders a silently
    truncated catalogue.
    """
    lines = markdown.splitlines()

    heading_at = None
    for i, line in enumerate(lines):
        if line.strip() == f"## {CATALOGUE_HEADING}":
            heading_at = i
            break
    if heading_at is None:
        raise PatternCatalogueError(
            f"pattern catalogue heading not found: '## {CATALOGUE_HEADING}'")

    # the table directly under the heading
    patterns: list[PatternSpec] = []
    seen: set[str] = set()
    row = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*$")
    table_started = False
    for line in lines[heading_at + 1:]:
        stripped = line.strip()
        if stripped.startswith("| `"):
            match = row.match(stripped)
            if match is None:
                raise PatternCatalogueError(
                    f"malformed catalogue row: {line!r}")
            identifier, name, category = match.groups()
            if identifier in seen:
                raise PatternCatalogueError(
                    f"duplicate pattern identifier: {identifier!r}")
            if category not in CATEGORIES:
                raise PatternCatalogueError(
                    f"unknown category {category!r} for {identifier!r} "
                    f"(expected one of {list(CATEGORIES)})")
            seen.add(identifier)
            patterns.append(PatternSpec(
                identifier=identifier, name=name, category=category))
            table_started = True
        elif table_started and not stripped.startswith("|"):
            break  # table ended

    if not table_started:
        raise PatternCatalogueError("catalogue table not found under the heading")

    # the notes section: bullets of the form ``* **`identifier`** — text``
    notes = _parse_notes(lines, heading_at)
    by_id = {p.identifier: p for p in patterns}
    for identifier, note_text in notes.items():
        if identifier not in by_id:
            raise PatternCatalogueError(
                f"note for unknown pattern identifier: {identifier!r}")
        base = by_id[identifier]
        by_id[identifier] = PatternSpec(
            identifier=identifier,
            name=base.name,
            category=base.category,
            note=note_text,
        )

    return [by_id[p.identifier] for p in patterns]


def _parse_notes(lines: list[str], heading_at: int) -> dict[str, str]:
    """Per-pattern notes: ``* **`identifier`** — text`` bullets after the
    catalogue table (the 'Notes on the two value-driven patterns' block)."""
    notes: dict[str, str] = {}
    note = re.compile(r"^\*\s*\*\*`([^`]+)`\*\*\s*—\s*(.+)$")
    for line in lines[heading_at + 1:]:
        if line.strip().startswith("## "):
            break  # next section — notes are over
        match = note.match(line.strip())
        if match:
            notes[match.group(1)] = match.group(2).strip()
    return notes


def load_catalogue(path: Path | None = None) -> list[PatternSpec]:
    """Load the catalogue from the authored markdown (default: the canonical
    ``schema/transformations/patterns.md``)."""
    file = path if path is not None else default_patterns_path()
    try:
        markdown = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise PatternCatalogueError(
            f"pattern catalogue not readable at {file}: {exc}") from exc
    return parse_catalogue(markdown)


def by_category(patterns: list[PatternSpec]) -> dict[str, list[PatternSpec]]:
    """Group the catalogue by its four categories (document order)."""
    grouped: dict[str, list[PatternSpec]] = {
        category: [] for category in CATEGORIES}
    for pattern in patterns:
        grouped[pattern.category].append(pattern)
    return grouped
