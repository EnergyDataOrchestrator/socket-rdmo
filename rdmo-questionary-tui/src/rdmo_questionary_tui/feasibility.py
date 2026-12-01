"""Feasibility evaluation of a DOI drop-in (FEAT-013 / CF1-015-T02).

Turns the mapped DOI plan into an explicit **verdict** before anything is
written to the instance.

Verdict rules (explicit, per [[CF1-015-T02-S02]]; documented deviation from
the card's example thresholds — see the card's activity log):

* **Not feasible (hard fail)** when
  - any entry resolves to ``no attribute`` — the mapping table is stale with
    respect to the instance's domain (nothing should be written from a stale
    map), or
  - an **option-bearing** entry (``option`` / ``option+text``) ends in
    ``option miss`` or ``no question in catalog`` — RDMO could not resolve the
    option like the interview would, so the stored value would be garbage, or
  - **no entry at all is writable** — a drop-in that would create an empty
    project is not a drop-in (CF1-015-T04-S03 live finding: the probe DOI
    whose intents are all unmappable produced a 0-value project).
* **Feasible with warnings** otherwise:
  - ``unmapped`` intents stay open (no fabricated answers — CF1-013),
  - a **text** entry with ``no question in catalog`` is *not* written by the
    drop-in (no question means no interview path) but stays a plain-text
    storable candidate — a warning, not a blocker,
  - the catalog's **mandatory** questions the plan leaves open are listed as
    ``mandatory_open`` — a warning, *not* a blocker: RDMO does not enforce
    completeness at project creation and the fields stay editable in the UI.

The evaluation is read-only: the ORM-side resolution runs as the
:func:`rdmo_questionary_tui.orm_ops.feasibility_script` payload; this module
parses the ``RESULT`` JSON and derives the verdict.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .rdmo_bridge import RdmoConnection, run_in_host

#: statuses emitted by the feasibility payload
UNMAPPED = "unmapped"
MAPPED = "mapped"
NO_ATTRIBUTE = "no attribute"
NO_QUESTION = "no question in catalog"
OPTION_MISS = "option miss"

#: option-bearing plan kinds (must resolve an option to be writable)
_OPTION_KINDS = ("option", "option+text")


@dataclass(frozen=True)
class EntryEvaluation:
    """Resolution outcome for one mapped plan entry."""

    intent: str
    kind: str
    attribute_uri: str
    status: str
    attribute_path: str = ""
    question_uri: str = ""
    value_type: str = ""
    is_collection: bool = False
    option_uri: str = ""
    option_text_resolved: str = ""
    expected_option: str = ""
    collection_index: int = 0
    in_dataset_set: bool = False

    @property
    def ok_for_writing(self) -> bool:
        """Whether the drop-in can write this entry via the interview path.

        Only fully resolved entries (``mapped``) qualify: an option the
        interview would not resolve or a text with no question in the catalog
        would end up as a value RDMO cannot present back in the interview.
        """
        return self.status == MAPPED


@dataclass(frozen=True)
class FeasibilityReport:
    """Result of the feasibility evaluation for one variant's catalog."""

    variant_key: str
    catalog_uri: str
    entries: tuple[EntryEvaluation, ...]
    mandatory_open: tuple[dict, ...] = field(default_factory=tuple)

    # -- verdict -------------------------------------------------------------
    @property
    def blockers(self) -> tuple[EntryEvaluation, ...]:
        """Entries that make the drop-in not feasible."""
        return tuple(
            e for e in self.entries
            if e.status == NO_ATTRIBUTE
            or (e.status in (OPTION_MISS, NO_QUESTION)
                and e.kind in _OPTION_KINDS)
        )

    @property
    def warnings(self) -> tuple[EntryEvaluation, ...]:
        """Entries that stay open but do not block the drop-in."""
        return tuple(
            e for e in self.entries
            if e.status == UNMAPPED
            or (e.status == NO_QUESTION and e.kind not in _OPTION_KINDS)
        )

    @property
    def feasible(self) -> bool:
        """Explicit verdict (rules in the module docstring)."""
        return not self.blockers and bool(self.writable)

    @property
    def writable(self) -> tuple[EntryEvaluation, ...]:
        return tuple(e for e in self.entries if e.ok_for_writing and e.attribute_uri)

    # -- rendering -----------------------------------------------------------
    def render(self) -> str:
        """Human-readable coverage report (CLI dry-run and TUI preview)."""
        lines = [
            f"Feasibility for catalog '{self.variant_key}' ({self.catalog_uri}):",
            f"  verdict: {'FEASIBLE' if self.feasible else 'NOT FEASIBLE'}"
            f" — {len(self.writable)} writable value(s)",
        ]
        if self.writable:
            lines.append("  writable values:")
            for e in self.writable:
                lines.append(f"    - [{e.intent}] {e.attribute_path or e.attribute_uri}")
        if self.blockers:
            lines.append("  blockers:")
            for e in self.blockers:
                lines.append(f"    - [{e.intent}] {e.status}"
                             + (f" (expected option '{e.expected_option}')"
                                if e.expected_option else ""))
        if self.warnings:
            lines.append("  stays open (no fabricated answers):")
            for e in self.warnings:
                lines.append(f"    - [{e.intent}] {e.status}")
        if self.mandatory_open:
            lines.append(f"  mandatory questions left open ({len(self.mandatory_open)}):")
            for m in self.mandatory_open:
                text = (m.get("text") or "").strip()
                lines.append(f"    - {m['attribute_uri']}"
                             + (f" — {text}" if text else ""))
        return "\n".join(lines)


def evaluate(conn: RdmoConnection, variant, mapped_entries) -> FeasibilityReport:
    """Run the feasibility payload and derive the verdict.

    ``mapped_entries`` are :class:`~rdmo_questionary_tui.doi_plan.MappedEntry`
    objects (as produced by :func:`doi_plan.map_plan`).
    """
    from . import orm_ops
    from .doi_plan import serialize_entries

    script = orm_ops.feasibility_script(variant, serialize_entries(mapped_entries))
    stdout = run_in_host(conn, "feasibility", script)
    return report_from_stdout(variant, stdout)


def report_from_stdout(variant, stdout: str) -> FeasibilityReport:
    """Parse the payload's ``RESULT`` line into a :class:`FeasibilityReport`."""
    import json

    payload = None
    for line in stdout.splitlines():
        if line.startswith("RESULT "):
            payload = json.loads(line[len("RESULT "):])
    if payload is None:
        raise ValueError("feasibility payload returned no RESULT line")

    entries = tuple(
        EntryEvaluation(
            intent=e["intent"],
            kind=e["kind"],
            attribute_uri=e["attribute_uri"],
            status=e["status"],
            attribute_path=e.get("attribute_path", ""),
            question_uri=e.get("question_uri", ""),
            value_type=e.get("value_type", ""),
            is_collection=e.get("is_collection", False),
            option_uri=e.get("option_uri", ""),
            option_text_resolved=e.get("option_text_resolved", ""),
            expected_option=e.get("expected", ""),
            collection_index=e.get("collection_index", 0),
            in_dataset_set=e.get("in_dataset_set", False),
        )
        for e in payload["entries"]
    )
    return FeasibilityReport(
        variant_key=variant.key,
        catalog_uri=payload.get("catalog_uri", ""),
        entries=entries,
        mandatory_open=tuple(payload.get("mandatory_open", [])),
    )
