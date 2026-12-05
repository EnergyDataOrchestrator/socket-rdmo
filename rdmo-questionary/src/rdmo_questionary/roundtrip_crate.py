"""Round-trip RO-Crate: execute, write, read, re-execute-verify (CF2-014).

One crate per transformation round trip (bespoke baseline vs the resolved
linkml-map spec over a seed) — the self-sufficient, re-executable evidence
layer for the [[CF2-013]] engine-comparison loop.  Layout and self-sufficiency
rule are defined of record in ``projecting_spaces/EDO/Artefacts/09_ROCrates/
README.md`` ([[CF2-014-T01-S01]]).

Reuse map — this module re-implements NOTHING of the harness:

* round-trip execution   → :func:`transformation_run.run_report` (engine
  resolution, RowsExport wrapping, driver CV filter all inherited)
* parity evidence        → :func:`transformation_eval.normalize` +
  ``transformation_eval._diff`` (the exact semantics of the M1 gate)
* structural gate        → ``rdmo_madmp_exporter.validation.structural_checks``
* engine rebuild (crate) → ``detect_kind`` / ``from_file`` /
  ``LinkmlMapTransformation.from_spec`` on the crate's own spec files

The writer is deliberately the ONE place with filesystem I/O (called from the
emission hooks); the verifier reads only crate contents — repo state is never
consulted, so a crate copied anywhere verifies identically.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rdmo_madmp_exporter.transformation import (
    TransformationError,
    detect_kind,
    from_file,
)
from rdmo_madmp_exporter.validation import structural_checks, summarize_checks

from .transformation_eval import _bundled_mapping_path, _diff, normalize
from .transformation_linkml import LinkmlMapTransformation
from .transformation_run import EngineParams, currency_codes, run

__all__ = [
    "PROFILE_ID",
    "CrateError",
    "NotReproducibleError",
    "VerifyResult",
    "execute_roundtrip",
    "write_crate",
    "zip_crate",
    "read_crate",
    "verify_crate",
    "discover_crates",
    "SeedInfo",
    "default_seed_dirs",
    "discover_seeds",
]

PROFILE_ID = "https://w3id.org/edo/trafos/roundtrip-crate/1.0"

#: profile values of crates written before the profile became an absolute
#: URI (accepted by :func:`read_crate` for backwards compatibility)
_LEGACY_PROFILE_IDS = frozenset({"edo-roundtrip-crate/1.0"})


class CrateError(TransformationError):
    """A crate is missing, malformed, or its manifest does not match."""


class NotReproducibleError(TransformationError):
    """Re-execution deviates from the recorded round trip (loud, with diff)."""


# ----------------------------------------------------------------------
# execution: the round-trip record (writer input)
# ----------------------------------------------------------------------

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tool_versions() -> dict[str, str]:
    import rdmo_madmp_exporter
    import rdmo_questionary
    return {
        "rdmo-madmp-exporter": getattr(rdmo_madmp_exporter, "__version__", "unknown"),
        "rdmo-questionary": getattr(rdmo_questionary, "__version__", "unknown"),
    }


# ----------------------------------------------------------------------
# seed discovery (TUI composer input)
# ----------------------------------------------------------------------

SEED_DIRS_ENV_VAR = "RDMO_QTUI_SEED_DIRS"


@dataclass
class SeedInfo:
    """One discovered seed file (a JSON with an ``answers`` list)."""

    path: Path
    answer_count: int


def default_seed_dirs() -> list[Path]:
    """Seed dirs scanned when none are given (env-extensible, same pattern
    as the schema-dir discovery). If the CWD-relative ``testing/`` does not
    exist, discovery is anchored at the monorepo root instead (TUI launched
    from a subdirectory)."""
    from .transform_registry import _monorepo_root

    dirs = [Path("testing")]
    extra = os.environ.get(SEED_DIRS_ENV_VAR, "")
    for part in extra.split(os.pathsep):
        if part.strip():
            dirs.append(Path(part.strip()))
    if not dirs[0].is_dir():
        anchor = _monorepo_root()
        if anchor is not None:
            dirs[0] = anchor / "testing"
    return dirs


def discover_seeds(dirs: list[Path] | None = None) -> list[SeedInfo]:
    """Find seed files (JSON mappings with an ``answers`` list) under dirs.

    Only structurally valid seeds are returned — the composer presents
    choices, and an invalid candidate is not a choice. Unreadable or
    non-seed JSON files are skipped silently (they are not errors here,
    unlike the schema discovery, which is loud by design).
    """
    seeds: list[SeedInfo] = []
    seen: set[Path] = set()
    for directory in (dirs if dirs is not None else default_seed_dirs()):
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.json")):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            rows = data.get("answers") if isinstance(data, dict) else None
            if isinstance(rows, list):
                seeds.append(SeedInfo(path=path, answer_count=len(rows)))
    return seeds


def execute_roundtrip(spec: str | Path, seed: Path,
                      params: EngineParams | None = None) -> dict:
    """Run the round trip (resolved spec engine + bundled bespoke baseline)
    over the seed and return the crate record (writer input).

    The record is plain JSON-serialisable data — engine documents, structural
    evidence, parity evidence and the recipe echo — so ``write_crate`` is a
    pure packaging step.
    """
    from .transformation_run import resolve_spec  # local: avoid import cycle

    spec_path = resolve_spec(spec)
    seed_path = Path(seed)
    if not seed_path.is_file():
        raise CrateError(f"seed file not found: {seed_path}")
    seed_rows = json.loads(seed_path.read_text())["answers"]
    params = params or EngineParams()

    # inputs: seed + the spec + the schema files it references
    import yaml

    spec_yaml = yaml.safe_load(spec_path.read_text())
    if not isinstance(spec_yaml, dict):
        raise CrateError(f"spec is not a mapping: {spec_path}")
    schemas: dict[str, Path] = {}
    for key in ("source_schema", "target_schema"):
        ref = spec_yaml.get(key)
        if ref:
            schemas[key] = (spec_path.parent / str(ref)).resolve()

    bespoke_spec = _bundled_mapping_path()
    inputs: dict[str, Path] = {
        "seed": seed_path,
        "spec": spec_path,
        "bespoke_spec": bespoke_spec,
        **{name: path for name, path in schemas.items() if path.is_file()},
    }

    outputs: dict[str, dict] = {}
    for engine_name, engine_spec in (
        ("linkml-map", spec_path),
        ("bespoke", bespoke_spec),
    ):
        # the round trip is auto-dispatch per spec kind — the recorded spec
        # pair (linkml spec + bundled bespoke baseline) carries the engines
        run_params = EngineParams(engine="auto",
                                  sections=params.sections,
                                  apply_currency_cv=params.apply_currency_cv)
        outputs[engine_name] = run(engine_spec, seed_rows, run_params)

    evidence: dict[str, dict] = {"structural": {}, "parity": {}}
    cv = currency_codes()
    for engine_name, document in outputs.items():
        evidence["structural"][engine_name] = summarize_checks(
            structural_checks({"dmp": document}))

    linkml_norm = normalize(outputs["linkml-map"], cv)
    bespoke_norm = normalize(outputs["bespoke"], cv)
    deviations = _diff(bespoke_norm, linkml_norm, limit=1000)
    evidence["parity"] = {
        "verdict": "IDENTICAL" if not deviations else "DEVIATIONS",
        "deviation_count": len(deviations),
        "deviations": deviations,
        "normalisation": {
            "currency_cv_filter": params.apply_currency_cv,
            "cv_size": len(cv),
            "list_order": "sorted (aggregation artifact, not semantics)",
        },
    }

    key = spec_path.parent.name  # registry convention: <source>__to__<target>
    source, _, target = key.partition("__to__")
    from .socket_wiring import roundtrip_declaration  # local: avoid import cycle

    return {
        "profile": PROFILE_ID,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "transformation": {"key": key, "source": source or key, "target": target},
        "socket": roundtrip_declaration(),
        "spec": {"key": key, "path": str(spec_path)},
        "engines": {
            "linkml-map": {"spec_file": spec_path.name,
                           "params": {"engine": "linkml-map",
                                      "sections": params.sections,
                                      "apply_currency_cv": params.apply_currency_cv}},
            "bespoke": {"spec_file": bespoke_spec.name,
                        "params": {"engine": "bespoke",
                                   "sections": params.sections,
                                   "apply_currency_cv": params.apply_currency_cv}},
        },
        "inputs": [
            {"name": name, "origin": str(path), "sha256": _sha256(path)}
            for name, path in inputs.items()
        ],
        "outputs": outputs,
        "evidence": evidence,
        "tool_versions": _tool_versions(),
        "command": "rdmo-questionary roundtrip-crate",
    }


# ----------------------------------------------------------------------
# writer: record → crate folder
# ----------------------------------------------------------------------

def _selfcontained_spec(origin: Path) -> str:
    """Spec text with source/target schema refs rewritten to basenames."""
    import re

    text = origin.read_text()
    return re.sub(
        r"^(\s*(?:source_schema|target_schema):\s*)\S+\s*$",
        lambda m: m.group(1) + Path(m.group(0).split(":", 1)[1].strip()).name,
        text, flags=re.MULTILINE)


def zip_crate(crate: Path) -> Path:
    """Zip a written crate folder next to itself (``<crate>.zip``).

    The archive keeps the crate folder as its single top-level entry, so
    unpacking restores the ``<stamp>-<key>`` layout directly.
    Returns the zip path.
    """
    crate = Path(crate)
    zip_base = crate.parent / crate.name  # make_archive appends '.zip'
    if zip_base.with_suffix(".zip").exists():
        zip_base.with_suffix(".zip").unlink()
    return Path(shutil.make_archive(str(zip_base), "zip",
                                    root_dir=crate.parent,
                                    base_dir=crate.name))


def write_crate(record: dict, dest_root: Path,
                stamp: str | None = None) -> Path:
    """Package a round-trip record into a crate folder under ``dest_root``.

    Folder name per profile: ``YYYYMMDD-HHMMSS-<source>__to__<target>``.
    Returns the crate folder path.
    """
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    key = record["transformation"]["key"]
    crate = Path(dest_root) / f"{stamp}-{key}"
    if crate.exists():
        raise CrateError(f"crate folder already exists: {crate}")

    (crate / "data" / "inputs").mkdir(parents=True)
    (crate / "data" / "spec").mkdir()
    (crate / "data" / "outputs").mkdir()
    (crate / "data" / "evidence").mkdir()
    (crate / "provenance").mkdir()

    # inputs + spec files, hashed (manifest lives in the recipe).
    # Spec copies are made self-contained: the schema refs are rewritten to
    # their basenames (line-preserving, comments kept) because the original
    # relative paths point OUTSIDE the crate — re-execution must resolve
    # within the crate (self-sufficiency rule, 09_ROCrates/README.md).
    manifest: list[dict] = []
    for entry in record["inputs"]:
        origin = Path(entry["origin"])
        # spec + schemas land in data/spec, the seed in data/inputs
        is_spec = entry["name"] in ("spec", "bespoke_spec", "source_schema",
                                    "target_schema")
        target = crate / ("data/spec" if is_spec else "data/inputs") / origin.name
        if is_spec:
            target.write_text(_selfcontained_spec(origin))
        else:
            shutil.copy2(origin, target)
        manifest.append({"name": entry["name"], "path": str(target.relative_to(crate)),
                         "sha256": _sha256(target)})

    for engine_name, document in record["outputs"].items():
        (crate / "data" / "outputs" / f"{engine_name}.json").write_text(
            json.dumps(document, indent=2, default=str) + "\n")

    (crate / "data" / "evidence" / "structural.json").write_text(
        json.dumps(record["evidence"]["structural"], indent=2) + "\n")
    (crate / "data" / "evidence" / "parity.json").write_text(
        json.dumps(record["evidence"]["parity"], indent=2) + "\n")

    recipe = {
        "profile": record["profile"],
        "created_utc": record["created_utc"],
        "transformation": record["transformation"],
        "engines": record["engines"],
        "manifest": manifest,
        "tool_versions": record["tool_versions"],
        "command": record["command"],
    }
    if record.get("socket"):
        # socket provenance (WP2): which socket performed the round trip and
        # where its result is emitted (absent in crates written before WP2).
        recipe["socket"] = record["socket"]
    (crate / "provenance" / "recipe.json").write_text(
        json.dumps(recipe, indent=2) + "\n")

    # RO-Crate 1.1 metadata: descriptor + root Data Entity in one @graph.
    # The 1.1 spec mandates the file name ``ro-crate-metadata.json`` and a
    # root ``Dataset`` entity (``./``) — external loaders (rocrate, novacrate)
    # identify the crate root through it.
    # Every hasPart target must be an entity in the graph, so the crate tree
    # is walked: directories become ``Dataset`` entities, files ``File``
    # entities (sha256 + encodingFormat) chained via nested hasPart.
    (crate / "ro-crate-metadata.json").write_text(json.dumps({
        "@context": "https://w3id.org/ro/crate/1.1/context",
        "@graph": [
            {
                "@id": "ro-crate-metadata.json",
                "@type": "CreativeWork",
                "about": {"@id": "./"},
                "conformsTo": [
                    {"@id": "https://w3id.org/ro/crate/1.1"},
                    {"@id": PROFILE_ID},
                ],
            },
            *_crate_entities(crate,
                             root_name=f"Round-trip crate {key} "
                                       f"({record['created_utc']})",
                             root_description=(
                                 "EDO round-trip RO-Crate: "
                                 f"{record.get('transformation', {}).get('source', '?')} "
                                 f"to {record.get('transformation', {}).get('target', '?')}"),
                             root_extra={
                                 "conformsTo": [{"@id": PROFILE_ID}],
                                 "license": {"@id": "https://spdx.org/licenses/MIT"},
                                 "datePublished": record["created_utc"],
                             }),
        ],
    }, indent=2) + "\n")

    zip_crate(crate)
    return crate


# ----------------------------------------------------------------------
# crate verification (re-execution from the crate alone)
# ----------------------------------------------------------------------

def _encoding_format(path: Path) -> str:
    """Minimal MIME guess (no mimetypes dependency state)."""
    return {
        ".json": "application/json",
        ".yaml": "application/yaml",
        ".yml": "application/yaml",
        ".md": "text/markdown",
    }.get(path.suffix.lower(), "application/octet-stream")


def _crate_entities(crate: Path, *, root_name: str, root_description: str,
                    root_extra: dict | None = None) -> list[dict]:
    """RO-Crate 1.1 entity graph for the crate tree (flat list).

    Directories → ``Dataset`` entities, files → ``File`` entities, each
    linked to its parent via ``hasPart`` — every ``hasPart`` target exists
    in the graph, which is what external viewers traverse to show content.
    The metadata file itself is excluded (it is the descriptor).
    """
    entities: list[dict] = []

    def entity_id(path: Path) -> str:
        return (str(path.relative_to(crate)) + ("/" if path.is_dir() else ""))

    def walk(path: Path) -> dict:
        if path.is_dir():
            entity: dict = {
                "@id": entity_id(path),
                "@type": "Dataset",
                "name": path.relative_to(crate).as_posix(),
                "hasPart": [],
            }
            for child in sorted(path.iterdir()):
                if child.name == "ro-crate-metadata.json":
                    continue
                entity["hasPart"].append({"@id": entity_id(child)})
                entities.append(walk(child))
        else:
            entity = {
                "@id": entity_id(path),
                "@type": "File",
                "name": path.name,
                "encodingFormat": _encoding_format(path),
                "contentSize": str(path.stat().st_size),
            }
        return entity

    root = walk(crate)
    root.update({
        "name": root_name,
        "description": root_description,
    })
    if root_extra:
        root.update(root_extra)
    return [root, *entities]


#
@dataclass
class CrateData:
    """A validated crate: recipe, seed rows and spec file paths inside it."""

    crate: Path
    recipe: dict
    seed_rows: list[dict]
    seed_path: Path
    spec_paths: dict[str, Path] = field(default_factory=dict)
    recorded_outputs: dict[str, dict] = field(default_factory=dict)
    recorded_evidence: dict[str, dict] = field(default_factory=dict)


def read_crate(crate: Path) -> CrateData:
    """Read + validate a crate (structure, recipe, sha256 manifest) → CrateData.

    Loud failure modes: missing file, hash mismatch, malformed recipe
    (:class:`CrateError` with the actionable reason).
    """
    crate = Path(crate)
    recipe_path = crate / "provenance" / "recipe.json"
    if not recipe_path.is_file():
        raise CrateError(f"not a round-trip crate (no provenance/recipe.json): {crate}")
    recipe = json.loads(recipe_path.read_text())
    if recipe.get("profile") not in ({PROFILE_ID} | _LEGACY_PROFILE_IDS):
        raise CrateError(
            f"unsupported crate profile {recipe.get('profile')!r} "
            f"(expected {PROFILE_ID!r}) in {crate}")

    # manifest integrity: every recorded file must exist with the recorded hash
    for entry in recipe.get("manifest", []):
        path = crate / entry["path"]
        if not path.is_file():
            raise CrateError(f"crate input missing: {entry['path']} ({crate})")
        actual = _sha256(path)
        if actual != entry["sha256"]:
            raise CrateError(
                f"hash mismatch for {entry['path']}: recorded "
                f"{entry['sha256'][:12]}…, actual {actual[:12]}… — the crate "
                f"was modified after recording")

    seed_entry = next((e for e in recipe["manifest"] if e["name"] == "seed"), None)
    if seed_entry is None:
        raise CrateError(f"crate has no seed input in its manifest: {crate}")
    seed_path = crate / seed_entry["path"]
    seed_rows = json.loads(seed_path.read_text())["answers"]

    spec_paths: dict[str, Path] = {}
    for engine_name, engine in recipe["engines"].items():
        spec_paths[engine_name] = crate / "data" / "spec" / engine["spec_file"]

    recorded_outputs = {
        engine: json.loads((crate / "data" / "outputs" / f"{engine}.json").read_text())
        for engine in recipe["engines"]
    }
    recorded_evidence = {
        "structural": json.loads((crate / "data" / "evidence" / "structural.json").read_text()),
        "parity": json.loads((crate / "data" / "evidence" / "parity.json").read_text()),
    }
    return CrateData(crate=crate, recipe=recipe, seed_rows=seed_rows,
                     seed_path=seed_path, spec_paths=spec_paths,
                     recorded_outputs=recorded_outputs,
                     recorded_evidence=recorded_evidence)


def _rebuild_engine(engine_name: str, spec_path: Path):
    """Engine instance from the CRATE's spec file (never the repo)."""
    kind = detect_kind(spec_path)
    if kind != engine_name:
        raise CrateError(
            f"crate spec {spec_path.name} is of kind {kind!r} but the recipe "
            f"records engine {engine_name!r}")
    if engine_name == "linkml-map":
        return LinkmlMapTransformation.from_spec(spec_path)
    return from_file(spec_path)


@dataclass
class VerifyResult:
    """Loud verdict + diff report for a crate re-execution."""

    verdict: str  # "REPRODUCIBLE" | "NOT REPRODUCIBLE"
    crate: Path
    reasons: list[str] = field(default_factory=list)
    deviations: list[dict] = field(default_factory=list)
    structural: dict[str, dict] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.verdict == "REPRODUCIBLE"

    def render(self) -> str:
        lines = [
            f"{'✅' if self.ok else '❌'} {self.verdict}: {self.crate.name}",
        ]
        for reason in self.reasons:
            lines.append(f"  - {reason}")
        for deviation in self.deviations:
            lines.append(f"  - deviation {deviation['path']} "
                         f"({deviation.get('engine')}): "
                         f"recorded={deviation.get('a')!r} "
                         f"fresh={deviation.get('b')!r}")
        return "\n".join(lines)


def _rows_provider(rows: list[dict]):
    """The one wrapping rule for both engines (transformation_run.run)."""
    from .transformation_linkml import RowsExport

    return RowsExport(rows)


def _apply_currency_cv(document: dict, codes: list[str]) -> dict:
    """Re-applied at verify time (the recorded params say whether it ran)."""
    from .transformation_run import _apply_currency_cv as apply_cv

    return apply_cv(document, codes)


def verify_crate(crate: Path, params: EngineParams | None = None) -> VerifyResult:
    """Re-execute the recorded round trip from the crate alone and compare.

    Rebuilds both engines from the crate's own spec files, re-runs them over
    the crate's seed with the recorded parameters, then compares fresh
    outputs vs recorded outputs (normalised, path-level diff) and fresh
    structural evidence vs recorded evidence.
    """
    data = read_crate(crate)
    params = params or EngineParams()
    reasons: list[str] = []
    deviations: list[dict] = []
    structural: dict[str, dict] = {}

    fresh_outputs: dict[str, dict] = {}
    for engine_name in data.recipe["engines"]:
        spec_path = data.spec_paths[engine_name]
        recorded = data.recipe["engines"][engine_name]["params"]
        engine_params = EngineParams(
            engine=engine_name,
            sections=recorded.get("sections"),
            apply_currency_cv=recorded.get("apply_currency_cv", True),
        )
        engine = _rebuild_engine(engine_name, spec_path)
        document = engine.transform(data.seed_rows,
                                    sections=engine_params.sections) \
            if engine_name == "linkml-map" else engine.transform(
                _rows_provider(data.seed_rows),
                sections=engine_params.sections)
        if engine_name == "linkml-map" and engine_params.apply_currency_cv:
            document = _apply_currency_cv(document, currency_codes())
        fresh_outputs[engine_name] = document
        structural[engine_name] = summarize_checks(
            structural_checks({"dmp": document}))
        recorded_structural = data.recorded_evidence["structural"].get(engine_name)
        if recorded_structural and structural[engine_name] != recorded_structural:
            reasons.append(
                f"structural checks changed for {engine_name}: recorded "
                f"{recorded_structural}, fresh {structural[engine_name]}")

    cv = currency_codes()
    fresh_parity = _diff(normalize(fresh_outputs["bespoke"], cv),
                         normalize(fresh_outputs["linkml-map"], cv),
                         limit=1000)
    recorded_parity = data.recorded_evidence.get("parity", {})
    if fresh_parity != recorded_parity.get("deviations", []):
        reasons.append(
            f"engine parity changed: recorded "
            f"{recorded_parity.get('deviation_count', '?')} deviation(s), "
            f"fresh {len(fresh_parity)}")

    # recorded vs fresh — the actual reproducibility question
    for engine_name in data.recipe["engines"]:
        engine_deviations = _diff(
            normalize(data.recorded_outputs[engine_name], cv),
            normalize(fresh_outputs[engine_name], cv),
            limit=1000)
        for deviation in engine_deviations:
            deviation = dict(deviation, engine=engine_name)
            deviations.append(deviation)
        if engine_deviations:
            reasons.append(
                f"{engine_name}: {len(engine_deviations)} deviation(s) between "
                f"recorded and re-executed output")

    if deviations or any("changed" in r or "deviation(s) between" in r
                         for r in reasons):
        return VerifyResult(verdict="NOT REPRODUCIBLE", crate=Path(crate),
                            reasons=reasons, deviations=deviations,
                            structural=structural)
    return VerifyResult(verdict="REPRODUCIBLE", crate=Path(crate),
                        reasons=[], deviations=[], structural=structural)


def discover_crates(crate_home: Path) -> list[Path]:
    """Crate folders under ``crate_home`` (sorted, newest last)."""
    home = Path(crate_home)
    if not home.is_dir():
        return []
    return sorted(p for p in home.iterdir()
                  if p.is_dir() and (p / "provenance" / "recipe.json").is_file())


def transformation_board(crate_home: Path) -> list[dict]:
    """The verify state of every transformation in ``crate_home`` (Phase 3).

    Folds the crate tree into :class:`regimo_core.domain.Transformation`
    aggregates — one per transformation key, newest crate last, each crate
    recorded as provenance and crate re-execution (when the crate has been
    verified before) folded into the last entry. Returns plain dicts (the
    aggregates' ``to_dict``) for the TUI/CLI to render.

    Crates that fail to read (corrupted, modified) are skipped silently here
    — the board is a status overview; :func:`read_crate` is the loud path.
    """
    from regimo_core.domain import (RoundTripRecord, Transformation,
                                    TransformationInvariantError, VerifyStatus)

    board: dict[str, Transformation] = {}
    for crate in discover_crates(crate_home):
        try:
            recipe = json.loads(
                (crate / "provenance" / "recipe.json").read_text())
            # the parity verdict lives in the crate's evidence, not the recipe
            parity = json.loads(
                (crate / "data" / "evidence" / "parity.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        key = (recipe.get("transformation") or {}).get("key", "")
        if not key:
            continue
        agg = board.setdefault(key, Transformation(
            key=key,
            source=(recipe.get("transformation") or {}).get("source", ""),
            target=(recipe.get("transformation") or {}).get("target", ""),
            spec_ref=(recipe.get("engines", {}).get("linkml-map", {})
                      or {}).get("spec_file", ""),
        ))
        try:
            recipe.setdefault("evidence", {})["parity"] = parity
            record = RoundTripRecord.from_recipe(recipe, crate=crate.name)
            agg.record_roundtrip(record)
            verified = (crate / "provenance" / "verification.json").is_file()
            if verified:
                verdict = json.loads(
                    (crate / "provenance" / "verification.json").read_text())
                agg.record_reexecution(
                    verdict.get("verdict") == "REPRODUCIBLE")
        except Exception:  # a bad crate must not break the board
            continue
    return [agg.to_dict() for agg in board.values()]


def announce_verification(crate: Path, client: Any = None,
                          ontology_uri: str = "") -> bool:
    """Announce a crate verification on the bus (Phase 3 wiring).

    Reads the crate's own parity evidence and folds it into a
    :class:`regimo_core.domain_events.TransformationVerified` event — the
    event the transformation board's consumers have been waiting for instead
    of polling the crate tree. Best-effort, never raises: a missing bus or a
    corrupted crate logs a warning and returns ``False``.

    ``client`` is any ``publish(topic, payload, header)``-style object (e.g.
    :class:`regimo_core.lib.bus.BusClient`); ``None`` short-circuits.
    """
    from regimo_core.domain import TransformationInvariantError, VerifyStatus
    from regimo_core.domain_events import (TransformationVerified,
                                           publish_transformation_verified)

    if client is None:
        return False
    crate = Path(crate)
    try:
        recipe = json.loads(
            (crate / "provenance" / "recipe.json").read_text())
        parity = json.loads(
            (crate / "data" / "evidence" / "parity.json").read_text())
    except (OSError, json.JSONDecodeError) as exc:
        logging.getLogger(__name__).warning(
            "cannot announce verification of %s: %s", crate, exc)
        return False
    key = (recipe.get("transformation") or {}).get("key", "")
    if not key:
        return False
    verdict = parity.get("verdict", "")
    try:
        status = VerifyStatus.from_parity_verdict(verdict)
    except TransformationInvariantError:
        logging.getLogger(__name__).warning(
            "cannot announce verification of %s: unknown parity verdict "
            "%r", crate, verdict)
        return False
    event = TransformationVerified(
        key=key,
        status=status.value,
        deviation_count=int(parity.get("deviation_count", 0)),
        crate=crate.name,
        verified_utc=datetime.now(timezone.utc).isoformat(),
    )
    return publish_transformation_verified(client, event, ontology_uri)
