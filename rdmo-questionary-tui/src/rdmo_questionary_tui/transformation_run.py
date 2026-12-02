"""Runtime engine selection + parametrisation (CF2-012-T03-S04).

One call site resolves spec file + engine → interpreter instance, and one
parameter object carries the run configuration through BOTH engines
identically — the data-steward surface for evaluating transformation
methods with different parameters without touching code (the harness that
consumes this follows in CF2-012-T03-S05; the TUI run/compare screens in
CF2-013-T03 call exactly these functions).

TUI-callable by design: everything here is plain functions/dataclasses over
the engine abstraction (S02/S03) — no CLI, no I/O side effects beyond the
transformation itself.  ``cli.transform-run`` is a thin wrapper over
:func:`run_report`.

Engine selection semantics (loud, never silent):

* ``engine="auto"`` (default) — sniff the spec kind (:func:`detect_kind`)
  and dispatch through the engine registry (:func:`from_file`).
* ``engine="bespoke" | "linkml-map"`` — the requested engine must match
  the spec kind (a bespoke grammar file is NOT executable by the linkml-map
  engine and vice versa → :class:`EngineSpecMismatchError`), and the engine
  must be registered in this environment (linkml-map is outer-env only →
  ``EngineNotAvailableError``).

Parametrisation — the parameters carry through both engines identically:

* ``sections`` — the section subset; both engines filter to the same keys
  (documented engine capability: the bespoke render is post-filtered).
* ``apply_currency_cv`` — the DRIVER flag from the S01/S03 engine notes:
  the linkml-map engine emits the RAW ``currency_code`` (first-3-uppercase
  of the unit); when this flag is set (default), the driver filters values
  against the ISO 4217 CV of the bundled mapping's ``options`` section —
  the same filter the bespoke engine applies natively — so both engines
  produce IDENTICAL documents.  Set it to ``False`` to observe the raw
  linkml output (that difference IS the evaluation signal).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rdmo_madmp_exporter.transformation import (
    BespokeTransformation,
    EngineNotAvailableError,
    Transformation,
    TransformationError,
    available_engines,
    detect_kind,
    from_file,
)

from .transform_registry import discover
from .transformation_linkml import (
    SECTION_CAPABILITIES,
    LinkmlMapTransformation,
    RowsExport,
)

__all__ = [
    "EngineParams",
    "EngineSpecMismatchError",
    "SpecNotFoundError",
    "resolve_engine",
    "resolve_spec",
    "currency_codes",
    "run",
    "run_report",
]


class EngineSpecMismatchError(TransformationError):
    """The requested engine cannot execute this spec kind."""


class SpecNotFoundError(TransformationError):
    """The spec argument is neither a file nor a registered registry key."""


@dataclass
class EngineParams:
    """The run configuration — carried through both engines identically."""

    #: ``auto`` (sniff the spec) or an explicit ``bespoke`` / ``linkml-map``
    engine: str = "auto"
    #: section subset (None = the engine's producible sections)
    sections: list[str] | None = None
    #: driver-side ISO 4217 CV filter for raw linkml currency codes
    #: (True = both engines emit identical documents)
    apply_currency_cv: bool = True


# ----------------------------------------------------------------------
# resolution: spec argument + engine (the ONE factory dispatch call site)
# ----------------------------------------------------------------------

def resolve_spec(spec: str | Path,
                 roots: list[Path] | None = None) -> Path:
    """Resolve a spec by file path **or** registry key (folder name).

    Registry-key resolution uses :func:`discover` — the same convention the
    TUI screens will use, so a key shown by ``transforms`` is directly
    runnable here.
    """
    path = Path(spec)
    if path.is_file():
        return path
    result = discover(roots)
    matches = [s.path for s in result.specs if s.key == str(spec)]
    if len(matches) == 1:
        return matches[0]
    keys = sorted(s.key for s in result.specs)
    raise SpecNotFoundError(
        f"no transformation spec {str(spec)!r} "
        f"({'ambiguous' if len(matches) > 1 else 'not found'}; "
        f"registered keys: {', '.join(keys) or 'none'})")


def resolve_engine(spec_path: str | Path,
                   engine: str = "auto") -> Transformation:
    """Resolve spec file + engine → interpreter instance (one call site)."""
    kind = detect_kind(spec_path)  # loud: UnknownSpecKindError
    if engine in (None, "auto"):
        return from_file(spec_path)
    if engine != kind:
        raise EngineSpecMismatchError(
            f"engine {engine!r} cannot execute this spec kind {kind!r} "
            f"({spec_path}) — a bespoke grammar file is not executable by "
            f"the linkml-map engine and vice versa")
    if engine not in available_engines():
        raise EngineNotAvailableError(
            f"engine {engine!r} requested but not registered in this "
            f"environment (available: {', '.join(available_engines())}) — "
            f"linkml-map is outer-env only")
    return from_file(spec_path)  # dispatches to the registered factory


# ----------------------------------------------------------------------
# parametrisation: the driver-side CV filter (engine capability, S01/S03)
# ----------------------------------------------------------------------

def currency_codes() -> list[str]:
    """The ISO 4217 CV of the bundled bespoke mapping (``options`` section)."""
    mapping = BespokeTransformation.from_bundled().mapping
    return list(mapping.get("options", {}).get("currency_codes", []))


def _apply_currency_cv(document: dict, codes: list[str]) -> dict:
    """Drop raw ``currency_code`` values outside the CV (non-mutating)."""
    filtered: dict[str, Any] = {}
    for section, value in document.items():
        if isinstance(value, list):
            value = [
                {k: v for k, v in entry.items() if k != "currency_code"}
                if isinstance(entry, dict) and entry.get("currency_code")
                and entry["currency_code"] not in codes
                else entry
                for entry in value
            ]
        filtered[section] = value
    return filtered


# ----------------------------------------------------------------------
# execution
# ----------------------------------------------------------------------

def _as_rows(source: Any) -> list[dict]:
    """Answer-rows from a rows list or a provider exposing ``.answers``."""
    if isinstance(source, list):
        return source
    rows = getattr(source, "answers", None)
    if rows is not None:
        return rows
    raise TransformationError(
        "source must be an answer-rows list or a provider exposing .answers")


def run(spec_path: str | Path, source: Any,
        params: EngineParams | None = None) -> dict:
    """Execute the spec against ``source`` under ``params`` → document."""
    params = params or EngineParams()
    engine = resolve_engine(spec_path, params.engine)
    rows = _as_rows(source)
    if isinstance(engine, LinkmlMapTransformation):
        document = engine.transform(rows, sections=params.sections)
        if params.apply_currency_cv:
            document = _apply_currency_cv(document, currency_codes())
    else:
        # bespoke engine #1 needs the Export provider surface; a plain rows
        # list is wrapped in RowsExport (the same bridge the linkml engine's
        # fallback uses — one wrapping rule for both engines)
        provider = source if hasattr(source, "get_text") else RowsExport(rows)
        document = engine.transform(provider, sections=params.sections)
    return document


def _section_engines(engine: Transformation, document: dict) -> dict:
    """Per-section engine attribution without re-running the transform:
    derivable sections of the linkml-map engine come from its capability
    map, everything else (its explicit bespoke fallback) says so."""
    if isinstance(engine, LinkmlMapTransformation):
        derivable = {
            SECTION_CAPABILITIES[name]
            for name in engine._doc.get("class_derivations", {})
            if name in SECTION_CAPABILITIES
        }
        return {section: ("linkml-map" if section in derivable
                          else "bespoke (fallback)")
                for section in document}
    return {section: engine.engine for section in document}


def run_report(spec_path: str | Path, source: Any,
               params: EngineParams | None = None) -> dict:
    """:func:`run` plus the metadata an evaluation needs (S05 input):
    resolved spec path, engine attribution per section, params echo."""
    params = params or EngineParams()
    engine = resolve_engine(spec_path, params.engine)
    document = run(spec_path, source, params)
    return {
        "spec": str(Path(spec_path)),
        "engine": engine.engine,
        "params": asdict(params),
        "sections": _section_engines(engine, document),
        "document": document,
    }
