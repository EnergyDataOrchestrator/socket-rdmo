"""Tests for transform_scaffold (CF2-013-T02-S01 / T02-S02).

Schema discovery, draft scaffolding (generate screen) and grammar-aware
spec validation (edit screen) — all TUI-agnostic, Django-free.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from rdmo_questionary_tui.transform_scaffold import (
    SchemaInfo,
    ScaffoldError,
    default_schema_dirs,
    discover_schemas,
    scaffold_transformation,
    validate_spec,
)

#: a minimal but valid LinkML schema (classes key is the recognition cue)
SCHEMA_YAML = """\
id: https://example.org/answers-source-schema
name: answers-source-schema
classes:
  Answer:
    attributes:
      attribute:
        range: string
  Project:
    attributes:
      title:
        range: string
"""

#: the maDMP lightmodel subset stands in for a target schema
TARGET_YAML = """\
id: https://example.org/target-schema
name: target-schema
classes:
  Dmp:
    attributes:
      title:
        range: string
"""


@pytest.fixture
def schema_tree(tmp_path: Path) -> tuple[Path, Path, Path]:
    src_dir = tmp_path / "schemas"
    src_dir.mkdir()
    source = src_dir / "answers-source-schema.yaml"
    source.write_text(SCHEMA_YAML, encoding="utf-8")
    target = src_dir / "madmp-schema.yaml"
    target.write_text(TARGET_YAML, encoding="utf-8")
    root = tmp_path / "transformations"
    root.mkdir()
    return source, target, root


def _schema(path: Path) -> SchemaInfo:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return SchemaInfo(path=path, title=str(data["name"]),
                      classes=tuple(sorted(data["classes"])))


# ----------------------------------------------------------------------
# schema discovery
# ----------------------------------------------------------------------

def test_discover_schemas_finds_both_and_skips_specs(
        schema_tree: tuple[Path, Path, Path]) -> None:
    source, target, _ = schema_tree
    discovery = discover_schemas([source.parent])
    names = [s.title for s in discovery.schemas]
    assert sorted(names) == ["answers-source-schema", "target-schema"]
    assert not discovery.errors
    answers = next(s for s in discovery.schemas if s.title == "answers-source-schema")
    assert answers.classes == ("Answer", "Project")


def test_discover_schemas_reports_missing_dir_loudly(tmp_path: Path) -> None:
    discovery = discover_schemas([tmp_path / "does-not-exist"])
    assert not discovery.schemas
    assert len(discovery.errors) == 1
    assert "does not exist" in discovery.errors[0].reason


def test_discover_schemas_skips_map_files(schema_tree: tuple[Path, Path, Path]) -> None:
    source, target, _ = schema_tree
    # a transformation spec inside the schema dir is NOT a schema
    (source.parent / "map.linkml-map.yaml").write_text(
        "id: x\nclass_derivations: {A: {populated_from: B}}\n", encoding="utf-8")
    discovery = discover_schemas([source.parent])
    assert len(discovery.schemas) == 2  # source + target, spec skipped


def test_default_schema_dirs_env_extensible(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDO_SCHEMA_DIRS", "/a:/b")
    dirs = [str(d) for d in default_schema_dirs()]
    assert "/a" in dirs and "/b" in dirs
    assert dirs[:2] == [str(d) for d in default_schema_dirs()][:2]  # defaults first


# ----------------------------------------------------------------------
# scaffolding
# ----------------------------------------------------------------------

def test_scaffold_creates_discoverable_folder(
        schema_tree: tuple[Path, Path, Path]) -> None:
    source, target, root = schema_tree
    result = scaffold_transformation(_schema(source), _schema(target), root)
    assert result.folder == root / "answers-source-schema__to__madmp-schema"
    map_file = result.folder / "map.linkml-map.yaml"
    assert map_file.is_file() and (result.folder / "README.md").is_file()

    data = yaml.safe_load(map_file.read_text(encoding="utf-8"))
    assert data["id"].endswith("answers-source-schema__to__madmp-schema")
    assert data["source_schema"].endswith("answers-source-schema.yaml")
    assert data["target_schema"].endswith("madmp-schema.yaml")
    derivations = data["class_derivations"]
    assert list(derivations) == ["Dmp"]  # starter: first target class
    assert derivations["Dmp"]["populated_from"] == "Answer"  # first source class

    # immediately discoverable by the registry (acceptance #3)
    from rdmo_questionary_tui.transform_registry import discover
    result2 = discover([root])
    assert not result2.errors
    assert [s.key for s in result2.specs] == ["answers-source-schema__to__madmp-schema"]


def test_scaffold_refuses_to_overwrite(schema_tree: tuple[Path, Path, Path]) -> None:
    source, target, root = schema_tree
    scaffold_transformation(_schema(source), _schema(target), root)
    with pytest.raises(ScaffoldError, match="already exists"):
        scaffold_transformation(_schema(source), _schema(target), root)


def test_scaffold_rejects_identical_schemas(
        schema_tree: tuple[Path, Path, Path]) -> None:
    source, _, root = schema_tree
    with pytest.raises(ScaffoldError, match="same file"):
        scaffold_transformation(_schema(source), _schema(source), root)


def test_scaffold_relpaths_survive_relocation(
        schema_tree: tuple[Path, Path, Path]) -> None:
    """source_schema/target_schema are written relative to the folder."""
    source, target, root = schema_tree
    result = scaffold_transformation(_schema(source), _schema(target), root)
    data = yaml.safe_load((result.folder / "map.linkml-map.yaml").read_text())
    assert not Path(data["source_schema"]).is_absolute()
    assert not Path(data["target_schema"]).is_absolute()
    # they resolve from the folder
    assert (result.folder / data["source_schema"]).resolve() == source.resolve()
    assert (result.folder / data["target_schema"]).resolve() == target.resolve()


# ----------------------------------------------------------------------
# grammar-aware validation
# ----------------------------------------------------------------------

def test_validate_spec_linkml_map_valid_and_invalid(
        schema_tree: tuple[Path, Path, Path]) -> None:
    source, target, root = schema_tree
    result = scaffold_transformation(_schema(source), _schema(target), root)
    map_file = result.folder / "map.linkml-map.yaml"

    ok = validate_spec(map_file)
    assert ok.ok and ok.kind == "linkml-map", ok.render()

    # break it: drop target_schema — required-key contract fires
    broken = result.folder / "broken.linkml-map.yaml"
    data = yaml.safe_load(map_file.read_text())
    del data["target_schema"]
    broken.write_text(yaml.safe_dump(data), encoding="utf-8")
    bad = validate_spec(broken)
    assert not bad.ok
    assert any("target_schema" in e for e in bad.errors)

    # break it harder: not parseable as a spec at all
    junk = result.folder / "junk.linkml-map.yaml"
    junk.write_text("just: a mapping\n", encoding="utf-8")
    unknown = validate_spec(junk)
    assert unknown.kind is None and not unknown.ok


def test_validate_spec_bespoke_grammar(tmp_path: Path) -> None:
    """The bespoke grammar validates via engine load (from_spec →
    load_mapping's validate_mapping)."""
    spec = tmp_path / "madmp-export.mapping.yaml"
    spec.write_text(
        "options: {}\n"
        "dmp:\n  title: 'maDMP for {project.title}'\n"
        "dataset:\n  set: project/dataset/id\n", encoding="utf-8")
    ok = validate_spec(spec)
    assert ok.ok and ok.kind == "bespoke", ok.render()

    bad = tmp_path / "broken-bespoke.yaml"
    bad.write_text("options: {}\ndmp: {}\ndataset: {}\n", encoding="utf-8")
    invalid = validate_spec(bad)
    assert not invalid.ok
    assert any("engine load failed" in e for e in invalid.errors)


def test_validate_spec_engine_load_catches_broken_schema_paths(
        schema_tree: tuple[Path, Path, Path]) -> None:
    """Eager engine load catches broken schema paths / unparseable spec
    blocks at validation time (execution-time errors stay loud at run)."""
    source, target, root = schema_tree
    result = scaffold_transformation(_schema(source), _schema(target), root)
    map_file = result.folder / "map.linkml-map.yaml"
    data = yaml.safe_load(map_file.read_text())
    data["source_schema"] = "does-not-exist.yaml"
    (result.folder / "map.linkml-map.yaml").write_text(
        yaml.safe_dump(data), encoding="utf-8")
    validation = validate_spec(map_file)
    assert not validation.ok
    assert any("engine load failed" in e for e in validation.errors)
