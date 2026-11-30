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


def test_orm_remove_script_is_variant_scoped_and_bottom_up():
    script = orm_ops.remove_script(OEP)
    # imports the models involved in the scoped delete
    for cls in ("Catalog", "Section", "Page", "QuestionSet", "Question"):
        assert "from rdmo.questions.models import" in script
        assert cls in script
    # binds this variant's own catalog + section URIs
    for u in OEP.catalog_uris:
        assert repr(u) in script
    for u in OEP.section_uris:
        assert repr(u) in script
    # variant-scoped: keeps the user's other catalogs
    assert "kept_catalogs" in script
    assert "exclude(uri__in=catalog_uris)" in script
    # deletes children before parents (bottom-up), in the delete phase
    assert script.index("\nout['questions'], _ = Question.objects.filter") < \
        script.index("\nout['questionsets'], _ = QuestionSet.objects.filter")
    assert script.index("\nout['questionsets'], _ = QuestionSet.objects.filter") < \
        script.index("\nout['pages'], _ = Page.objects.filter")
    assert script.index("\nout['pages'], _ = Page.objects.filter") < \
        script.index("\nout['sections'], _ = Section.objects.filter")
    # emits a parseable result marker
    assert "RESULT" in script
    assert "json.dumps(out, sort_keys=True)" in script


def test_orm_remove_script_deletes_only_unreferenced_kit_content():
    script = orm_ops.remove_script(OEP)
    # the attribute GC is ancestor-aware: it protects referenced attributes and
    # their ancestors (because Attribute.parent CASCADEs), so it never wipes a
    # kept question's attribute or its parents.
    assert "_protected" in script
    assert "set(_id2o) - _protected" in script  # delete only unprotected kit attrs
    assert "parent_id is not None" in script  # climb the parent tree
    # optionsets / options are M2M-through only; a plain orphan check is fine
    assert "questions__isnull=True" in script  # optionset GC
    assert "optionsets__isnull=True" in script  # option GC
    # the object deletes are ID-based, never a URI-based blanket delete
    assert "objects.filter(" in script and ".delete()" in script
