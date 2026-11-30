"""The EDO questionary variants a datasteward can manage.

Each variant is assembled from the shared Pigeon XML sources in
``../pigeon-questionary/``; only the catalog section wiring (and, for the
Dublin-Core variant, the schema grounding) differs.  Variants are distinguished
by:

* a stable :attr:`key` used by the CLI/TUI and tests,
* an ordered import set (hard dependency order: attributes → options →
  sections → catalog, as encoded by
  :func:`rdmo_questionary_tui.orm_ops.import_script`),
* the URI namespace to scope a safe delete to (so removing one variant never
  touches unrelated RDMO data).

The model is plain data so it can be unit-tested without a live RDMO.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: shared Pigeon XML sources (sibling of this package inside socket-rdmo)
_DEFAULT_XML_DIR = Path(__file__).resolve().parents[3] / "pigeon-questionary"

#: base namespace under which all EDO/Pigeon terms live (delete scoping)
KIT_EDO_URI_PREFIX = "https://kit.edu/terms"

#: every variant imports these four files, in hard dependency order
_IMPORT_ORDER = [
    "pigeon_attributes.xml",
    "pigeon_options.xml",
    "pigeon_sections.xml",
    "pigeon_catalog.xml",
]


@dataclass(frozen=True)
class QuestionaryVariant:
    """A named, importable/removable questionary variant."""

    key: str
    label: str           # human title shown in the TUI
    description: str
    #: section URIs that belong to this variant's catalog (drives delete scope)
    section_uris: tuple[str, ...] = ()
    #: catalog URI(s) this variant installs
    catalog_uris: tuple[str, ...] = ()
    #: XML file (relative to the questionary xml dir) to import, in order
    import_files: tuple[str, ...] = field(default_factory=lambda: tuple(_IMPORT_ORDER))

    def xml_files(self, xml_dir: Path = _DEFAULT_XML_DIR) -> tuple[Path, ...]:
        """Resolve this variant's ordered import set."""
        return tuple(xml_dir / name for name in self.import_files)


#: the OEP-suitable questionary — the full Pigeon catalog incl. the Dataset
#: Description section (wires OEP/maDMP ``distribution/*`` attributes).
OEP = QuestionaryVariant(
    key="oep",
    label="Pigeon: OEP Catalog",
    description=(
        "OEP-suitable questionary: the full Pigeon catalog with Publication "
        "Target, Instrument Identification and a repeatable Dataset "
        "Description (distribution) section for OEP/maDMP descriptions."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
        "https://kit.edu/terms/questions/sections/pigeon_dataset_description",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon",),
)

#: the KIT-suitable questionary — the KIT *publication* catalog (Publication
#: Target + Instrument Identification), i.e. without the Dataset Description
#: section.  Shares the same XML sources; a restricted catalog wiring.
KIT = QuestionaryVariant(
    key="kit",
    label="Pigeon: KIT Publication Catalog",
    description=(
        "KIT-suitable questionary: Publication Target and Instrument "
        "Identification sections (no Dataset Description)."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon_kit",),
)

#: the Dublin-Core-suitable questionary — grounded in the Dublin-Core schema
#: (``simpledc20021212.xsd``).  The catalog wiring / section set is provided
#: by the same Pigeon sources; the Dublin-Core grounding is the distinguishing
#: primitive (see CF2-001-T04 / simplesdc schema file).
DUBLIN_CORE = QuestionaryVariant(
    key="dublin-core",
    label="Pigeon: Dublin-Core Catalog",
    description=(
        "Dublin-Core-suitable questionary: grounded in the Dublin Core "
        "element set (simpledc20021212.xsd)."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
        "https://kit.edu/terms/questions/sections/pigeon_dataset_description",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon_dc",),
)

VARIANTS: dict[str, QuestionaryVariant] = {
    v.key: v for v in (OEP, KIT, DUBLIN_CORE)
}


def get_variant(key: str) -> QuestionaryVariant:
    """Return the variant for ``key`` or raise ``KeyError``."""
    return VARIANTS[key]


def all_variants() -> tuple[QuestionaryVariant, ...]:
    """All registered variants, in a stable order for the TUI."""
    return (OEP, KIT, DUBLIN_CORE)
