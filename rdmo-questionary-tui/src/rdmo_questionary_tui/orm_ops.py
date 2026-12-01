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


#: body of the feasibility payload (CF1-015-T02-S01).  Resolves the mapped DOI
#: plan entries against the *selected catalog* exactly like RDMO would resolve
#: them in the interview: attribute present in the domain?  question asked by
#: *this* catalog (directly on a page or inside a nested questionset)?  option
#: resolvable from the question's option sets (exact, then prefix match — the
#: same match the proven ``doi_project`` flow uses)?  Emits one status per
#: entry plus the catalog's mandatory (``is_optional=False``) questions that
#: the plan leaves open.
_FEASIBILITY_BODY = '''
import json
from rdmo.domain.models import Attribute
from rdmo.questions.models import Question

catalog_uri = catalog_uris[0]
entries = json.loads(entries_json)


def reachable_questions(attr):
    qs = list(Question.objects.filter(
        attribute=attr,
        pages__sections__catalogs__uri=catalog_uri).distinct())
    qs += list(Question.objects.filter(
        attribute=attr,
        questionsets__pages__sections__catalogs__uri=catalog_uri).distinct())
    return qs


def option_for(question, option_text):
    options, seen = [], set()
    for os_ in question.optionsets.all():
        for o in os_.options.all():
            if o.id not in seen:
                seen.add(o.id)
                options.append(o)
    for o in options:
        if o.text == option_text:
            return o
    for o in options:
        if option_text and o.text.startswith(option_text):
            return o
    return None


results = []
for e in entries:
    r = {'intent': e['intent'], 'kind': e['kind'],
         'attribute_uri': e['attribute_uri'],
         'collection_index': e['collection_index'],
         'in_dataset_set': e['in_dataset_set']}
    if not e['attribute_uri']:
        r['status'] = 'unmapped'
        results.append(r)
        continue
    attr = Attribute.objects.filter(uri=e['attribute_uri']).first()
    if attr is None:
        r['status'] = 'no attribute'
        results.append(r)
        continue
    r['attribute_path'] = attr.path
    questions = reachable_questions(attr)
    if not questions:
        r['status'] = 'no question in catalog'
        results.append(r)
        continue
    question = questions[0]
    r['question_uri'] = question.uri
    r['value_type'] = question.value_type or 'text'
    r['is_collection'] = question.is_collection
    if e['kind'] in ('option', 'option+text'):
        expected = e['option_text'] or (e['payload'][0] if e['payload'] else '')
        option = option_for(question, expected)
        if option is None:
            r['status'] = 'option miss'
            r['expected'] = expected
        else:
            r['status'] = 'mapped'
            r['option_uri'] = option.uri
            r['option_text_resolved'] = option.text
    else:
        r['status'] = 'mapped'
    results.append(r)

# mandatory (is_optional=False) questions of this catalog the plan leaves open
mandatory_open = []
covered = {r['attribute_uri'] for r in results if r['attribute_uri']}
mandatory_qs = set(Question.objects.filter(
    is_optional=False,
    pages__sections__catalogs__uri=catalog_uri).distinct())
mandatory_qs |= set(Question.objects.filter(
    is_optional=False,
    questionsets__pages__sections__catalogs__uri=catalog_uri).distinct())
for q in sorted(mandatory_qs, key=lambda q: q.uri):
    uri = q.attribute.uri if q.attribute else ''
    if uri and uri not in covered:
        mandatory_open.append({
            'attribute_uri': uri,
            'question_uri': q.uri,
            'text': getattr(q, 'text_lang1', '') or '',
        })

out = {'catalog_uri': catalog_uri, 'entries': results,
       'mandatory_open': mandatory_open}
print('RESULT', json.dumps(out, sort_keys=True))
'''


def feasibility_script(variant: QuestionaryVariant, entries: list[dict]) -> str:
    """Resolve the mapped DOI plan entries against ``variant``'s catalog.

    ``entries`` are the serialized :class:`~rdmo_questionary_tui.doi_plan.
    MappedEntry` dicts (see :func:`doi_plan.serialize_entries`).  The payload
    is read-only: it never writes to the instance.
    """
    import json

    catalog_refs = ", ".join(repr(u) for u in variant.catalog_uris)
    head = "\n".join(
        (
            f"catalog_uris = [{catalog_refs}]",
            "entries_json = %r" % (json.dumps(entries, sort_keys=True),),
        )
    )
    return run_script(head + _FEASIBILITY_BODY)


#: body of the creation payload (CF1-015-T04-S01).  Runs inside the RDMO
#: instance env with the already-feasible drop-in plan: creates the project on
#: the selected catalog, the owner membership and one ``Value`` per writable
#: entry — with the **set context derived from the installed catalog
#: structure**, exactly the way the interview computes it (verified against
#: ``rdmo/projects/assets/js/interview`` of this RDMO version):
#:
#: * ``set_prefix`` is the ``|``-joined chain of ancestor set indexes (``''``
#:   for a question directly on a page, ``'0'`` one questionset level down),
#: * ``set_collection`` of a value is its *immediate* parent's
#:   ``is_collection`` (page or questionset),
#: * only a collection **page with an attribute** gets an explicit set value
#:   (``PageHead``); collection *questionsets* get none — their set instance
#:   is implied by the member values (``QuestionSetAddSet``),
#: * ``collection_index`` stays 0 for non-repeatable questions.
#:
#: Finishes with the project XML export (``RDMOXMLExport``, the proven
#: ``doi_project.py`` step 4) and a ``RESULT`` line for the bridge.
_CREATION_BODY = '''
import json
import sys
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.db import transaction

from rdmo.projects.exports import RDMOXMLExport
from rdmo.projects.models import Membership, Project, Value
from rdmo.questions.models import Catalog, Question

data = json.loads(payload_json)

catalog = Catalog.objects.filter(uri=data["catalog_uri"]).first()
if catalog is None:
    print("ERROR: catalog '%s' not found on the instance" % data["catalog_uri"],
          file=sys.stderr)
    sys.exit(1)

owner = get_user_model().objects.filter(username=data["owner"]).first()
if owner is None:
    print("ERROR: user '%s' not found" % data["owner"], file=sys.stderr)
    sys.exit(1)

if Project.objects.filter(title=data["title"]).exists() and not data["force"]:
    print("ERROR: a project titled '%s' already exists (use --force to "
          "create a duplicate)" % data["title"], file=sys.stderr)
    sys.exit(1)


def placement(question):
    """Where the question sits in this catalog (page or questionset chain).

    Returns ``(page, chain)`` with ``chain`` the questionset ancestors below
    the page (outermost first), or ``None`` when the question is not placed
    in the catalog.  A question placed both directly on a page and inside a
    questionset resolves to the page placement.
    """
    for page in question.pages.filter(
            sections__catalogs__uri=catalog.uri).distinct():
        return page, []
    for qs in question.questionsets.filter(
            pages__sections__catalogs__uri=catalog.uri).distinct():
        page = qs.pages.filter(sections__catalogs__uri=catalog.uri).first()
        if page is None:
            continue
        chain, current = [qs], qs
        for _ in range(16):
            parents = list(current.parents.all())
            if not parents:
                break
            current = parents[0]
            chain.append(current)
        return page, chain
    return None


def chain_prefix(n):
    return "|".join(["0"] * n)


set_values, entry_values, skipped = {}, [], []
for e in data["entries"]:
    question = Question.objects.filter(uri=e["question_uri"]).first()
    if question is None or question.attribute is None:
        skipped.append([e["intent"], "no question/attribute"])
        continue
    placed = placement(question)
    if placed is None:
        skipped.append([e["intent"], "not placed in catalog"])
        continue
    page, chain = placed
    option = None
    if e["option_uri"]:
        option = Option.objects.filter(uri=e["option_uri"]).first()
        if option is None:
            skipped.append([e["intent"], "option vanished"])
            continue
    parent = chain[0] if chain else page
    collection_index = e["collection_index"] \
        if question.is_collection else 0
    entry_values.append(Value(
        attribute=question.attribute,
        set_prefix=chain_prefix(len(chain)), set_index=0,
        set_collection=bool(parent.is_collection),
        collection_index=collection_index,
        text=e["text"], option=option,
        value_type=question.value_type or "text",
        unit=getattr(question, "unit", "") or "",
    ))
    # a collection page with an attribute carries the set label value
    # (PageHead); collection questionsets need none (QuestionSetAddSet)
    if page.is_collection and page.attribute:
        set_values.setdefault((page.attribute_id, "", 0), Value(
            attribute=page.attribute,
            set_prefix="", set_index=0, set_collection=True,
            collection_index=0, text="", value_type="text"))

with transaction.atomic():
    # the UI sets site from the request; without it the project detail view
    # crashes in rdmo.projects.rules.is_site_manager (project.site.pk on None)
    try:
        site = Site.objects.get(pk=settings.SITE_ID)
    except (Site.DoesNotExist, AttributeError):
        site = Site.objects.first()
    project = Project.objects.create(
        title=data["title"], description=data["description"], catalog=catalog,
        site=site)
    Membership.objects.create(project=project, user=owner, role="owner")
    for value in list(set_values.values()) + entry_values:
        value.project = project
        # per-row save(): rdmo.core.models.Model sets created/updated in save()
        value.save()

path = Path(data["xml_out"])
path.parent.mkdir(parents=True, exist_ok=True)
exporter = RDMOXMLExport("xml", "RDMO XML", "rdmo.projects.exports.RDMOXMLExport")
exporter.project = project
path.write_bytes(exporter.render().content)

out = {
    "project_id": project.pk, "title": project.title,
    "catalog_uri": catalog.uri, "values": len(entry_values),
    "set_values": len(set_values), "skipped": skipped,
    "xml_out": str(path),
}
print("RESULT", json.dumps(out, sort_keys=True))
'''


def creation_script(payload: dict) -> str:
    """Build the creation payload for an already-feasible drop-in plan.

    ``payload`` is the JSON-able dict built by
    :func:`rdmo_questionary_tui.creation.creation_payload` (catalog URI,
    owner, title/description, force flag, XML output path and the writable
    entries with their resolved question/option URIs).
    """
    import json

    return run_script("payload_json = %r\n" % (json.dumps(payload, sort_keys=True),)
                      + _CREATION_BODY)
