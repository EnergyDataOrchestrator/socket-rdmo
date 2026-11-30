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

from .variants import QuestionaryVariant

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


#: body of the idempotent, variant-scoped ``remove`` payload.  The body runs
#: inside the RDMO instance env after ``django.setup()`` and the variant's
#: ``catalog_uris``/``section_uris`` are already bound.  It deletes only this
#: variant's *own* catalog, the sections it uniquely owns, and the shared
#: kit.edu content (pages/questionsets/questions/attributes/options) that is no
#: longer referenced — i.e. it never touches content still reachable from a
#: catalog that the user is keeping.  Nothing here is destructive to unrelated
#: RDMO data: the only variant-unique artifact is the catalog, and everything
#: below is guarded by a "kept catalogs" reference count.
_REMOVE_BODY = '''
import json
from rdmo.domain.models import Attribute
from rdmo.options.models import OptionSet, Option
from rdmo.questions.models import Catalog, Section, Page, QuestionSet, Question

scope_prefix = 'https://kit.edu/terms'

# ---- 1. this variant's own catalogs ----
out = {'catalogs': 0, 'sections': 0, 'pages': 0,
       'questionsets': 0, 'questions': 0,
       'attributes': 0, 'optionsets': 0, 'options': 0}
out['catalogs'], _ = Catalog.objects.filter(uri__in=catalog_uris).delete()

# ---- 2. sections this variant uniquely owns ----
kept_catalogs = Catalog.objects.filter(uri__startswith=scope_prefix) \\
    .exclude(uri__in=catalog_uris)
kept_section_ids = set(kept_catalogs.values_list('sections__id', flat=True))
target_sections = list(
    Section.objects.filter(uri__in=section_uris).exclude(id__in=kept_section_ids)
)

# ---- 3. collect this variant's pages / nested questionsets / questions ----
page_ids, qs_ids, q_ids = set(), set(), set()


def collect_questionsets(roots):
    stack = list(roots)
    while stack:
        qs = stack.pop()
        if qs.id in qs_ids:
            continue
        qs_ids.add(qs.id)
        for q in qs.questions.all():
            q_ids.add(q.id)
        for child in qs.questionsets.all():
            stack.append(child)


for s in target_sections:
    for p in s.pages.all():
        page_ids.add(p.id)
        for q in p.questions.all():
            q_ids.add(q.id)
        collect_questionsets(p.questionsets.all())

# ---- 4. keep whatever a kept catalog can still reach ----
kept_page_ids = set(Page.objects.filter(
    sections__catalogs__in=kept_catalogs).values_list('id', flat=True))
kept_qs_ids = set(QuestionSet.objects.filter(
    pages__sections__catalogs__in=kept_catalogs).values_list('id', flat=True))
kept_q_direct = set(Question.objects.filter(
    pages__sections__catalogs__in=kept_catalogs).values_list('id', flat=True))
kept_q_nested = set(Question.objects.filter(
    questionsets__pages__sections__catalogs__in=kept_catalogs)
    .values_list('id', flat=True))
kept_q_ids = kept_q_direct | kept_q_nested

page_ids -= kept_page_ids
qs_ids -= kept_qs_ids
q_ids -= kept_q_ids

# ---- 5. delete bottom-up (children before parents) ----
out['questions'], _ = Question.objects.filter(id__in=q_ids).delete()
out['questionsets'], _ = QuestionSet.objects.filter(id__in=qs_ids).delete()
out['pages'], _ = Page.objects.filter(id__in=page_ids).delete()
out['sections'], _ = Section.objects.filter(
    id__in=[s.id for s in target_sections]).delete()

# ---- 6. garbage-collect orphaned kit.edu content ----
# Attribute has a self-FK ``parent`` with on_delete=CASCADE, so deleting one
# attribute deletes every descendant in its parent tree.  We must therefore
# never delete an attribute that is referenced by a kept question, nor any of
# that referenced attribute's ancestors (deleting an ancestor would cascade
# to it).  Build the *protected* set = referenced kit attributes + all their
# kit ancestors, then delete only the kit attributes outside it.
_kit_attrs = list(Attribute.objects.filter(
    uri__startswith=scope_prefix + '/domain'))
_id2o = {a.id: a for a in _kit_attrs}
_referenced = set(Question.objects.filter(
    attribute__in=_kit_attrs).values_list('attribute_id', flat=True))
_protected = set()
_stack = list(_referenced)
while _stack:
    _nid = _stack.pop()
    if _nid is None or _nid in _protected:
        continue
    _protected.add(_nid)
    _p = _id2o.get(_nid)
    if _p is not None and _p.parent_id is not None:
        _stack.append(_p.parent_id)
out['attributes'], _ = Attribute.objects.filter(
    id__in=(set(_id2o) - _protected)).delete()
# optionsets/options are M2M-through only (no destructive self-FK), so a plain
# orphan check is safe here.
out['optionsets'], _ = OptionSet.objects.filter(
    uri__startswith=scope_prefix + '/options').filter(
    questions__isnull=True).delete()
out['options'], _ = Option.objects.filter(
    uri__startswith=scope_prefix + '/options').filter(
    optionsets__isnull=True).delete()

print('RESULT', json.dumps(out, sort_keys=True))
'''


def remove_script(variant: QuestionaryVariant) -> str:
    """Delete this variant's RDMO questionary, scoped so only its own content
    (and the shared ``kit.edu`` content it uniquely owns) is removed.

    The returned script deletes the variant's catalog, the sections that no
    kept catalog still references, the subtree reachable from those sections
    (pages → nested questionsets → questions), and finally garbage-collects any
    orphaned ``kit.edu`` attributes/optionsets/options.  Content that is still
    reachable from a catalog the user is keeping is left untouched.
    """
    section_refs = ", ".join(repr(u) for u in variant.section_uris)
    catalog_refs = ", ".join(repr(u) for u in variant.catalog_uris)
    head = "\n".join(
        (
            f"catalog_uris = [{catalog_refs}]",
            f"section_uris = [{section_refs}]",
        )
    )
    return run_script(head + _REMOVE_BODY)
