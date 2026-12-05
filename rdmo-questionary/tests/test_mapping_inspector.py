"""Unit tests for the mapping inspector (CF3-001-T03-S01).

The parser is exercised against the real ``dmp__to__regimo`` spec (legacy,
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
DMP_SPEC = REPO / "schema" / "transformations" / "dmp__to__regimo" \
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
    assert label.source == 'fixed'


def test_inspect_spec_without_class_derivations_is_loud():
    with pytest.raises(MappingInspectorError, match="class_derivations"):
        inspect_spec("id: x\ntarget_schema: t.yaml\n")


def test_inspect_empty_class_derivations_yields_no_steps():
    assert inspect_spec("id: x\nclass_derivations: {}\n") == []
