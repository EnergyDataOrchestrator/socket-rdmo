"""Per-pattern interviews + pattern→spec-fragment emission (CF3-001-T02).

The editing core of the mapping TUI ([[CF3-001-mapping-procedure]]): every
Pattern Catalogue identifier (CF3-001-T01) has a defined *interview* —
exactly the inputs the pattern needs — and the answers are emitted as a
linkml-map spec fragment at the right place in the mapping file, tagged with
the pattern identifier (provenance for the review-by-pattern view,
CF3-001-T03).

Everything here is TUI-agnostic pure logic (house pattern, cf.
``transform_scaffold``) so it is testable headless and reusable by CLIs.

Loud, never silent (CF2-012 rule):

* an unknown pattern identifier, malformed answer tables, missing required
  inputs and schema-incompatible answers raise
  :class:`PatternInterviewError`;
* :func:`apply_pattern` re-validates the written spec through the registry's
  grammar-aware :func:`validate_spec` and RESTORES the previous content when
  validation fails — an invalid spec never survives a pattern application.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .mapping_inspector import (
    MappingInspectorError,
    MappingStep,
    replace_step,
    tag_step,
)
from .transform_scaffold import SpecValidation, validate_spec


class PatternInterviewError(ValueError):
    """A pattern interview precondition failed (loud, nothing written)."""


# ----------------------------------------------------------------------
# interview definitions (pattern -> required inputs)
# ----------------------------------------------------------------------

#: field kinds: ``text`` single-line, ``lines`` one value per line,
#: ``table`` ``key -> value`` pairs (the value-driven patterns' special input)
TEXT = "text"
LINES = "lines"
TABLE = "table"


@dataclass(frozen=True)
class InterviewField:
    """One question the pattern's interview asks."""

    #: answer key (the emitted fragment consumes these)
    key: str
    #: human label shown in the interview
    label: str
    #: required inputs must be non-empty (loud otherwise)
    required: bool = False
    #: :data:`TEXT` / :data:`LINES` / :data:`TABLE`
    kind: str = TEXT
    #: placeholder / guidance shown under the question
    hint: str = ""


@dataclass(frozen=True)
class Interview:
    """The defined interview for one catalogue pattern."""

    identifier: str
    prompt: str
    fields: tuple[InterviewField, ...]
    #: ``True`` -> the fragment DERIVES ``target_class`` (class-level);
    #: ``False`` -> the fragment lands in an EXISTING class derivation as a
    #: slot derivation on ``target_slot`` (property/conditional-level)
    class_level: bool = False

    def field(self, key: str) -> InterviewField:
        for f in self.fields:
            if f.key == key:
                return f
        raise PatternInterviewError(
            f"interview {self.identifier!r} has no field {key!r}")


def _interviews() -> dict[str, Interview]:
    def f(key: str, label: str, required: bool = False, kind: str = TEXT,
          hint: str = "") -> InterviewField:
        return InterviewField(key=key, label=label, required=required,
                              kind=kind, hint=hint)

    return {
        "direct-class-mapping": Interview(
            "direct-class-mapping",
            "Map one source class 1:1 onto one target class.",
            (f("source_class", "Source class", True,
               hint="class name in the source schema"),
             f("target_class", "Target class", True,
               hint="class name in the target schema")),
            class_level=True),
        "class-specialisation": Interview(
            "class-specialisation",
            "Split a source class by a discriminator value.",
            (f("source_class", "Source class", True),
             f("target_class", "Target class (specialisation)", True),
             f("discriminator_slot", "Discriminator slot", True),
             f("discriminator_value", "Discriminator value", True)),
            class_level=True),
        "class-generalisation": Interview(
            "class-generalisation",
            "Merge several source classes into one target class.",
            (f("source_classes", "Source classes (one per line)", True,
               LINES, "at least two class names"),
             f("target_class", "Target class", True)),
            class_level=True),
        "direct-property-mapping": Interview(
            "direct-property-mapping",
            "Carry a source slot's value over to a target slot.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot", True))),
        "literal-transformation": Interview(
            "literal-transformation",
            "Cast / transform a literal before it lands in the target slot.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot", True),
             f("expression", "Transformation expression", True,
               hint="e.g. value.upper() or datetime.date.fromisoformat(value)"))),
        "inverse-property-mapping": Interview(
            "inverse-property-mapping",
            "Map a property along its inverse.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot", True),
             f("inverse_slot", "Inverse slot", True))),
        "literal-to-node-promotion": Interview(
            "literal-to-node-promotion",
            "Use a literal as a lookup key to SELECT the target — the "
            "interview collects the value→target lookup table.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot (the lookup key)", True),
             f("target_slot", "Target slot", True),
             f("lookup", "Value→target lookup table", True, TABLE,
               hint="one mapping per line: <value> -> <target>"))),
        "type-conditional": Interview(
            "type-conditional",
            "Map differently depending on the literal's type.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot", True),
             f("type_condition", "Type condition", True,
               hint="e.g. value starts with http (URI)"),
             f("then_expr", "Then expression", True))),
        "value-conditional": Interview(
            "value-conditional",
            "Map differently depending on the literal's value.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot", True),
             f("when_value", "When value", True),
             f("then_expr", "Then expression", True))),
        "existence-conditional": Interview(
            "existence-conditional",
            "Only map when the source value exists (guard), else fall back.",
            (f("target_class", "Target class", True),
             f("source_slot", "Source slot (guarded)", True),
             f("target_slot", "Target slot", True),
             f("fallback", "Fallback when absent (optional)"))),
        "flattening": Interview(
            "flattening",
            "Unnest a structure along a path into the target class.",
            (f("source_class", "Source class", True),
             f("target_class", "Target class", True),
             f("path", "Structural path (dotted)", True,
               hint="e.g. funding.funder.name")),
            class_level=True),
        "nesting": Interview(
            "nesting",
            "Aggregate fields into a new node class.",
            (f("source_class", "Source class", True),
             f("node_class", "Node class to derive", True),
             f("source_slot", "Source slot", True),
             f("target_slot", "Target slot on the node", True)),
            class_level=True),
        "reification": Interview(
            "reification",
            "Turn an association into its own association class.",
            (f("source_class", "Source class", True),
             f("association_class", "Association class to derive", True),
             f("subject_slot", "Subject slot", True),
             f("object_slot", "Object slot", True)),
            class_level=True),
        "default-injection": Interview(
            "default-injection",
            "Complete mandatory target attributes (required: true, i.e. "
            "minCount ≥ 1) the source lacks with schema-compliant defaults.",
            (f("source_class", "Source class", True),
             f("target_class", "Target class", True),
             f("defaults", "Defaults (slot -> default; optional — "
                           "prefilled from the target schema's mandatory "
                           "attributes)", False, TABLE,
               hint="one default per line: <slot> -> <default value>")),
            class_level=True),
    }


INTERVIEWS: dict[str, Interview] = _interviews()

#: the two value-driven patterns of the catalogue notes
LOOKUP_PATTERN = "literal-to-node-promotion"
DEFAULTS_PATTERN = "default-injection"


def interview_for(identifier: str) -> Interview:
    """The defined interview for a catalogue identifier (loud on unknown)."""
    interview = INTERVIEWS.get(identifier)
    if interview is None:
        raise PatternInterviewError(
            f"no interview defined for pattern {identifier!r} — every "
            "catalogue identifier needs one (CF3-001-T02-S01)")
    return interview


# ----------------------------------------------------------------------
# answer parsing + in-place validation
# ----------------------------------------------------------------------

_TABLE_ROW = re.compile(r"^(?P<key>.+?)\s*->\s*(?P<value>.+)$")


def parse_table(text: str, what: str) -> dict[str, str]:
    """Parse a ``key -> value`` table (one pair per line, loud on drift)."""
    table: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _TABLE_ROW.match(stripped)
        if match is None:
            raise PatternInterviewError(
                f"{what}: malformed line {line!r} — expected '<key> -> "
                "<value>'")
        key, value = match.group("key").strip(), match.group("value").strip()
        if not key or not value:
            raise PatternInterviewError(
                f"{what}: malformed line {line!r} — empty key or value")
        if key in table:
            raise PatternInterviewError(
                f"{what}: duplicate key {key!r}")
        table[key] = value
    return table


def parse_lines(text: str, what: str, *, minimum: int = 1) -> list[str]:
    """Parse one value per line (loud when fewer than ``minimum``)."""
    values = [stripped for stripped in
              (line.strip() for line in text.splitlines()) if stripped]
    if len(values) < minimum:
        raise PatternInterviewError(
            f"{what}: expected at least {minimum} lines, got {len(values)}")
    return values


def validate_answers(interview: Interview, answers: dict[str, str],
                     *, source_schema: Path | None = None,
                     target_schema: Path | None = None) -> list[str]:
    """In-place validation of the collected answers (returns loud reasons).

    Always: required inputs non-empty + format checks (lookup tables, line
    lists). When schema paths are given, the referenced classes/slots must
    EXIST in them and — for ``default-injection`` — every default must hit a
    MANDATORY target attribute (``required: true``, the LinkML rendering of
    minCount ≥ 1).
    """
    errors: list[str] = []
    for field_ in interview.fields:
        value = (answers.get(field_.key) or "").strip()
        if field_.required and not value:
            errors.append(f"missing required input: {field_.label} "
                          f"({field_.key})")
            continue
        if not value:
            continue
        try:
            if field_.kind == TABLE:
                parse_table(value, field_.label)
            elif field_.kind == LINES:
                parse_lines(value, field_.label,
                            minimum=2 if field_.key == "source_classes" else 1)
        except PatternInterviewError as exc:
            errors.append(str(exc))

    if source_schema is not None:
        errors.extend(_schema_checks(interview, answers, source_schema,
                                     target=False))
    if target_schema is not None:
        errors.extend(_schema_checks(interview, answers, target_schema,
                                     target=True))
    return errors


def _schema_checks(interview: Interview, answers: dict[str, str],
                   schema_path: Path, *, target: bool) -> list[str]:
    """Existence checks of the interview's class/slot answers against one
    schema; for ``default-injection`` also the mandatory-attribute check."""
    prefix = "target" if target else "source"
    try:
        index = index_schema(schema_path)
    except (OSError, ValueError) as exc:
        return [f"{prefix} schema unreadable ({schema_path}): {exc}"]

    errors: list[str] = []
    if not target and "source_class" in answers:
        _check_class(index, answers["source_class"], "source_class", errors)
    if not target and "source_classes" in answers:
        for name in parse_lines(answers["source_classes"], "source classes"):
            _check_class(index, name, "source_classes", errors)
    if not target and "source_slot" in answers:
        _check_slot(index, answers["source_slot"], "source_slot", errors)
    if target and "target_class" in answers:
        _check_class(index, answers["target_class"], "target_class", errors)
    if target and "node_class" in answers:
        _check_class(index, answers["node_class"], "node_class", errors)
    if target and "association_class" in answers:
        _check_class(index, answers["association_class"], "association_class",
                     errors)
    if target and "target_slot" in answers:
        _check_slot(index, answers["target_slot"], "target_slot", errors)
    if target and interview.identifier == DEFAULTS_PATTERN \
            and answers.get("defaults", "").strip():
        mandatory = index.mandatory.get(answers["target_class"].strip(), set())
        for slot in parse_table(answers["defaults"], "defaults"):
            if slot not in mandatory:
                errors.append(
                    f"defaults: slot {slot!r} is not a mandatory attribute of "
                    f"{answers['target_class'].strip()} (required: true in "
                    f"{schema_path.name}) — default-injection only completes "
                    "minCount ≥ 1 attributes")
    return errors


def _check_class(index: "SchemaIndex", name: str, key: str,
                 errors: list[str]) -> None:
    name = name.strip()
    if name and name not in index.classes:
        errors.append(f"{key}: class {name!r} not declared in the schema "
                      f"(declared: {sorted(index.classes)})")


def _check_slot(index: "SchemaIndex", name: str, key: str,
                errors: list[str]) -> None:
    name = name.strip()
    if name and name not in index.slots:
        errors.append(f"{key}: slot {name!r} not declared in the schema "
                      f"(declared: {sorted(index.slots)})")


# ----------------------------------------------------------------------
# schema index (target-driven defaults, existence checks)
# ----------------------------------------------------------------------

@dataclass
class SchemaIndex:
    """What the interviews need to know about one LinkML schema."""

    #: declared class names
    classes: set[str] = field(default_factory=set)
    #: every slot/attribute name (top-level slots, class slots, attributes)
    slots: set[str] = field(default_factory=set)
    #: class -> its MANDATORY slots (``required: true`` / minCount ≥ 1)
    mandatory: dict[str, set[str]] = field(default_factory=dict)
    #: class -> number of declared slots/attributes (selection-list info)
    slot_counts: dict[str, int] = field(default_factory=dict)


def index_schema(schema_path: Path) -> SchemaIndex:
    """Index one LinkML schema file (loud on unreadable / non-mapping)."""
    import yaml

    data = yaml.safe_load(Path(schema_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("schema must be a YAML mapping")
    index = SchemaIndex()
    top_slots = data.get("slots") or {}
    top_required = {name for name, spec in top_slots.items()
                    if isinstance(spec, dict) and spec.get("required")}

    classes = data.get("classes") or {}
    for class_name, spec in classes.items():
        if not isinstance(spec, dict):
            continue
        index.classes.add(str(class_name))
        mandatory: set[str] = set()
        attributes = spec.get("attributes") or {}
        for attr_name, attr_spec in attributes.items():
            index.slots.add(str(attr_name))
            if isinstance(attr_spec, dict) and attr_spec.get("required"):
                mandatory.add(str(attr_name))
        for slot_name in spec.get("slots") or []:
            index.slots.add(str(slot_name))
            if str(slot_name) in top_required:
                mandatory.add(str(slot_name))
        for usage_name, usage_spec in (spec.get("slot_usage") or {}).items():
            index.slots.add(str(usage_name))
            if isinstance(usage_spec, dict) and usage_spec.get("required"):
                mandatory.add(str(usage_name))
        index.slot_counts[str(class_name)] = (
            len(attributes) + len(spec.get("slots") or [])
            + len(spec.get("slot_usage") or {}))
        if mandatory:
            index.mandatory[str(class_name)] = mandatory
    return index


def mandatory_slots(schema_path: Path, class_name: str) -> list[str]:
    """The mandatory (``required: true``, i.e. minCount ≥ 1) attributes of a
    target class — the slots ``default-injection`` completes."""
    index = index_schema(schema_path)
    return sorted(index.mandatory.get(class_name, set()))


def derive_defaults(schema_path: Path, class_name: str) -> dict[str, str]:
    """Schema-derived defaults for a target class' mandatory attributes.

    Values are TODO placeholders the steward confirms in the interview —
    the SCHEMA decides WHICH slots need a default, not the steward's memory.
    """
    return {slot: "TODO: schema-mandated default"
            for slot in mandatory_slots(schema_path, class_name)}


# ----------------------------------------------------------------------
# class selection (selectable lists instead of typing names)
# ----------------------------------------------------------------------

#: which schema side a class-name field selects from
CLASS_FIELD_SIDE: dict[str, str] = {
    "source_class": "source",
    "target_class": "target",
    "node_class": "target",
    "association_class": "target",
}


def derived_classes(spec_text: str) -> dict[str, str | None]:
    """The spec's class_derivations: class name -> ``populated_from``
    (None when unset). Loud on a non-mapping spec; an empty/absent
    class_derivations block is simply no derivations."""
    import yaml

    data = yaml.safe_load(spec_text)
    if not isinstance(data, dict):
        raise PatternInterviewError("spec must be a YAML mapping")
    derivations = data.get("class_derivations")
    if not isinstance(derivations, dict):
        return {}
    derived: dict[str, str | None] = {}
    for name, spec in derivations.items():
        populated = spec.get("populated_from") \
            if isinstance(spec, dict) else None
        derived[str(name)] = str(populated) if populated else None
    return derived


def class_options(index: SchemaIndex, *, side: str,
                  derived: Mapping[str, str | None],
                  class_level: bool) -> list[tuple[str, str]]:
    """The selectable class options ``(id, label)`` for one schema side,
    with the available information in the label:

    * class-level targets: every class of the TARGET schema (slot/mandatory
      counts), already-derived ones marked — selecting them is loud at
      apply time ("edit the existing derivation instead");
    * slot-level targets: the spec's DERIVED classes only (a slot fragment
      lands inside an existing derivation), labelled with their
      ``populated_from``;
    * source side: every class of the SOURCE schema.
    """
    if side == "target" and not class_level:
        return [(name, f"{name}  (populated_from: {populated or '?'})")
                for name, populated in sorted(derived.items())]
    options: list[tuple[str, str]] = []
    for name in sorted(index.classes):
        count = index.slot_counts.get(name, 0)
        mandatory = len(index.mandatory.get(name, set()))
        label = f"{name} — {count} slot{'s' if count != 1 else ''}"
        if mandatory:
            label += f", {mandatory} mandatory"
        if side == "target" and name in derived:
            label += " — already derived"
        options.append((name, label))
    return options


# ----------------------------------------------------------------------
# fragment emission + insertion (linkml-map grammar)
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class SpecFragment:
    """The emitted spec change, ready to insert into the mapping file."""

    #: provenance: the catalogue identifier that produced this fragment
    identifier: str
    #: the class derivation the fragment concerns
    target_class: str
    #: None -> fragment DERIVES ``target_class`` (class-level);
    #: set -> slot derivation ``slot_name`` inside ``target_class``
    slot_name: str | None
    #: rendered YAML block at its natural indentation inside class_derivations
    yaml_block: str


def _oneline(value: str) -> str:
    return " ".join(value.split())


def _answers_summary(answers: dict[str, str]) -> str:
    parts = []
    for key, value in answers.items():
        value = _oneline(value)
        if not value:
            continue
        if "->" in value:
            value = ", ".join(part.strip() for part in value.split("->")
                              if part.strip())
        parts.append(f"{key}={value}")
    return "; ".join(parts)


def emit_fragment(interview: Interview,
                  answers: dict[str, str]) -> SpecFragment:
    """Emit the interview answers as the pattern's linkml-map spec fragment.

    The fragment is tagged with the pattern identifier twice (provenance for
    the review-by-pattern view, CF3-001-T03): as a YAML comment line AND in
    the derivation's description (which survives YAML round-trips).
    """
    tag = f"pattern:{interview.identifier}"
    summary = _answers_summary(answers)
    description = (f"applied via {tag} ({interview.prompt.strip()}) "
                   f"[{summary}]")

    if interview.class_level:
        target_class = answers["target_class"].strip()
        populated = _oneline(answers.get("source_class")
                             or (parse_lines(answers["source_classes"],
                                             "source classes")[0]
                                 if answers.get("source_classes") else ""))
        body = [
            f"  # {tag}",
            f"  {target_class}:",
            f"    populated_from: {populated}" if populated else None,
            "    description: >-",
            f"      {description}",
        ]
        slot_key = answers.get("target_slot", "").strip()
        source_slot = answers.get("source_slot", "").strip()
        if interview.identifier == "nesting" and slot_key and source_slot:
            body += [
                "    slot_derivations:",
                f"      {slot_key}:",
                f"        expr: {source_slot}",
            ]
        block = "\n".join(line for line in body if line is not None)
        return SpecFragment(identifier=interview.identifier,
                            target_class=target_class, slot_name=None,
                            yaml_block=block)

    # slot-level: lands inside the EXISTING derivation of target_class
    target_class = answers["target_class"].strip()
    slot_name = answers["target_slot"].strip()
    expr = _slot_expr(interview, answers)
    block = "\n".join([
        f"      # {tag}",
        f"      {slot_name}:",
        f"        expr: {expr}",
        "        description: >-",
        f"          {description}",
    ])
    return SpecFragment(identifier=interview.identifier,
                        target_class=target_class, slot_name=slot_name,
                        yaml_block=block)


def _slot_expr(interview: Interview, answers: dict[str, str]) -> str:
    """The ``expr`` the pattern's slot derivation carries (draft semantics;
    the steward refines the expression in the edit screen if needed)."""
    source = _oneline(answers.get("source_slot", ""))
    if interview.identifier == "literal-transformation":
        return f"{source} | {_oneline(answers['expression'])}"
    if interview.identifier == "literal-to-node-promotion":
        lookup = ", ".join(
            f"{key}->{value}"
            for key, value in parse_table(answers["lookup"], "lookup").items())
        return f"{source} (lookup: {lookup})"
    if interview.identifier == "inverse-property-mapping":
        return f"{source} (inverse: {_oneline(answers['inverse_slot'])})"
    if interview.identifier == "type-conditional":
        return (f"{source} when {_oneline(answers['type_condition'])} "
                f"then {_oneline(answers['then_expr'])}")
    if interview.identifier == "value-conditional":
        return (f"{source} when value == {_oneline(answers['when_value'])} "
                f"then {_oneline(answers['then_expr'])}")
    if interview.identifier == "existence-conditional":
        fallback = _oneline(answers.get("fallback", ""))
        return (f"{source} if present"
                + (f" else {fallback}" if fallback else ""))
    return source


# --- textual insertion into class_derivations -------------------------

def _locate_class_derivations(lines: list[str]) -> int:
    for i, line in enumerate(lines):
        if line.rstrip() == "class_derivations:":
            return i
    raise PatternInterviewError(
        "spec has no top-level 'class_derivations:' block — a pattern "
        "fragment can only be inserted into a linkml-map spec")


def _block_end(lines: list[str], start: int, indent: int) -> int:
    """First line index after ``start`` whose indentation is <= ``indent``
    (the end of the block opened at ``start``); defaults to end of file."""
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line.strip() and _indent_of(line) <= indent:
            return i
    return len(lines)


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _class_keys(lines: list[str], start: int, end: int) -> set[str]:
    return {line.strip().rstrip(":").strip()
            for line in lines[start + 1:end]
            if _indent_of(line) == 2 and line.strip().endswith(":")}


def insert_fragment(spec_text: str, fragment: SpecFragment) -> str:
    """Insert a fragment at its right place in the spec text (loud).

    * class-level: appended as a NEW derivation at the end of
      ``class_derivations`` (loud when the class is already derived);
    * slot-level: appended under the target class' ``slot_derivations``
      (loud when the class is not derived or the slot already exists —
      ``slot_derivations`` is created when the class lacks it).
    """
    lines = spec_text.splitlines()
    header = _locate_class_derivations(lines)
    header_end = _block_end(lines, header, 0)

    if fragment.slot_name is None:
        if fragment.target_class in _class_keys(lines, header, header_end):
            raise PatternInterviewError(
                f"target class {fragment.target_class!r} is already derived "
                "in the spec — edit the existing derivation instead of "
                "applying the pattern twice")
        lines[header_end:header_end] = fragment.yaml_block.splitlines()
    else:
        class_line = None
        for i in range(header + 1, header_end):
            if lines[i].strip() == f"{fragment.target_class}:" \
                    and _indent_of(lines[i]) == 2:
                class_line = i
                break
        if class_line is None:
            raise PatternInterviewError(
                f"target class {fragment.target_class!r} is not derived in "
                "the spec — apply a class-level pattern first (e.g. "
                "direct-class-mapping)")
        class_end = _block_end(lines, class_line, 2)
        slot_header = None
        for i in range(class_line + 1, class_end):
            if lines[i].strip() == "slot_derivations:" \
                    and _indent_of(lines[i]) == 4:
                slot_header = i
                break
        if slot_header is None:
            insertion = ["    slot_derivations:"] \
                + fragment.yaml_block.splitlines()
            lines[class_end:class_end] = insertion
        else:
            slot_end = _block_end(lines, slot_header, 4)
            existing = {line.strip().rstrip(":").strip()
                        for line in lines[slot_header + 1:slot_end]
                        if _indent_of(line) == 6
                        and line.strip().endswith(":")}
            if fragment.slot_name in existing:
                raise PatternInterviewError(
                    f"slot {fragment.slot_name!r} is already derived for "
                    f"{fragment.target_class!r} — edit the existing "
                    "derivation instead of applying the pattern twice")
            lines[slot_end:slot_end] = fragment.yaml_block.splitlines()
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------
# application: write + loud re-validation (previous content restored)
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class ApplyResult:
    """A successful pattern application (spec written + re-validated)."""

    #: the spec that was written
    spec_path: Path
    #: the fragment that was inserted
    fragment: SpecFragment
    #: the post-write validation (always ``ok`` — else nothing lands)
    validation: SpecValidation

    def render(self) -> str:
        where = (f"{self.fragment.target_class}.{self.fragment.slot_name}"
                 if self.fragment.slot_name
                 else f"class {self.fragment.target_class}")
        return (f"pattern {self.fragment.identifier} applied to {where} — "
                f"{self.validation.render()}")


def apply_pattern(spec_path: Path, identifier: str, answers: dict[str, str],
                  *, source_schema: Path | None = None,
                  target_schema: Path | None = None) -> ApplyResult:
    """Apply a catalogue pattern to a spec: interview → fragment → insert →
    write → loud re-validation (CF3-001-T02-S02).

    Loud everywhere: unknown pattern, invalid answers, uninsertable fragment
    or a post-write validation failure raises :class:`PatternInterviewError`
    (file + reason) and the previous spec content is restored — an invalid
    spec never survives a pattern application.
    """
    spec_path = Path(spec_path)
    interview = interview_for(identifier)
    errors = validate_answers(interview, answers,
                              source_schema=source_schema,
                              target_schema=target_schema)
    if errors:
        raise PatternInterviewError(
            f"interview answers rejected for {identifier}:\n  "
            + "\n  ".join(errors))

    try:
        previous = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"spec not readable at {spec_path}: {exc}") from exc

    fragment = emit_fragment(interview, answers)
    try:
        new_text = insert_fragment(previous, fragment)
    except PatternInterviewError:
        raise
    try:
        spec_path.write_text(new_text, encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"write failed at {spec_path}: {exc}") from exc

    validation = validate_spec(spec_path)
    if not validation.ok:
        spec_path.write_text(previous, encoding="utf-8")
        raise PatternInterviewError(
            f"PATTERN APPLICATION REJECTED, previous content restored — "
            f"{spec_path}: {validation.render()}")
    return ApplyResult(spec_path=spec_path, fragment=fragment,
                       validation=validation)


# ----------------------------------------------------------------------
# review-by-pattern: replace / tag-only application (CF3-001-T03-S02)
# ----------------------------------------------------------------------

def apply_pattern_replace(spec_path: Path, step: MappingStep,
                          identifier: str, answers: dict[str, str],
                          *, source_schema: Path | None = None,
                          target_schema: Path | None = None) -> ApplyResult:
    """Re-apply a catalogue pattern to an EXISTING step (CF3-001-T03-S02).

    Same pipeline as :func:`apply_pattern` — interview answers validated,
    fragment emitted, written, re-validated loudly, previous content
    restored on any failure — but the new fragment REPLACES the step's
    derivation block instead of being appended (the steward is re-editing,
    not authoring a duplicate).
    """
    spec_path = Path(spec_path)
    interview = interview_for(identifier)
    if interview.class_level and step.kind != "class":
        raise PatternInterviewError(
            f"pattern {identifier} is class-level but {step.path} is a slot "
            "derivation — re-edit slot steps with a slot-level pattern")
    if not interview.class_level and step.kind != "slot":
        raise PatternInterviewError(
            f"pattern {identifier} is slot-level but {step.path} is a class "
            "derivation — re-edit class steps with a class-level pattern")
    errors = validate_answers(interview, answers,
                              source_schema=source_schema,
                              target_schema=target_schema)
    if errors:
        raise PatternInterviewError(
            f"interview answers rejected for {identifier}:\n  "
            + "\n  ".join(errors))

    try:
        previous = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"spec not readable at {spec_path}: {exc}") from exc

    fragment = emit_fragment(interview, answers)
    try:
        new_text = replace_step(previous, step, fragment.yaml_block)
    except MappingInspectorError as exc:
        raise PatternInterviewError(str(exc)) from exc
    try:
        spec_path.write_text(new_text, encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"write failed at {spec_path}: {exc}") from exc

    validation = validate_spec(spec_path)
    if not validation.ok:
        spec_path.write_text(previous, encoding="utf-8")
        raise PatternInterviewError(
            f"RE-EDIT REJECTED, previous content restored — "
            f"{spec_path}: {validation.render()}")
    return ApplyResult(spec_path=spec_path, fragment=fragment,
                       validation=validation)


def tag_step_validated(spec_path: Path, step: MappingStep,
                       identifier: str) -> SpecValidation:
    """Assign a pattern identifier to an untagged step in the spec FILE
    (the legacy-spec initial-tagging run, CF3-001-T03-S02).

    Comment-only change (no semantics), but the write is still validated
    loudly and the previous content restored on failure — the same rule as
    every other write path (CF2-012).
    """
    spec_path = Path(spec_path)
    try:
        previous = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"spec not readable at {spec_path}: {exc}") from exc
    try:
        new_text = tag_step(previous, step, identifier)
    except MappingInspectorError as exc:
        raise PatternInterviewError(str(exc)) from exc
    try:
        spec_path.write_text(new_text, encoding="utf-8")
    except OSError as exc:
        raise PatternInterviewError(
            f"write failed at {spec_path}: {exc}") from exc
    validation = validate_spec(spec_path)
    if not validation.ok:
        spec_path.write_text(previous, encoding="utf-8")
        raise PatternInterviewError(
            f"TAGGING REJECTED, previous content restored — "
            f"{spec_path}: {validation.render()}")
    return validation
