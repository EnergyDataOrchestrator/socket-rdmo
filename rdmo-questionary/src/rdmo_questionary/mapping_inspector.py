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

    for line in lines[start:]:
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if not stripped:
            continue

        if stripped.startswith("#"):
            match = TAG_RE.match(stripped)
            if match:
                pending_tag = match.group(1)
            continue

        if indent == 0:
            break  # end of the class_derivations block

        key_match = _KEY_LINE.match(stripped)
        key = key_match.group(1) if key_match else None
        value = key_match.group(2).strip().strip('"').strip("'") \
            if key_match else ""

        if indent <= _CLASS_INDENT:  # a class derivation key
            flush()
            cls = _Acc(path=key or "", kind="class", tag=pending_tag)
            in_slots = False
            desc_of = None
        elif indent <= 4 and cls is not None and key is not None \
                and desc_of is None:  # class body key
            if key == "slot_derivations":
                in_slots = True
            elif key == "populated_from" and not in_slots:
                cls.source = value or None
            elif key == "description":
                cls.inline = value
                desc_of = cls if not value else None
        elif indent <= _SLOT_INDENT and in_slots and cls is not None \
                and key is not None and desc_of is None:  # slot key
            slot = _Acc(path=f"{cls.path}.{key}", kind="slot",
                        tag=pending_tag, cls_path=cls.path, slot=key)
            slots.append(slot)
            desc_of = None
        elif desc_of is not None:  # description block text
            desc_of.block.append(stripped)
        elif indent >= 8 and slot is not None and key is not None:
            # slot body key (expr / populated_from / description / other)
            if key in ("expr", "populated_from") and slot.source is None:
                slot.source = value or None
            elif key == "description":
                slot.inline = value
                desc_of = slot if not value else None
        # anything else (nested maps under class bodies etc.) is ignored —
        # the inspector reports steps, not a full YAML re-parse
        pending_tag = None

    flush()
    return steps


def _description_tag(description: str) -> str | None:
    match = TAG_RE.search(description)
    return match.group(1) if match else None


class _Acc:
    """Accumulator for one derivation (class or slot) while walking lines."""

    def __init__(self, path: str, kind: str, tag: str | None,
                 cls_path: str | None = None, slot: str | None = None):
        self.path = path
        self.kind = kind
        self.tag = tag
        self.cls_path = cls_path or path
        self.slot = slot
        self.source: str | None = None
        self.inline = ""
        self.block: list[str] = []

    def finish(self) -> MappingStep:
        description = self.inline or " ".join(self.block).strip()
        tag = self.tag or _description_tag(description)
        return MappingStep(
            path=self.path, kind=self.kind, target_class=self.cls_path,
            slot_name=self.slot, source=self.source, pattern=tag,
            description=description)
