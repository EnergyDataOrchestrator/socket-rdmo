"""Tests for the transformation board (Phase 3 aggregate wire-in)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rdmo_questionary.roundtrip_crate import (
    announce_verification,
    transformation_board,
)


@pytest.fixture
def crate_home(tmp_path: Path) -> Path:
    """Two crates for the same transformation + one for another key."""
    def write_crate(name: str, key: str, verdict: str, deviations: int = 0,
                    verification: dict | None = None) -> None:
        crate = tmp_path / name
        (crate / "provenance").mkdir(parents=True)
        (crate / "data" / "evidence").mkdir(parents=True)
        (crate / "provenance" / "recipe.json").write_text(json.dumps({
            "profile": "https://w3id.org/edo/trafos/roundtrip-crate/1.0",
            "created_utc": "2026-12-04T12:00:00Z",
            "transformation": {"key": key,
                               "source": key.split("__to__")[0],
                               "target": key.split("__to__", 1)[1]},
            "engines": {"linkml-map": {"spec_file": "map.linkml-map.yaml"}},
        }))
        # the parity verdict lives in the evidence, not the recipe
        (crate / "data" / "evidence" / "parity.json").write_text(json.dumps({
            "verdict": verdict, "deviation_count": deviations}))
        if verification is not None:
            (crate / "provenance" / "verification.json").write_text(
                json.dumps(verification))

    write_crate("20261204-100000-a__to__b", "a__to__b", "DEVIATIONS", 3)
    write_crate("20261204-110000-a__to__b", "a__to__b", "IDENTICAL",
                verification={"verdict": "REPRODUCIBLE"})
    write_crate("20261204-120000-c__to__d", "c__to__d", "IDENTICAL")
    # a corrupt crate must not break the board
    (tmp_path / "20261204-130000-e__to__f").mkdir()
    (tmp_path / "20261204-130000-e__to__f" / "provenance").mkdir()
    return tmp_path


def test_board_folds_crates_into_aggregates(crate_home: Path) -> None:
    board = {entry["key"]: entry for entry in transformation_board(crate_home)}
    assert sorted(board) == ["a__to__b", "c__to__d"]

    a = board["a__to__b"]
    # two provenance entries, latest wins: IDENTICAL + reproducible
    assert a["status"] == "parity-identical"
    assert len(a["provenance"]) == 2
    assert a["provenance"][-1]["crate"] == "20261204-110000-a__to__b"
    assert a["provenance"][-1]["reproducible"] is True
    assert a["provenance"][0]["deviation_count"] == 3

    c = board["c__to__d"]
    assert c["status"] == "parity-identical"
    assert c["provenance"][-1]["reproducible"] is None  # never re-executed


# -- verification announcements (Phase 3 wiring) ---------------------------------

class _FakeBus:
    """Records publish calls (topic, payload, header) — never raises."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def publish(self, topic, payload, header, flush=True):
        self.calls.append((topic, payload, header))
        return header


def test_announce_publishes_the_declared_event(crate_home: Path) -> None:
    bus = _FakeBus()
    ok = announce_verification(crate_home / "20261204-110000-a__to__b", client=bus)
    assert ok is True
    topic, payload, header = bus.calls[0]
    assert topic == "edo.transformations.v1"
    transformation = payload["transformation"]
    assert transformation["key"] == "a__to__b"
    assert transformation["status"] == "parity-identical"
    assert transformation["crate"] == "20261204-110000-a__to__b"
    assert transformation["verified_utc"]  # set
    # the header follows the 6-header contract on the declared schema_id
    assert header.schema_id == "edo.transformations.v1"
    assert header.socket_id == "regimo-core"
    assert "a__to__b" in header.lineage


def test_announce_reports_deviations(crate_home: Path) -> None:
    bus = _FakeBus()
    announce_verification(crate_home / "20261204-100000-a__to__b", client=bus)
    _, payload, _ = bus.calls[0]
    assert payload["transformation"]["status"] == "parity-deviations"
    assert payload["transformation"]["deviation_count"] == 3


def test_announce_without_client_is_a_noop(crate_home: Path) -> None:
    assert announce_verification(
        crate_home / "20261204-110000-a__to__b", client=None) is False


def test_announce_never_raises_on_bad_crate(crate_home: Path) -> None:
    # corrupt crate: no recipe/parity → warning + False, no exception
    assert announce_verification(
        crate_home / "20261204-130000-e__to__f", client=_FakeBus()) is False


def test_announce_unknown_parity_verdict_is_loud_but_quiet(
        crate_home: Path) -> None:
    # a crate with an unknown verdict must not crash the verify command
    bad = crate_home / "20261204-140000-g__to__h"
    (bad / "provenance").mkdir(parents=True)
    (bad / "data" / "evidence").mkdir(parents=True)
    (bad / "provenance" / "recipe.json").write_text(json.dumps(
        {"transformation": {"key": "g__to__h"}}))
    (bad / "data" / "evidence" / "parity.json").write_text(json.dumps(
        {"verdict": "MYSTERY"}))
    assert announce_verification(bad, client=_FakeBus()) is False


def test_board_of_missing_home_is_empty(tmp_path: Path) -> None:
    assert transformation_board(tmp_path / "nope") == []


def test_board_skips_crates_without_transformation_key(tmp_path: Path) -> None:
    crate = tmp_path / "20261204-100000-x"
    (crate / "provenance").mkdir(parents=True)
    (crate / "provenance" / "recipe.json").write_text(json.dumps({"profile": "p"}))
    assert transformation_board(tmp_path) == []
