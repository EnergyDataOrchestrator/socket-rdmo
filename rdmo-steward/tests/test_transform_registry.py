"""Tests for the linkml-map transformation registry (FEAT-015 / CF2-012-T01-S02)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from rdmo_steward.transform_registry import (
    JAVA_CLASS_FILENAME,
    MAP_FILENAME,
    discover,
    default_roots,
)

JAVA_CLASS_MAP = {
    "id": "https://w3id.org/edo/trafos/test-to-target-java",
    "title": "Test → Target (Java)",
    "kind": "java-class",
    "source_schema": "source.schema.yaml",
    "target_schema": "target.schema.yaml",
    "java_class": "org.example.TestToTarget",
    "java_source": "java/src/main/java/org/example/TestToTarget.java",
}

VALID_MAP = {
    "id": "https://w3id.org/edo/trafos/test-to-target",
    "title": "Test → Target",
    "source_schema": "source.schema.yaml",
    "target_schema": "target.schema.yaml",
    "class_derivations": {
        "TargetClass": {"populated_from": "SourceClass"},
    },
}


def _write_map(root: Path, folder: str, data: dict, name: str = MAP_FILENAME) -> Path:
    folder_path = root / folder
    folder_path.mkdir(parents=True, exist_ok=True)
    path = folder_path / name
    path.write_text(str(yaml.safe_dump(data)), encoding="utf-8")
    return path


def test_discovers_canonical_folder_spec(tmp_path: Path) -> None:
    _write_map(tmp_path, "answers__to__madmp", VALID_MAP)
    result = discover([tmp_path])

    assert not result.errors
    assert len(result.specs) == 1
    spec = result.specs[0]
    assert spec.key == "answers__to__madmp"
    assert spec.id == VALID_MAP["id"]
    assert spec.title == "Test → Target"
    assert spec.source_schema == "source.schema.yaml"
    assert spec.target_schema == "target.schema.yaml"
    assert spec.class_count == 1


def test_discovers_legacy_flat_spec(tmp_path: Path) -> None:
    path = tmp_path / "dmp-to-internal.linkml-map.yaml"
    path.write_text(str(yaml.safe_dump(VALID_MAP)), encoding="utf-8")
    result = discover([tmp_path])

    assert not result.errors
    assert [s.key for s in result.specs] == ["dmp-to-internal"]
    assert result.specs[0].path == path


def test_missing_required_keys_is_a_loud_error(tmp_path: Path) -> None:
    _write_map(tmp_path, "broken__to__target",
               {"id": "x", "source_schema": "a"})  # no target_schema/derivations
    result = discover([tmp_path])

    assert not result.specs
    assert len(result.errors) == 1
    assert "target_schema" in result.errors[0].reason
    assert "class_derivations" in result.errors[0].reason


def test_empty_class_derivations_is_an_error(tmp_path: Path) -> None:
    data = dict(VALID_MAP, class_derivations={})
    _write_map(tmp_path, "empty__to__target", data)
    result = discover([tmp_path])

    assert not result.specs
    assert "non-empty" in result.errors[0].reason


def test_unparsable_yaml_is_an_error_not_a_crash(tmp_path: Path) -> None:
    bad = tmp_path / "bad" / MAP_FILENAME
    bad.parent.mkdir()
    bad.write_text("id: [unbalanced", encoding="utf-8")
    result = discover([tmp_path])

    assert not result.specs
    assert "unreadable" in result.errors[0].reason


def test_missing_root_is_reported(tmp_path: Path) -> None:
    result = discover([tmp_path / "does-not-exist"])
    assert not result.specs
    assert "does not exist" in result.errors[0].reason


def test_duplicate_spec_roots_are_deduplicated(tmp_path: Path) -> None:
    _write_map(tmp_path, "answers__to__madmp", VALID_MAP)
    result = discover([tmp_path, tmp_path])

    assert len(result.specs) == 1
    assert not result.errors


def test_render_lists_specs_and_errors(tmp_path: Path) -> None:
    _write_map(tmp_path, "answers__to__madmp", VALID_MAP)
    _write_map(tmp_path, "broken__to__target", {"id": "x"})
    result = discover([tmp_path])
    text = result.render()

    assert "answers__to__madmp" in text
    assert "source.schema.yaml -> target.schema.yaml" in text
    assert "ERROR" in text


def test_discovers_java_class_folder_spec(tmp_path: Path) -> None:
    _write_map(tmp_path, "orcid__to__regimo", JAVA_CLASS_MAP,
               name=JAVA_CLASS_FILENAME)
    result = discover([tmp_path])

    assert not result.errors
    assert len(result.specs) == 1
    spec = result.specs[0]
    assert spec.key == "orcid__to__regimo"
    assert spec.kind == "java-class"
    assert spec.java_class == "org.example.TestToTarget"
    assert spec.class_count == 0


def test_java_class_missing_keys_is_a_loud_error(tmp_path: Path) -> None:
    data = {k: v for k, v in JAVA_CLASS_MAP.items()
            if k not in ("java_class", "java_source")}
    _write_map(tmp_path, "broken__to__target", data, name=JAVA_CLASS_FILENAME)
    result = discover([tmp_path])

    assert not result.specs
    assert len(result.errors) == 1
    assert "java_class" in result.errors[0].reason
    assert "java_source" in result.errors[0].reason


def test_unknown_kind_is_a_loud_error(tmp_path: Path) -> None:
    _write_map(tmp_path, "weird__to__target",
               dict(VALID_MAP, kind="regex-magic"))
    result = discover([tmp_path])

    assert not result.specs
    assert "unknown transformation kind" in result.errors[0].reason


def test_render_shows_java_class_kind(tmp_path: Path) -> None:
    _write_map(tmp_path, "orcid__to__regimo", JAVA_CLASS_MAP,
               name=JAVA_CLASS_FILENAME)
    text = discover([tmp_path]).render()

    assert "orcid__to__regimo" in text
    assert "[java-class]" in text
    assert "org.example.TestToTarget" in text


def test_default_roots_env_extension(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EDO_TRANSFORMATIONS_ROOTS", raising=False)
    roots = default_roots()
    # CWD-relative default, anchored at the monorepo root when the CWD
    # has no schema/transformations (e.g. the TUI launched from a subdir)
    assert roots[-1].name == "transformations"
    assert len(roots) == 1

    monkeypatch.setenv("EDO_TRANSFORMATIONS_ROOTS",
                       f"/tmp/a{':' if True else ''}/tmp/b")
    roots = default_roots()
    assert Path("/tmp/a") in roots and Path("/tmp/b") in roots
