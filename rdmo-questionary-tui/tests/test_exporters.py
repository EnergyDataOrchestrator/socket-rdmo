"""Unit tests for the exporter manager (FEAT-011 slice).

Covers :mod:`rdmo_questionary_tui.exporters` — discovery (incl. the real
madmp-exporter metadata), install-state reading from config files (never from
a running instance), idempotent patching/unpatching of ``local.py`` /
``urls.py``, the uv package install and the CLI surface.  No live RDMO.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from rdmo_questionary_tui import cli, exporters
from rdmo_questionary_tui.dropin import EXIT_OK
from rdmo_questionary_tui.rdmo_bridge import FakeRdmoConnection

LOCAL_PY = """# local settings
DEBUG = True
"""

URLS_PY = """from django.urls import include, path

urlpatterns = [
    path('api/v1/', include('rdmo.core.urls.v1')),
]
"""


@pytest.fixture
def rdmo_app(tmp_path: Path) -> Path:
    app = tmp_path / "rdmo-app"
    (app / "config" / "settings").mkdir(parents=True)
    (app / "config").mkdir(parents=True, exist_ok=True)
    (app / "config" / "settings" / "local.py").write_text(LOCAL_PY,
                                                          encoding="utf-8")
    (app / "config" / "urls.py").write_text(URLS_PY, encoding="utf-8")
    return app


@pytest.fixture
def exporter_root(tmp_path: Path) -> Path:
    root = tmp_path / "socket-rdmo"
    demo = root / "demo-exporter"
    (demo / "src" / "rdmo_demo_exporter").mkdir(parents=True)
    (demo / "pyproject.toml").write_text(
        '[project]\nname = "rdmo-demo-exporter"\n\n'
        '[tool.edo-exporter]\nplugin_key = "demo"\n'
        'label = "Demo Export"\n'
        'plugin_class = "rdmo_demo_exporter.rdmo.DemoExport"\n'
        'url_prefix = "demo"\n',
        encoding="utf-8")
    (demo / "src" / "rdmo_demo_exporter" / "__init__.py").write_text("",
                                                                    encoding="utf-8")
    return root


# ---------------------------------------------------------------------------
# discovery — including the real madmp-exporter in this repo
# ---------------------------------------------------------------------------
def test_discover_reads_tool_edo_exporter_metadata(exporter_root: Path):
    specs = exporters.discover_exporters(exporter_root)
    assert [s.key for s in specs] == ["demo-exporter"]
    spec = specs[0]
    assert spec.package == "rdmo_demo_exporter"
    assert spec.plugin_key == "demo"
    assert spec.label == "Demo Export"
    assert spec.plugin_class == "rdmo_demo_exporter.rdmo.DemoExport"
    assert spec.url_prefix == "demo"
    assert spec.plugin_entry == (
        "PROJECT_EXPORTS += [('demo', 'Demo Export', "
        "'rdmo_demo_exporter.rdmo.DemoExport')]")
    assert spec.url_line == (
        "    path('api/v1/demo/', include('rdmo_demo_exporter.urls')),")


def test_discover_defaults_without_metadata(tmp_path: Path):
    root = tmp_path / "socket-rdmo"
    bare = root / "bare-exporter"
    bare.mkdir(parents=True)
    (bare / "pyproject.toml").write_text(
        '[project]\nname = "rdmo-bare-exporter"\n', encoding="utf-8")
    spec = exporters.discover_exporters(root)[0]
    assert spec.package == "rdmo_bare_exporter"
    # derived defaults: rdmo_ prefix / _exporter suffix stripped
    assert spec.plugin_key == "bare"
    assert spec.url_prefix == "bare"
    assert spec.plugin_class == "rdmo_bare_exporter.rdmo.Export"


def test_discover_finds_madmp_exporter_in_this_repo():
    specs = exporters.discover_exporters()
    assert [s.key for s in specs] == ["madmp-exporter"]
    spec = specs[0]
    assert spec.package == "rdmo_madmp_exporter"
    assert spec.plugin_key == "madmp"
    assert spec.label == "maDMP Export Plugin"
    assert spec.plugin_class == "rdmo_madmp_exporter.rdmo.MaDMPExport"
    assert spec.url_prefix == "madmp"


def test_get_exporter_unknown_key_raises(exporter_root: Path):
    with pytest.raises(KeyError, match="nope"):
        exporters.get_exporter("nope", exporter_root)


# ---------------------------------------------------------------------------
# install state — from config files only (never the live instance)
# ---------------------------------------------------------------------------
def test_is_installed_follows_the_config_files(exporter_root, rdmo_app):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    assert exporters.is_installed(spec, rdmo_app) is False
    exporters.write_registration(spec, rdmo_app)
    assert exporters.is_installed(spec, rdmo_app) is True
    exporters.strip_registration(spec, rdmo_app)
    assert exporters.is_installed(spec, rdmo_app) is False


def test_registration_lines_tolerate_missing_files(exporter_root, tmp_path):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    assert exporters.registration_lines(spec, tmp_path / "x.py",
                                        tmp_path / "y.py") == (False, False)


# ---------------------------------------------------------------------------
# write side — idempotent patch / unpatch
# ---------------------------------------------------------------------------
def test_write_registration_is_idempotent(exporter_root, rdmo_app):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    assert exporters.write_registration(spec, rdmo_app) == (True, True)
    assert exporters.write_registration(spec, rdmo_app) == (False, False)

    local_text = (rdmo_app / "config" / "settings" / "local.py").read_text()
    assert "PROJECT_EXPORTS += [('demo'" in local_text
    assert "managed by rdmo-questionary-tui" in local_text
    urls_text = (rdmo_app / "config" / "urls.py").read_text()
    # inserted after the api/v1 anchor
    assert urls_text.index("api/v1/demo/") > urls_text.index("api/v1/', include")
    assert urls_text.count("api/v1/demo/") == 1


def test_write_registration_without_anchor_raises(exporter_root, tmp_path):
    app = tmp_path / "app"
    (app / "config" / "settings").mkdir(parents=True)
    (app / "config" / "settings" / "local.py").write_text("", encoding="utf-8")
    (app / "config" / "urls.py").write_text("urlpatterns = []\n",
                                            encoding="utf-8")
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    with pytest.raises(RuntimeError, match="anchor"):
        exporters.write_registration(spec, app)


def test_strip_registration_is_idempotent(exporter_root, rdmo_app):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    exporters.write_registration(spec, rdmo_app)
    assert exporters.strip_registration(spec, rdmo_app) == (True, True)
    assert exporters.strip_registration(spec, rdmo_app) == (False, False)
    assert (rdmo_app / "config" / "settings" / "local.py").read_text().strip() \
        == LOCAL_PY.strip()
    assert (rdmo_app / "config" / "urls.py").read_text() == URLS_PY


def test_strip_recognises_the_older_edo_infra_marker(exporter_root, rdmo_app):
    """A previously patched instance (edo-infra marker) is still removable."""
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    local_py = rdmo_app / "config" / "settings" / "local.py"
    local_py.write_text(
        LOCAL_PY + "\n# --- demo exporter (managed by edo-infra "
        "install-exporter) ---\n" + spec.plugin_entry + "\n",
        encoding="utf-8")
    removed_settings, _ = exporters.strip_registration(spec, rdmo_app)
    assert removed_settings is True
    text = local_py.read_text()
    assert "managed by" not in text
    assert "PROJECT_EXPORTS" not in text


def test_strip_keeps_other_exporters(exporter_root, rdmo_app):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    exporters.write_registration(spec, rdmo_app)
    other = "PROJECT_EXPORTS += [('other', 'Other', 'other.rdmo.Export')]"
    local_py = rdmo_app / "config" / "settings" / "local.py"
    local_py.write_text(local_py.read_text() + other + "\n", encoding="utf-8")

    exporters.strip_registration(spec, rdmo_app)
    assert other in local_py.read_text()


# ---------------------------------------------------------------------------
# package install (uv) + full install/remove summaries
# ---------------------------------------------------------------------------
def test_install_package_skips_when_importable(exporter_root, rdmo_app,
                                                monkeypatch):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0,
                                           stdout="", stderr="")

    monkeypatch.setattr(exporters.subprocess, "run", fake_run)
    assert exporters.install_package(spec, rdmo_app) is False
    assert len(calls) == 1  # only the import probe, no uv install
    assert "import rdmo_demo_exporter" in calls[0][-1]


def test_install_package_runs_uv_editable(exporter_root, rdmo_app, monkeypatch):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        rc = 1 if "import " in cmd[-1] else 0  # probe fails, uv succeeds
        return subprocess.CompletedProcess(args=cmd, returncode=rc,
                                           stdout="", stderr="")

    monkeypatch.setattr(exporters.subprocess, "run", fake_run)
    assert exporters.install_package(spec, rdmo_app) is True
    assert ["uv", "pip", "install", "--python"] == calls[1][:4]
    assert str(spec.path) in calls[1]


def test_install_package_failure_surfaces(exporter_root, rdmo_app,
                                          monkeypatch):
    spec = exporters.get_exporter("demo-exporter", exporter_root)

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(args=cmd, returncode=1,
                                           stdout="", stderr="boom")

    monkeypatch.setattr(exporters.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="boom"):
        exporters.install_package(spec, rdmo_app)


def test_install_exporter_summarises_and_verifies(exporter_root, rdmo_app,
                                                  monkeypatch):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    monkeypatch.setattr(exporters, "install_package",
                        lambda spec, app, uv_exe="uv": False)
    conn = FakeRdmoConnection(stdout="  plugin: Demo Export | x.DemoExport\n")
    summary = exporters.install_exporter(spec, rdmo_app, conn=conn)
    assert "package already importable" in summary
    assert "settings registered" in summary
    assert "urls wired" in summary
    assert "Demo Export" in summary
    # the verify payload asserts the plugin key inside the instance
    assert "'demo' in plugins" in conn.calls[0]
    assert exporters.is_installed(spec, rdmo_app)


def test_install_exporter_reports_failed_verification(exporter_root, rdmo_app,
                                                      monkeypatch):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    monkeypatch.setattr(exporters, "install_package",
                        lambda spec, app, uv_exe="uv": False)

    class Failing(FakeRdmoConnection):
        def run_python(self, script):
            return subprocess.CompletedProcess(args=["fake"], returncode=1,
                                               stdout="",
                                               stderr="not registered")

    summary = exporters.install_exporter(spec, rdmo_app, conn=Failing())
    assert "verification FAILED" in summary
    assert "not registered" in summary


def test_remove_exporter_summarises(exporter_root, rdmo_app):
    spec = exporters.get_exporter("demo-exporter", exporter_root)
    summary = exporters.remove_exporter(spec, rdmo_app)
    assert "were not registered" in summary
    assert "were not wired" in summary
    exporters.write_registration(spec, rdmo_app)
    summary = exporters.remove_exporter(spec, rdmo_app)
    assert "de-registered" in summary and "unwired" in summary


# ---------------------------------------------------------------------------
# CLI exporters list / dry-run
# ---------------------------------------------------------------------------
def test_cli_exporters_list_unknown_state_without_rdmo_app(
        exporter_root, monkeypatch, capsys):
    monkeypatch.setattr(exporters, "EXPORTER_ROOT", exporter_root)
    monkeypatch.setattr(cli, "_make_conn",
                        lambda args: FakeRdmoConnection())
    rc = cli.main(["exporters", "list"])
    assert rc == EXIT_OK
    assert "demo-exporter" in capsys.readouterr().out


def test_cli_exporters_list_reads_config_state(exporter_root, rdmo_app,
                                               monkeypatch, capsys):
    monkeypatch.setattr(exporters, "EXPORTER_ROOT", exporter_root)

    conn = FakeRdmoConnection()
    conn.rdmo_app = rdmo_app
    monkeypatch.setattr(cli, "_make_conn", lambda args: conn)
    cli.main(["exporters", "list"])
    assert "not installed" in capsys.readouterr().out
    exporters.write_registration(
        exporters.get_exporter("demo-exporter", exporter_root), rdmo_app)
    cli.main(["exporters", "list"])
    assert "INSTALLED" in capsys.readouterr().out


def test_cli_exporters_dry_run_never_touches_files(exporter_root, rdmo_app,
                                                   monkeypatch, capsys):
    monkeypatch.setattr(exporters, "EXPORTER_ROOT", exporter_root)

    conn = FakeRdmoConnection()
    conn.rdmo_app = rdmo_app
    monkeypatch.setattr(cli, "_make_conn", lambda args: conn)
    rc = cli.main(["--dry-run", "exporters", "install", "demo-exporter"])
    assert rc == EXIT_OK
    assert "PROJECT_EXPORTS += [('demo'" in capsys.readouterr().out
    assert exporters.is_installed(
        exporters.get_exporter("demo-exporter", exporter_root),
        rdmo_app) is False


def test_cli_exporters_unknown_key_exits_error(exporter_root, monkeypatch,
                                               capsys):
    monkeypatch.setattr(exporters, "EXPORTER_ROOT", exporter_root)
    monkeypatch.setattr(cli, "_make_conn",
                        lambda args: FakeRdmoConnection())
    with pytest.raises(KeyError):
        cli.main(["exporters", "install", "nope"])


def test_exporters_module_has_no_top_level_django_import():
    """The outer half must stay Django-free at import (bridge pattern).

    Payload strings that run inside the instance env (VERIFY_SCRIPT) may name
    django — only real top-level imports count.
    """
    import ast

    tree = ast.parse(Path(exporters.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("django") for a in node.names), node
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").startswith("django") is False, node
