"""The EDO questionary variants a datasteward can manage.

Each variant is **self-contained** in its own folder under
``schema/source_models/pigeon/variants/<key>/`` (``oep``, ``kit``, ``dublin-core``,
``zenodo``), following
a standardised structure: ``schema/`` (the metadata schema the variant is
developed for), ``xml/`` (the importable artifacts, in dependency order) and
``rdmo_mapping.md`` (the mapping to the RDMO domain).  “Pigeon” is the internal
project codename — user-facing labels never use it.

Variants are distinguished by:

* a stable :attr:`key` used by the CLI/TUI, tests and folder name,
* an ordered import set (hard dependency order: attributes → options →
  sections → catalog, as encoded by
  :func:`rdmo_steward.orm_ops.import_script`),
* the URI namespace to scope a safe delete to (so removing one variant never
  touches unrelated RDMO data).

The model is plain data so it can be unit-tested without a live RDMO.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

def _variants_base_dir() -> Path:
    """The variant folders live in the declarative source layer
    (``schema/source_models/pigeon/variants/`` at the monorepo root — see
    ``schema/source_models/pigeon/README.md``); only the install/remove **code**
    stays in this package.  The monorepo root is found by walking up from
    this file, so the TUI/CLI work from any directory of the repo."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "schema" / "source_models" / "pigeon" / "variants"
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        "questionary variants not found: no ancestor directory of "
        "rdmo_steward contains schema/source_models/pigeon/variants")


#: base dir of the variant folders (resolved once at import; CWD-independent)
_VARIANTS_BASE_DIR = _variants_base_dir()

#: base namespace under which all EDO terms live (delete scoping).  The URIs
#: keep the internal codename “pigeon” for stability — do not rename.
KIT_EDO_URI_PREFIX = "https://kit.edu/terms"

#: every variant imports these four files from its own ``xml/`` dir,
#: in hard dependency order
_IMPORT_ORDER = [
    "attributes.xml",
    "options.xml",
    "sections.xml",
    "catalog.xml",
]


@dataclass(frozen=True)
class QuestionaryVariant:
    """A named, importable/removable questionary variant."""

    key: str
    label: str           # human title shown in the TUI (no internal codename)
    description: str
    #: section URIs that belong to this variant's catalog (drives delete scope)
    section_uris: tuple[str, ...] = ()
    #: catalog URI(s) this variant installs
    catalog_uris: tuple[str, ...] = ()
    #: XML file names (relative to this variant's ``xml/`` dir) to import,
    #: in order
    import_files: tuple[str, ...] = field(default_factory=lambda: tuple(_IMPORT_ORDER))

    @property
    def xml_dir(self) -> Path:
        """This variant's own XML dir: ``schema/source_models/pigeon/variants/<key>/xml``."""
        return _VARIANTS_BASE_DIR / self.key / "xml"

    @property
    def variant_dir(self) -> Path:
        """This variant's own folder: ``schema/source_models/pigeon/variants/<key>``."""
        return _VARIANTS_BASE_DIR / self.key

    @property
    def doi_mapping_path(self) -> Path:
        """This variant's DOI drop-in mapping file (FEAT-013 / CF1-015-T05)."""
        return self.variant_dir / "doi_mapping.yaml"

    def xml_files(self) -> tuple[Path, ...]:
        """Resolve this variant's ordered import set inside its own dir."""
        return tuple(self.xml_dir / name for name in self.import_files)


#: the OEP-suitable questionary — the full catalog incl. the Dataset
#: Description section (wires OEP/maDMP ``distribution/*`` attributes) and the
#: OEP Metadata section asking every badged OEMetadata field — Iron, Bronze,
#: Silver, Gold, Platinum and the energy-system Module tier (grounded in
#: ``oep/schema/schema.json``).
OEP = QuestionaryVariant(
    key="oep",
    label="OEP Catalog",
    description=(
        "OEP-suitable questionary: Publication Target, Instrument "
        "Identification, a repeatable Dataset Description (distribution) "
        "section and the OEP Metadata section asking the full badged "
        "OEMetadata field set (Iron/Bronze/Silver/Gold/Platinum/Module)."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
        "https://kit.edu/terms/questions/sections/pigeon_dataset_description",
        "https://kit.edu/terms/questions/sections/pigeon_oep_metadata",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon",),
)

#: the KIT-suitable questionary — the KIT *publication* catalog (Publication
#: Target + Instrument Identification + RADAR Publication Record).  Lives in
#: its own self-contained folder; the RADAR section asks the full RADAR 9.3
#: metadata record (per ``kit/schema/RadarElements.xsd`` + the controlled
#: vocabularies of ``kit/schema/RadarTypes.xsd``).
KIT = QuestionaryVariant(
    key="kit",
    label="KIT Publication Catalog",
    description=(
        "KIT-suitable questionary: Publication Target, Instrument "
        "Identification and the RADAR Publication Record section asking the "
        "full RADAR 9.3 metadata record (controlled vocabularies included; "
        "no Dataset Description)."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
        "https://kit.edu/terms/questions/sections/pigeon_kit_radar_record",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon_kit",),
)

#: the Dublin-Core-suitable questionary — grounded in the Dublin-Core schema
#: (``simpledc20021212.xsd``).  Same sections as OEP; the Dublin-Core grounding
#: (schema + element mapping) lives in its folder and is the distinguishing
#: primitive (see CF2-001-T04).
DUBLIN_CORE = QuestionaryVariant(
    key="dublin-core",
    label="Dublin-Core Catalog",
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

#: the Zenodo-suitable questionary — grounded in the Zenodo deposit metadata
#: schema (fetched from developers.zenodo.org, see
#: ``zenodo/schema/README.md``).  Its section asks the full documented
#: deposit-metadata field set: the fields Zenodo requires for every deposit
#: plus the optional ones (journal/conference/imprint book metadata, thesis
#: info, subjects, locations, dates, method, references, notes, related
#: identifiers, contributors, grants, communities, prereserved DOI).
ZENODO = QuestionaryVariant(
    key="zenodo",
    label="Zenodo Deposit Catalog",
    description=(
        "Zenodo-suitable questionary: Publication Target, Instrument "
        "Identification and the Zenodo Deposit Record section covering the "
        "full documented deposit metadata — upload type, title, creators, "
        "description, access right, dates, subjects, locations, journal/"
        "conference/book/thesis metadata, method, references, related "
        "material, funding and notes."
    ),
    section_uris=(
        "https://kit.edu/terms/questions/sections/pigeon_publication_settings",
        "https://kit.edu/terms/questions/sections/pigeon_instruments",
        "https://kit.edu/terms/questions/sections/pigeon_zenodo_deposit_record",
    ),
    catalog_uris=("https://kit.edu/terms/questions/catalog/pigeon_zenodo",),
)

VARIANTS: dict[str, QuestionaryVariant] = {
    v.key: v for v in (OEP, KIT, DUBLIN_CORE, ZENODO)
}


def get_variant(key: str) -> QuestionaryVariant:
    """Return the variant for ``key`` or raise ``KeyError``."""
    return VARIANTS[key]


def all_variants() -> tuple[QuestionaryVariant, ...]:
    """All registered variants, in a stable order for the TUI."""
    return (OEP, KIT, DUBLIN_CORE, ZENODO)
