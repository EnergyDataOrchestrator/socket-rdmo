"""Seed a ready-made RDMO project into the running instance (FEAT-013 slice).

A data steward needs a populated project to exercise questionaries, exports
and the DOI drop-in against.  The canonical seed lives in the shared test-data
folder (``testing/rdmo/seed_project.py`` + ``testing/rdmo/project-measurement-02/``)
and is imported by the madmp-exporter live tests too — this module is the
thin outer half that drives it through the two-env bridge
(:mod:`rdmo_questionary_tui.rdmo_bridge`): it builds a stdlib-only payload
that ``exec_module``s the runner with the instance env python and parses the
``EXISTS`` / ``IMPORTED`` line back.

The runner is idempotent: it locates the project **by title** and imports the
seed XML only when absent, so seeding twice is a no-op.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import orm_ops
from .rdmo_bridge import RdmoConnection, run_in_host

#: repo-root-relative home of the shared test data (see testing/README.md)
SEED_ROOT = Path(__file__).resolve().parents[5] / "testing" / "rdmo"
RUNNER = SEED_ROOT / "seed_project.py"
DEFAULT_XML = SEED_ROOT / "project-measurement-02" / "Measurement_02.project.xml"
DEFAULT_TITLE = ("Active power generation through a photovoltaic installation "
                 "in February 2023")

_RESULT_RE = re.compile(r"^(EXISTS|IMPORTED) project (\d+): (.*)$", re.M)


@dataclass(frozen=True)
class SeedResult:
    """What the instance reported after the seed payload ran."""

    status: str  # "EXISTS" | "IMPORTED"
    project_id: int
    title: str

    @property
    def created(self) -> bool:
        return self.status == "IMPORTED"

    def render(self) -> str:
        verb = "Seeded" if self.created else "Already present"
        return (f"{verb}: project #{self.project_id} '{self.title}' "
                f"({self.status.lower()})")


def seed_payload(xml_path: Path, title: str, owner: str) -> str:
    """Script that runs ``testing/rdmo/seed_project.py`` in the instance env.

    The runner is loaded by path (not copied) so there is exactly one seed
    implementation; ``sys.argv`` carries the CLI options its ``main()``
    already understands.
    """
    argv = [str(RUNNER), "--xml", str(xml_path), "--title", title,
            "--owner", owner]
    body = "\n".join((
        "import importlib.util, sys",
        f"sys.argv = {argv!r}",
        "spec = importlib.util.spec_from_file_location('edo_seed_project', sys.argv[0])",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)",
        "rc = mod.main()",
        "if rc:",
        "    sys.exit(rc)",
    ))
    return orm_ops.run_script(body)


def parse_seed(stdout: str) -> SeedResult:
    """Parse the runner's ``EXISTS|IMPORTED project <pk>: <title>`` line."""
    match = _RESULT_RE.search(stdout)
    if match is None:
        raise ValueError("seed payload returned no EXISTS/IMPORTED line")
    return SeedResult(status=match.group(1), project_id=int(match.group(2)),
                      title=match.group(3))


def seed_project(
    conn: RdmoConnection,
    *,
    xml_path: Path | None = None,
    title: str | None = None,
    owner: str = "admin",
) -> SeedResult:
    """Ensure the seed project exists on the instance (idempotent).

    Import failures inside the instance surface as :class:`RuntimeError` via
    the bridge; the caller decides how to present them (CLI exit code / TUI
    notify).
    """
    script = seed_payload(xml_path or DEFAULT_XML, title or DEFAULT_TITLE,
                          owner)
    stdout = run_in_host(conn, "seed", script)
    return parse_seed(stdout)
