"""Headless evaluation harness: parity matrix + timing (CF2-012-T03-S05).

The data-steward library layer for comparing transformation methods
factually — N cases (engine × parameters) × M sources → per-section
parity matrix (identical / deviation detail) plus wall-clock timings.
The [[CF2-013-T03-S02]] compare screen renders exactly this report; the
CLI ``transform-eval`` command is a thin wrapper.

Comparison semantics (generalised from the S01 cost harness,
``schema/transformations/answers__to__madmp/verify_cost.py``):

* documents are **normalised** before comparison — the driver-side ISO 4217
  CV filter is applied (raw ``currency_code`` values outside the CV are
  dropped, mirroring what the bespoke engine applies natively) and list
  entries are sorted by a stable key (the engines may aggregate in
  different orders);
* after normalisation the comparison is **exact**, with path-level
  deviation detail (``cost[3].value: 1500 != 1500.0``) — never just a
  boolean.

Timings are wall-clock (``time.perf_counter``), min/mean over ``repeats``
runs per case — indication, not benchmark (both engines differ
structurally: the bespoke render is post-filtered per section; see the
S02 engine-capability notes).

TUI-callable by design: plain dataclasses + functions, no I/O side
effects beyond the transformations themselves.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from rdmo_madmp_exporter.transformation import TransformationError

from .transformation_run import (
    EngineParams,
    SpecNotFoundError,
    currency_codes,
    resolve_engine,
    resolve_spec,
    run,
)

__all__ = [
    "EvalCase",
    "EvalSource",
    "EvalReport",
    "evaluate",
    "render_report",
    "default_cases",
]


class EvalError(TransformationError):
    """A misconfigured evaluation (loud, never silent)."""


@dataclass(frozen=True)
class EvalCase:
    """One engine × parameter-set configuration to evaluate."""

    label: str
    #: spec file path or registry key (resolved via :func:`resolve_spec`)
    spec: str
    engine: str = "auto"
    sections: list[str] | None = None
    apply_currency_cv: bool = True

    def params(self) -> EngineParams:
        return EngineParams(engine=self.engine, sections=self.sections,
                            apply_currency_cv=self.apply_currency_cv)


@dataclass(frozen=True)
class EvalSource:
    """One seed source (answer rows) every case runs against."""

    label: str
    rows: list[dict]


@dataclass
class EvalReport:
    """Machine-readable evaluation result (JSON-serialisable)."""

    cases: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    runs: list[dict] = field(default_factory=list)
    parity: list[dict] = field(default_factory=list)

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(asdict(self), indent=indent, default=str)


# ----------------------------------------------------------------------
# normalisation + diff (the generalised S01 comparison semantics)
# ----------------------------------------------------------------------

def _sort_key(entry: Any) -> str:
    if isinstance(entry, dict):
        for key in ("title", "id", "dataset_id"):
            if key in entry:
                return str(entry[key])
    return json.dumps(entry, sort_keys=True, default=str)


def normalize(document: dict, cv_codes: list[str]) -> dict:
    """Driver-side normalisation before comparison: apply the CV filter and
    sort list entries by a stable key (order is an aggregation artifact,
    not semantics)."""
    normalized: dict[str, Any] = {}
    for section, value in document.items():
        if isinstance(value, list):
            entries = []
            for entry in value:
                if (isinstance(entry, dict) and entry.get("currency_code")
                        and entry["currency_code"] not in cv_codes):
                    entry = {k: v for k, v in entry.items()
                             if k != "currency_code"}
                entries.append(entry)
            value = sorted(entries, key=_sort_key)
        normalized[section] = value
    return normalized


def _diff(a: Any, b: Any, path: str = "",
          limit: int = 10) -> list[dict]:
    """Path-level deviation detail (capped — a report, not a log)."""
    if isinstance(a, dict) and isinstance(b, dict):
        diffs: list[dict] = []
        for key in sorted(set(a) | set(b)):
            child = f"{path}.{key}" if path else str(key)
            diffs += _diff(a.get(key), b.get(key), child, limit - len(diffs))
            if len(diffs) >= limit:
                break
        return diffs
    if isinstance(a, list) and isinstance(b, list):
        diffs = []
        for index in range(max(len(a), len(b))):
            child = f"{path}[{index}]"
            diffs += _diff(a[index] if index < len(a) else None,
                           b[index] if index < len(b) else None,
                           child, limit - len(diffs))
            if len(diffs) >= limit:
                break
        return diffs
    if a != b:
        return [{"path": path or "<root>", "a": a, "b": b}]
    return []


# ----------------------------------------------------------------------
# evaluation
# ----------------------------------------------------------------------

def default_cases(specs: list[str], engine: str = "auto",
                  sections: list[str] | None = None,
                  apply_currency_cv: bool = True) -> list[EvalCase]:
    """Build cases from spec paths/registry keys.

    Convenience for the common comparison — when exactly ONE spec is given
    and it resolves to the linkml-map engine, the bundled bespoke mapping is
    appended as the baseline case (label ``bespoke (bundled baseline)``), so
    ``transform-eval answers__to__madmp`` compares engine #2 against
    engine #1 out of the box.
    """
    cases = [EvalCase(label=str(spec), spec=spec, engine=engine,
                      sections=sections, apply_currency_cv=apply_currency_cv)
             for spec in specs]
    if len(cases) == 1:
        kind_engine = resolve_engine(resolve_spec(cases[0].spec),
                                     cases[0].engine)
        if kind_engine.engine == "linkml-map":
            cases.append(EvalCase(
                label="bespoke (bundled baseline)",
                spec=str(_bundled_mapping_path()), engine="bespoke",
                sections=sections, apply_currency_cv=apply_currency_cv))
    return cases


def _bundled_mapping_path() -> Path:
    import rdmo_madmp_exporter
    return (Path(rdmo_madmp_exporter.__file__).parent / "data"
            / "madmp-export.mapping.yaml")


def evaluate(cases: list[EvalCase], sources: list[EvalSource],
             repeats: int = 3) -> EvalReport:
    """Run every case over every source: timings + pairwise parity."""
    if not cases:
        raise EvalError("no cases to evaluate (pass at least one spec)")
    if not sources:
        raise EvalError("no sources to evaluate (pass at least one seed)")

    # resolve + warm every engine ONCE (lazy SchemaView/ObjectTransformer
    # construction must not pollute the timings)
    resolved = {case.label: resolve_engine(resolve_spec(case.spec),
                                           case.engine) for case in cases}

    report = EvalReport(
        cases=[asdict(case) for case in cases],
        sources=[source.label for source in sources],
    )

    for source in sources:
        documents: dict[str, dict] = {}
        for case in cases:
            engine = resolved[case.label]
            timings = []
            document: dict = {}
            for _ in range(max(1, repeats)):
                start = time.perf_counter()
                document = run(case.spec, source.rows, case.params())
                timings.append(time.perf_counter() - start)
            documents[case.label] = normalize(document, currency_codes())
            report.runs.append({
                "source": source.label,
                "case": case.label,
                "engine": engine.engine,
                "sections": sorted(document),
                "seconds_min": round(min(timings), 6),
                "seconds_mean": round(sum(timings) / len(timings), 6),
                "repeats": max(1, repeats),
            })
        # pairwise parity over the same source
        labels = [case.label for case in cases]
        for i, first in enumerate(labels):
            for second in labels[i + 1:]:
                a, b = documents[first], documents[second]
                sections = sorted(set(a) | set(b))
                for section in sections:
                    if section not in a or section not in b:
                        report.parity.append({
                            "source": source.label,
                            "case_a": first, "case_b": second,
                            "section": section,
                            "verdict": "deviation",
                            "detail": [{"path": section,
                                        "a": "absent" if section not in a
                                        else "present",
                                        "b": "absent" if section not in b
                                        else "present"}],
                        })
                        continue
                    detail = _diff(a[section], b[section])
                    report.parity.append({
                        "source": source.label,
                        "case_a": first, "case_b": second,
                        "section": section,
                        "verdict": "identical" if not detail
                        else "deviation",
                        "detail": detail,
                    })
    return report


# ----------------------------------------------------------------------
# human-readable rendering
# ----------------------------------------------------------------------

def render_report(report: EvalReport) -> str:
    """Human table: per-run timings, then the parity matrix."""
    lines: list[str] = []
    lines.append(f"evaluation — {len(report.cases)} case(s) × "
                 f"{len(report.sources)} source(s)")
    lines.append("")
    lines.append("runs (wall-clock, min/mean over repeats):")
    lines.append(f"  {'source':<28} {'case':<32} {'engine':<12} "
                 f"{'sections':<22} {'min s':>9} {'mean s':>9}")
    for entry in report.runs:
        lines.append(
            f"  {entry['source']:<28} {entry['case']:<32} "
            f"{entry['engine']:<12} {','.join(entry['sections']):<22} "
            f"{entry['seconds_min']:>9.6f} {entry['seconds_mean']:>9.6f}")
    lines.append("")
    lines.append("parity matrix (normalised: driver CV filter + stable order):")
    identical = 0
    for entry in report.parity:
        mark = "IDENTICAL" if entry["verdict"] == "identical" else "DEVIATION"
        identical += entry["verdict"] == "identical"
        lines.append(f"  [{entry['source']}] {entry['case_a']} vs "
                     f"{entry['case_b']} · {entry['section']}: {mark}")
        for item in entry["detail"][:5]:
            lines.append(f"      {item['path']}: "
                         f"a={item['a']!r} b={item['b']!r}")
        if len(entry["detail"]) > 5:
            lines.append(f"      … {len(entry['detail']) - 5} more")
    lines.append("")
    total = len(report.parity)
    lines.append(f"parity: {identical}/{total} section comparisons identical")
    return "\n".join(lines)
