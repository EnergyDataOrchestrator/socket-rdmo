"""DOI drop-in orchestration shared by CLI and TUI (FEAT-013 / CF1-015-T03).

The drop-in is staged across two tasks: this module wires the **read-only
feasibility phase** (fetch DataCite record → build the intent plan → map it to
the selected catalog → evaluate against the live instance), while the write
phase (project creation, values, owner, XML export) is CF1-015-T04 — both UX
surfaces (`cli.add-project`, `tui.DropinScreen`) call into this module and will
gain the creation call without changes once T04 lands.

Everything here runs in the *outer* env; the only instance contact is the
read-only feasibility payload (:func:`feasibility.evaluate`).  No DB writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import orm_ops
from .doi_plan import (
    DEFAULT_DOI,
    MappedEntry,
    build_value_plan,
    describe_plan,
    extract_metadata,
    fetch_doi_metadata,
    map_plan,
)
from .feasibility import FeasibilityReport, evaluate
from .rdmo_bridge import RdmoConnection, run_in_host
from .variants import QuestionaryVariant, all_variants

#: exit codes for ``rdmo-questionary-tui add-project`` (CF1-015-T03-S01)
EXIT_OK = 0
EXIT_ERROR = 1            # fetch / mapping / instance errors
EXIT_NOT_FEASIBLE = 2     # evaluation ran, verdict: NOT FEASIBLE

_RESULT_MARKER = "RESULT "


@dataclass(frozen=True)
class DropinResult:
    """Everything the UX surfaces need after the read-only feasibility phase."""

    doi: str
    variant: QuestionaryVariant
    meta: dict
    mapped: tuple[MappedEntry, ...]
    report: FeasibilityReport

    @property
    def feasible(self) -> bool:
        return self.report.feasible

    def render(self) -> str:
        """Plan + coverage report for CLI output and the TUI preview."""
        return describe_plan(self.meta, list(self.mapped)) + "\n\n" \
            + self.report.render()


def parse_inspect(stdout: str) -> dict:
    """Extract the per-variant installed-state dict from an inspect stdout."""
    for line in stdout.splitlines():
        if line.startswith(_RESULT_MARKER):
            import json

            return json.loads(line[len(_RESULT_MARKER):])
    return {}


def installed_variants(conn: RdmoConnection) -> list[QuestionaryVariant]:
    """Variants whose *own* catalog is installed on the instance.

    Sections are shared across variants, so — as in ``list`` — only the
    catalog's presence counts.  One read-only inspect payload per variant.
    """
    installed: list[QuestionaryVariant] = []
    for variant in all_variants():
        stdout = run_in_host(conn, "inspect", orm_ops.inspect_script(variant))
        if parse_inspect(stdout).get("catalogs"):
            installed.append(variant)
    return installed


def first_installed_variant(conn: RdmoConnection) -> QuestionaryVariant | None:
    """The first installed variant (stable order), or ``None``."""
    installed = installed_variants(conn)
    return installed[0] if installed else None


def resolve_catalog(conn: RdmoConnection, catalog_key: str | None) -> QuestionaryVariant:
    """Resolve the target catalog: ``--catalog`` or the first installed one.

    Raises ``RuntimeError`` when nothing is installed and no catalog was given
    — the drop-in needs an installed catalog to drop into.
    """
    from .variants import get_variant

    if catalog_key:
        return get_variant(catalog_key)
    installed = installed_variants(conn)
    if not installed:
        raise RuntimeError(
            "no installed catalog found — run 'rdmo-questionary-tui add "
            "<variant>' first or pass --catalog explicitly")
    print(f"No --catalog given — using the first installed catalog: "
          f"{installed[0].key} ({installed[0].label})")
    others = [v.key for v in installed[1:]]
    if others:
        print(f"Other installed catalogs: {', '.join(others)}")
    return installed[0]


def run_feasibility(
    conn: RdmoConnection,
    doi: str,
    variant: QuestionaryVariant,
    doi_json: str | Path | None = None,
) -> DropinResult:
    """Read-only drop-in evaluation for ``doi`` against ``variant``'s catalog.

    Fetches the DataCite record (or the cached ``doi_json``), builds the
    intent plan, maps it to the catalog and evaluates the mapping against the
    live instance via the read-only feasibility payload.  Never writes.
    """
    payload = fetch_doi_metadata(doi, doi_json)
    meta = extract_metadata(payload)
    mapped = map_plan(build_value_plan(meta), variant)
    report = evaluate(conn, variant, mapped)
    return DropinResult(
        doi=doi, variant=variant, meta=meta,
        mapped=tuple(mapped), report=report)
