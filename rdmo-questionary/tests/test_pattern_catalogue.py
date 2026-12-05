"""Pattern Catalogue sync tests (CF3-001-T01-S01).

The markdown ``schema/transformations/patterns.md`` is the authored
document; :mod:`rdmo_questionary.pattern_catalogue` parses it for the TUI.
These tests pin the two together: a drifted catalogue (identifier renamed,
category changed, note dropped) fails here first.
"""

from __future__ import annotations

import pytest

from rdmo_questionary.pattern_catalogue import (
    CATEGORIES,
    CATALOGUE_HEADING,
    PatternCatalogueError,
    by_category,
    load_catalogue,
    parse_catalogue,
)

#: The fourteen identifiers of the Pattern Catalogue — exactly the ones the
#: interactive CLI tags decisions with. Renaming one in patterns.md must
#: break this test (and the card that documents it), not the TUI silently.
EXPECTED_IDENTIFIERS = [
    "direct-class-mapping",
    "class-specialisation",
    "class-generalisation",
    "direct-property-mapping",
    "literal-transformation",
    "inverse-property-mapping",
    "literal-to-node-promotion",
    "type-conditional",
    "value-conditional",
    "existence-conditional",
    "flattening",
    "nesting",
    "reification",
    "default-injection",
]


@pytest.fixture()
def catalogue():
    return load_catalogue()


def test_real_catalogue_has_the_fourteen_identifiers(catalogue) -> None:
    assert [p.identifier for p in catalogue] == EXPECTED_IDENTIFIERS


def test_every_pattern_has_name_and_known_category(catalogue) -> None:
    for pattern in catalogue:
        assert pattern.name
        assert pattern.category in CATEGORIES
    grouped = by_category(catalogue)
    assert sum(len(v) for v in grouped.values()) == 14
    # document order per category: 3 class-level, 4 property-level,
    # 3 conditional, 4 structural
    assert [len(grouped[c]) for c in CATEGORIES] == [3, 4, 3, 4]


def test_value_driven_patterns_carry_their_notes(catalogue) -> None:
    by_id = {p.identifier: p for p in catalogue}
    assert "lookup" in by_id["literal-to-node-promotion"].note
    assert "defaults" in by_id["default-injection"].note


# -- loud parsing -----------------------------------------------------------

def _catalogue_markdown() -> str:
    from rdmo_questionary.pattern_catalogue import default_patterns_path
    return default_patterns_path().read_text(encoding="utf-8")


def test_missing_heading_is_loud() -> None:
    markdown = _catalogue_markdown().replace(f"## {CATALOGUE_HEADING}",
                                             "## Something Else")
    with pytest.raises(PatternCatalogueError, match="heading not found"):
        parse_catalogue(markdown)


def test_duplicate_identifier_is_loud() -> None:
    markdown = _catalogue_markdown()
    first_row = "| `direct-class-mapping` | Direct Class Mapping | Entity/Class-Level |"
    duplicated = markdown.replace(
        first_row, first_row + "\n" + first_row, 1)
    with pytest.raises(PatternCatalogueError, match="duplicate"):
        parse_catalogue(duplicated)


def test_unknown_category_is_loud() -> None:
    markdown = _catalogue_markdown().replace(
        "Direct Class Mapping | Entity/Class-Level",
        "Direct Class Mapping | Made-Up Category")
    with pytest.raises(PatternCatalogueError, match="unknown category"):
        parse_catalogue(markdown)


def test_note_for_unknown_identifier_is_loud() -> None:
    markdown = _catalogue_markdown().replace(
        "* **`literal-to-node-promotion`** —",
        "* **`no-such-pattern`** —")
    with pytest.raises(PatternCatalogueError, match="unknown pattern identifier"):
        parse_catalogue(markdown)


def test_malformed_row_is_loud() -> None:
    markdown = _catalogue_markdown().replace(
        "| `direct-class-mapping` | Direct Class Mapping | Entity/Class-Level |",
        "| `direct-class-mapping` | Direct Class Mapping |")
    with pytest.raises(PatternCatalogueError, match="malformed catalogue row"):
        parse_catalogue(markdown)
