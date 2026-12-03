"""Schema discovery + transformation-spec scaffolding and validation
(FEAT-015 / CF2-013-T02).

The generate screen (CF2-013-T02-S01) scaffolds a draft transformation
folder from a schema pair; the edit screen (CF2-013-T02-S02) re-validates a
spec on every save. Both are TUI-agnostic pure functions so they are
testable headless and reusable by future CLIs.

Canonical layout (transform_registry) — the scaffold writes::

    <root>/<source>__to__<target>/
      map.linkml-map.yaml     # THE specification (starter skeleton)
      README.md               # provenance stub (cards, verification)

Validation is grammar-aware (loud, never silent):

* ``linkml-map`` specs must carry id/source_schema/target_schema and a
  non-empty class_derivations mapping (the registry's required keys —
  the same check that makes a draft discoverable);
* ``bespoke`` specs (the maDMP-export mapping grammar) must LOAD via
  ``BespokeTransformation.from_file`` — the engine is the validator.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .transform_registry import MAP_FILENAME, SpecError, required_key_errors

#: directories scanned for LinkML schemas by default (relative to cwd —
#: the TUI runs from the repo root)
DEFAULT_SCHEMA_DIRS = [Path("schema"),
                       Path("infrastructure/fuseki-proto/inputs/linkml")]

#: environment variable extending the schema dirs (os.pathsep-separated)
SCHEMA_DIRS_ENV_VAR = "EDO_SCHEMA_DIRS"

#: id URI prefix for scaffolded specifications
ID_PREFIX = "https://w3id.org/edo/trafos"


# ----------------------------------------------------------------------
# schema discovery
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class SchemaInfo:
    """One recognised LinkML schema file."""

    #: absolute path of the schema file
    path: Path
    #: ``id`` / ``name`` of the schema (falls back to the file stem)
    title: str
    #: sorted class names declared in the schema
    classes: tuple[str, ...]

    @property
    def label(self) -> str:
        """Display label: name + class count."""
        return f"{self.title} ({len(self.classes)} classes)"


@dataclass
class SchemaDiscovery:
    """Everything :func:`discover_schemas` found in the given dirs."""

    schemas: list[SchemaInfo] = field(default_factory=list)
    errors: list[SpecError] = field(default_factory=list)


def default_schema_dirs() -> list[Path]:
    """Schema dirs scanned when none are given (env-extensible)."""
    dirs = list(DEFAULT_SCHEMA_DIRS)
    extra = os.environ.get(SCHEMA_DIRS_ENV_VAR, "")
    for part in extra.split(os.pathsep):
        if part.strip():
            dirs.append(Path(part.strip()))
    return dirs


def discover_schemas(dirs: list[Path] | None = None) -> SchemaDiscovery:
    """Scan ``dirs`` for LinkML schema files (``classes`` key, YAML mapping).

    Recognised by structure, not by name: every ``*.yaml`` / ``*.yml`` file
    that parses as a mapping with a ``classes`` entry is a schema;
    transformation specs (``map.linkml-map.yaml``) are skipped — they are
    mappings, not schemas. Anything that looks like a schema but does not
    validate becomes a loud :class:`SpecError`.
    """
    result = SchemaDiscovery()
    dirs = dirs if dirs is not None else default_schema_dirs()
    seen: set[Path] = set()

    for directory in dirs:
        if not directory.is_dir():
            result.errors.append(SpecError(
                path=directory,
                reason="declared schema dir does not exist (or is not a directory)"))
            continue
        for path in sorted(list(directory.rglob("*.yaml"))
                           + list(directory.rglob("*.yml"))):
            resolved = path.resolve()
            if resolved in seen or path.name == MAP_FILENAME:
                continue
            seen.add(resolved)
            _load_schema(path, result)
    return result


def _load_schema(path: Path, result: SchemaDiscovery) -> None:
    """Parse one candidate schema file (loud on malformed candidates)."""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        result.errors.append(SpecError(path=path, reason=f"unreadable: {exc}"))
        return
    if not isinstance(data, dict):
        return  # not a mapping — not a schema, silently not a candidate
    classes = data.get("classes")
    if not isinstance(classes, dict):
        return  # no classes — not a LinkML schema
    result.schemas.append(SchemaInfo(
        path=path,
        title=str(data.get("name") or data.get("id") or path.stem),
        classes=tuple(sorted(str(c) for c in classes if c)),
    ))


# ----------------------------------------------------------------------
# scaffolding (generate screen)
# ----------------------------------------------------------------------

class ScaffoldError(Exception):
    """A scaffolding precondition failed (loud, nothing written)."""


@dataclass(frozen=True)
class ScaffoldResult:
    """What the scaffold wrote (for the screen's status line)."""

    #: the created folder
    folder: Path
    #: files written (relative to the folder)
    files: tuple[Path, ...]

    def render(self) -> str:
        return f"scaffolded {self.folder.name}/: " + ", ".join(
            f.name for f in self.files)


def _starter_derivations(source: SchemaInfo, target: SchemaInfo) -> str:
    """One starter derivation (first source class -> first target class).

    The registry's loud validation rejects an EMPTY class_derivations
    mapping ("a spec without derivations maps nothing"), so the skeleton
    ships a clearly-marked starter derivation instead — this keeps the
    draft immediately discoverable (CF2-013-T02-S01 acceptance #3).
    """
    src = source.classes[0] if source.classes else "SourceClass"
    tgt = target.classes[0] if target.classes else "TargetClass"
    return f"""class_derivations:
  {tgt}:
    populated_from: {src}
    description: >-
      STARTER derivation ({src} -> {tgt}) so the draft is discoverable and
      loadable. TODO: add the slot_derivations for {tgt} below, e.g.
      #   title:
      #     expr: source_slot_name
"""


def scaffold_transformation(source: SchemaInfo, target: SchemaInfo,
                            root: Path) -> ScaffoldResult:
    """Write the draft transformation folder for a schema pair.

    Folder ``<source>__to__<target>`` inside ``root`` (never overwritten —
    an existing folder is a loud :class:`ScaffoldError`).
    """
    if source.path.resolve() == target.path.resolve():
        raise ScaffoldError(
            f"source and target schema are the same file: {source.path}")
    folder_name = f"{source.path.stem}__to__{target.path.stem}"
    folder = root / folder_name
    if folder.exists():
        raise ScaffoldError(
            f"transformation folder already exists (not overwritten): {folder}")

    map_rel = _relative(source.path, folder)
    target_rel = _relative(target.path, folder)
    map_text = f"""# Draft transformation scaffolded by the EDO TUI (CF2-013-T02-S01)
# Source: {source.path.name}  Target: {target.path.name}
# Replace the starter derivation below with the real mapping logic.
id: {ID_PREFIX}/{folder_name}
title: {source.title} -> {target.title} (DRAFT)
description: >-
  Draft linkml-map TransformationSpecification scaffolded from the schema
  pair {source.path} / {target.path}. TODO: describe the mapped decisions
  (and every DRIVER assembly concern) here — see
  schema/transformations/answers__to__madmp/README.md for the house style.
source_schema: {map_rel}
target_schema: {target_rel}
""" + _starter_derivations(source, target)

    readme_text = f"""# {folder_name} — {source.title} → {target.title}

**Status:** DRAFT — scaffolded by the EDO TUI (CF2-013-T02-S01), not yet
verified.

**Specification:** [`map.linkml-map.yaml`](map.linkml-map.yaml) — replace the
starter derivation with the real mapping logic.

## Provenance
- **Source schema:** `{source.path}` ({source.label})
- **Target schema:** `{target.path}` ({target.label})
- **Cards:** [[CF2-013-T02-S01]]

## Verification
- [ ] equivalence harness vs the bespoke baseline (see
  `schema/transformations/answers__to__madmp/verify_m1_parity.py` for the
  house pattern)
"""

    folder.mkdir(parents=True)
    (folder / MAP_FILENAME).write_text(map_text, encoding="utf-8")
    (folder / "README.md").write_text(readme_text, encoding="utf-8")
    return ScaffoldResult(
        folder=folder,
        files=(folder / MAP_FILENAME, folder / "README.md"))


def _relative(path: Path, start: Path) -> str:
    """Posix-relative path from ``start`` to ``path`` (absolute fallback)."""
    try:
        rel = os.path.relpath(path.resolve(), start.resolve())
    except ValueError:  # different drive (windows) — absolute fallback
        return str(path.resolve())
    return rel.replace(os.sep, "/")


# ----------------------------------------------------------------------
# grammar-aware validation (edit screen)
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class SpecValidation:
    """Result of validating one spec file (edit screen / save action)."""

    #: absolute path of the spec
    path: Path
    #: detected grammar kind (``linkml-map`` / ``bespoke``), None = unknown
    kind: str | None
    #: reasons the spec is invalid (empty list = valid)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def render(self) -> str:
        head = f"{self.path.name} [{self.kind or 'unknown kind'}]"
        if self.ok:
            return f"{head} — valid"
        return f"{head} — INVALID\n  " + "\n  ".join(self.errors)


def validate_spec(path: Path) -> SpecValidation:
    """Validate a spec file with its own grammar (loud, engine-grade).

    * kind detection via ``detect_kind`` (loud on unknown);
    * ``linkml-map``: the registry's required-key contract (a validated
      spec is discoverable by construction);
    * ``bespoke``: the engine IS the validator — the spec must load via
      ``BespokeTransformation.from_file``.
    """
    import yaml

    from rdmo_madmp_exporter.transformation import (  # noqa: PLC0415 — lazy: engine import is heavy
        BespokeTransformation,
        UnknownSpecKindError,
        detect_kind,
    )

    path = Path(path)
    try:
        kind = detect_kind(path)
    except UnknownSpecKindError as exc:
        return SpecValidation(path=path, kind=None, errors=[str(exc)])

    if kind == "bespoke":
        try:
            BespokeTransformation.from_spec(path)
        except Exception as exc:  # engine-grade validation: any failure counts
            return SpecValidation(path=path, kind=kind,
                                  errors=[f"engine load failed: {exc}"])
        return SpecValidation(path=path, kind=kind)

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return SpecValidation(path=path, kind=kind, errors=[f"unreadable: {exc}"])
    if not isinstance(data, dict):
        return SpecValidation(path=path, kind=kind,
                              errors=["spec must be a YAML mapping"])
    errors = required_key_errors(data)
    if errors:
        return SpecValidation(path=path, kind=kind, errors=errors)

    # engine-grade extra: the spec must LOAD into the linkml-map engine
    # (schemaviews + transformer spec) — eager, so a broken schema path or
    # an unparseable derivation block fails at SAVE time, not at run time
    from .transformation_linkml import LinkmlMapTransformation
    try:
        engine = LinkmlMapTransformation.from_spec(path)
        engine._object_transformer()
    except Exception as exc:
        return SpecValidation(path=path, kind=kind,
                              errors=[f"engine load failed: {exc}"])
    return SpecValidation(path=path, kind=kind)
