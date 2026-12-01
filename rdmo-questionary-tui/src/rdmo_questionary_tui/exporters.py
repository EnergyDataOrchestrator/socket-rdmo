"""Exporter management for the questionary TUI (FEAT-011 slice, CF1-014).

Discovers the ``*-exporter`` packages under ``components/socket-rdmo/`` and
installs / de-installs them into a running RDMO instance — the same wiring the
proven ``edo-infra install-exporter`` performs for the maDMP exporter, but
**generic**: any future exporter is auto-detected from the repo layout and
declares how it registers itself in its ``pyproject.toml``:

```toml
[tool.edo-exporter]
plugin_key    = "madmp"                                # PROJECT_EXPORTS key
label         = "maDMP Export Plugin"
plugin_class  = "rdmo_madmp_exporter.rdmo.MaDMPExport"
url_prefix    = "madmp"                                # api/v1/<prefix>/
```

Install (idempotent):
1. ``uv pip install -e <exporter>`` into the instance env (uv-managed, no pip).
2. Append a marked ``PROJECT_EXPORTS += [(…)]`` block to
   ``config/settings/local.py`` (RDMO's base settings define the four standard
   exports; local.py loads last, so ``+=`` extends them).
3. Insert ``path('api/v1/<prefix>/', include('<package>.urls'))`` into
   ``config/urls.py`` after the ``api/v1/`` include anchor.
4. Verify via the instance env python (``get_plugins('PROJECT_EXPORTS')`` +
   ``reverse()``).

De-install strips steps 2–3 (the editable package stays in the env — pure
de-registration, nothing else depends on the lines).  A running RDMO server
needs a reload/restart to pick up settings/urls changes either way.

File patching happens in the **outer** env (plain text edits, no Django) —
only the verification runs through the :mod:`rdmo_questionary_tui.rdmo_bridge`.
Install state is derived from the config files, never from the running
instance's database — the tool must not rely on any live-instance state.
"""

from __future__ import annotations

import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host

#: repo-root-relative home of the exporter packages
EXPORTER_ROOT = Path(__file__).resolve().parents[5] / "components" / "socket-rdmo"

#: per-exporter marker written above the PROJECT_EXPORTS line in local.py
MARKER_FMT = "# --- {package} exporter (managed by rdmo-questionary-tui) ---"

#: anchor in config/urls.py the API include is inserted after
URL_ANCHOR = "path('api/v1/', include('rdmo.core.urls.v1'))"


@dataclass(frozen=True)
class ExporterSpec:
    """One detected ``*-exporter`` package and how it registers in RDMO."""

    key: str          # folder name, e.g. "madmp-exporter"
    package: str      # import name, e.g. "rdmo_madmp_exporter"
    path: Path        # components/socket-rdmo/madmp-exporter
    plugin_key: str   # PROJECT_EXPORTS key, e.g. "madmp"
    label: str        # plugin label shown in the RDMO UI
    plugin_class: str # export plugin class path
    url_prefix: str   # api/v1/<url_prefix>/ include prefix

    @property
    def plugin_entry(self) -> str:
        return (f"PROJECT_EXPORTS += [('{self.plugin_key}', '{self.label}', "
                f"'{self.plugin_class}')]")

    @property
    def url_line(self) -> str:
        return (f"    path('api/v1/{self.url_prefix}/', "
                f"include('{self.package}.urls')),")


def discover_exporters(root: Path | None = None) -> list[ExporterSpec]:
    """Detect ``*-exporter`` packages under the socket-rdmo component dir.

    An exporter is a directory ``<key>-exporter`` with a ``pyproject.toml``
    and an src layout (``src/<package>/``).  Registration metadata comes from
    ``[tool.edo-exporter]``; sane defaults keep discovery working for
    exporters that do not carry the table yet.
    """
    root = root or EXPORTER_ROOT
    specs: list[ExporterSpec] = []
    if not root.is_dir():
        return specs
    for path in sorted(root.glob("*-exporter")):
        pyproject = path / "pyproject.toml"
        if not pyproject.is_file():
            continue
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        name = data.get("project", {}).get("name")
        if not name:
            continue
        package = name.replace("-", "_")
        meta = data.get("tool", {}).get("edo-exporter", {})
        default_key = package.removeprefix("rdmo_").removesuffix("_exporter")
        specs.append(ExporterSpec(
            key=path.name,
            package=package,
            path=path.resolve(),
            plugin_key=meta.get("plugin_key", default_key),
            label=meta.get("label", name),
            plugin_class=meta.get("plugin_class", f"{package}.rdmo.Export"),
            url_prefix=meta.get("url_prefix", default_key),
        ))
    return specs


def get_exporter(key: str, root: Path | None = None) -> ExporterSpec:
    """Look a detected exporter up by folder key (raises ``KeyError``)."""
    for spec in discover_exporters(root):
        if spec.key == key:
            return spec
    raise KeyError(f"no exporter detected under {root or EXPORTER_ROOT} "
                   f"with key {key!r}")


# ---------------------------------------------------------------------------
# install state (read side — pure text checks, no subprocess, no live DB)
# ---------------------------------------------------------------------------
def registration_lines(spec: ExporterSpec, local_py: Path,
                       urls_py: Path) -> tuple[bool, bool]:
    """``(registered_in_settings, wired_in_urls)`` for the spec."""
    local_text = local_py.read_text(encoding="utf-8") if local_py.is_file() else ""
    urls_text = urls_py.read_text(encoding="utf-8") if urls_py.is_file() else ""
    registered = (MARKER_FMT.format(package=spec.package) in local_text
                  or spec.plugin_entry in local_text)
    wired = f"include('{spec.package}.urls')" in urls_text
    return registered, wired


def is_installed(spec: ExporterSpec, rdmo_app: Path) -> bool:
    """An exporter counts as installed when settings *and* urls are wired."""
    registered, wired = registration_lines(
        spec, rdmo_app / "config" / "settings" / "local.py",
        rdmo_app / "config" / "urls.py")
    return registered and wired


# ---------------------------------------------------------------------------
# write side — patch local.py / urls.py
# ---------------------------------------------------------------------------
def write_registration(spec: ExporterSpec, rdmo_app: Path) -> tuple[bool, bool]:
    """Idempotently add the settings block and the urls include.

    Returns ``(added_settings, added_urls)`` — ``False`` means the line was
    already there.
    """
    local_py = rdmo_app / "config" / "settings" / "local.py"
    urls_py = rdmo_app / "config" / "urls.py"

    added_settings = False
    text = local_py.read_text(encoding="utf-8")
    if (MARKER_FMT.format(package=spec.package) not in text
            and spec.plugin_entry not in text):
        block = (f"\n\n{MARKER_FMT.format(package=spec.package)}\n"
                 f"{spec.plugin_entry}\n")
        local_py.write_text(text.rstrip() + block, encoding="utf-8")
        added_settings = True

    added_urls = False
    lines = urls_py.read_text(encoding="utf-8").splitlines(keepends=True)
    if f"include('{spec.package}.urls')" not in "".join(lines):
        anchor = next((i for i, line in enumerate(lines)
                       if URL_ANCHOR in line), None)
        if anchor is None:
            raise RuntimeError(
                f"could not find the api/v1 include anchor in {urls_py}; "
                f"add this line manually:\n{spec.url_line}")
        lines.insert(anchor + 1, spec.url_line + "\n")
        urls_py.write_text("".join(lines), encoding="utf-8")
        added_urls = True
    return added_settings, added_urls


def strip_registration(spec: ExporterSpec, rdmo_app: Path) -> tuple[bool, bool]:
    """Remove the settings block and the urls include (idempotent).

    Returns ``(removed_settings, removed_urls)``.  The editable package stays
    installed in the env — de-install is pure de-registration.
    """
    local_py = rdmo_app / "config" / "settings" / "local.py"
    urls_py = rdmo_app / "config" / "urls.py"

    removed_settings = False
    lines = local_py.read_text(encoding="utf-8").splitlines(keepends=True)
    keep: list[str] = []
    for line in lines:
        if spec.plugin_entry in line or spec.plugin_class in line:
            # drop the registration line plus a directly preceding managed
            # marker comment (ours or a legacy "edo-infra install-exporter")
            removed_settings = True
            if keep and keep[-1].lstrip().startswith("# ---"):
                keep.pop()
            continue
        keep.append(line)
    if removed_settings:
        local_py.write_text("".join(keep), encoding="utf-8")

    urls_lines = urls_py.read_text(encoding="utf-8").splitlines(keepends=True)
    keep = [line for line in urls_lines
            if f"include('{spec.package}.urls')" not in line]
    removed_urls = len(keep) != len(urls_lines)
    if removed_urls:
        urls_py.write_text("".join(keep), encoding="utf-8")
    return removed_settings, removed_urls


# ---------------------------------------------------------------------------
# package install + verification (instance env / uv)
# ---------------------------------------------------------------------------
def install_package(spec: ExporterSpec, rdmo_app: Path,
                    uv_exe: str = "uv") -> bool:
    """``uv pip install -e`` the exporter into the instance env.

    Returns ``True`` when a package install actually ran, ``False`` when the
    package is already importable (idempotent, like edo-infra's installer).
    """
    env_python = rdmo_app / "env" / "bin" / "python"
    probe = subprocess.run(
        [str(env_python), "-c", f"import {spec.package}"],
        cwd=str(rdmo_app), text=True, capture_output=True)
    if probe.returncode == 0:
        return False
    result = subprocess.run(
        [uv_exe, "pip", "install", "--python", str(env_python), "-e",
         str(spec.path)],
        cwd=str(rdmo_app), text=True, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"uv pip install failed for {spec.key}: "
            f"{(result.stderr or result.stdout).strip()}")
    return True


VERIFY_SCRIPT = (
    "import django, os; "
    "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
    "django.setup(); "
    "from rdmo.core.plugins import get_plugins; "
    "plugins = get_plugins('PROJECT_EXPORTS'); "
    "assert {plugin_key!r} in plugins, {plugin_key!r} + ' plugin not registered'; "
    "p = plugins[{plugin_key!r}]; "
    "print('  plugin:', p.label, '|', p.class_name)"
)


def verify(spec: ExporterSpec, conn: RdmoConnection) -> str:
    """Confirm plugin registration inside the instance env.

    Only the ``PROJECT_EXPORTS`` registration is asserted generically — API
    route names are exporter-specific (the urls wiring itself is checked on
    the config-file level by :func:`registration_lines`).
    """
    script = VERIFY_SCRIPT.format(plugin_key=spec.plugin_key)
    return run_in_host(conn, "verify-exporter", script).strip()


def install_exporter(spec: ExporterSpec, rdmo_app: Path,
                     conn: RdmoConnection | None = None,
                     uv_exe: str = "uv") -> str:
    """Full install: package, settings, urls, verification.  Human summary."""
    rdmo_app = rdmo_app.resolve()
    installed_pkg = install_package(spec, rdmo_app, uv_exe=uv_exe)
    added_settings, added_urls = write_registration(spec, rdmo_app)
    lines = [f"{spec.key}: "
             + ("package installed" if installed_pkg
                else "package already importable")
             + (", settings registered" if added_settings
                else ", settings already registered")
             + (", urls wired" if added_urls
                else ", urls already wired")]
    if conn is None:
        conn = HostRdmoConnection(rdmo_app=rdmo_app)
    try:
        lines.append(verify(spec, conn))
    except (RuntimeError, OSError) as exc:
        lines.append(f"verification FAILED: {exc}")
    lines.append("(reload/restart the RDMO server to pick up the changes)")
    return "\n".join(lines)


def remove_exporter(spec: ExporterSpec, rdmo_app: Path) -> str:
    """De-register the exporter (settings + urls).  Human summary."""
    removed_settings, removed_urls = strip_registration(spec, rdmo_app)
    return (f"{spec.key}: "
            + ("settings de-registered" if removed_settings
               else "settings were not registered")
            + ", "
            + ("urls unwired" if removed_urls
               else "urls were not wired")
            + " (the package stays installed in the env; "
              "reload/restart the RDMO server)")
