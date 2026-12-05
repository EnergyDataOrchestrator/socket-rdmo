"""CF3-001-T02 — per-pattern interviews, fragment emission + loud
re-validation. Pure logic; no Textual, no RDMO needed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rdmo_questionary.pattern_catalogue import load_catalogue
from rdmo_questionary.pattern_interview import (
    CLASS_FIELD_SIDE,
    DEFAULTS_PATTERN,
    LOOKUP_PATTERN,
    PatternInterviewError,
    apply_pattern,
    class_options,
    derive_defaults,
    derived_classes,
    emit_fragment,
    index_schema,
    insert_fragment,
    interview_for,
    parse_lines,
    parse_table,
    validate_answers,
)

SOURCE_YAML = """\
id: https://example.org/source
name: source
classes:
  Answer:
    attributes:
      value:
        range: string
  Response:
    attributes:
      text:
        range: string
"""

TARGET_YAML = """\
id: https://example.org/target
name: target
classes:
  Dmp:
    attributes:
      title:
        range: string
      dmp_id:
        range: string
        required: true
  Project:
    attributes:
      dcterms_title:
        range: string
"""


@pytest.fixture
def schema_tree(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "source-schema.yaml"
    source.write_text(SOURCE_YAML, encoding="utf-8")
    target = tmp_path / "target-schema.yaml"
    target.write_text(TARGET_YAML, encoding="utf-8")
    return source, target


# ----------------------------------------------------------------------
# S01: every catalogue identifier has a defined interview
# ----------------------------------------------------------------------

def test_every_catalogue_identifier_has_an_interview() -> None:
    identifiers = [p.identifier for p in load_catalogue()]
    assert set(identifiers) == set(interview_for(i).identifier
                                   for i in identifiers)
    with pytest.raises(PatternInterviewError, match="no interview defined"):
        interview_for("no-such-pattern")


def test_value_driven_patterns_collect_their_special_inputs() -> None:
    lookup = interview_for(LOOKUP_PATTERN)
    field = lookup.field("lookup")
    assert field.required and field.kind == "table"

    defaults = interview_for(DEFAULTS_PATTERN)
    # the defaults table is optional — it is PREFILLED from the schema
    assert not defaults.field("defaults").required
    assert defaults.field("defaults").kind == "table"


def test_parse_table_loud_on_malformed_and_duplicate() -> None:
    assert parse_table("a -> b\nc -> d", "lookup") == {"a": "b", "c": "d"}
    with pytest.raises(PatternInterviewError, match="malformed line"):
        parse_table("a: b", "lookup")
    with pytest.raises(PatternInterviewError, match="duplicate key"):
        parse_table("a -> b\na -> c", "lookup")


def test_parse_lines_loud_on_too_few() -> None:
    assert parse_lines("a\nb", "classes") == ["a", "b"]
    with pytest.raises(PatternInterviewError, match="at least 2"):
        parse_lines("a", "classes", minimum=2)


def test_validate_answers_missing_required_is_loud() -> None:
    interview = interview_for("direct-property-mapping")
    errors = validate_answers(interview, {"target_class": "Dmp"})
    assert any("source_slot" in e for e in errors)
    assert any("target_slot" in e for e in errors)


def test_validate_answers_against_schemas(schema_tree) -> None:
    source, target = schema_tree
    interview = interview_for("direct-property-mapping")
    ok = {"target_class": "Dmp", "source_slot": "value",
          "target_slot": "title"}
    assert validate_answers(interview, ok, source_schema=source,
                            target_schema=target) == []

    bad = dict(ok, source_slot="no_such_slot", target_class="NoSuch")
    errors = validate_answers(interview, bad, source_schema=source,
                              target_schema=target)
    assert any("no_such_slot" in e for e in errors)
    assert any("NoSuch" in e for e in errors)


def test_validate_lookup_table_format(schema_tree) -> None:
    source, target = schema_tree
    interview = interview_for(LOOKUP_PATTERN)
    answers = {"target_class": "Dmp", "source_slot": "value",
               "target_slot": "title", "lookup": "v -> Dmp"}
    assert validate_answers(interview, answers, source_schema=source,
                            target_schema=target) == []
    errors = validate_answers(
        interview, dict(answers, lookup="v: Dmp"),  # wrong arrow
        source_schema=source, target_schema=target)
    assert any("malformed line" in e for e in errors)


def test_default_injection_defaults_must_hit_mandatory_slots(schema_tree) -> None:
    _, target = schema_tree
    interview = interview_for(DEFAULTS_PATTERN)
    answers = {"source_class": "Answer", "target_class": "Dmp",
               "defaults": "dmp_id -> minted:urn:uuid"}
    assert validate_answers(interview, answers, target_schema=target) == []

    errors = validate_answers(
        interview, dict(answers, defaults="title -> 'Untitled'"),
        target_schema=target)
    assert any("not a mandatory attribute" in e for e in errors)


def test_derive_defaults_from_mandatory_slots(schema_tree) -> None:
    _, target = schema_tree
    assert derive_defaults(target, "Dmp") == {
        "dmp_id": "TODO: schema-mandated default"}
    assert derive_defaults(target, "Project") == {}
    index = index_schema(target)
    assert "Dmp" in index.classes and "dmp_id" in index.slots


# ----------------------------------------------------------------------
# class selection helpers (selectable lists, preselection)
# ----------------------------------------------------------------------

def test_derived_classes_parses_spec() -> None:
    assert derived_classes(SPEC) == {"Dmp": "Answer"}
    assert derived_classes("id: x\nclass_derivations: {}\n") == {}
    with pytest.raises(PatternInterviewError, match="YAML mapping"):
        derived_classes("- just\n- a list\n")


def test_class_options_carry_information_and_already_derived_marker(
        schema_tree) -> None:
    _, target = schema_tree
    index = index_schema(target)
    derived = {"Dmp": "Answer"}

    # class-level targets: both schema classes, Dmp marked, info in labels
    options = dict(class_options(index, side="target", derived=derived,
                                 class_level=True))
    assert set(options) == {"Dmp", "Project"}
    assert "already derived" in options["Dmp"]
    assert "2 slots, 1 mandatory" in options["Dmp"]
    assert "already derived" not in options["Project"]

    # slot-level targets: ONLY the derived classes, with populated_from
    options = dict(class_options(index, side="target", derived=derived,
                                 class_level=False))
    assert options == {"Dmp": "Dmp  (populated_from: Answer)"}

    # source side: every source-schema class
    source, _ = schema_tree
    source_index = index_schema(source)
    source_options = class_options(source_index, side="source",
                                   derived=derived, class_level=True)
    assert {name for name, _ in source_options} == {"Answer", "Response"}


def test_class_field_sides_cover_all_class_name_fields() -> None:
    for identifier in (interview_for(i).identifier
                       for i in [p.identifier for p in load_catalogue()]):
        interview = interview_for(identifier)
        for field_ in interview.fields:
            if field_.key.endswith("_class") and field_.key != \
                    "source_classes":
                assert field_.key in CLASS_FIELD_SIDE, \
                    f"{identifier}: {field_.key} missing from CLASS_FIELD_SIDE"


# ----------------------------------------------------------------------
# S02: emission + insertion
# ----------------------------------------------------------------------

def test_emit_slot_level_fragment_is_pattern_tagged() -> None:
    interview = interview_for("direct-property-mapping")
    fragment = emit_fragment(interview, {
        "target_class": "Dmp", "source_slot": "value",
        "target_slot": "title"})
    assert fragment.slot_name == "title"
    assert fragment.target_class == "Dmp"
    assert "# pattern:direct-property-mapping" in fragment.yaml_block
    assert "expr: value" in fragment.yaml_block
    # the description carries the identifier too (survives YAML round-trips)
    assert "pattern:direct-property-mapping" in fragment.yaml_block.split(
        "description:")[1]


def test_emit_class_level_fragment_populates_from_source() -> None:
    interview = interview_for("direct-class-mapping")
    fragment = emit_fragment(interview, {"source_class": "Answer",
                                         "target_class": "Dmp"})
    assert fragment.slot_name is None
    assert "  Dmp:" in fragment.yaml_block
    assert "populated_from: Answer" in fragment.yaml_block
    assert "# pattern:direct-class-mapping" in fragment.yaml_block


def test_emit_lookup_fragment_carries_the_table() -> None:
    interview = interview_for(LOOKUP_PATTERN)
    fragment = emit_fragment(interview, {
        "target_class": "Dmp", "source_slot": "value",
        "target_slot": "title", "lookup": "open -> Dmp\nclosed -> Closed"})
    assert "lookup: open->Dmp, closed->Closed" in fragment.yaml_block


SPEC = """\
id: x
source_schema: s.yaml
target_schema: t.yaml
class_derivations:
  Dmp:
    populated_from: Answer
"""


def test_insert_slot_fragment_creates_slot_derivations() -> None:
    fragment = emit_fragment(interview_for("direct-property-mapping"), {
        "target_class": "Dmp", "source_slot": "value",
        "target_slot": "title"})
    text = insert_fragment(SPEC, fragment)
    assert "    slot_derivations:" in text
    assert "      title:" in text
    assert "        expr: value" in text


def test_insert_slot_fragment_appends_to_existing_slot_derivations() -> None:
    spec = SPEC + "    slot_derivations:\n      title:\n        expr: value\n"
    fragment = emit_fragment(interview_for("literal-transformation"), {
        "target_class": "Dmp", "source_slot": "value", "target_slot": "dmp_id",
        "expression": "value.upper()"})
    text = insert_fragment(spec, fragment)
    assert "      dmp_id:" in text
    assert "title:" in text  # the existing derivation survives


def test_insert_loud_on_missing_class_and_duplicate_slot() -> None:
    fragment = emit_fragment(interview_for("direct-property-mapping"), {
        "target_class": "Project", "source_slot": "value",
        "target_slot": "title"})
    with pytest.raises(PatternInterviewError, match="not derived in the spec"):
        insert_fragment(SPEC, fragment)

    duplicate = emit_fragment(interview_for("direct-property-mapping"), {
        "target_class": "Dmp", "source_slot": "text",
        "target_slot": "title"})
    spec = SPEC + "    slot_derivations:\n      title:\n        expr: value\n"
    with pytest.raises(PatternInterviewError, match="already derived"):
        insert_fragment(spec, duplicate)


def test_insert_class_fragment_loud_on_existing_class() -> None:
    fragment = emit_fragment(interview_for("direct-class-mapping"),
                             {"source_class": "Response",
                              "target_class": "Project"})
    text = insert_fragment(SPEC, fragment)
    assert "  Project:" in text and "populated_from: Response" in text

    with pytest.raises(PatternInterviewError, match="already derived"):
        insert_fragment(text, fragment)


# ----------------------------------------------------------------------
# S02: apply = write + loud re-validation (previous content restored)
# ----------------------------------------------------------------------

def _write_spec(tmp_path: Path, source: Path, target: Path) -> Path:
    folder = tmp_path / "trafo"
    folder.mkdir(exist_ok=True)
    (folder / "s.yaml").write_text(SOURCE_YAML, encoding="utf-8")
    (folder / "t.yaml").write_text(TARGET_YAML, encoding="utf-8")
    map_file = folder / "map.linkml-map.yaml"
    map_file.write_text(
        "id: x\nsource_schema: s.yaml\ntarget_schema: t.yaml\n"
        "class_derivations:\n  Dmp:\n    populated_from: Answer\n",
        encoding="utf-8")
    return map_file


def test_apply_pattern_writes_and_revalidates(tmp_path, schema_tree) -> None:
    source, target = schema_tree
    map_file = _write_spec(tmp_path, source, target)
    result = apply_pattern(
        map_file, "direct-property-mapping",
        {"target_class": "Dmp", "source_slot": "value",
         "target_slot": "title"},
        source_schema=source, target_schema=target)
    assert result.validation.ok
    text = map_file.read_text(encoding="utf-8")
    assert "# pattern:direct-property-mapping" in text
    assert "expr: value" in text


def test_apply_pattern_rejects_invalid_answers_loudly(tmp_path,
                                                      schema_tree) -> None:
    source, target = schema_tree
    map_file = _write_spec(tmp_path, source, target)
    before = map_file.read_text(encoding="utf-8")
    with pytest.raises(PatternInterviewError, match="interview answers "
                                                    "rejected"):
        apply_pattern(map_file, "direct-property-mapping",
                      {"target_class": "Dmp"},  # slots missing
                      source_schema=source, target_schema=target)
    assert map_file.read_text(encoding="utf-8") == before  # nothing written


def test_apply_pattern_restores_spec_when_validation_fails(
        tmp_path, schema_tree) -> None:
    """A post-write validation failure is loud AND the previous content is
    restored — an invalid spec never survives a pattern application."""
    source, target = schema_tree
    map_file = _write_spec(tmp_path, source, target)
    # break the spec's schema reference so the engine load fails post-write
    map_file.write_text(
        "id: x\nsource_schema: s.yaml\ntarget_schema: missing.yaml\n"
        "class_derivations:\n  Dmp:\n    populated_from: Answer\n",
        encoding="utf-8")
    before = map_file.read_text(encoding="utf-8")
    with pytest.raises(PatternInterviewError, match="REJECTED") as excinfo:
        apply_pattern(map_file, "direct-property-mapping",
                      {"target_class": "Dmp", "source_slot": "value",
                       "target_slot": "title"})
    assert "missing.yaml" in str(excinfo.value) or "engine" in str(excinfo.value)
    assert map_file.read_text(encoding="utf-8") == before
