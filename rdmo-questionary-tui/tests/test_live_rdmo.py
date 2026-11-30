"""Live smoke test — real RDMO in the loop (CF1-014, marker ``live``).

Read-only: it only *inspects* the current installed state of each variant via
:class:`HostRdmoConnection`, it never imports or deletes anything.  It is
auto-skipped when no RDMO instance is configured and must be run with the
instance env's Python:

    infrastructure/Servers/rdmo-app/env/bin/python \\
        -m pytest tests/test_live_rdmo.py -m live

(i.e. run from inside the rdmo-questionary-tui package dir.)
"""

from __future__ import annotations

import pytest

from conftest import RDMO_APP
from rdmo_questionary_tui import orm_ops
from rdmo_questionary_tui.rdmo_bridge import HostRdmoConnection, run_in_host
from rdmo_questionary_tui.variants import all_variants

pytestmark = pytest.mark.live

if not RDMO_APP.exists():
    pytest.skip(f"no RDMO instance at {RDMO_APP}", allow_module_level=True)


@pytest.fixture(scope="module")
def conn():
    return HostRdmoConnection(rdmo_app=RDMO_APP)


def test_each_variant_can_be_inspected(conn):
    """The inspect payload must run in the live instance without error."""
    for variant in all_variants():
        stdout = run_in_host(conn, "inspect", orm_ops.inspect_script(variant))
        assert "RESULT" in stdout, f"{variant.key}: no RESULT marker"


def test_oep_catalog_installed_state_readable(conn):
    import json

    stdout = run_in_host(conn, "inspect", orm_ops.inspect_script(all_variants()[0]))
    for line in stdout.splitlines():
        if line.startswith("RESULT "):
            state = json.loads(line[len("RESULT "):])
            assert "catalogs" in state and "sections" in state and "attributes" in state
            assert "options" in state and "optionsets" in state
            break
    else:
        pytest.fail("no RESULT line in inspect output")
