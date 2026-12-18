"""Transformation abstraction — one interface, two runtime engines.

CF2-012-T03-S02. EDO principle (user decision 2026-12-04): the system is
**extended** with the linkml methodology, not transformed away from the
bespoke one. An abstract :class:`Transformation` is interpreted at runtime
by either engine, each starting from its own spec file:

``bespoke``
    the current declarative grammar (``madmp-export.mapping.yaml``),
    executed by the generic :class:`~rdmo_madmp_exporter.renderer.MaDMPRenderer`
    driver. Runs inside the RDMO env — no linkml dependency.
``linkml-map``
    a linkml-map ``TransformationSpecification`` from the canonical
    registry tree (``schema/transformations/``), executed by the
    ``ObjectTransformer``. Arrives with CF2-012-T03-S03 (outer env only —
    linkml-map is not a dependency of the RDMO env).

The factory :func:`from_file` sniffs the spec kind and dispatches through
an engine registry (:func:`register_engine`), so a new engine is plugged in
by registering a factory — no change where transformations are consumed.
Both engines must produce the same shape for the same provider (verified
per section; the cost slice is proven in
``schema/transformations/answers__to__madmp/verify_cost.py``).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

import yaml

import rdmo_madmp_exporter
from .mapping import load_mapping
from .renderer import MaDMPRenderer

__all__ = [
    "Transformation",
    "BespokeTransformation",
    "TransformationError",
    "UnknownSpecKindError",
    "EngineNotAvailableError",
    "UnknownSectionError",
    "detect_kind",
    "from_file",
    "register_engine",
    "available_engines",
]


class TransformationError(Exception):
    """Base class for transformation-spec problems (loud, never silent)."""


class UnknownSpecKindError(TransformationError):
    """The file is not a recognised transformation spec."""


class EngineNotAvailableError(TransformationError):
    """The spec kind is recognised, but no engine for it is registered."""


class UnknownSectionError(TransformationError):
    """A requested section does not exist in the rendered document."""


class Transformation(ABC):
    """Abstract transformation: load a spec file, execute it against a provider.

    The provider contract mirrors the RDMO ``Export`` base class
    (``project`` attribute plus ``get_text`` / ``get_list`` / ``get_bool`` /
    ``get_timestamp`` / ``get_value`` / ``get_values`` / ``get_option`` /
    ``get_set`` helpers) — see ``tests/fakes.py`` for the mock.
    """

    #: Engine identifier, e.g. ``"bespoke"`` or ``"linkml-map"``.
    engine: str = "abstract"

    @classmethod
    @abstractmethod
    def from_spec(cls, path: str | Path) -> "Transformation":
        """Load a transformation spec from ``path`` and build the engine."""

    @abstractmethod
    def transform(self, provider, sections: list[str] | None = None) -> dict:
        """Render the target document for ``provider``.

        ``sections`` optionally restricts the output to the named sections.
        Engines that cannot skip a section natively may render it and filter
        afterwards (documented engine capability — timing comparisons should
        be made at whole-document level).
        """

    def sections(self) -> list[str]:
        """Sections this engine can produce (best effort, for tooling)."""
        return []


# ----------------------------------------------------------------------
# Engine registry + spec-kind sniffing
# ----------------------------------------------------------------------

_ENGINE_FACTORIES: dict[str, Callable[[Path], Transformation]] = {}


def register_engine(kind: str,
                    factory: Callable[[Path], Transformation]) -> None:
    """Register the factory that builds an engine from its spec file."""
    _ENGINE_FACTORIES[kind] = factory


def available_engines() -> list[str]:
    """Engine kinds registered in this environment."""
    return sorted(_ENGINE_FACTORIES)


def detect_kind(path: str | Path) -> str:
    """Sniff the spec kind of ``path`` (loud errors, never silent guesses).

    * ``class_derivations`` at top level -> ``linkml-map``
      (a linkml-map ``TransformationSpecification``, as produced by the
      registry tree — the LinkML *schema* files carry ``classes`` and are
      rejected as specs).
    * ``dmp`` or ``dataset`` at top level -> ``bespoke``
      (the maDMP-export mapping grammar).
    """
    source = Path(path)
    if not source.is_file():
        raise UnknownSpecKindError(f"transformation spec not found: {source}")
    try:
        doc = yaml.safe_load(source.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise UnknownSpecKindError(f"not parseable as YAML: {source}: {exc}")
    if not isinstance(doc, dict):
        raise UnknownSpecKindError(f"not a mapping (YAML dict): {source}")
    if "class_derivations" in doc:
        return "linkml-map"
    if "dmp" in doc or "dataset" in doc:
        return "bespoke"
    raise UnknownSpecKindError(
        f"not a recognised transformation spec (no class_derivations, dmp or "
        f"dataset at top level): {source}")


def from_file(path: str | Path) -> Transformation:
    """Build the right engine for the spec file ``path`` (runtime dispatch)."""
    kind = detect_kind(path)
    factory = _ENGINE_FACTORIES.get(kind)
    if factory is None:
        raise EngineNotAvailableError(
            f"spec kind {kind!r} recognised in {path} but no engine for it is "
            f"registered in this environment "
            f"(available: {', '.join(available_engines()) or 'none'})")
    return factory(Path(path))


# ----------------------------------------------------------------------
# Engine #1: the bespoke grammar (current methodology, unchanged)
# ----------------------------------------------------------------------

#: Sections the bespoke ``get_dmp`` can produce (top-level keys).
BESPOKE_SECTIONS = [
    "title", "created", "modified", "contact", "contributor", "cost",
    "dataset", "dmp_id", "funding", "language", "project",
]


class BespokeTransformation(Transformation):
    """Interpreter for the current bespoke mapping grammar (engine #1).

    Zero behaviour change: rendering is delegated to the existing
    :class:`MaDMPRenderer` driver; this class only puts the existing
    methodology behind the abstract interface so it can be evaluated
    against the linkml-map engine at runtime.
    """

    engine = "bespoke"

    def __init__(self, mapping: dict, spec_path: Path | None = None):
        self.mapping = mapping
        self.spec_path = spec_path

    @classmethod
    def from_spec(cls, path: str | Path) -> "BespokeTransformation":
        # load_mapping() carries the grammar's validation (loud errors).
        return cls(load_mapping(path), Path(path))

    @classmethod
    def from_bundled(cls) -> "BespokeTransformation":
        """Load the packaged ``transfo_spec/madmp-export.mapping.yaml``.

        Single source of truth since the vault seed
        (``07_Fragments/scripts/dmp/03_P03_S03_madmp-export.mapping.yaml``)
        was deleted 2026-12-03. Used as the explicit fallback engine by the
        linkml-map interpreter (CF2-012-T03-S03).
        """
        path = (Path(rdmo_madmp_exporter.__file__).parent
                / "transfo_spec" / "madmp-export.mapping.yaml")
        return cls(load_mapping(path), path)

    @classmethod
    def from_mapping(cls, mapping: dict) -> "BespokeTransformation":
        """Build from an already-loaded mapping dict (tests, embedding)."""
        return cls(mapping)

    def sections(self) -> list[str]:
        return list(BESPOKE_SECTIONS)

    def transform(self, provider, sections: list[str] | None = None) -> dict:
        dmp: dict[str, Any] = MaDMPRenderer(self.mapping, provider).get_dmp()
        if sections is not None:
            unknown = [s for s in sections if s not in dmp]
            if unknown:
                raise UnknownSectionError(
                    f"requested section(s) {unknown} not present in the "
                    f"rendered document (available: {sorted(dmp)})")
            dmp = {key: value for key, value in dmp.items() if key in sections}
        return dmp


register_engine("bespoke", BespokeTransformation.from_spec)
