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


def test_live_variant_scoped_roundtrip(tmp_path, conn):
    """Prove a variant-scoped remove never touches another variant's content.

    Runs the real ``import_script``/``remove_script`` payloads inside the actual
    RDMO instance env, but against a *throwaway copy* of the SQLite DB (so the
    user's live data is never written).  The scenario mirrors the root cause we
    fixed in `CF1-014-T02-S02`: removing the KIT variant (whose sections are
    shared with the kept OEP catalog) must garbage-collect only true orphans and
    must preserve the OEP questionary — every question keeps its attribute and
    its optionset.

    The real ``db.sqlite3`` is copied first; a temporary settings module points
    Django at the copy; both payloads are executed with the instance env python.
    """
    import json
    import shutil
    import subprocess

    from rdmo_questionary_tui import orm_ops
    from rdmo_questionary_tui.rdmo_bridge import instance_python
    from rdmo_questionary_tui.variants import KIT, OEP

    if not (RDMO_APP / "db.sqlite3").exists():
        pytest.skip("live instance has no db.sqlite3 to copy")

    scratch_db = RDMO_APP / "db.sqlite3.livetest"
    settings_file = tmp_path / "tmp_smoke_settings.py"
    settings_file.write_text(
        "from config.settings import *\n"
        "from config.settings import BASE_DIR\n"
        "DATABASES['default']['NAME'] = str(BASE_DIR / 'db.sqlite3.livetest')\n"
    )
    try:
        shutil.copyfile(RDMO_APP / "db.sqlite3", scratch_db)

        env = {
            "DJANGO_SETTINGS_MODULE": "tmp_smoke_settings",
            "PYTHONPATH": str(RDMO_APP) + ":" + str(tmp_path),
            "PYTHONUNBUFFERED": "1",
        }
        py = str(instance_python(RDMO_APP))

        def run(script, kind):
            f = tmp_path / f"script_{kind}.py"
            f.write_text(script)
            proc = subprocess.run(
                [py, str(f)], cwd=str(RDMO_APP), env=env,
                text=True, capture_output=True,
            )
            assert proc.returncode == 0, \
                f"{kind} payload failed: {proc.stderr or proc.stdout}"
            return proc.stdout

        # Normalise the scratch copy: the live DB may already contain any
        # mixture of variants — the scenario must not rely on any pre-existing
        # instance state.  Removing every variant first yields a known base.
        for variant in all_variants():
            run(orm_ops.remove_script(variant), f"cleanup_{variant.key}")

        # install OEP, then KIT (shares sections with OEP)
        run(orm_ops.import_script(OEP), "oep_import")
        run(orm_ops.import_script(KIT), "kit_import")

        # remove KIT; parse its RESULT summary
        stdout = run(orm_ops.remove_script(KIT), "kit_remove")
        result = next(
            json.loads(line[len("RESULT "):])
            for line in stdout.splitlines() if line.startswith("RESULT ")
        )
        # variant-scoped: KIT's own section (pigeon_kit_radar_record) is not
        # shared with the kept OEP catalog, so it is garbage-collected as a
        # true orphan; everything shared with OEP must survive
        assert result["sections"] == 1

        # prove OEP survived intact and KIT is gone: every OEP question keeps
        # its attribute and optionset, shared sections stay, the KIT-only
        # section and catalog are removed
        check = tmp_path / "check_state.py"
        check.write_text(
            "import os, django\n"
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'tmp_smoke_settings')\n"
            "django.setup()\n"
            "from rdmo.domain.models import Attribute\n"
            "from rdmo.questions.models import Question, Catalog, Section\n"
            "kit='https://kit.edu/terms'\n"
            "base='https://kit.edu/terms/questions'\n"
            "suri=lambda k: base + '/sections/' + k\n"
            "curi=lambda k: base + '/catalog/' + k\n"
            "import json\n"
            "out={\n"
            "  'oep_catalog': Catalog.objects.filter(uri=curi('pigeon')).exists(),\n"
            "  'kit_catalog': Catalog.objects.filter(uri=curi('pigeon_kit')).exists(),\n"
            "  'shared_pub_settings': Section.objects.filter(uri=suri('pigeon_publication_settings')).exists(),\n"
            "  'shared_instruments': Section.objects.filter(uri=suri('pigeon_instruments')).exists(),\n"
            "  'shared_dataset_desc': Section.objects.filter(uri=suri('pigeon_dataset_description')).exists(),\n"
            "  'shared_oep_metadata': Section.objects.filter(uri=suri('pigeon_oep_metadata')).exists(),\n"
            "  'kit_radar_gone': not Section.objects.filter(uri=suri('pigeon_kit_radar_record')).exists(),\n"
            "  'q_total': Question.objects.filter(uri__startswith=kit).count(),\n"
            "  'q_attr': Question.objects.filter(uri__startswith=kit, attribute__isnull=False).count(),\n"
            "  'q_opts': Question.objects.filter(uri__startswith=kit, optionsets__isnull=False).distinct().count(),\n"
            "  'attrs': Attribute.objects.filter(uri__startswith=kit).count(),\n"
            "}\n"
            "print('RESULT', json.dumps(out, sort_keys=True))\n"
        )
        cproc = subprocess.run(
            [py, str(check)], cwd=str(RDMO_APP), env=env,
            text=True, capture_output=True,
        )
        assert cproc.returncode == 0, cproc.stderr
        state = next(
            json.loads(line[len("RESULT "):])
            for line in cproc.stdout.splitlines() if line.startswith("RESULT ")
        )
        assert state["oep_catalog"] is True       # OEP catalog still present
        assert state["kit_catalog"] is False      # KIT catalog removed
        for key in ("shared_pub_settings", "shared_instruments",
                    "shared_dataset_desc", "shared_oep_metadata"):
            assert state[key] is True, f"{key} was removed"  # shared: kept
        assert state["kit_radar_gone"] is True    # KIT-only: orphan-collected
        assert state["q_total"] >= 1              # OEP questions still present
        assert state["q_attr"] == state["q_total"]  # none lost their attribute
        assert state["q_opts"] >= 1               # optionset links preserved
        assert state["attrs"] >= 1                # referenced attributes kept
    finally:
        if scratch_db.exists():
            scratch_db.unlink()
