"""RDMO attributes XML export → LinkML schema (the standard RDMO domain).

The pivot layer of the EDO domain layering (see ``schema/ontology/README.md``):
an RDMO attributes export (``<rdmo><attribute>…``) is parsed into an attribute
tree and emitted as a LinkML schema (by ``rdmo-questionary domain convert``,
previously the standalone ``rdmo-domain`` tool):

* attribute with children → LinkML class (``research_field`` → ``ResearchField``)
* leaf attribute → a **generic top-level slot** keyed by the attribute key
  (``identifier``); every class containing that leaf references the same
  slot via its ``slots:`` list, so different classes may share property
  names (RDMO reuses keys like ``identifier`` or ``title`` across contexts)
* child with children → a class-level ``attributes`` entry with the
  ``range:`` of the child's class (context-specific, because the same key
  can lead to different classes in different places)
* class-name collisions (two branch attributes with the same key) are
  resolved by qualifying with the parent key (``Identifier`` →
  ``OrganizationIdentifier``) instead of failing

The parser is tolerant across RDMO export flavours (nested ``<parent>``
elements, flat parent-URI text, ``parent/@uri`` attributes, path-derived
parenting) and loud: ambiguity raises :class:`RdmoAttributesError` instead of
guessing. Pure module — no I/O beyond string in / string out.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import cast

import yaml

#: default identity of the generated pivot schema
DEFAULT_SCHEMA_ID = "https://w3id.org/edo/domains/rdmo"
DEFAULT_SCHEMA_NAME = "rdmo-schema"

#: RDMO terms namespace used in the generated schema's prefixes
RDMO_PREFIX = "https://w3id.org/edo/rdmo/terms/"


class RdmoAttributesError(ValueError):
    """Loud failure while parsing an RDMO attributes export."""


@dataclass
class AttributeNode:
    """One node of the RDMO attribute tree."""

    #: RDMO attribute URI (may be empty in exotic exports)
    uri: str | None
    #: full RDMO attribute path, e.g. ``project/title``
    path: str | None
    #: the path segment / ``<key>`` element
    key: str
    children: list["AttributeNode"] = field(default_factory=list)

    def label(self) -> str:
        """Tree-view label: key plus child count."""
        if self.children:
            return f"{self.key} ({len(self.children)})"
        return self.key


def _child_text(element: ET.Element, tag: str) -> str | None:
    child = element.find(tag)
    if child is None:
        return None
    text = (child.text or "").strip()
    return text or None


def _parent_reference(element: ET.Element) -> str | None:
    """The parent reference of one ``<attribute>`` element, in any flavour:
    nested ``<parent><attribute>…</attribute></parent>``, flat URI text
    (``<parent>https://…</parent>``) or ``<parent uri="https://…"/>``."""
    parent = element.find("parent")
    if parent is None:
        return None
    nested = parent.find("attribute")
    if nested is not None:
        return (_child_text(nested, "uri") or _child_text(nested, "path")
                or None)
    uri_attr = parent.get("uri")
    if uri_attr:
        return uri_attr.strip()
    return (parent.text or "").strip() or None


def parse_attributes_xml(text: str) -> list[AttributeNode]:
    """Parse an RDMO attributes export into its attribute tree (roots only
    returned; children reachable via :attr:`AttributeNode.children`).

    Raises :class:`RdmoAttributesError` loudly on invalid XML, missing
    ``<attribute>`` elements, attributes without identity, unknown parent
    references, or duplicate ``(parent, key)`` pairs.
    """
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise RdmoAttributesError(f"attributes export is not valid XML: {exc}") from exc

    elements = root.findall(".//attribute")
    if not elements:
        raise RdmoAttributesError(
            "no <attribute> elements found — is this an RDMO attributes "
            "XML export (rdmo → attributes → export)?")

    nodes: dict[str, AttributeNode] = {}
    parents: dict[str, str | None] = {}
    order: list[str] = []
    for element in elements:
        uri = _child_text(element, "uri") or ""
        path = _child_text(element, "path") or ""
        key = _child_text(element, "key") or ""
        if not key and path:
            key = path.rsplit("/", 1)[-1]
        if not (uri or path):
            raise RdmoAttributesError(
                "an <attribute> element carries neither <uri> nor <path> — "
                "cannot identify it")
        ident = uri if uri else path
        if ident in nodes:
            continue  # nested re-export of an already-parsed attribute
        nodes[ident] = AttributeNode(uri=uri, path=path, key=key or ident)
        parents[ident] = _parent_reference(element)
        order.append(ident)

    # link children to parents; unknown parents fail loudly, absent parent
    # info falls back to the path (``project/title`` → ``project``)
    roots: list[AttributeNode] = []
    for ident in order:
        node = nodes[ident]
        parent_ref = parents[ident]
        if parent_ref is None and node.path and "/" in node.path:
            parent_ref = node.path.rsplit("/", 1)[0]
        if parent_ref is None:
            roots.append(node)
            continue
        parent = nodes.get(parent_ref)
        if parent is None:
            # a path-derived reference may point at a path while nodes are
            # keyed by URI — resolve by path as a second chance
            parent = next((n for n in nodes.values() if n.path == parent_ref),
                          None)
        if parent is None:
            raise RdmoAttributesError(
                f"attribute `{node.path or node.key}` references unknown "
                f"parent `{parent_ref}` — broken or partial export?")
        if any(child.key == node.key for child in parent.children):
            raise RdmoAttributesError(
                f"duplicate attribute key `{node.key}` under "
                f"`{parent.path or parent.key}`")
        parent.children.append(node)

    if not roots:
        raise RdmoAttributesError(
            "no root attributes found — the export is a cycle?")

    # stable, document-order trees
    def _sort(node: AttributeNode) -> None:
        node.children.sort(key=lambda n: n.key)
        for child in node.children:
            _sort(child)

    roots.sort(key=lambda n: n.key)
    for root_node in roots:
        _sort(root_node)
    return roots


def class_name(key: str) -> str:
    """RDMO snake_case key → LinkML class name (``research_field`` →
    ``ResearchField``)."""
    return "".join(part.capitalize() for part in key.split("_"))


def _slot_description(key: str, paths: list[str]) -> str:
    """Description of a generic slot: one path, or all paths sharing it."""
    if len(paths) == 1:
        return f"RDMO attribute `{paths[0]}`."
    return (f"RDMO attribute `{key}` — shared by the contexts: "
            + "; ".join(paths) + ".")


def _class_names(roots: list[AttributeNode]) -> dict[int, str]:
    """Resolve a unique LinkML class name for every branch attribute.

    Two branch attributes may share a key (RDMO legitimately reuses
    ``identifier`` and friends in different contexts) — the second and
    later occurrences get their parent key prefixed until unique
    (``Identifier`` → ``ProjectIdentifier`` → …), deterministically in
    document order.
    """
    taken: set[str] = set()
    names: dict[int, str] = {}

    def assign(node: AttributeNode, ancestors: list[str]) -> None:
        if not node.children:
            return
        candidate = class_name(node.key)
        index = len(ancestors) - 1
        while candidate in taken:
            if index < 0:
                # same key at the top level: fall back to a name derived
                # from the full RDMO path (unique by construction)
                candidate = class_name(
                    (node.path or node.key).replace("/", "_"))
                suffix = 2
                while candidate in taken:
                    candidate = f"{candidate}{suffix}"
                    suffix += 1
                break
            candidate = class_name(ancestors[index]) + candidate
            index -= 1
        taken.add(candidate)
        names[id(node)] = candidate
        for child in node.children:
            assign(child, ancestors + [node.key])

    for root_node in roots:
        assign(root_node, [])
    return names


def build_schema(roots: list[AttributeNode],
                 schema_id: str = DEFAULT_SCHEMA_ID,
                 schema_name: str = DEFAULT_SCHEMA_NAME) -> dict:
    """The attribute tree as a LinkML schema dict: classes for attributes
    with children, **generic top-level slots** for leaves (shared by every
    class containing the same key), and ``range:`` attributes preserving
    the nesting.

    Raises :class:`RdmoAttributesError` only on invalid input; class names
    are always resolvable (parent-key qualification, then full-path names).
    """
    schema: dict = {
        "id": schema_id,
        "name": schema_name,
        "description": (
            "The standard RDMO domain (pivot layer) — generated from an RDMO "
            "attributes XML export by rdmo-questionary "
            "(rdmo_attributes_to_linkml). Every RDMO attribute with children "
            "is a class; every leaf attribute is a generic top-level slot "
            "referenced by all classes sharing its key."),
        "prefixes": {
            "linkml": "https://w3id.org/linkml/",
            "rdmo": RDMO_PREFIX,
        },
        "default_range": "string",
        "classes": {},
    }
    class_names = _class_names(roots)
    slots: dict[str, dict] = {}
    slot_paths: dict[str, list[str]] = {}

    def walk(node: AttributeNode) -> None:
        if not node.children:
            return
        cls: dict = {
            "description": f"RDMO attribute `{node.path or node.key}`.",
            "slots": [],
        }
        for child in node.children:
            if child.children:
                cls.setdefault("attributes", {})[child.key] = {
                    "description": (
                        f"RDMO attribute `{child.path or child.key}`."),
                    "range": class_names[id(child)],
                }
            else:
                cls["slots"].append(child.key)
                if child.key not in slots:
                    slots[child.key] = {}
                    slot_paths[child.key] = []
                slot_paths[child.key].append(child.path or child.key)
        if not cls["slots"]:
            del cls["slots"]
        schema["classes"][class_names[id(node)]] = cls
        for child in node.children:
            walk(child)

    for root_node in roots:
        walk(root_node)

    # top-level leaf slots may also be root attributes (no parent class)
    for root_node in roots:
        if not root_node.children:
            slots.setdefault(root_node.key, {})
            slot_paths.setdefault(root_node.key, []).append(
                root_node.path or root_node.key)

    for key, paths in slot_paths.items():
        slots[key]["description"] = _slot_description(key, paths)
    if slots:
        schema["slots"] = slots
    return schema


def emit_linkml(schema: dict) -> str:
    """Serialise the schema dict as LinkML YAML (stable order, unicode)."""
    text = yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)
    return cast(str, text)  # safe_dump always returns str for a dict


def convert_text(text: str,
                 schema_id: str = DEFAULT_SCHEMA_ID,
                 schema_name: str = DEFAULT_SCHEMA_NAME) -> str:
    """One-shot: attributes-export text → LinkML YAML text (loud)."""
    roots = parse_attributes_xml(text)
    return emit_linkml(build_schema(roots, schema_id, schema_name))


def count_nodes(roots: list[AttributeNode]) -> int:
    """Total number of attributes in the tree (for summaries)."""
    total = 0
    stack = list(roots)
    while stack:
        node = stack.pop()
        total += 1
        stack.extend(node.children)
    return total
