"""Render a questionary variant's structure before it is added to RDMO.

The TUI's *preview* view (task T03-S02) shows a datasteward exactly what a
variant would install, without touching the RDMO instance.  This module parses
a variant's own XML sources (``pigeon-questionary/<key>/xml``) in the **outer**
env (so no live RDMO is needed) using only the stdlib
``xml.etree.ElementTree``.

The parsed tree is a plain, JSON-serialisable structure so it can be unit-tested
without RDMO and rendered by any UI layer:

    {"catalogs": [{"uri": ..., "title": ...,
                   "sections": [{"uri": ..., "title": ...,
                                 "pages": [{"uri": ..., "title": ...,
                                            "questions": [{"order": ..., "uri": ...,
                                                           "text": ..., "widget_type": ...,
                                                           "attribute": ...,
                                                           "optionsets": [...],
                                                           "options": [...]}] }] }] }]}
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: the ``dc`` namespace used by RDMO export XML throughout the questionary
#: sources
DC = "{http://purl.org/dc/elements/1.1/}"


@dataclass(frozen=True)
class QuestionPreview:
    order: int
    uri: str
    text: str
    widget_type: str
    attribute: str
    optionsets: tuple[str, ...]
    options: tuple[str, ...]


@dataclass(frozen=True)
class QuestionSetPreview:
    uri: str
    title: str
    attribute: str
    is_collection: bool
    questions: tuple[QuestionPreview, ...]


@dataclass(frozen=True)
class PagePreview:
    uri: str
    title: str
    questions: tuple[QuestionPreview, ...]
    questionsets: tuple[QuestionSetPreview, ...]


@dataclass(frozen=True)
class SectionPreview:
    uri: str
    title: str
    pages: tuple[PagePreview, ...]


@dataclass(frozen=True)
class CatalogPreview:
    uri: str
    title: str
    sections: tuple[SectionPreview, ...]


def _uri(elem: ET.Element) -> str:
    """Return the ``dc:uri`` of an XML element."""
    return elem.get(f"{DC}uri", "")


def _title(elem: ET.Element) -> str:
    """Return the English title / text of an element (fallback: first lang)."""
    for title in elem.findall("title"):
        if title.get("lang") == "en":
            return (title.text or "").strip()
    for title in elem.findall("title"):
        if title.text and title.text.strip():
            return title.text.strip()
    return ""


def _text(elem: ET.Element) -> str:
    return (elem.findtext("text") or "").strip()


def build_index(xml_dir: Path) -> dict[str, ET.Element]:
    """Eagerly parse a variant's XML sources, keyed by ``dc:uri``.

    Later files win when URIs collide (matching RDMO's get-or-create import).
    """
    order = [
        "attributes.xml",
        "options.xml",
        "sections.xml",
        "catalog.xml",
    ]
    index: dict[str, ET.Element] = {}
    for name in order:
        path = xml_dir / name
        root = ET.parse(path).getroot()
        for child in root:
            uri = _uri(child)
            if uri:
                index[uri] = child
    return index


def _question_options(question: ET.Element, index: dict[str, ET.Element]) -> tuple[str, ...]:
    """Resolve the options reachable from a question's optionsets."""
    options: list[str] = []
    for os_elem in question.findall("optionsets/optionset"):
        optionset_uri = _uri(os_elem)
        optionset = index.get(optionset_uri)
        if optionset is None:
            options.append(f"{optionset_uri} (@TODO options)")
            continue
        for opt_elem in optionset.findall("options/option"):
            opt_uri = _uri(opt_elem)
            opt = index.get(opt_uri)
            if opt is not None:
                options.append(_title(opt) or opt_uri)
    return tuple(options)


def _render_questions(elem: ET.Element, index: dict[str, ET.Element], key: str) -> tuple[QuestionPreview, ...]:
    """Render the ``<key>`` collection of an element (questions or questionsets)."""
    rendered: list[QuestionPreview] = []
    for q_elem in elem.findall(f"{key}/question"):
        q_uri = _uri(q_elem)
        question = index.get(q_uri, q_elem)
        rendered.append(
            QuestionPreview(
                order=int(q_elem.get("order", 0)),
                uri=q_uri,
                text=_text(question),
                widget_type=question.findtext("widget_type") or "",
                attribute=_uri(question.find("attribute"))
                or question.findtext("attribute_target"),
                optionsets=tuple(_uri(os) for os in question.findall("optionsets/optionset")),
                options=_question_options(question, index),
            )
        )
    rendered.sort(key=lambda q: q.order)
    return tuple(rendered)


def _render_questionsets(elem: ET.Element, index: dict[str, ET.Element]) -> tuple[QuestionSetPreview, ...]:
    rendered: list[QuestionSetPreview] = []
    for qs_elem in elem.findall("questionsets/questionset"):
        qs_uri = _uri(qs_elem)
        qset = index.get(qs_uri, qs_elem)
        rendered.append(
            QuestionSetPreview(
                uri=qs_uri,
                title=_title(qset) or _uri(qset),
                attribute=_uri(qset.find("attribute")),
                is_collection=(qset.findtext("is_collection") or "").strip().lower() == "true",
                questions=_render_questions(qset, index, "questions"),
            )
        )
    return tuple(rendered)


def _render_page(page: ET.Element, index: dict[str, ET.Element]) -> PagePreview:
    return PagePreview(
        uri=_uri(page),
        title=_title(page),
        questions=_render_questions(page, index, "questions"),
        questionsets=_render_questionsets(page, index),
    )


def _render_section(section: ET.Element, index: dict[str, ET.Element]) -> SectionPreview:
    # section element lists its pages; resolve each referenced page element
    pages: list[PagePreview] = []
    for p_elem in section.findall("pages/page"):
        p_uri = _uri(p_elem)
        page = index.get(p_uri)
        if page is not None:
            pages.append(_render_page(page, index))
    return SectionPreview(uri=_uri(section), title=_title(section), pages=tuple(pages))


def preview_variant(xml_dir: Path, catalog_uris: tuple[str, ...]) -> list[dict[str, Any]]:
    """Render a variant's catalog(s) as JSON-serialisable dicts.

    ``catalog_uris`` come from a
    :class:`~rdmo_questionary_tui.variants.QuestionaryVariant`; the referenced
    catalog element in the XML then pulls in its sections (rendered recursively).
    """
    index = build_index(xml_dir)
    result: list[dict[str, Any]] = []
    for cat_uri in catalog_uris:
        catalog = index.get(cat_uri)
        if catalog is None:
            result.append({"uri": cat_uri, "title": cat_uri, "sections": []})
            continue
        sections: list[dict[str, Any]] = []
        for s_elem in catalog.findall("sections/section"):
            section = index.get(_uri(s_elem))
            if section is not None:
                sp = _render_section(section, index)
                sections.append(
                    {
                        "uri": sp.uri,
                        "title": sp.title,
                        "pages": [
                            {
                                "uri": pg.uri,
                                "title": pg.title,
                                "questions": [
                                    {
                                        "order": q.order,
                                        "uri": q.uri,
                                        "text": q.text,
                                        "widget_type": q.widget_type,
                                        "attribute": q.attribute,
                                        "optionsets": list(q.optionsets),
                                        "options": list(q.options),
                                    }
                                    for q in pg.questions
                                ],
                                "questionsets": [
                                    {
                                        "uri": qs.uri,
                                        "title": qs.title,
                                        "attribute": qs.attribute,
                                        "is_collection": qs.is_collection,
                                        "questions": [
                                            {
                                                "order": q.order,
                                                "uri": q.uri,
                                                "text": q.text,
                                                "widget_type": q.widget_type,
                                                "attribute": q.attribute,
                                                "optionsets": list(q.optionsets),
                                                "options": list(q.options),
                                            }
                                            for q in qs.questions
                                        ],
                                    }
                                    for qs in pg.questionsets
                                ],
                            }
                            for pg in sp.pages
                        ],
                    }
                )
        result.append({"uri": cat_uri, "title": _title(catalog), "sections": sections})
    return result
