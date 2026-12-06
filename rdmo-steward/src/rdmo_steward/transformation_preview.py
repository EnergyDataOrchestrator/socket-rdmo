"""Transformation preview: source/target schema outlines + the map's steps.

Pure module behind :class:`rdmo_steward.tui.PreviewTransformationScreen`:
read a linkml-map TransformationSpecification, resolve its
``source_schema`` / ``target_schema`` relative to the spec folder, and render

* each schema as a markdown outline (classes with their slots), and
* the spec's class/slot derivations as a step list (via
  ``mapping_inspector.inspect_spec``), including pattern provenance.

Everything is read-only and loud: problems raise
:class:`TransformationPreviewError` instead of half-rendered panes.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from .mapping_inspector import MappingInspectorError, MappingStep, inspect_spec


class TransformationPreviewError(ValueError):
    """Loud failure while building a transformation preview."""


def _load_yaml(path: Path, what: str) -> dict:
    """Read + parse a YAML document, raising loud, specific errors."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TransformationPreviewError(
            f"cannot read {what} {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TransformationPreviewError(
            f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise TransformationPreviewError(f"{path}: not a YAML mapping")
    return data


def _load_spec(spec_path: Path) -> dict:
    data = _load_yaml(spec_path, "spec")
    for key in ("source_schema", "target_schema"):
        if not data.get(key):
            raise TransformationPreviewError(
                f"{spec_path}: missing '{key}' — cannot preview")
    return data


def _resolve_schema(spec_path: Path, ref: str) -> Path:
    """Schema references resolve relative to the spec folder (linkml-map
    convention — e.g. ``../../target_models/regimo/regimo-schema.yaml``)."""
    path = Path(ref)
    if not path.is_absolute():
        path = spec_path.parent / path
    return path


def _schema_outline_markdown(schema_path: Path, title: str) -> str:
    """One LinkML schema as a markdown outline: classes with their slots."""
    data = _load_yaml(schema_path, "schema")
    classes = data.get("classes")
    if not isinstance(classes, dict) or not classes:
        raise TransformationPreviewError(
            f"{schema_path}: no 'classes' section — not a LinkML schema "
            "we can outline")
    lines = [f"### {title} — `{schema_path.name}`\n"]
    for name, cls in classes.items():
        if not isinstance(cls, dict):
            continue
        lines.append(f"#### {name}\n")
        if cls.get("is_a"):
            lines.append(f"is_a: `{cls['is_a']}`\n")
        description = cls.get("description")
        if isinstance(description, str) and description.strip():
            lines.append(f"_{description.strip().splitlines()[0]}_\n")
        slot_names = list(cls.get("slots") or [])
        attributes = list(cls.get("attributes") or {})
        all_slots = slot_names + attributes
        if all_slots:
            lines.append(
                "slots: " + ", ".join(f"`{s}`" for s in all_slots) + "\n")
        else:
            lines.append("_(no slots)_\n")
    return "\n".join(lines)


def _tag(step: MappingStep) -> str:
    if step.pattern:
        return f" — pattern `{step.pattern}`"
    return " — **UNTAGGED**"


def _steps_markdown(steps: list[MappingStep]) -> str:
    """The spec's derivations as an indented step list (class → its slots)."""
    lines = ["### Mapping steps — `map.linkml-map.yaml`\n"]
    if not steps:
        lines.append("_(no class derivations)_\n")
        return "\n".join(lines)
    for step in steps:
        if step.kind == "class":
            source = f" ← `{step.source}`" if step.source else ""
            lines.append(f"- **{step.target_class}**{source}{_tag(step)}\n")
        else:
            source = f"`{step.source}`" if step.source else "_(computed)_"
            lines.append(
                f"  - `{step.slot_name}` ← {source}{_tag(step)}\n")
    return "\n".join(lines)


def _spec_header_markdown(spec_path: Path, data: dict) -> str:
    title = data.get("title") or spec_path.parent.name
    lines = [f"**{title}**\n"]
    if data.get("id"):
        lines.append(f"id: `{data['id']}`\n")
    lines.append(
        f"source: `{data.get('source_schema')}` → "
        f"target: `{data.get('target_schema')}`\n")
    return "\n".join(lines)


def build_preview(spec_path: Path) -> tuple[str, str, str]:
    """Build the three preview documents for one transformation spec.

    Returns ``(source_markdown, target_markdown, steps_markdown)``; raises
    :class:`TransformationPreviewError` loudly on any problem.
    """
    spec_path = Path(spec_path)
    data = _load_spec(spec_path)
    source_markdown = _schema_outline_markdown(
        _resolve_schema(spec_path, str(data["source_schema"])),
        "Source schema")
    target_markdown = _schema_outline_markdown(
        _resolve_schema(spec_path, str(data["target_schema"])),
        "Target schema")
    try:
        steps = inspect_spec(spec_path.read_text(encoding="utf-8"))
    except (OSError, MappingInspectorError) as exc:
        raise TransformationPreviewError(f"{spec_path}: {exc}") from exc
    steps_markdown = (_spec_header_markdown(spec_path, data) + "\n"
                      + _steps_markdown(steps))
    return source_markdown, target_markdown, steps_markdown
