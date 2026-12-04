"""ACL boundary guard — the RDMO Django ORM stays behind rdmo_bridge (WP3).

Phase 2 of the DDD refactoring (Context Map §5): the outer env (TUI, root
workspace) must never import ``django`` or the RDMO models directly. The
audit (2026-12-04, card REF-002) found the boundary intact:

* ``rdmo_questionary_tui.orm_ops`` carries the Django/RDMO code ONLY inside
  string payload bodies (``_*_BODY``) — executed in the RDMO instance env
  through :mod:`rdmo_questionary_tui.rdmo_bridge`, never importable here.
* ``rdmo_madmp_exporter`` is the in-RDMO Django app; the modules the TUI
  imports (``__init__``, ``transformation``, ``mapping``, ``renderer``,
  ``validation``) are Django-free at import time.

This test keeps it that way: it AST-scans the outer-env import surface and
fails loudly on any real (code-level) ``django`` / ``rdmo.*`` import — the
string payloads are invisible to the AST, which is exactly what makes the
scan correct.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import rdmo_questionary_tui
import rdmo_madmp_exporter

#: top-level module names that may only appear in inner-env payloads
BANNED_ROOTS = ("django", "rdmo")

#: exporter modules the outer env imports (the Django-app side of the
#: exporter — rdmo.py, api.py, urls.py, traceability.py — is exempt: it runs
#: INSIDE RDMO by design)
TUI_EXPORTER_SURFACE = ("__init__", "transformation", "mapping",
                        "renderer", "validation")


def _banned_imports(path: Path) -> list[str]:
    """Code-level ``django`` / ``rdmo.*`` imports in one file (AST-based)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names
                         if alias.name.split(".")[0] in BANNED_ROOTS)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module and node.module.split(".")[0] in BANNED_ROOTS:
                found.append(node.module)
    return found


def _package_files(package, names) -> list[Path]:
    root = Path(package.__file__).parent
    return [root / f"{name}.py" for name in names]


@pytest.mark.parametrize("path", _package_files(
    rdmo_questionary_tui,
    [p.stem for p in sorted((Path(rdmo_questionary_tui.__file__).parent)
                            .glob("*.py"))]))
def test_tui_package_is_django_free(path: Path) -> None:
    """No module of the TUI package imports django/rdmo as code.

    orm_ops.py passes BECAUSE its Django/RDMO imports live inside string
    payload bodies (the inner-phase scripts) — invisible to the AST.
    """
    leaked = _banned_imports(path)
    assert not leaked, (
        f"ACL violation: {path.name} imports {leaked} as code — the RDMO "
        f"Django ORM must stay behind rdmo_bridge.py (inner-env payloads "
        f"in orm_ops._*_BODY only; see card REF-002)")


@pytest.mark.parametrize("name", TUI_EXPORTER_SURFACE)
def test_tui_visible_exporter_surface_is_django_free(name: str) -> None:
    """The exporter modules the TUI imports are Django-free at import time."""
    path = _package_files(rdmo_madmp_exporter, [name])[0]
    leaked = _banned_imports(path)
    assert not leaked, (
        f"ACL violation: rdmo_madmp_exporter.{name} (imported by the outer "
        f"env) imports {leaked} as code — Django-app modules (rdmo.py, "
        f"api.py, urls.py, traceability.py) must stay out of the TUI "
        f"import surface (see card REF-002)")
