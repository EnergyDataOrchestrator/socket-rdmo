"""Mapping inspector: steps + pattern provenance (CF3-001-T03-S01).

Review-by-pattern ([[CF3-001-T03]]) starts with seeing an existing mapping as
the catalogue patterns it applies. This module parses a linkml-map
TransformationSpecification *text* into :class:`MappingStep` records — one
per class derivation and per slot derivation — and extracts each step's
pattern provenance.

Provenance comes from the two tags :func:`pattern_interview.emit_fragment`
writes (CF3-001-T02-S02): the ``# pattern:<identifier>`` YAML comment line
directly above the derivation key, or (after a YAML round-trip, which drops
comments) the ``pattern:<identifier>`` occurrence inside the derivation's
description. Steps with neither are ``pattern=None`` — the *legacy* case the
inspector must surface loudly (no silent drift, CF2-012 rule).

Line-based on purpose: the emitted fragments are authored text, and the
inspector must see the comments a YAML round-trip would erase.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: provenance tag as written by ``emit_fragment`` (comment or description)
TAG_RE = re.compile(r"#\s*pattern:([A-Za-z0-9_-]+)")

#: the two indents ``emit_fragment`` writes tags at (class / slot key lines)
_CLASS_INDENT = 2
_SLOT_INDENT = 6

_KEY_LINE = re.compile(r"^([A-Za-z][\w-]*):(.*)$")


class MappingInspectorError(ValueError):
    """Raised for a spec the inspector cannot walk (loud, never silent)."""


@dataclass(frozen=True)
class MappingStep:
    """One transformation step: a class or slot derivation of the spec."""

    #: dotted path, e.g. ``Project`` or ``Project.title``
    path: str
    #: ``"class"`` or ``"slot"``
    kind: str
    #: the target class the derivation lives in (``path`` for class steps)
    target_class: str
    #: ``None`` for class steps
    slot_name: str | None
    #: ``populated_from`` (class steps) or the ``expr``/``populated_from``
    #: value (slot steps) — first line only, for the overview
    source: str | None
    #: catalogue identifier from the provenance tag, ``None`` = untagged
    pattern: str | None
    #: the derivation's description (inline value or accumulated block)
    description: str
    #: class steps only: does the derivation carry ``slot_derivations``?
    has_slots: bool = False


def inspect_spec(spec_text: str) -> list[MappingStep]:
    """Parse the ``class_derivations`` block of a spec into steps.

    Loud: a spec without a ``class_derivations`` mapping is
    :class:`MappingInspectorError` — the inspector never reports an empty
    mapping for a spec it simply failed to read.
    """
    lines = spec_text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.rstrip() == "class_derivations:":
            start = i + 1
            break
        if re.match(r"^class_derivations:\s*{}\s*$", line):
            return []  # flow-style empty mapping
    if start is None:
        raise MappingInspectorError(
            "no 'class_derivations:' block found — is this a linkml-map "
            "transformation specification?")

    steps: list[MappingStep] = []
    cls: _Acc | None = None
    slots: list[_Acc] = []
    slot: _Acc | None = None
    in_slots = False
    pending_tag: str | None = None
    tag_line: int | None = None  # line index of the pending provenance comment
    desc_of: _Acc | None = None  # accumulator collecting a >- description

    def flush() -> None:
        nonlocal cls, slots, slot
        if cls is not None:
            steps.append(cls.finish())
        for pending in slots:
            steps.append(pending.finish())
        cls = None
        slots = []
        slot = None

    for line_no, line in enumerate(lines[start:], start):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if not stripped:
            continue

        if stripped.startswith("#"):
            match = TAG_RE.match(stripped)
            if match:
                pending_tag = match.group(1)
                tag_line = line_no
            continue

        if indent == 0:
            if cls is not None:
                cls.end = line_no
            if slot is not None:
                slot.end = line_no
            break  # end of the class_derivations block

        key_match = _KEY_LINE.match(stripped)
        key = key_match.group(1) if key_match else None
        raw_value = key_match.group(2).strip() if key_match else ""
        value = raw_value.strip('"').strip("'")

        if indent <= _CLASS_INDENT:  # a class derivation key
            if cls is not None:
                cls.end = line_no
            if slot is not None:
                slot.end = line_no
            flush()
            cls = _Acc(path=key or "", kind="class", tag=pending_tag,
                       start=tag_line if tag_line is not None else line_no)
            in_slots = False
            desc_of = None
        elif indent <= 4 and cls is not None and key is not None \
                and desc_of is None:  # class body key
            if key == "slot_derivations":
                in_slots = True
                cls.has_slots = True
            elif key == "populated_from" and not in_slots:
                cls.source = value or None
            elif key == "description":
                cls.inline = value
                desc_of = cls if not value else None
        elif indent <= _SLOT_INDENT and in_slots and cls is not None \
                and key is not None and desc_of is None:  # slot key
            if slot is not None:
                slot.end = line_no
            slot = _Acc(path=f"{cls.path}.{key}", kind="slot",
                        tag=pending_tag, cls_path=cls.path, slot=key,
                        start=tag_line if tag_line is not None else line_no)
            slots.append(slot)
            desc_of = None
        elif desc_of is not None:  # description block text
            desc_of.block.append(stripped)
        elif indent >= 8 and slot is not None and key is not None:
            # slot body key (expr / populated_from / description / other);
            # the raw value keeps quotes — a quoted literal is NOT a bare
            # identifier, and the prefill must not mistake it for one
            if key in ("expr", "populated_from") and slot.source is None:
                slot.source = raw_value or None
            elif key == "description":
                slot.inline = value
                desc_of = slot if not value else None
        # anything else (nested maps under class bodies etc.) is ignored —
        # the inspector reports steps, not a full YAML re-parse
        pending_tag = None
        tag_line = None

    if cls is not None:
        cls.end = len(lines)
    if slot is not None:
        slot.end = len(lines)
    flush()
    return steps


def _description_tag(description: str) -> str | None:
    match = TAG_RE.search(description)
    return match.group(1) if match else None


def step_span(spec_text: str, path: str) -> tuple[int, int]:
    """The line span (start inclusive, end exclusive) of one step's
    derivation block, provenance comment included.

    Loud: an unknown step path is :class:`MappingInspectorError` — a stale
    step is never silently ignored.
    """
    lines = spec_text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.rstrip() == "class_derivations:":
            start = i + 1
            break
    if start is None:
        raise MappingInspectorError(
            "no 'class_derivations:' block found — is this a linkml-map "
            "transformation specification?")
    for step_path, span_start, span_end in \
            _walk_spans(lines[start:], start):
        if step_path == path:
            return span_start, span_end
    raise MappingInspectorError(
        f"no derivation {path!r} in the spec's class_derivations")


def _walk_spans(lines: list[str], offset: int) -> list[tuple[str, int, int]]:
    """``(path, start, end)`` per derivation, mirroring :func:`inspect_spec`
    boundary rules (a block ends where the next key of its level begins).
    """
    spans: list[tuple[str, int, int]] = []
    open_cls: tuple[str, int] | None = None   # (path, start)
    open_slot: tuple[str, int] | None = None
    in_slots = False
    comment_line: int | None = None  # last comment seen (index in `lines`)

    def close_slot(end: int) -> None:
        nonlocal open_slot
        if open_slot is not None:
            spans.append((open_slot[0], open_slot[1], end))
            open_slot = None

    def close_cls(end: int) -> None:
        nonlocal open_cls
        close_slot(end)
        if open_cls is not None:
            spans.append((open_cls[0], open_cls[1], end))
            open_cls = None

    for i, line in enumerate(lines):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if not stripped:
            continue
        if stripped.startswith("#"):
            comment_line = i
            continue
        if indent == 0:
            close_cls(offset + i)
            break
        key = stripped.split(":", 1)[0].strip()
        # a provenance comment directly above the key belongs to the block
        block_start = i
        if comment_line is not None and comment_line == i - 1:
            block_start = comment_line
        comment_line = None
        start = offset + block_start
        if indent <= 2:
            close_cls(offset + i)
            open_cls = (key, start)
            in_slots = False
        elif indent <= 4:
            if key == "slot_derivations":
                in_slots = True
            elif not in_slots:
                pass  # populated_from / description / other class body keys
        elif indent <= 6 and in_slots:
            close_slot(offset + i)
            open_slot = (f"{open_cls[0]}.{key}" if open_cls else key, start)
    close_cls(offset + len(lines))
    return spans


def replace_step(spec_text: str, step: MappingStep, yaml_block: str) -> str:
    """Replace one step's derivation block with a newly emitted fragment.

    Loud: an unknown step path is :class:`MappingInspectorError`. The block
    boundaries follow :func:`inspect_spec`'s walk, so the replaced text is
    exactly what the inspector displayed.
    """
    start, end = step_span(spec_text, step.path)
    lines = spec_text.splitlines()
    lines[start:end] = yaml_block.splitlines()
    return "\n".join(lines) + "\n"


def tag_step(spec_text: str, step: MappingStep, identifier: str) -> str:
    """Assign a pattern identifier to an untagged step: insert the provenance
    comment directly above the derivation key (no semantic change — the
    initial-tagging run for legacy specs, CF3-001-T03-S02).

    Loud: a step that already carries a tag, or an unknown path, is
    :class:`MappingInspectorError`.
    """
    if step.pattern is not None:
        raise MappingInspectorError(
            f"step {step.path!r} is already tagged with {step.pattern!r} — "
            "re-edit it via its pattern interview instead")
    start, _ = step_span(spec_text, step.path)
    lines = spec_text.splitlines()
    indent = "  " if step.kind == "class" else "      "
    lines.insert(start, f"{indent}# pattern:{identifier}")
    return "\n".join(lines) + "\n"


def prefill_answers(step: MappingStep) -> dict[str, str]:
    """Answers for a pattern interview, derived from an existing step
    (CF3-001-T03-S02): what the spec records is pre-filled; the steward
    only confirms or corrects it."""
    prefill: dict[str, str] = {"target_class": step.target_class}
    if step.slot_name:
        prefill["target_slot"] = step.slot_name
        # a bare identifier expr is the populated source slot; expressions
        # (operators, access chains) are left to the steward
        if step.source and re.fullmatch(r"[A-Za-z_][\w.-]*", step.source):
            prefill["source_slot"] = step.source
    elif step.source:
        prefill["source_class"] = step.source
    return prefill


class _Acc:
    """Accumulator for one derivation (class or slot) while walking lines."""

    def __init__(self, path: str, kind: str, tag: str | None,
                 cls_path: str | None = None, slot: str | None = None,
                 start: int = 0):
        self.path = path
        self.kind = kind
        self.tag = tag
        self.cls_path = cls_path or path
        self.slot = slot
        self.start = start   # first line of the block (incl. tag comment)
        self.end = 0         # exclusive; set at the next boundary
        self.source: str | None = None
        self.inline = ""
        self.block: list[str] = []
        self.has_slots = False

    def finish(self) -> MappingStep:
        description = self.inline or " ".join(self.block).strip()
        tag = self.tag or _description_tag(description)
        return MappingStep(
            path=self.path, kind=self.kind, target_class=self.cls_path,
            slot_name=self.slot, source=self.source, pattern=tag,
            description=description, has_slots=self.has_slots)
