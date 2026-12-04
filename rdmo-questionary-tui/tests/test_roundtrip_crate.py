"""Round-trip RO-Crate tests (CF2-014-T01-S02 writer + T02-S01 verifier).

Offline in the sense of "no RDMO instance" — the fixture round trip runs the
real engines (bespoke bundled baseline + linkml-map spec) over the ground
truth seed, exactly like ``verify_m1_parity.py`` and the engine tests.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from rdmo_questionary_tui.roundtrip_crate import (
    PROFILE_ID,
    CrateError,
    execute_roundtrip,
    read_crate,
    verify_crate,
    write_crate,
)

REPO = Path(__file__).resolve().parents[4]
SEED = REPO / "testing/rdmo/project-measurement-02/ground-truth-answers.json"
SPEC = REPO / "schema/transformations/answers__to__madmp/map.linkml-map.yaml"


@pytest.fixture(scope="module")
def record() -> dict:
    return execute_roundtrip(SPEC, SEED)


def test_execute_roundtrip_runs_both_engines_with_evidence(record: dict) -> None:
    assert record["profile"] == PROFILE_ID
    assert set(record["outputs"]) == {"linkml-map", "bespoke"}
    assert record["transformation"]["key"] == "answers__to__madmp"
    # inputs recorded with hashes: seed + both specs + referenced schemas
    names = {entry["name"] for entry in record["inputs"]}
    assert {"seed", "spec", "bespoke_spec", "source_schema", "target_schema"} <= names
    assert all(len(entry["sha256"]) == 64 for entry in record["inputs"])
    # the fixture round trip is the M1 gate: structural + parity must be clean
    for engine, checks in record["evidence"]["structural"].items():
        assert checks["failed"] == [], f"{engine}: {checks}"
    assert record["evidence"]["parity"]["verdict"] == "IDENTICAL"


def test_write_crate_layout_matches_profile(record: dict, tmp_path: Path) -> None:
    crate = write_crate(record, tmp_path, stamp="20261203-120000")
    assert crate.name == "20261203-120000-answers__to__madmp"
    for relative in (
        "ro-crate-metadata.json",
        "provenance/recipe.json",
        "data/inputs/ground-truth-answers.json",
        "data/spec/map.linkml-map.yaml",
        "data/outputs/linkml-map.json",
        "data/outputs/bespoke.json",
        "data/evidence/structural.json",
        "data/evidence/parity.json",
    ):
        assert (crate / relative).is_file(), f"missing {relative}"
    recipe = json.loads((crate / "provenance" / "recipe.json").read_text())
    assert recipe["profile"] == PROFILE_ID
    assert {entry["name"] for entry in recipe["manifest"]} == {
        entry["name"] for entry in record["inputs"]}
    metadata = json.loads(
        (crate / "ro-crate-metadata.json").read_text())
    graph = {node["@id"]: node for node in metadata["@graph"]}
    assert "conformsTo" in graph["ro-crate-metadata.json"]
    # RO-Crate 1.1: the root Data Entity must be a Dataset at "./"
    assert graph["./"]["@type"] == "Dataset"
    # required + recommended root properties (ro-crate-java validates these)
    assert graph["./"]["name"]
    assert graph["./"]["description"]
    assert graph["./"]["license"]["@id"] == "https://spdx.org/licenses/MIT"
    assert graph["./"]["datePublished"]
    assert graph["./"]["conformsTo"] == [{"@id": PROFILE_ID}]
    # every hasPart target must resolve to an entity in the graph, and the
    # crate tree must be represented (dirs as Dataset, files as File)
    for node in metadata["@graph"]:
        for part in node.get("hasPart", []):
            assert part["@id"] in graph, \
                f"dangling hasPart {part['@id']!r} in {node['@id']!r}"
    assert graph["data/"]["@type"] == "Dataset"
    assert graph["provenance/recipe.json"]["@type"] == "File"
    assert graph["data/outputs/linkml-map.json"]["@type"] == "File"


def test_read_crate_rejects_missing_recipe_and_tampered_input(
        record: dict, tmp_path: Path) -> None:
    crate = write_crate(record, tmp_path)
    assert read_crate(crate).recipe["profile"] == PROFILE_ID

    not_a_crate = tmp_path / "empty"
    not_a_crate.mkdir()
    with pytest.raises(CrateError, match="no provenance/recipe.json"):
        read_crate(not_a_crate)

    tampered = write_crate(record, tmp_path, stamp="20261203-130000")
    seed = tampered / "data/inputs/ground-truth-answers.json"
    seed.write_text(seed.read_text() + "\n")  # any byte change must be caught
    with pytest.raises(CrateError, match="hash mismatch"):
        read_crate(tampered)


def test_verify_crate_reproducible_on_moved_crate(record: dict, tmp_path: Path) -> None:
    crate = write_crate(record, tmp_path)
    moved = tmp_path / "moved-anywhere"
    shutil.move(str(crate), str(moved))  # self-sufficiency: crate anywhere
    result = verify_crate(moved)
    assert result.ok, result.render()
    assert result.verdict == "REPRODUCIBLE"
    assert "REPRODUCIBLE" in result.render()


def test_verify_crate_flags_recorded_output_tampering(
        record: dict, tmp_path: Path) -> None:
    crate = write_crate(record, tmp_path, stamp="20261203-140000")
    output = crate / "data/outputs/linkml-map.json"
    document = json.loads(output.read_text())
    first_section = next(iter(document))
    document[first_section] = "tampered"
    output.write_text(json.dumps(document))
    result = verify_crate(crate)
    assert not result.ok
    assert result.verdict == "NOT REPRODUCIBLE"
    assert any("linkml-map" in reason for reason in result.reasons)
