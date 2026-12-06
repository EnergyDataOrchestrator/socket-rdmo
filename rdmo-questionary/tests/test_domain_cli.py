"""CLI tests for the `rdmo-questionary domain` subcommand (loud exit codes)."""

from __future__ import annotations

from pathlib import Path

import yaml
from typing import cast

from rdmo_questionary.cli import main

FIXTURE = Path(__file__).parent / "fixtures" / "attributes.xml"


def test_convert_writes_default_output(tmp_path: Path) -> None:
    work = tmp_path / "rdmo"
    work.mkdir()
    xml = work / "attributes.xml"
    xml.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    rc = main(["domain", "convert", str(xml)])
    assert rc == 0
    output = work / "rdmo.linkml.yaml"
    assert output.exists()
    schema = cast(dict, yaml.safe_load(output.read_text(encoding="utf-8")))
    assert schema["name"] == "rdmo-schema"
    assert "Project" in schema["classes"]


def test_convert_explicit_output_and_id(tmp_path: Path) -> None:
    output = tmp_path / "pivot.yaml"
    rc = main(["domain", "convert", str(FIXTURE), "-o", str(output),
               "--id", "https://example.org/pivot",
               "--name", "pivot"])
    assert rc == 0
    schema = cast(dict, yaml.safe_load(output.read_text(encoding="utf-8")))
    assert schema["id"] == "https://example.org/pivot"
    assert schema["name"] == "pivot"


def test_convert_missing_input_is_loud(tmp_path: Path,
                                       capsys) -> None:
    rc = main(["domain", "convert", str(tmp_path / "nope.xml")])
    assert rc == 2
    assert "cannot read" in capsys.readouterr().err


def test_convert_broken_xml_is_loud(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "bad.xml"
    bad.write_text("<rdmo><questionset /></rdmo>", encoding="utf-8")
    rc = main(["domain", "convert", str(bad)])
    assert rc == 1
    assert "no <attribute> elements" in capsys.readouterr().err
