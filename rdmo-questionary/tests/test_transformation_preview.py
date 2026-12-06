"""Pure tests for the transformation preview builder (schema outlines +
mapping steps) — no TUI, no engine, just YAML parsing and rendering."""

from __future__ import annotations

from pathlib import Path

import pytest

from rdmo_questionary.transformation_preview import (
    TransformationPreviewError,
    build_preview,
)

SOURCE_SCHEMA = """\
id: https://example.org/source
name: source-schema
classes:
  Device:
    description: An SMS device record.
    slots:
      - short_name
      - model
  Reading:
    slots:
      - value
slots:
  short_name: {}
  model: {}
  value: {}
"""

TARGET_SCHEMA = """\
id: https://example.org/target
name: target-schema
classes:
  Sensor:
    description: A regimo sensor.
    attributes:
      title:
        range: string
      model:
        range: string
"""

SPEC = """\
id: https://example.org/trafos/test
title: test trafo
source_schema: source-schema.yaml
target_schema: ../targets/target-schema.yaml
class_derivations:
  # pattern:direct-class-mapping
  Sensor:
    populated_from: Device
    description: "Device -> Sensor."
    slot_derivations:
      # pattern:literal-to-node-promotion
      title:
        expr: short_name
      model:
        populated_from: model
"""


@pytest.fixture
def preview_tree(tmp_path: Path) -> Path:
    trafo_dir = tmp_path / "test__to__target"
    trafo_dir.mkdir()
    (trafo_dir / "source-schema.yaml").write_text(SOURCE_SCHEMA, encoding="utf-8")
    tgt_dir = tmp_path / "targets"
    tgt_dir.mkdir()
    (tgt_dir / "target-schema.yaml").write_text(TARGET_SCHEMA, encoding="utf-8")
    (trafo_dir / "map.linkml-map.yaml").write_text(SPEC, encoding="utf-8")
    return trafo_dir / "map.linkml-map.yaml"


def test_build_preview_renders_both_schemas_and_steps(preview_tree: Path) -> None:
    source_md, target_md, steps_md = build_preview(preview_tree)
    # source outline: classes with their slots
    assert "Source schema" in source_md
    assert "`source-schema.yaml`" in source_md
    assert "#### Device" in source_md
    assert "`short_name`, `model`" in source_md
    assert "#### Reading" in source_md
    # target outline
    assert "Target schema" in target_md
    assert "#### Sensor" in target_md
    assert "`title`, `model`" in target_md
    # steps: class step with provenance, slots nested, tag vs untagged
    assert "**Sensor** ← `Device`" in steps_md
    assert "pattern `direct-class-mapping`" in steps_md
    assert "`title` ← `short_name`" in steps_md
    assert "pattern `literal-to-node-promotion`" in steps_md
    assert "`model` ← `model`" in steps_md
    assert "**UNTAGGED**" in steps_md
    # spec header carries id + title + schema refs
    assert "test trafo" in steps_md
    assert "source: `source-schema.yaml`" in steps_md


def test_build_preview_missing_spec_key(tmp_path: Path) -> None:
    spec = tmp_path / "map.linkml-map.yaml"
    spec.write_text(
        "id: t\nclass_derivations: {}\n", encoding="utf-8")
    with pytest.raises(TransformationPreviewError, match="missing 'source_schema'"):
        build_preview(spec)


def test_build_preview_unreadable_schema(tmp_path: Path) -> None:
    spec = tmp_path / "map.linkml-map.yaml"
    spec.write_text(
        "id: t\nsource_schema: nope.yaml\ntarget_schema: also-nope.yaml\n"
        "class_derivations:\n  X:\n    populated_from: Y\n",
        encoding="utf-8")
    with pytest.raises(TransformationPreviewError, match="cannot read schema"):
        build_preview(spec)


def test_build_preview_schema_without_classes(tmp_path: Path) -> None:
    bad = tmp_path / "bad-schema.yaml"
    bad.write_text("id: x\nname: bad\n", encoding="utf-8")
    good = tmp_path / "good-schema.yaml"
    good.write_text(TARGET_SCHEMA, encoding="utf-8")
    spec = tmp_path / "map.linkml-map.yaml"
    spec.write_text(
        "id: t\nsource_schema: bad-schema.yaml\ntarget_schema: good-schema.yaml\n"
        "class_derivations:\n  X:\n    populated_from: Y\n",
        encoding="utf-8")
    with pytest.raises(TransformationPreviewError, match="no 'classes' section"):
        build_preview(spec)


def test_build_preview_specs_relative_resolution(preview_tree: Path) -> None:
    """A spec whose schema refs sit next to it (no ..) resolves too."""
    spec = preview_tree
    source_md, _, _ = build_preview(spec)
    assert "source-schema.yaml" in source_md
