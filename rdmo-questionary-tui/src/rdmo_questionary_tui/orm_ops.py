"""Rediscovered stdlib-only ORM payloads run inside the RDMO instance env.

Each function returns the **source text** of a script handed to
:meth:`rdmo_questionary_tui.rdmo_bridge.RdmoConnection.run_python`.  The
script is executed by the instance env python with ``DJANGO_SETTINGS_MODULE``
already set (see the bridge), so it only needs to call ``django.setup()`` and
then work with the ORM.  They intentionally use no third-party imports beyond
Django/rdmo — the instance env is the runtime.

Payload functions are pure: they take a
:class:`~rdmo_questionary_tui.variants.QuestionaryVariant` and return script
text, so they can be unit-tested without a live instance.
"""

from __future__ import annotations

import json

from .variants import QuestionaryVariant

#: models + relation names to include in a scoped delete, in dependency order.
_DELETE_MODELS = [
    ("options.optionsetoption", "OptionSetOption"),
    ("options.option", "Option"),
    ("options.optionset", "OptionSet"),
    ("questions.question", "Question"),
    ("questions.questionset", "QuestionSet"),
    ("questions.page", "Page"),
    ("questions.section", "Section"),
    ("questions.catalog", "Catalog"),
    ("domain.attribute", "Attribute"),
]

_PROLOGUE = (
    "import os, django\n"
    "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')\n"
    "django.setup()\n"
)


def run_script(extras: str) -> str:
    """Wrap instance ``extras`` with the prologue."""
    return _PROLOGUE + extras


def import_script(variant: QuestionaryVariant) -> str:
    """Import a variant's XML files in hard dependency order (get-or-create)."""
    files = [str(p) for p in variant.xml_files()]
    body = "\n".join(
        (
            "from django.core.management import call_command",
            "for f in [%s]:" % ", ".join(repr(f) for f in files),
            "    call_command('import', f)",
        )
    )
    return run_script(body)


def inspect_script(variant: QuestionaryVariant) -> str:
    """Print a JSON summary of what the variant would install (from source)."""
    # Preview is parsed from XML in the outer env (preview.py); this ORM-side
    # inspect reports what is *currently installed* for the variant.
    section_refs = ", ".join(repr(u) for u in variant.section_uris)
    catalog_refs = ", ".join(repr(u) for u in variant.catalog_uris)
    body = "\n".join(
        (
            "import json",
            "from rdmo.domain.models import Attribute",
            "from rdmo.options.models import OptionSet, Option",
            "from rdmo.questions.models import Catalog, Section",
            f"section_uris = [{section_refs}]",
            f"catalog_uris = [{catalog_refs}]",
            "out = {",
            "    'sections': [s.uri for s in Section.objects.filter(",
            "        uri__in=section_uris)]",
            "    if section_uris else [],",
            "    'catalogs': [c.uri for c in Catalog.objects.filter(",
            "        uri__in=catalog_uris)] if catalog_uris else [],",
            "    'attributes': list(Attribute.objects.filter(",
            "        uri__startswith='https://kit.edu/terms/domain').values_list(",
            "        'uri', flat=True)),",
            "    'options': list(Option.objects.filter(",
            "        uri__startswith='https://kit.edu/terms/options').values_list(",
            "        'uri', flat=True)),",
            "    'optionsets': list(OptionSet.objects.filter(",
            "        uri__startswith='https://kit.edu/terms/options').values_list(",
            "        'uri', flat=True)),",
            "}",
            "print('RESULT', json.dumps(out, sort_keys=True))",
        )
    )
    return run_script(body)


def remove_script(variant: QuestionaryVariant) -> str:
    """Delete every RDMO element whose URI belongs to the EDO scope."""
    imports = "\n".join(
        "from {mod} import {cls}".format(mod=mod, cls=cls)
        for mod, cls in _DELETE_MODELS
    )
    models = ", ".join(cls for _, cls in _DELETE_MODELS)
    body = "\n".join(
        (
            imports,
            "scope = 'https://kit.edu/terms'",
            "for model in [%s]:" % models,
            "    qs = model.objects.filter(uri__startswith=scope)",
            "    print(model.__name__, qs.count())",
            "    qs.delete()",
        )
    )
    return run_script(body)
