"""Unit tests for the mapping inspector (CF3-001-T03-S01).

The parser is exercised against the real ``madmp__to__regimo`` spec (legacy,
hand-written, untagged — the exact case the cards call out) and against a
synthetic spec in the shape ``pattern_interview.emit_fragment`` produces.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rdmo_questionary.mapping_inspector import (
    MappingInspectorError,
    inspect_spec,
)

REPO = Path(__file__).resolve().parents[4]
DMP_SPEC = REPO / "schema" / "transformations" / "madmp__to__regimo" \
    / "map.linkml-map.yaml"

TAGGED_SPEC = """\
id: test
target_schema: t.yaml
class_derivations:
  # pattern:literal-to-node-promotion
  Node:
    populated_from: Source
    description: >-
      applied via pattern:literal-to-node-promotion (promote a literal)
      [target_class=Node; source_class=Source]
    slot_derivations:
      # pattern:default-injection
      label:
        expr: "fixed"
        description: >-
          applied via pattern:default-injection (inject a default)
          [target_slot=label]
  Other:
    populated_from: Source2
    description: "legacy hand-written derivation, no tag anywhere"
    slot_derivations:
      title:
        expr: name
"""


def test_inspect_real_dmp_spec_lists_class_and_slot_steps():
    steps = inspect_spec(DMP_SPEC.read_text(encoding="utf-8"))
    paths = [s.path for s in steps]
    assert "Project" in paths
    assert "Project.title" in paths
    assert "Project.description" in paths
    assert "Project.language" in paths


def test_inspect_legacy_spec_surfaces_untagged_steps():
    """The hand-written dmp spec carries no pattern tags — every step must
    come out with pattern=None (the loud UNTAGGED case)."""
    steps = inspect_spec(DMP_SPEC.read_text(encoding="utf-8"))
    assert steps, "the real dmp spec must yield steps"
    assert all(s.pattern is None for s in steps)


def test_inspect_class_step_captures_source_and_description():
    steps = inspect_spec(DMP_SPEC.read_text(encoding="utf-8"))
    project = next(s for s in steps if s.path == "Project")
    assert project.kind == "class"
    assert project.target_class == "Project"
    assert project.slot_name is None
    assert project.source == "DMP"
    assert "Root derivation" in project.description


def test_inspect_slot_step_captures_expr():
    steps = inspect_spec(DMP_SPEC.read_text(encoding="utf-8"))
    title = next(s for s in steps if s.path == "Project.title")
    assert title.kind == "slot"
    assert title.target_class == "Project"
    assert title.slot_name == "title"
    assert title.source == "project and project[0].title or title"


def test_inspect_tagged_spec_resolves_both_tag_forms():
    steps = inspect_spec(TAGGED_SPEC)
    by_path = {s.path: s for s in steps}
    assert by_path["Node"].pattern == "literal-to-node-promotion"
    assert by_path["Node.label"].pattern == "default-injection"
    assert by_path["Other"].pattern is None
    assert by_path["Other.title"].pattern is None


def test_inspect_tagged_spec_step_details():
    steps = inspect_spec(TAGGED_SPEC)
    by_path = {s.path: s for s in steps}
    node = by_path["Node"]
    assert node.kind == "class"
    assert node.source == "Source"
    assert node.slot_name is None
    label = by_path["Node.label"]
    assert label.kind == "slot"
    assert label.target_class == "Node"
    assert label.slot_name == "label"
    # quotes are preserved — a quoted literal is not a bare identifier
    assert label.source == '"fixed"'


def test_inspect_spec_without_class_derivations_is_loud():
    with pytest.raises(MappingInspectorError, match="class_derivations"):
        inspect_spec("id: x\ntarget_schema: t.yaml\n")


def test_inspect_empty_class_derivations_yields_no_steps():
    assert inspect_spec("id: x\nclass_derivations: {}\n") == []


# --------------------------------------------------------------------------- #
# CF3-001-T03-S02 — spans, replace, tag-only, prefill
# --------------------------------------------------------------------------- #
from rdmo_questionary.mapping_inspector import (
    prefill_answers,
    replace_step,
    step_span,
    tag_step,
)


def test_step_span_covers_tag_comment_and_block():
    spec = TAGGED_SPEC
    start, end = step_span(spec, "Node.label")
    block = spec.splitlines()[start:end]
    assert block[0].strip() == "# pattern:default-injection"
    assert block[1].strip() == "label:"
    # the block ends before the next class key
    assert all(not line.startswith("  Other") for line in block)


def test_step_span_unknown_path_is_loud():
    with pytest.raises(MappingInspectorError, match="Nope"):
        step_span(TAGGED_SPEC, "Nope")


def test_replace_step_swaps_slot_block_and_keeps_rest():
    steps = inspect_spec(TAGGED_SPEC)
    label = next(s for s in steps if s.path == "Node.label")
    new_block = (
        "      # pattern:default-injection\n"
        "      label:\n"
        "        expr: other\n"
        "        description: >-\n"
        "          applied via pattern:default-injection (injected)\n")
    new_spec = replace_step(TAGGED_SPEC, label, new_block)
    steps2 = inspect_spec(new_spec)
    label2 = next(s for s in steps2 if s.path == "Node.label")
    assert label2.source == "other"
    assert label2.pattern == "default-injection"
    # the untouched class survives the replacement verbatim
    other = next(s for s in steps2 if s.path == "Other")
    assert other.source == "Source2"


def test_replace_step_class_block_includes_slots():
    steps = inspect_spec(TAGGED_SPEC)
    node = next(s for s in steps if s.path == "Node")
    assert node.has_slots
    start, end = step_span(TAGGED_SPEC, "Node")
    block = TAGGED_SPEC.splitlines()[start:end]
    assert block[0].strip() == "# pattern:literal-to-node-promotion"
    assert any("slot_derivations:" in line for line in block)


def test_tag_step_assigns_identifier_to_untagged_step():
    spec = TAGGED_SPEC
    other = next(s for s in inspect_spec(spec) if s.path == "Other")
    tagged = tag_step(spec, other, "direct-class-mapping")
    steps = inspect_spec(tagged)
    other2 = next(s for s in steps if s.path == "Other")
    assert other2.pattern == "direct-class-mapping"
    # semantics untouched: source/description identical
    assert other2.source == other.source
    assert other2.description == other.description
    # slot under the newly tagged class is unchanged and still untagged
    title = next(s for s in steps if s.path == "Other.title")
    assert title.pattern is None
    # the previously tagged class is untouched
    node = next(s for s in steps if s.path == "Node")
    assert node.pattern == "literal-to-node-promotion"


def test_tag_step_refuses_already_tagged_step():
    node = next(s for s in inspect_spec(TAGGED_SPEC) if s.path == "Node")
    with pytest.raises(MappingInspectorError, match="already tagged"):
        tag_step(TAGGED_SPEC, node, "direct-class-mapping")


def test_prefill_answers_from_class_step():
    steps = inspect_spec(TAGGED_SPEC)
    node = next(s for s in steps if s.path == "Node")
    prefill = prefill_answers(node)
    assert prefill == {"target_class": "Node", "source_class": "Source"}


def test_prefill_answers_from_slot_step_with_bare_expr():
    steps = inspect_spec(TAGGED_SPEC)
    title = next(s for s in steps if s.path == "Other.title")
    prefill = prefill_answers(title)
    assert prefill == {"target_class": "Other", "target_slot": "title",
                       "source_slot": "name"}


def test_prefill_answers_leaves_expressions_to_the_steward():
    steps = inspect_spec(TAGGED_SPEC)
    label = next(s for s in steps if s.path == "Node.label")
    prefill = prefill_answers(label)
    assert "source_slot" not in prefill  # '"fixed"' is not a bare identifier
    assert prefill["target_slot"] == "label"
