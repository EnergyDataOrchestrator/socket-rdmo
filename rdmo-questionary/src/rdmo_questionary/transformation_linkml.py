"""Linkml-map interpreter — engine #2 of the Transformation abstraction.

CF2-012-T03-S03. Executes a linkml-map ``TransformationSpecification`` from
the canonical registry tree (``schema/transformations/``) at runtime against
the answers provider, behind the same abstract interface as the bespoke
engine (:class:`rdmo_madmp_exporter.transformation.Transformation`).

EDO principle (user decision 2026-12-04): the system is *extended* with the
linkml methodology, not transformed away from the bespoke one — both engines
stay runnable and comparable (the evaluation harness follows in
CF2-012-T03-S05).

Engine capability notes (continuing the S01 documentation pattern):

* **Source binding** — the source contract is the *answer rows* list (the
  same format as the ground-truth dumps: ``{attribute, set_prefix,
  set_index, collection_index, text, value, unit, option}``).  Rows are
  mapped one by one through the linkml-map ``ObjectTransformer``
  (``unrestricted_eval``, the ``agnostic_trip`` pattern).  A provider object
  exposing ``.answers`` rows is accepted as well.
* **Unanswered rows** are filtered driver-side (``value is None``), exactly
  as the bespoke ``get_cost`` skips them — documented in
  ``schema/transformations/answers__to__madmp/README.md``.
* **Per-section capability map** — ``SECTIONS`` declares which target
  sections the registered derivations can produce (``Cost`` → ``cost``).
  Sections requested but NOT derivable are **fallen back to the bespoke
  engine** over the bundled ``madmp-export.mapping.yaml`` on the same
  source — explicitly and visibly (the ``engine`` of each returned section
  is reported by :meth:`LinkmlMapTransformation.transform_report`), never
  silently.
* **Outer env only** — linkml-map is not a dependency of the RDMO env; this
  module registers itself into the engine registry when imported, so the
  generic ``from_file()`` factory dispatches linkml-map specs here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from linkml_map.transformer.object_transformer import ObjectTransformer
from linkml_runtime import SchemaView

from rdmo_madmp_exporter.transformation import (
    BespokeTransformation,
    Transformation,
    TransformationError,
    register_engine,
)

from .transform_registry import discover
from .transformation_madmp import assemble_document, project_info_from

__all__ = [
    "LinkmlMapTransformation",
    "RowsExport",
    "SECTION_CAPABILITIES",
    "SECTION_DERIVATIONS",
]


class SectionNotDerivableError(TransformationError):
    """A requested section has no registered derivation and no fallback."""


#: Class-derivation name -> maDMP document section this engine can produce.
#: Kept for the one-derivation-per-section case; full-document assembly is
#: driven by SECTION_DERIVATIONS (CF2-013-T01-S02).
SECTION_CAPABILITIES: dict[str, str] = {
    "Cost": "cost",
}

#: maDMP section -> the class derivations (or driver concerns) that produce
#: it (CF2-013-T01-S02).  An empty list marks a DRIVER-only section
#: (``dmp_id`` is minted by the driver, uuid5 over ``rdmo:project:{pk}`` —
#: no derivation by design, documented in transformation_madmp).
#: ``certified_with`` is deliberately derivation-free (yesno widget, empty
#: CV, never emitted; gap register #12/#25).
SECTION_DERIVATIONS: dict[str, list[str]] = {
    "title": ["DmpHeader"],
    "created": ["DmpHeader"],
    "modified": ["DmpHeader"],
    "contact": ["Contact"],
    "contributor": ["PreservationContributor", "MetadataContributor"],
    "cost": ["Cost"],
    "dmp_id": [],
    "funding": ["FunderName", "FunderId"],
    "language": ["DmpLanguage"],
    "project": ["ProjectMeta", "ProjectSchedule"],
    "dataset": [
        "DatasetDescription", "DatasetQa", "DatasetTitle",
        "DatasetIdentifier", "DataAccess", "DistributionFormat",
        "PidSystem", "LicenseRef", "LicenseStartDate", "DatasetIssued",
        "Keyword", "DatasetLanguage", "PersonalData", "SensitiveData",
        "PreservationStatement", "SecurityAndPrivacy", "DatasetType",
        "AccessUrl", "Host", "MetadataStandard",
    ],
}


class RowsExport:
    """Minimal RDMO ``Export`` mock over answer rows (the provider bridge).

    Mirrors the semantics of ``madmp-exporter/tests/fakes.py::FakeExport``
    (which lives in the exporter's *tests*, not the shipped package) so the
    bespoke fallback can run over the same rows source in the outer env.
    The parity tests guard against drift between the two.
    """

    def __init__(self, rows: list[dict], project: Any = None):
        from collections import defaultdict
        from types import SimpleNamespace

        self.project = project or _FakeProject()
        self._values: dict[str, list[Any]] = defaultdict(list)
        for row in rows:
            self._values[row["attribute"]].append(SimpleNamespace(
                set_index=row.get("set_index", 0),
                collection_index=row.get("collection_index", 0),
                text=row.get("text"),
                value=row.get("value"),
                unit=row.get("unit"),
                option=SimpleNamespace(uri_path=row.get("option")),
            ))

    def _lookup(self, attribute, set_index=0):
        for value in self._values.get(attribute, []):
            if value.set_index == set_index:
                return value
        return None

    def get_text(self, attribute, set_prefix="", set_index=0, collection_index=0):
        value = self._lookup(attribute, set_index=set_index)
        return value.text if value else None

    def get_list(self, attribute, set_prefix="", set_index=0, collection_index=0):
        return [v.text for v in self._values.get(attribute, []) if v.text]

    def get_values(self, attribute, set_prefix="", set_index=0):
        values = [v for v in self._values.get(attribute, [])
                  if v.set_index == set_index]
        return sorted(values, key=lambda v: v.collection_index)

    def get_bool(self, attribute, set_prefix="", set_index=0, collection_index=0):
        value = self._lookup(attribute, set_index=set_index)
        if value is None or value.text is None:
            return None
        return value.text.strip() in ("1", "true", "True", "yes")

    def get_timestamp(self, attribute, set_prefix="", set_index=0, collection_index=0):
        import datetime as dt
        value = self._lookup(attribute, set_index=set_index)
        if value is None or not value.text:
            return None
        return dt.date.fromisoformat(str(value.text)[:10])

    def get_value(self, attribute, set_prefix="", set_index=0, collection_index=0):
        return self._lookup(attribute, set_index=set_index)

    def get_option(self, option_map, attribute, set_prefix="", set_index=0,
                   collection_index=0, default=None):
        value = self._lookup(attribute, set_index=set_index)
        if value is None or value.option.uri_path is None:
            return default
        return option_map.get(value.option.uri_path, default)

    def get_set(self, attribute):
        return list(self._values.get(attribute, []))


class _FakeProject:
    """Project fields the bespoke mapping templates may reference."""

    def __init__(self, title="EDO seed project", pk=0):
        self.title = title
        self.pk = pk
        self.description = None
        import datetime as dt
        self.created = dt.datetime(2026, 1, 1, 0, 0, 0)
        self.updated = dt.datetime(2026, 1, 1, 0, 0, 0)


class LinkmlMapTransformation(Transformation):
    """Engine #2: execute a registry linkml-map spec at runtime."""

    engine = "linkml-map"

    def __init__(self, spec_path: Path):
        self.spec_path = spec_path
        loaded = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise TransformationError(
                f"linkml-map spec is not a mapping: {spec_path}")
        self._doc = loaded
        self._transformer: ObjectTransformer | None = None

    # -- construction --------------------------------------------------

    @classmethod
    def from_spec(cls, path: str | Path) -> "LinkmlMapTransformation":
        source = Path(path)
        # loud validation through the registry's discovery loader
        result = discover([source.parent])
        # discover() returns paths relative to the root when the root is
        # relative (CLI registry-key resolution) — compare resolved on BOTH
        # sides so the match is cwd-independent
        match = [s for s in result.specs
                 if s.path.resolve() == source.resolve()]
        if not match:
            reasons = "; ".join(e.reason for e in result.errors) or "not found"
            raise TransformationError(
                f"not a valid linkml-map specification: {source} ({reasons})")
        return cls(source.resolve())

    def sections(self) -> list[str]:
        # full-document capability: every bespoke section is derivable now
        # (CF2-013-T01-S02); the bespoke fallback remains for sections the
        # map does not cover (loud attribution via transform_report)
        return sorted(set(self.derivable_sections())
                      | set(BespokeTransformation.from_bundled().sections()))

    def derivable_sections(self, doc: dict | None = None) -> set[str]:
        """Sections producible from THIS spec's class derivations (plus the
        driver-only sections that need no derivation)."""
        derivations = set((doc or self._doc).get("class_derivations", {}))
        return {section for section, names in SECTION_DERIVATIONS.items()
                if not names or derivations & set(names)}

    # -- engine plumbing -------------------------------------------------

    def _object_transformer(self) -> ObjectTransformer:
        if self._transformer is None:
            spec_dir = self.spec_path.parent
            source_schema = (spec_dir / self._doc["source_schema"]).resolve()
            target_schema = (spec_dir / self._doc["target_schema"]).resolve()
            tr = ObjectTransformer(unrestricted_eval=True)
            tr.source_schemaview = SchemaView(str(source_schema))
            tr.load_transformer_specification(str(self.spec_path))
            tr.target_schemaview = SchemaView(str(target_schema))
            self._transformer = tr
        return self._transformer

    # -- execution -------------------------------------------------------

    @staticmethod
    def _as_rows(source) -> list[dict]:
        if isinstance(source, list):
            return source
        rows = getattr(source, "answers", None)
        if rows is not None:
            return rows
        raise TransformationError(
            "source must be an answer-rows list or a provider exposing "
            ".answers (the linkml-map engine binds the AnswerRow contract)")

    def transform(self, provider, sections: list[str] | None = None) -> dict:
        rows = self._as_rows(provider)
        derivable = self.derivable_sections()
        requested = sections if sections is not None else sorted(derivable)
        unsupported = [s for s in requested if s not in derivable]

        # full-document assembly: every row mapped through the derivations,
        # the driver assembles the maDMP wire form (transformation_madmp)
        info = project_info_from(provider)
        derivations = {name: cd for name, cd in
                       ((getattr(c, "name", None), c) for c in
                        self._object_transformer().specification.class_derivations
                        or []) if name}
        document = assemble_document(self._object_transformer(), derivations,
                                     rows, info, BespokeTransformation.from_bundled().mapping)
        document = {key: value for key, value in document.items()
                    if key in requested}
        if unsupported:
            # explicit, reported fallback to the bespoke engine (engine #1)
            bespoke = BespokeTransformation.from_bundled()
            fallback_source = (provider if hasattr(provider, "get_text")
                               else RowsExport(rows))
            fallback = bespoke.transform(fallback_source, sections=unsupported)
            document.update(fallback)
        return document

    def transform_report(self, source, sections: list[str] | None = None) -> dict:
        """``transform`` plus per-section engine attribution (S04 input)."""
        document = self.transform(source, sections=sections)
        derivable = self.derivable_sections()
        engines = {s: ("linkml-map" if s in derivable else "bespoke (fallback)")
                   for s in document}
        return {"engine": self.engine, "sections": engines, "document": document}


register_engine("linkml-map", LinkmlMapTransformation.from_spec)
