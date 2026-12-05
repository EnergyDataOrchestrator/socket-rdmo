"""Tests for review-by-pattern re-editing (CF3-001-T03-S02).

Pure: replace/tag-only application against a spec file with the loud
write-validate-restore rule. The TUI flow tests live in
``tests/test_tui_inspector.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rdmo_questionary.mapping_inspector import inspect_spec
from rdmo_questionary.pattern_interview import (
    PatternInterviewError,
    apply_pattern_replace,
    tag_step_validated,
)
from rdmo_questionary.transform_scaffold import SpecValidation

SPEC = """\
id: test
source_schema: s.yaml
target_schema: t.yaml
class_derivations:
  # pattern:literal-to-node-promotion
  Node:
    populated_from: Source
    description: >-
      applied via pattern:literal-to-node-promotion
    slot_derivations:
      # pattern:default-injection
      label:
        expr: "fixed"
        description: >-
          applied via pattern:default-injection
  Other:
    populated_from: Source2
    slot_derivations:
      title:
        expr: name
"""


@pytest.fixture()
def spec_file(tmp_path: Path) -> Path:
    # the registry validation engine-loads the schemas — stubs must exist
    (tmp_path / "s.yaml").write_text(
        "id: s\nname: s\nprefixes: {}\nclasses:\n  Source: {}\n"
        "  Source2: {}\nslots:\n  name: {}\n", encoding="utf-8")
    (tmp_path / "t.yaml").write_text(
        "id: t\nname: t\nprefixes: {}\nclasses:\n  Node: {}\n"
        "  Other: {}\nslots:\n  label: {}\n  title: {}\n", encoding="utf-8")
    path = tmp_path / "map.linkml-map.yaml"
    path.write_text(SPEC, encoding="utf-8")
    return path


def _step(spec_path: Path, path: str):
    return next(s for s in inspect_spec(
        spec_path.read_text(encoding="utf-8")) if s.path == path)


def test_apply_pattern_replace_rewrites_slot_block(spec_file: Path) -> None:
    label = _step(spec_file, "Node.label")
    result = apply_pattern_replace(
        spec_file, label, "direct-property-mapping",
        {"target_class": "Node", "target_slot": "label",
         "source_slot": "name"})
    assert result.validation.ok
    steps = inspect_spec(spec_file.read_text(encoding="utf-8"))
    label2 = next(s for s in steps if s.path == "Node.label")
    # replaced: new expr, new provenance — the tag survives the round trip
    assert label2.source == "name"
    assert label2.pattern == "direct-property-mapping"
    # the rest of the spec is untouched
    node = next(s for s in steps if s.path == "Node")
    assert node.pattern == "literal-to-node-promotion"
    other = next(s for s in steps if s.path == "Other.title")
    assert other.source == "name"


def test_apply_pattern_replace_kind_mismatch_is_loud(spec_file: Path) -> None:
    label = _step(spec_file, "Node.label")
    with pytest.raises(PatternInterviewError, match="class-level"):
        apply_pattern_replace(
            spec_file, label, "direct-class-mapping",
            {"target_class": "Node", "source_class": "Source"})


def test_apply_pattern_replace_invalid_answers_rejected(spec_file: Path) -> None:
    label = _step(spec_file, "Node.label")
    with pytest.raises(PatternInterviewError, match="rejected"):
        apply_pattern_replace(
            spec_file, label, "direct-property-mapping",
            {"target_class": "Node", "target_slot": "label"})


def test_apply_pattern_replace_restores_on_validation_failure(
        spec_file: Path, monkeypatch) -> None:
    """A post-write validation failure restores the previous content."""
    label = _step(spec_file, "Node.label")

    def boom(path):
        return SpecValidation(path=path, kind=None,
                              errors=["engine exploded"])

    from rdmo_questionary import pattern_interview as pi
    monkeypatch.setattr(pi, "validate_spec", boom)
    before = spec_file.read_text(encoding="utf-8")
    with pytest.raises(PatternInterviewError, match="restored"):
        apply_pattern_replace(
            spec_file, label, "direct-property-mapping",
            {"target_class": "Node", "target_slot": "label",
             "source_slot": "name"})
    assert spec_file.read_text(encoding="utf-8") == before


def test_tag_step_validated_writes_and_round_trips(spec_file: Path) -> None:
    other = _step(spec_file, "Other")
    validation = tag_step_validated(spec_file, other, "direct-class-mapping")
    assert validation.ok
    steps = inspect_spec(spec_file.read_text(encoding="utf-8"))
    other2 = next(s for s in steps if s.path == "Other")
    assert other2.pattern == "direct-class-mapping"
    # semantics untouched: source/description identical
    assert other2.source == other.source
    assert other2.description == other.description


def test_tag_step_validated_refuses_already_tagged(spec_file: Path) -> None:
    node = _step(spec_file, "Node")
    with pytest.raises(PatternInterviewError, match="already tagged"):
        tag_step_validated(spec_file, node, "direct-class-mapping")
