"""Unit tests for the seed-project entry points (FEAT-013 slice / CF1-015).

Covers :mod:`rdmo_questionary_tui.seed` (payload, parsing, orchestration) and
the CLI ``seed-project`` command.  No live RDMO: everything runs through
:class:`FakeRdmoConnection` with canned runner output.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rdmo_questionary_tui import cli
from rdmo_questionary_tui.dropin import EXIT_ERROR, EXIT_OK
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection
from rdmo_questionary_tui.seed import (
    DEFAULT_TITLE,
    RUNNER,
    SeedResult,
    parse_seed,
    seed_payload,
    seed_project,
)

SEED_STDOUT = "EXISTS project 14: Active power generation through a photovoltaic installation in February 2023\n"


def test_seed_payload_drives_the_shared_runner():
    script = seed_payload(Path("/abs/seed.xml"), "Some title", "admin")
    # the runner is exec'd by path — one single seed implementation
    assert str(RUNNER) in script
    assert "seed_project.py" in script
    assert "spec.loader.exec_module(mod)" in script
    assert "'--xml', '/abs/seed.xml'" in script
    assert "'--title', 'Some title'" in script
    assert "'--owner', 'admin'" in script
    # a failing runner must fail the payload (bridge raises RuntimeError)
    assert "if rc:" in script and "sys.exit(rc)" in script
    # bridge pattern: Django is set up inside the instance env only
    assert "django.setup" in script


def test_parse_seed_reads_exists_and_imported():
    parsed = parse_seed(SEED_STDOUT)
    assert parsed.status == "EXISTS"
    assert parsed.project_id == 14
    assert parsed.created is False
    assert "Already present" in parsed.render()
    imported = parse_seed("parsed values: 3\nIMPORTED project 42: New Seed\n")
    assert imported.status == "IMPORTED"
    assert imported.project_id == 42
    assert imported.created is True
    assert "Seeded: project #42" in imported.render()


def test_parse_seed_without_result_line_raises():
    with pytest.raises(ValueError, match="EXISTS/IMPORTED"):
        parse_seed("nothing useful\n")


def test_seed_project_runs_payload_and_parses():
    conn = FakeRdmoConnection(stdout=SEED_STDOUT)
    result = seed_project(conn, title="T", owner="steward")
    assert isinstance(result, SeedResult)
    assert result.project_id == 14
    assert len(conn.calls) == 1
    assert "'--owner', 'steward'" in conn.calls[0]


def test_seed_project_failure_surfaces_as_runtime_error():
    class Failing(FakeRdmoConnection):
        def run_python(self, script):
            import subprocess
            return subprocess.CompletedProcess(
                args=["fake"], returncode=1, stdout="",
                stderr="ERROR: no seed XML at /abs/seed.xml")

    with pytest.raises(RuntimeError, match="no seed XML"):
        seed_project(Failing())


# ---------------------------------------------------------------------------
# CLI seed-project (dry-run must never execute)
# ---------------------------------------------------------------------------
@pytest.fixture
def fake_conn(monkeypatch):
    conn = FakeRdmoConnection(stdout=SEED_STDOUT)
    monkeypatch.setattr(cli, "_make_conn", lambda args: conn)
    return conn


def test_cli_seed_project_runs_and_parses(fake_conn, capsys):
    rc = cli.main(["seed-project", "--title", "T", "--owner", "steward"])
    assert rc == EXIT_OK
    assert "Already present: project #14" in capsys.readouterr().out
    assert len(fake_conn.calls) == 1


def test_cli_seed_project_defaults_use_shared_seed(fake_conn):
    cli.main(["seed-project"])
    assert f"'{RUNNER}'" in fake_conn.calls[0]
    assert f"'--title', '{DEFAULT_TITLE}'" in fake_conn.calls[0]


def test_cli_seed_project_dry_run_never_executes(fake_conn, capsys):
    rc = cli.main(["--dry-run", "seed-project"])
    assert rc == EXIT_OK
    assert "payload" in capsys.readouterr().out
    assert fake_conn.calls == []


def test_cli_seed_project_error_exits_one(fake_conn, monkeypatch, capsys):
    def failing(conn, **kwargs):
        raise RuntimeError("boom")

    from rdmo_questionary_tui import seed as seed_mod

    monkeypatch.setattr(seed_mod, "seed_project", failing)
    monkeypatch.setattr(cli, "seed_project", failing)
    rc = cli.main(["seed-project"])
    assert rc == EXIT_ERROR
    assert "boom" in capsys.readouterr().err


def test_seed_module_never_imports_django():
    """The outer half must stay Django-free (bridge pattern)."""
    from pathlib import Path

    import rdmo_questionary_tui.seed as module

    text = Path(module.__file__).read_text(encoding="utf-8")
    assert "django" not in text
