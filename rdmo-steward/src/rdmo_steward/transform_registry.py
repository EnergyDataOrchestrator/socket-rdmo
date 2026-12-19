"""EDO transformation registry — linkml-map-first discovery (FEAT-015 / CF2-012).

EDO's paradigm: every transformation is **fully described by a linkml-map
TransformationSpecification**; the executing engines are generic drivers.  The
specifications live in a canonical, discoverable tree and are recognised by
convention — a new transformation is "installed" by dropping a folder, with no
code change.

Canonical layout (see ``schema/transformations/README.md`` in the repo root)::

    schema/transformations/
      README.md                        # the convention (this file's twin)
      <source>__to__<target>/
        map.linkml-map.yaml            # THE specification — all mapping logic
        README.md                      # provenance: cards, engine, verification

Legacy flat specs (``*.linkml-map.yaml`` directly inside a root, e.g. the
``trafos/`` folder of the feasibility study) are recognised too, so the
registry can list them until they migrate (CF2-012-T01-S03).

:func:`discover` never swallows problems: a malformed spec produces a
:class:`SpecError` record in the result (file + reason), so a broken mapping
fails loudly in every TUI instead of silently disappearing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

#: the one file name that marks a transformation folder (declarative)
MAP_FILENAME = "map.linkml-map.yaml"

#: the file name of a procedural (generated Java class) transformation
JAVA_CLASS_FILENAME = "map.java-class.yaml"

#: the two recognised implementation kinds
VALID_KINDS = ("linkml-map", "java-class")

#: legacy flat spec pattern (directly inside a root, no folder)
FLAT_PATTERN = "*.linkml-map.yaml"

#: environment variable extending the default roots (``os.pathsep``-separated)
ROOTS_ENV_VAR = "EDO_TRANSFORMATIONS_ROOTS"


@dataclass(frozen=True)
class TransformSpec:
    """One recognised linkml-map transformation specification."""

    #: absolute path of the map file
    path: Path
    #: the spec's own ``id`` URI
    id: str
    #: human title (``title`` key; falls back to the folder/file name)
    title: str
    #: ``source_schema`` as declared in the spec (path or URI)
    source_schema: str
    #: ``target_schema`` as declared in the spec (path or URI)
    target_schema: str
    #: number of class derivations (the actual mapping logic units; 0 for java-class)
    class_count: int
    #: implementation kind: ``linkml-map`` (default) or ``java-class``
    kind: str = "linkml-map"
    #: fully qualified Java class (only for ``kind == "java-class"``)
    java_class: str = ""

    @property
    def key(self) -> str:
        """Short display key: the folder name, or the file stem for flat specs."""
        if self.path.name in (MAP_FILENAME, JAVA_CLASS_FILENAME):
            return self.path.parent.name
        stem = self.path.stem
        return stem[:-len(".linkml-map")] if stem.endswith(".linkml-map") else stem


@dataclass(frozen=True)
class SpecError:
    """A recognised-but-broken specification file — never silently dropped."""

    path: Path
    reason: str


@dataclass
class DiscoveryResult:
    """Everything :func:`discover` found in the given roots."""

    specs: list[TransformSpec] = field(default_factory=list)
    errors: list[SpecError] = field(default_factory=list)

    def render(self) -> str:
        """Human-readable listing (CLI ``transformations`` output)."""
        lines = []
        for spec in sorted(self.specs, key=lambda s: s.key):
            if spec.kind == "java-class":
                lines.append(
                    f"- {spec.key:<38} {spec.source_schema} -> "
                    f"{spec.target_schema}  [java-class] ({spec.java_class})")
            else:
                lines.append(
                    f"- {spec.key:<38} {spec.source_schema} -> {spec.target_schema}"
                    f"  ({spec.class_count} classes)")
            lines.append(f"    {spec.id}")
            lines.append(f"    {spec.title}")
            lines.append(f"    {spec.path}")
        for error in sorted(self.errors, key=lambda e: str(e.path)):
            lines.append(f"- ERROR {error.path}")
            lines.append(f"    {error.reason}")
        if not lines:
            lines.append("no transformation specifications found "
                         f"(roots scanned: see --root; set {ROOTS_ENV_VAR} "
                         "to add more)")
        return "\n".join(lines)


def _monorepo_root() -> Path | None:
    """The monorepo root (the dir containing schema/transformations), found
    by walking up from this file — makes discovery CWD-independent for the
    TUI, which may be launched from any directory of the repo."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "schema" / "transformations").is_dir():
            return parent
    return None


def default_roots() -> list[Path]:
    """The roots scanned when none are given explicitly.

    The canonical tree is ``schema/transformations/`` (next to the working
    directory); ``EDO_TRANSFORMATIONS_ROOTS`` (``os.pathsep``-separated)
    extends it, and a legacy ``transformations/`` folder is scanned only if
    it actually exists — a nonexistent default root must not be declared.
    If the CWD-relative root does not exist, discovery is anchored at the
    monorepo root instead (TUI launched from a subdirectory).
    """
    roots = [Path("schema/transformations")]
    extra = os.environ.get(ROOTS_ENV_VAR, "")
    for part in extra.split(os.pathsep):
        if not part.strip():
            continue
        candidate = Path(part.strip())
        if candidate not in roots:
            roots.append(candidate)
    if not roots[0].is_dir():
        anchor = _monorepo_root()
        if anchor is not None:
            roots[0] = anchor / "schema" / "transformations"
    return roots
    legacy = Path("transformations")
    if legacy.is_dir() and legacy not in roots:
        roots.append(legacy)
    return roots


def discover(roots: list[Path] | None = None) -> DiscoveryResult:
    """Scan ``roots`` for linkml-map transformation specifications.

    Recognised by convention, in this order:

    1. ``<root>/**/map.linkml-map.yaml`` — the canonical per-folder spec
    2. ``<root>/*.linkml-map.yaml`` — legacy flat specs (trafos-style)

    Valid specs become :class:`TransformSpec` records; anything that looks
    like a spec but does not validate becomes a loud :class:`SpecError`.
    Unreadable/unparsable files are skipped *with* an error record as well.
    """
    result = DiscoveryResult()
    roots = roots if roots is not None else default_roots()
    seen: set[Path] = set()

    for root in roots:
        if not root.is_dir():
            result.errors.append(SpecError(
                path=root, reason="declared root does not exist (or is not a directory)"))
            continue
        candidates = (sorted(root.rglob(MAP_FILENAME))
                      + sorted(root.rglob(JAVA_CLASS_FILENAME))
                      + sorted(root.glob(FLAT_PATTERN)))
        for path in candidates:
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            _load_spec(path, result)
    return result


def required_key_errors(data: object) -> list[str]:
    """The transformation spec required-key contract, shared by discovery and
    the edit screen's save validation (CF2-013-T02-S02) — empty list = valid.

    Branches on ``kind`` (default ``linkml-map``): a linkml-map spec needs
    ``id``, ``source_schema``, ``target_schema`` and a non-empty
    ``class_derivations``; a ``java-class`` spec needs ``id``,
    ``source_schema``, ``target_schema``, ``java_class`` and ``java_source``.
    An unknown kind is a loud error."""
    if not isinstance(data, dict):
        return ["spec must be a YAML mapping"]
    kind = data.get("kind", "linkml-map")
    if kind not in VALID_KINDS:
        return [f"unknown transformation kind {kind!r} — expected one of "
                + ", ".join(VALID_KINDS)]
    if kind == "java-class":
        missing = [key for key in ("id", "source_schema", "target_schema",
                                   "java_class", "java_source")
                   if key not in data]
        if missing:
            return (["missing required key(s): " + ", ".join(missing)
                     + " — a java-class transformation declares id, "
                       "source_schema, target_schema, java_class and "
                       "java_source"])
        return []
    missing = [key for key in ("id", "source_schema", "target_schema",
                               "class_derivations") if key not in data]
    if missing:
        return (["missing required key(s): " + ", ".join(missing)
                 + " — a linkml-map TransformationSpecification declares id, "
                   "source_schema, target_schema and class_derivations"])
    derivations = data["class_derivations"]
    if not isinstance(derivations, dict) or not derivations:
        return ["class_derivations must be a non-empty mapping — "
                "a spec without derivations maps nothing"]
    return []


def _load_spec(path: Path, result: DiscoveryResult) -> None:
    """Parse one candidate map file into ``result`` (spec or loud error)."""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        result.errors.append(SpecError(path=path, reason=f"unreadable: {exc}"))
        return
    errors = required_key_errors(data)
    if errors:
        result.errors.append(SpecError(path=path, reason="; ".join(errors)))
        return
    if not isinstance(data, dict):  # narrows for the checker; required_key_errors guarantees it
        return

    kind = str(data.get("kind", "linkml-map"))
    if kind == "java-class":
        result.specs.append(TransformSpec(
            path=path,
            id=str(data["id"]),
            title=str(data.get("title") or path.parent.name),
            source_schema=str(data["source_schema"]),
            target_schema=str(data["target_schema"]),
            class_count=0,
            kind=kind,
            java_class=str(data["java_class"]),
        ))
        return
    result.specs.append(TransformSpec(
        path=path,
        id=str(data["id"]),
        title=str(data.get("title") or path.stem),
        source_schema=str(data["source_schema"]),
        target_schema=str(data["target_schema"]),
        class_count=len(data["class_derivations"]),
    ))
