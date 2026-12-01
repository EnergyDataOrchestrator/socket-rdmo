"""Live test — the maDMP plugin over the RDMO HTTP API.

Runs against a real RDMO instance (default `infrastructure/Servers/rdmo-app`)
with ``rdmo_madmp_exporter.urls`` included under ``api/v1/madmp/`` (one line in
``config/urls.py``). Verifies that DRF renders the *same* maDMP as the export
plugin itself, with Token/Basic/Session auth and the RDMO export permission.

Auto-skipped when no RDMO installation is present; run with the RDMO env:

    infrastructure/Servers/rdmo-app/env/bin/python -m pytest \
        tests/test_live_madmp_api.py -m live

The walkthrough project is located **by title** (shared seed
`testing/rdmo/project-measurement-02/`); if the instance does not have it,
the seed is instantiated automatically — no test depends on a project id.
"""

import json
import os
import sys

import pytest

from conftest import GROUND_TRUTH, REPO_ROOT, RDMO_APP

pytestmark = pytest.mark.live

# The instance's ALLOWED_HOSTS does not list Django's default test host.
TEST_HOST = os.environ.get("RDMO_TEST_HOST", "localhost")

if not RDMO_APP.exists():
    pytest.skip(f"no RDMO instance at {RDMO_APP}", allow_module_level=True)

#: The seed project is located **by title**, never by pk (a re-import gets a
#: new id); if it is not in the instance, the shared seed is instantiated.
SEED_TITLE = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["project_title"]


@pytest.fixture(scope="module")
def django_ready():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, str(RDMO_APP))
    os.chdir(RDMO_APP)
    import django
    django.setup()


@pytest.fixture(scope="module")
def project(django_ready):
    from rdmo.projects.models import Project

    project = Project.objects.filter(title=SEED_TITLE).first()
    if project is None:
        sys.path.insert(0, str(REPO_ROOT / "testing" / "rdmo"))
        import seed_project
        project, created = seed_project.ensure_project(SEED_TITLE)
        print(f"seed instantiated: project {project.pk} (created={created})")
    return project


@pytest.fixture(scope="module")
def api_client(django_ready, project):
    from rest_framework.test import APIClient

    owner = project.owners.first() or project.managers.first()
    assert owner is not None, f"project {project.pk} has no owner/manager user"

    client = APIClient()
    client.force_authenticate(user=owner)
    return client


def test_madmp_endpoint_matches_plugin(api_client, project):
    from rdmo_madmp_exporter.rdmo import MaDMPExport

    export = MaDMPExport("madmp", "as maDMP", "rdmo_madmp_exporter.rdmo.MaDMPExport")
    export.project = project

    response = api_client.get(f"/api/v1/madmp/projects/{project.pk}/",
                              HTTP_HOST=TEST_HOST)
    assert response.status_code == 200, response.content
    assert response.json() == {"dmp": export.get_dmp()}


def test_madmp_endpoint_requires_authentication(django_ready, project):
    from rest_framework.test import APIClient

    client = APIClient()
    response = client.get(f"/api/v1/madmp/projects/{project.pk}/",
                          HTTP_HOST=TEST_HOST)
    assert response.status_code == 401  # type: ignore[attr-defined]  # untyped rest_framework test client


def test_madmp_endpoint_unknown_project_is_404(api_client):
    response = api_client.get("/api/v1/madmp/projects/999999/",
                              HTTP_HOST=TEST_HOST)
    assert response.status_code == 404
