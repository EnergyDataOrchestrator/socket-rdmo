"""CLI surface for the transformation registry (FEAT-015 / CF2-012-T02-S01)."""

from __future__ import annotations

from pathlib import Path

import yaml

from rdmo_steward.cli import main

VALID_MAP = {
    "id": "https://w3id.org/edo/trafos/test-to-target",
    "title": "Test → Target",
    "source_schema": "source.schema.yaml",
    "target_schema": "target.schema.yaml",
    "class_derivations": {"TargetClass": {"populated_from": "SourceClass"}},
}


def test_cli_transforms_lists_specs(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "answers__to__madmp"
    folder.mkdir()
    (folder / "map.linkml-map.yaml").write_text(
        yaml.safe_dump(VALID_MAP), encoding="utf-8")

    rc = main(["transformations", "--root", str(tmp_path)])
    out = capsys.readouterr().out

    assert rc == 0
    assert "answers__to__madmp" in out
    assert "source.schema.yaml -> target.schema.yaml" in out


def test_cli_transforms_reports_errors_with_exit_code(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "broken__to__target"
    folder.mkdir()
    (folder / "map.linkml-map.yaml").write_text("id: x\n", encoding="utf-8")

    rc = main(["transformations", "--root", str(tmp_path)])
    out = capsys.readouterr().out

    assert rc == 1
    assert "ERROR" in out
    assert "class_derivations" in out
