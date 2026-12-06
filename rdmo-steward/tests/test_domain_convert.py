"""Pure tests for the RDMO attributes → LinkML conversion (no TUI, no I/O
beyond strings)."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
import yaml

from conftest import TESTING
from rdmo_steward.rdmo_attributes_to_linkml import (
    AttributeNode,
    RdmoAttributesError,
    build_schema,
    class_name,
    convert_text,
    count_nodes,
    parse_attributes_xml,
)

FIXTURE = TESTING / "rdmo" / "attributes.xml"


@pytest.fixture
def roots() -> list[AttributeNode]:
    return parse_attributes_xml(FIXTURE.read_text(encoding="utf-8"))


def test_parse_builds_the_attribute_tree(roots: list[AttributeNode]) -> None:
    # roots: project, dataset, language (document/key order)
    assert [node.key for node in roots] == ["dataset", "language", "project"]
    project = roots[2]
    assert project.path == "project"
    assert [child.key for child in project.children] == ["contact", "title"]
    contact = project.children[0]
    assert [child.key for child in contact.children] == ["name"]
    # flavour 4: parent derived from the path
    dataset = roots[0]
    assert [child.key for child in dataset.children] == ["identifier", "title"]
    assert count_nodes(roots) == 8


def test_class_name_snake_to_camel() -> None:
    assert class_name("project") == "Project"
    assert class_name("research_field") == "ResearchField"
    assert class_name("uri_prefix") == "UriPrefix"


def test_schema_preserves_the_tree(roots: list[AttributeNode]) -> None:
    schema = build_schema(roots)
    assert schema["name"] == "rdmo-schema"
    assert schema["default_range"] == "string"
    # classes for attributes with children
    assert set(schema["classes"]) == {"Project", "Contact", "Dataset"}
    project = schema["classes"]["Project"]
    # leaf attribute → reference to the shared generic slot
    assert project["slots"] == ["title"]
    # child with children → range of the child's class
    assert project["attributes"]["contact"]["range"] == "Contact"
    # nesting preserved: Contact references its leaf slot
    assert schema["classes"]["Contact"]["slots"] == ["name"]
    # shared slots are defined once at the top level
    assert set(schema["slots"]) == {"identifier", "title", "language", "name"}
    assert schema["slots"]["title"]["description"] == (
        "RDMO attribute `title` — shared by the contexts: "
        "dataset/title; project/title.")
    # no tree_root surprises: classes only carry description + slots/attributes
    assert set(schema["classes"]["Dataset"]) == {"description", "slots"}


def test_same_key_in_two_classes_shares_one_slot() -> None:
    tree = AttributeNode(uri=None, path="project", key="project", children=[
        AttributeNode(uri=None, path="project/title", key="title"),
        AttributeNode(uri=None, path="study", key="study", children=[
            AttributeNode(uri=None, path="study/title", key="title"),
        ]),
    ])
    schema = build_schema([tree])
    # one generic slot, referenced by both classes
    assert set(schema["slots"]) == {"title"}
    assert schema["classes"]["Project"]["slots"] == ["title"]
    assert schema["classes"]["Study"]["slots"] == ["title"]
    assert schema["slots"]["title"]["description"] == (
        "RDMO attribute `title` — shared by the contexts: "
        "project/title; study/title.")


def test_duplicate_branch_key_qualifies_the_class_name() -> None:
    tree = AttributeNode(uri=None, path="project", key="project", children=[
        AttributeNode(uri=None, path="project/identifier", key="identifier",
                      children=[
            AttributeNode(uri=None, path="project/identifier/value",
                          key="value"),
        ]),
        AttributeNode(uri=None, path="project/organization", key="organization",
                      children=[
            AttributeNode(uri=None, path="project/organization/identifier",
                          key="identifier", children=[
                AttributeNode(uri=None,
                              path="project/organization/identifier/value",
                              key="value"),
            ]),
        ]),
    ])
    schema = build_schema([tree])
    # first come, first served; the second `identifier` branch is qualified
    assert set(schema["classes"]) == {"Project", "Identifier", "Organization",
                                      "OrganizationIdentifier"}
    assert schema["classes"]["Project"]["attributes"]["identifier"][
        "range"] == "Identifier"
    assert schema["classes"]["Organization"]["attributes"]["identifier"][
        "range"] == "OrganizationIdentifier"


def test_emitted_yaml_round_trips(roots: list[AttributeNode]) -> None:
    schema = build_schema(roots)
    text = yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)
    reloaded = cast(dict, yaml.safe_load(text))
    assert reloaded == schema


def test_convert_text_one_shot() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    yaml_text = convert_text(text, schema_id="https://example.org/x",
                             schema_name="x")
    schema = cast(dict, yaml.safe_load(yaml_text))
    assert schema["id"] == "https://example.org/x"
    assert "Project" in schema["classes"]


def test_empty_input_is_loud() -> None:
    with pytest.raises(RdmoAttributesError, match="not valid XML"):
        parse_attributes_xml("")
    with pytest.raises(RdmoAttributesError, match="no <attribute> elements"):
        parse_attributes_xml("<rdmo><questionset /></rdmo>")


def test_attribute_without_identity_is_loud() -> None:
    with pytest.raises(RdmoAttributesError, match="neither <uri> nor <path>"):
        parse_attributes_xml(
            "<rdmo><attribute><key>orphan</key></attribute></rdmo>")


def test_unknown_parent_is_loud() -> None:
    with pytest.raises(RdmoAttributesError, match="unknown parent"):
        parse_attributes_xml(
            "<rdmo><attribute><uri>u:child</uri><path>child</path>"
            "<key>child</key>"
            "<parent>u:missing</parent></attribute></rdmo>")


def test_duplicate_key_under_parent_is_loud() -> None:
    with pytest.raises(RdmoAttributesError, match="duplicate attribute key"):
        parse_attributes_xml(
            "<rdmo>"
            "<attribute><uri>u:p</uri><path>p</path><key>p</key></attribute>"
            "<attribute><uri>u:a</uri><path>p/a</path><key>a</key>"
            "<parent>u:p</parent></attribute>"
            "<attribute><uri>u:b</uri><path>p/a</path><key>a</key>"
            "<parent>u:p</parent></attribute>"
            "</rdmo>")


def test_duplicate_top_level_branch_keys_resolve() -> None:
    # two top-level subtrees with the same key: the second class name is
    # derived from the full path instead of failing
    text = (
        "<rdmo>"
        "<attribute><uri>u:a</uri><path>a</path><key>group</key></attribute>"
        "<attribute><uri>u:ax</uri><path>a/x</path><key>x</key>"
        "<parent>u:a</parent></attribute>"
        "<attribute><uri>u:b</uri><path>b</path><key>group</key></attribute>"
        "<attribute><uri>u:bx</uri><path>b/x</path><key>x</key>"
        "<parent>u:b</parent></attribute>"
        "</rdmo>")
    roots = parse_attributes_xml(text)
    schema = build_schema(roots)
    assert set(schema["classes"]) == {"Group", "B"}
    assert schema["classes"]["Group"]["slots"] == ["x"]
    assert schema["classes"]["B"]["slots"] == ["x"]
