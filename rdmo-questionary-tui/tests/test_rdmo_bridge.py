"""Unit tests for the RDMO bridge (CF1-014-T01 / T03, fake backend).

No live RDMO is needed: :class:`FakeRdmoConnection` is dependency-injected per
call so the outer-half of the bridge is exercised in isolation.
"""

from __future__ import annotations

import subprocess

import pytest

from rdmo_questionary_tui import rdmo_bridge, orm_ops
from rdmo_questionary_tui.variants import OEP


def test_fake_connection_records_calls_and_returns_stdout():
    conn = rdmo_bridge.FakeRdmoConnection(stdout="hello\n")
    result = conn.run_python("print(1)")
    assert result.returncode == 0
    assert result.stdout == "hello\n"
    assert conn.calls == ["print(1)"]


def test_run_in_host_raises_on_nonzero_return():
    class Boom(rdmo_bridge.RdmoConnection):
        def run_python(self, script):
            return subprocess.CompletedProcess(["x"], 1, stdout="", stderr="kaboom")

    with pytest.raises(RuntimeError, match="kaboom"):
        rdmo_bridge.run_in_host(Boom(), "op", "print(1)")


def test_run_in_host_returns_stdout():
    conn = rdmo_bridge.FakeRdmoConnection(stdout="RESULT {}\n")
    assert rdmo_bridge.run_in_host(conn, "op", "x") == "RESULT {}\n"


def test_default_rdmo_app_env_override(monkeypatch):
    monkeypatch.setenv("EDO_RDMO_APP", "/tmp/some/rdmo-app")
    assert rdmo_bridge.default_rdmo_app() == rdmo_bridge.Path("/tmp/some/rdmo-app")


def test_instance_python_path():
    app = rdmo_bridge.Path("/srv/rdmo-app")
    assert rdmo_bridge.instance_python(app) == rdmo_bridge.Path(
        "/srv/rdmo-app/env/bin/python"
    )


def test_host_connection_uses_instance_python_resolution(monkeypatch, tmp_path):
    env_bin = tmp_path / "env" / "bin"
    env_bin.mkdir(parents=True)
    py = env_bin / "python"
    py.write_text("#!/bin/sh\necho fake\n")
    py.chmod(0o755)
    conn = rdmo_bridge.HostRdmoConnection(rdmo_app=tmp_path)
    assert conn.python == py
    # the settings module is always configured
    assert conn.rdmo_app == tmp_path


def test_host_connection_raises_when_env_python_missing(tmp_path):
    conn = rdmo_bridge.HostRdmoConnection(rdmo_app=tmp_path)
    with pytest.raises(FileNotFoundError):
        conn.run_python("print(1)")


def test_orm_import_script_runs_within_prologue():
    script = orm_ops.import_script(OEP)
    assert script.startswith(orm_ops._PROLOGUE)
    assert "django.setup()" in script
    # imports each source file in dependency order
    assert "call_command('import'" in script
    for name in OEP.import_files:
        assert name in script
    # attributes are imported before the catalog
    assert script.index("pigeon_attributes.xml") < script.index("pigeon_catalog.xml")


def test_orm_inspect_script_scopes_to_variant_catalog_and_kit_scope():
    script = orm_ops.inspect_script(OEP)
    assert "RESULT" in script
    assert "https://kit.edu/terms/questions/catalog/pigeon" in script
    assert "https://kit.edu/terms/questions/sections/pigeon_dataset_description" in script
    assert "'options'" in script
    assert "'optionsets'" in script
    assert "https://kit.edu/terms/options" in script


def test_orm_remove_script_uses_kit_scope_and_delete_models():
    script = orm_ops.remove_script(OEP)
    assert "scope = 'https://kit.edu/terms'" in script
    for mod, cls in orm_ops._DELETE_MODELS:
        assert f"from {mod} import {cls}" in script
    assert ".delete()" in script
