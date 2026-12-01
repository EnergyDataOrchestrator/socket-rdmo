"""Project creation for the DOI drop-in (FEAT-013 / CF1-015-T04).

The write half of the drop-in: turns an already-**feasible**
:class:`~rdmo_questionary_tui.dropin.DropinResult` into a real RDMO project
on the selected catalog.  The heavy lifting runs as the
:func:`rdmo_questionary_tui.orm_ops.creation_script` payload inside the
instance env (transaction, owner membership, values with the interview's set
semantics, XML export); this module only assembles the payload from the
feasibility verdict and parses the ``RESULT`` line back.

Only the ``mapped`` entries of the feasibility report are written (no
fabricated answers — CF1-013); unmapped entries stay open in the project and
can be filled in the RDMO interview.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import orm_ops
from .dropin import DropinResult
from .rdmo_bridge import RdmoConnection, run_in_host

_RESULT_MARKER = "RESULT "

#: text kinds whose payload[0] is stored as the value text
_TEXT_KINDS = ("text", "boolean")


@dataclass(frozen=True)
class CreationResult:
    """What the instance reported after the creation payload ran."""

    project_id: int
    title: str
    catalog_uri: str
    values: int
    set_values: int
    xml_path: str
    skipped: tuple[tuple[str, str], ...] = ()

    def render(self) -> str:
        """Human-readable summary for CLI output and TUI notifications."""
        lines = [
            f"Created project #{self.project_id} '{self.title}' "
            f"on '{self.catalog_uri}': "
            f"{self.values} value(s), {self.set_values} set value(s)",
        ]
        if self.skipped:
            lines.append("  skipped entries:")
            for intent, reason in self.skipped:
                lines.append(f"    - [{intent}] {reason}")
        lines.append(f"  XML export: {self.xml_path}")
        return "\n".join(lines)


def default_xml_out(doi: str, variant_key: str) -> Path:
    """Default XML export path: ``infrastructure/fixtures/rdmo/…``.

    ``doi-<doi with / replaced>.<variant>.project.xml`` next to the proven
    standard-questionary export.  Falls back to the current directory when
    the repo layout is not present (e.g. the package is used stand-alone).
    """
    repo_root = Path(__file__).resolve().parents[5]
    base = repo_root / "infrastructure" / "fixtures" / "rdmo"
    if not base.is_dir():
        base = Path.cwd()
    slug = doi.replace("/", "-")
    return base / f"doi-{slug}.{variant_key}.project.xml"


def creation_entries(result: DropinResult) -> list[dict]:
    """Writable entries for the creation payload, keyed to the verdict.

    Zips the ``mapped`` evaluations of :attr:`DropinResult.report` with the
    mapped plan entries (same ``(intent, collection_index)`` — the keyword
    intent repeats with an index per keyword).  ``text`` is ``payload[0]``
    for text/boolean kinds and ``payload[1]`` for ``option+text`` (the option
    itself travels as the resolved ``option_uri`` from the feasibility
    payload); options carry no text (as in the proven ``doi_project`` flow).
    """
    mapped = {(m.entry.intent, m.entry.collection_index): m
              for m in result.mapped}
    entries: list[dict] = []
    for e in result.report.writable:
        m = mapped.get((e.intent, e.collection_index))
        if m is None:  # pragma: no cover — verdict and plan share the source
            continue
        payload = list(m.entry.payload)
        text = ""
        if e.kind in _TEXT_KINDS and payload:
            text = payload[0]
        elif e.kind == "option+text" and len(payload) > 1:
            text = payload[1]
        entries.append({
            "intent": e.intent,
            "kind": e.kind,
            "question_uri": e.question_uri,
            "attribute_uri": e.attribute_uri,
            "option_uri": e.option_uri,
            "collection_index": e.collection_index,
            "text": text,
        })
    return entries


def creation_payload(
    result: DropinResult,
    *,
    owner: str = "admin",
    force: bool = False,
    xml_out: Path | None = None,
) -> dict:
    """JSON-able payload for :func:`orm_ops.creation_script`."""
    return {
        "catalog_uri": result.variant.catalog_uris[0],
        "owner": owner,
        "title": result.meta.get("title") or result.doi,
        "description": result.meta.get("abstract") or "",
        "force": bool(force),
        "xml_out": str(xml_out or default_xml_out(
            result.doi, result.variant.key)),
        "entries": creation_entries(result),
    }


def parse_creation(stdout: str) -> CreationResult:
    """Parse the creation payload's ``RESULT`` line."""
    import json

    for line in stdout.splitlines():
        if line.startswith(_RESULT_MARKER):
            data = json.loads(line[len(_RESULT_MARKER):])
            return CreationResult(
                project_id=data["project_id"],
                title=data["title"],
                catalog_uri=data["catalog_uri"],
                values=data["values"],
                set_values=data["set_values"],
                xml_path=data["xml_out"],
                skipped=tuple(tuple(s) for s in data.get("skipped", [])),
            )
    raise ValueError("creation payload returned no RESULT line")


def create_project(
    conn: RdmoConnection,
    result: DropinResult,
    *,
    owner: str = "admin",
    force: bool = False,
    xml_out: Path | None = None,
) -> CreationResult:
    """Create the RDMO project for an already-feasible drop-in evaluation.

    Guard failures inside the instance (duplicate title, unknown owner,
    missing catalog) surface as :class:`RuntimeError` via the bridge —
    the caller decides how to present them (CLI exit code / TUI notify).
    """
    payload = creation_payload(result, owner=owner, force=force,
                               xml_out=xml_out)
    script = orm_ops.creation_script(payload)
    stdout = run_in_host(conn, "create", script)
    return parse_creation(stdout)
