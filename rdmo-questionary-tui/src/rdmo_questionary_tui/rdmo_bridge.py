"""Bridge to a running RDMO instance.

The only environment that has Django + rdmo models is the RDMO instance env
(``Servers/rdmo-app/env``).  This module follows the ``edo_infra`` two-phase
pattern already used in the repo:

* **outer phase** (this package, installed in the outer env): the TUI/CLI
  decides what to do and hands stdlib-only scripts to
  :meth:`RdmoConnection.run_python`.
* **inner phase** (the child process inside ``rdmo_app/env/bin/python``): runs
  ``django.setup()`` and executes the ORM operation, printing structured
  results back to stdout.

The exact child payloads live in :mod:`rdmo_questionary_tui.orm_ops`.
:class:`HostRdmoConnection` talks to a real local instance;
:class:`FakeRdmoConnection` is dependency-injected per-call for unit tests
(no live RDMO needed) — this is what makes the module testable (CF1-014-T04-S01).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: name of the Django settings module for the RDMO instance
DJANGO_SETTINGS_MODULE = "config.settings"


def default_rdmo_app() -> Path:
    """Locate the local RDMO instance, from the repo layout or env var.

    Precedence: ``EDO_RDMO_APP`` env var → a ``Servers/rdmo-app`` sibling of
    this package's enclosing repo → ``Servers/rdmo-app`` under an ``infra``
    checkout.  Resolved lazily so it can be overridden in tests.
    """
    env = os.environ.get("EDO_RDMO_APP")
    if env:
        return Path(env)

    # components/socket-rdmo/rdmo-questionary-tui/src/rdmo_questionary_tui
    # → walk up to the enclosing repo root (sibling of components/).
    repo_root = Path(__file__).resolve().parents[5]
    candidates = [
        repo_root / "infrastructure" / "Servers" / "rdmo-app",
        repo_root / "Servers" / "rdmo-app",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[0]


def instance_python(rdmo_app: Path) -> Path:
    """Absolute path to the RDMO instance env python."""
    return rdmo_app / "env" / "bin" / "python"


class RdmoConnection:
    """Runs Python payloads inside a (real or fake) RDMO environment."""

    #: last canned/returned stdout — declared here so tests can re-point a
    #: connection's ``stdout`` between calls regardless of the concrete class
    stdout: str = ""

    def run_python(self, script: str) -> subprocess.CompletedProcess:
        """Execute ``script`` with Django configured; return the result."""
        raise NotImplementedError


class HostRdmoConnection(RdmoConnection):
    """Talks to a real local RDMO instance via its env python."""

    def __init__(self, rdmo_app: Path | None = None):
        # Resolve to an absolute path up front.  ``instance_python`` must yield
        # an absolute child interpreter because ``run_python`` runs it with
        # ``cwd`` set to the instance dir — a relative python path would then be
        # resolved against that cwd (not the caller's), so a relative
        # ``--rdmo-app`` would produce "No such file or directory".
        self.rdmo_app = (Path(rdmo_app) if rdmo_app else default_rdmo_app()).resolve()
        self.python = instance_python(self.rdmo_app)

    def run_python(self, script: str) -> subprocess.CompletedProcess:
        if not self.python.is_file():
            raise FileNotFoundError(
                f"RDMO instance env python not found: {self.python}"
            )
        env = os.environ.copy()
        env["DJANGO_SETTINGS_MODULE"] = DJANGO_SETTINGS_MODULE
        env["PYTHONUNBUFFERED"] = "1"
        return subprocess.run(
            [str(self.python), "-c", script],
            cwd=str(self.rdmo_app),
            env=env,
            text=True,
            capture_output=True,
        )


class FakeRdmoConnection(RdmoConnection):
    """Records calls for unit tests — never touches a live RDMO.

    ``script``s are captured in :attr:`calls`; every invocation returns a
    canned :class:`~subprocess.CompletedProcess` whose stdout can be set via
    :attr:`stdout` (default ``""``).
    """

    def __init__(self, stdout: str = ""):
        self.calls: list[str] = []
        self.stdout = stdout
        self.rdmo_app: Path | None = None

    def run_python(self, script: str) -> subprocess.CompletedProcess:
        self.calls.append(script)
        return subprocess.CompletedProcess(
            args=["fake"], returncode=0, stdout=self.stdout, stderr=""
        )


def _assert_ok(result: subprocess.CompletedProcess) -> None:
    """Raise a helpful error when an ORM phase fails."""
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            f"RDMO ORM phase failed (rc={result.returncode}): {detail}"
        )


def run_in_host(conn: RdmoConnection, op: str, script: str) -> str:
    """Run an ORM payload and return its stdout (raising on failure)."""
    result = conn.run_python(script)
    _assert_ok(result)
    return result.stdout
