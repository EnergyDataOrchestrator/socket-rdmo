"""Command-line interface for the EDO questionary TUI (FEAT-010 / CF1-014).

The CLI is the outer-half of a two-env system (see :mod:`rdmo_bridge`): the
command here runs in the *outer* env and hands stdlib-only ORM payloads to the
RDMO instance env.  ``--rdmo-app`` overrides where the instance is found and
``--dry-run`` prints the payloads without executing them.

Subcommands:

* ``list``          — show each variant and whether it is installed.
* ``add <variant>`` — import a variant's XML into RDMO (in dependency order).
* ``remove <variant>`` — delete the variant's RDMO elements (scoped delete).
* ``preview <variant>`` — render the variant's structure from source XML.
* ``add-project [doi]`` — drop a DOI into a catalog: feasibility evaluation,
  verdict and — unless ``--dry-run`` — project creation (values, owner,
  XML export via ``rdmo_questionary.creation``).
* ``transforms``    — list the linkml-map transformation specifications the
  registry discovers in the declared roots (FEAT-015, read-only).
* ``transform-run`` — execute one spec (path or registry key) under explicit
  engine selection + parameters (``--engine auto|bespoke|linkml-map``,
  ``--sections``, ``--no-currency-cv``) against an answers JSON dump
  (FEAT-015 / CF2-012-T03-S04; outer env only).
* ``transform-eval`` — headless evaluation harness: run the spec(s) (plus
  the bundled bespoke baseline for a single linkml-map spec) over a source
  and report the parity matrix + wall-clock timings (FEAT-015 /
  CF2-012-T03-S05; outer env only).
* ``seed-project``  — ensure the shared seed project exists on the instance
  (idempotent, located by title; ``testing/rdmo/seed_project.py`` via
  ``rdmo_questionary.seed``).
* ``exporters list/install/remove`` — manage the ``*-exporter`` plugins
  detected under ``components/socket-rdmo/`` (install = uv editable install
  + settings/urls wiring; remove = de-registration) via
  ``rdmo_questionary.exporters``.
* ``tui``          — launch the interactive Textual terminal UI.
* ``domain convert|tui`` — generate the standard RDMO domain (pivot layer):
  an RDMO attributes XML export → LinkML schema (``domain convert``) or the
  interactive tree/preview/save TUI (``domain tui``) via
  ``rdmo_questionary.rdmo_attributes_to_linkml`` / ``.domain_tui``
  (formerly the standalone ``rdmo-domain`` tool).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from . import orm_ops, preview
from .creation import create_project
from .dropin import (
    EXIT_ERROR,
    EXIT_NOT_FEASIBLE,
    EXIT_OK,
    resolve_catalog,
    run_feasibility,
)
from . import exporters as exporter_ops
from .doi_plan import DEFAULT_DOI
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
from .seed import DEFAULT_TITLE, DEFAULT_XML, seed_project, seed_payload
from .transform_registry import default_roots, discover
from .roundtrip_crate import (
    announce_verification,
    execute_roundtrip,
    verify_crate,
    write_crate,
    zip_crate,
)
from .transformation_eval import EvalSource, default_cases, evaluate, render_report
from .transformation_run import (
    EngineParams,
    SpecNotFoundError,
    resolve_spec,
    run_report,
)
from .variants import all_variants, get_variant

#: RDMO's questionary catalog is what ``list`` reports on: which variant shells
#: the catalog URIs into existence (see orm_ops.inspect_script).
_RESULT_MARKER = "RESULT "


def _parse_inspect(stdout: str) -> dict:
    """Extract the per-variant installed-state dict from an inspect stdout."""
    for line in stdout.splitlines():
        if line.startswith(_RESULT_MARKER):
            return json.loads(line[len(_RESULT_MARKER):])
    return {}


def _make_conn(args: argparse.Namespace) -> RdmoConnection:
    return HostRdmoConnection(rdmo_app=args.rdmo_app)


def cmd_list(args: argparse.Namespace) -> int:
    conn = _make_conn(args)
    print("RDMO instance:", getattr(conn, "rdmo_app", "? (dry-run)"))
    for variant in all_variants():
        if args.dry_run:
            print(f"- {variant.key:<11} {variant.label}  (dry-run, payload skipped)")
            continue
        # Inspect what the variant's catalog / sections currently contain.
        script = orm_ops.inspect_script(variant)
        stdout = run_in_host(conn, "inspect", script)
        state = _parse_inspect(stdout)
        # Installed means this variant's *own* catalog exists. Sections are
        # shared across variants (OEP/KIT/DC assemble the same section
        # elements), so keying on sections alone made `add oep` report all
        # three variants as installed.
        installed = bool(state.get("catalogs"))
        print(f"- {variant.key:<11} {variant.label:<24} "
              f"{'INSTALLED' if installed else 'not installed'}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    conn = _make_conn(args)
    for key in args.variant:
        variant = get_variant(key)
        script = orm_ops.import_script(variant)
        if args.dry_run:
            print(f"=== add {key}: payload ===\n{script}")
            continue
        print(f"Importing {variant.label} …")
        stdout = run_in_host(conn, "import", script)
        if stdout.strip():
            print(stdout.rstrip())
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    conn = _make_conn(args)
    for key in args.variant:
        variant = get_variant(key)
        script = orm_ops.remove_script(variant)
        if args.dry_run:
            print(f"=== remove {key}: payload ===\n{script}")
            continue
        print(f"Removing {variant.label} …")
        stdout = run_in_host(conn, "remove", script)
        if stdout.strip():
            print(stdout.rstrip())
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    if args.variant:
        keys = [args.variant] if isinstance(args.variant, str) else list(args.variant)
    else:
        keys = [v.key for v in all_variants()]
    for key in keys:
        variant = get_variant(key)
        catalog_previews = preview.preview_variant(
            variant.xml_dir,
            variant.catalog_uris,
        )
        print(f"=== {key}: {variant.label} ===")
        for cat in catalog_previews:
            print(f" catalog: {cat['title']}")
            for s in cat["sections"]:
                print(f"  section: {s['title']}")
                for p in s["pages"]:
                    nq = len(p["questions"]) + sum(len(qs["questions"]) for qs in p["questionsets"])
                    print(f"    page: {p['title']} ({nq} questions)")
                    _print_page(p)
    return 0


def _print_page(page: dict, depth: int = 4) -> None:
    for q in page.get("questions", []):
        _print_question(q, depth=depth)
    for qs in page.get("questionsets", []):
        print(f"{' ' * depth}   [collection] {qs['title']} -> {qs['attribute']}")
        for q in qs.get("questions", []):
            _print_question(q, depth=depth + 1)
        _print_page({"questions": [], "questionsets": qs.get("questionsets", [])},
                    depth=depth + 1)


def _print_question(q: dict, depth: int) -> None:
    text = q.get("text") or q.get("uri", "")
    indent = " " * depth
    if q.get("is_optional") is True:
        required = " [optional]"
    elif q.get("is_optional") is False:
        required = " [required]"
    else:
        required = ""
    print(f"{indent}- ({q.get('widget_type', '')}) {text}{required}  -> {q.get('attribute', '')}")


def cmd_add_project(args: argparse.Namespace) -> int:
    """Drop a DOI into a catalog (FEAT-013 / CF1-015-T03 + T04).

    Feasibility first (fetch DataCite, map to the catalog, read-only
    evaluation).  Without ``--dry-run``, a FEASIBLE verdict continues into
    project creation (values, owner membership, XML export).  Exit codes:
    0 created/feasible, 2 not feasible, 1 fetch/mapping/instance errors.
    """
    conn = _make_conn(args)
    try:
        variant = _resolve_catalog(conn, args.catalog, args.dry_run)
        result = run_feasibility(conn, args.doi, variant, args.doi_json)
    except (RuntimeError, FileNotFoundError, ValueError, KeyError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(result.render())
    if not result.feasible:
        print("\nDrop-in blocked: resolve the blockers above.", file=sys.stderr)
        return EXIT_NOT_FEASIBLE
    if args.dry_run:
        print("\n[dry-run] feasibility only — no project created.")
        return EXIT_OK
    try:
        created = create_project(
            conn, result, owner=args.owner, force=args.force,
            xml_out=args.xml_out)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print("\n" + created.render())
    return EXIT_OK


def cmd_seed_project(args: argparse.Namespace) -> int:
    """Ensure the shared seed project exists (idempotent, located by title)."""
    conn = _make_conn(args)
    script = seed_payload(args.xml, args.title, args.owner)
    if args.dry_run:
        print("=== seed-project: payload ===\n" + script)
        return EXIT_OK
    try:
        result = seed_project(conn, xml_path=args.xml, title=args.title,
                              owner=args.owner)
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(result.render())
    return EXIT_OK


def _resolve_catalog(conn: RdmoConnection, catalog: str | None,
                     dry_run: bool):
    """``--catalog`` wins; otherwise the first installed catalog decides.

    With ``--dry-run`` nothing is executed, so the install state cannot be
    inspected and ``--catalog`` is required.
    """
    if catalog:
        return get_variant(catalog)
    if dry_run:
        raise RuntimeError(
            "--dry-run cannot inspect the install state — pass --catalog "
            f"explicitly (one of: {', '.join(v.key for v in all_variants())})")
    return resolve_catalog(conn, None)


def cmd_transforms(args: argparse.Namespace) -> int:
    """List the linkml-map transformation specifications the registry finds
    in the declared roots (FEAT-015 / CF2-012) — read-only, no RDMO needed."""
    roots = [Path(r) for r in args.root] if args.root else default_roots()
    result = discover(roots)
    print("Transformation registry (linkml-map specs):")
    for root in roots:
        print(f"  root: {root}")
    print()
    print(result.render())
    return 1 if result.errors else 0


def cmd_exporters(args: argparse.Namespace) -> int:
    """Manage the detected ``*-exporter`` plugins (FEAT-011 slice).

    Install/de-install never relies on instance state: install state is read
    from the instance's config files (settings/local.py, config/urls.py).
    """
    conn = _make_conn(args)
    rdmo_app = getattr(conn, "rdmo_app", None)
    if args.exporters_command == "list":
        specs = exporter_ops.discover_exporters()
        if not specs:
            print("no *-exporter packages detected under"
                  f" {exporter_ops.EXPORTER_ROOT}")
            return EXIT_OK
        for spec in specs:
            if rdmo_app is None:
                state = "(unknown, pass --rdmo-app)"
            else:
                state = ("INSTALLED" if exporter_ops.is_installed(spec, rdmo_app)
                         else "not installed")
            print(f"- {spec.key:<18} {spec.package:<24} {state}")
        return EXIT_OK

    spec = exporter_ops.get_exporter(args.key)
    if rdmo_app is None:
        print("ERROR: no RDMO instance resolved (pass --rdmo-app)",
              file=sys.stderr)
        return EXIT_ERROR
    if args.dry_run:
        print(f"=== exporters {args.exporters_command} {spec.key}: payload ===")
        print(f"settings block: {spec.plugin_entry}")
        print(f"urls include  : {spec.url_line.strip()}")
        return EXIT_OK
    try:
        if args.exporters_command == "install":
            print(exporter_ops.install_exporter(spec, rdmo_app))
        else:
            print(exporter_ops.remove_exporter(spec, rdmo_app))
    except (RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def cmd_tui(args: argparse.Namespace) -> int:
    from .tui import QuestionaryApp

    app = QuestionaryApp(rdmo_app=args.rdmo_app, dry_run=args.dry_run)
    app.run()
    return 0


def cmd_domain_convert(args: argparse.Namespace) -> int:
    """Attributes XML export → LinkML schema (the pivot layer)."""
    from .rdmo_attributes_to_linkml import (
        RdmoAttributesError,
        build_schema,
        count_nodes,
        emit_linkml,
        parse_attributes_xml,
    )

    input_path = Path(args.input)
    try:
        text = input_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {input_path}: {exc}", file=sys.stderr)
        return 2
    try:
        roots = parse_attributes_xml(text)
        schema = build_schema(roots, args.id, args.name)
        yaml_text = emit_linkml(schema)
    except RdmoAttributesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    output = (Path(args.output) if args.output
              else input_path.parent / "rdmo.linkml.yaml")
    try:
        output.write_text(yaml_text, encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot write {output}: {exc}", file=sys.stderr)
        return 2
    print(f"OK: {count_nodes(roots)} attributes -> {output} "
          f"({len(schema['classes'])} classes)")
    return 0


def cmd_domain_tui(args: argparse.Namespace) -> int:
    """Interactive attributes-export browser (tree + preview + save)."""
    from .domain_tui import RdmoDomainApp

    input_path = Path(args.input)
    app = RdmoDomainApp(
        xml_path=input_path,
        output_path=(Path(args.output) if args.output
                     else input_path.parent / "rdmo.linkml.yaml"))
    app.run()
    return 0


def cmd_transform_run(args: argparse.Namespace) -> int:
    """Execute a transformation spec (path or registry key) under explicit
    engine selection + parameters (FEAT-015 / CF2-012-T03-S04). Loud on
    every error; prints the per-section engine attribution + document."""
    try:
        spec = resolve_spec(args.spec, [Path(r) for r in args.root]
                            if args.root else None)
    except SpecNotFoundError as exc:
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    data = json.loads(Path(args.source).read_text(encoding="utf-8"))
    rows = data["answers"] if isinstance(data, dict) else data
    params = EngineParams(
        engine=args.engine,
        sections=args.sections.split(",") if args.sections else None,
        apply_currency_cv=not args.no_currency_cv,
    )
    try:
        report = run_report(spec, rows, params)
    except Exception as exc:  # loud: TransformationError taxonomy + engine errors
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    print(f"spec: {report['spec']}")
    print(f"engine: {report['engine']}")
    print(f"params: {report['params']}")
    for section, engine in report["sections"].items():
        print(f"  section {section}: engine {engine}")
    print(json.dumps(report["document"], indent=2, default=str))
    return EXIT_OK


def cmd_transform_eval(args: argparse.Namespace) -> int:
    """Headless evaluation harness (FEAT-015 / CF2-012-T03-S05): run the
    given spec(s) — plus the bundled bespoke baseline when a single
    linkml-map spec is given — over the source, print the parity matrix +
    timings (human table, or JSON with --json)."""
    data = json.loads(Path(args.source).read_text(encoding="utf-8"))
    rows = data["answers"] if isinstance(data, dict) else data
    try:
        cases = default_cases(
            args.spec, engine=args.engine,
            sections=args.sections.split(",") if args.sections else None,
            apply_currency_cv=not args.no_currency_cv)
        report = evaluate(cases, [EvalSource(label=args.source_label,
                                             rows=rows)],
                          repeats=args.repeats)
    except Exception as exc:  # loud: the TransformationError taxonomy
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    if args.json:
        print(report.to_json())
    else:
        print(render_report(report))
    return EXIT_OK


def cmd_roundtrip_crate(args: argparse.Namespace) -> int:
    """Emit a round-trip RO-Crate (FEAT-018 / CF2-014-T01): run the round
    trip (resolved spec + bundled bespoke baseline) over the seed and write
    the self-sufficient crate under --dest (crate home default)."""
    try:
        record = execute_roundtrip(
            args.spec, args.seed,
            EngineParams(engine="auto",
                         sections=args.sections.split(",") if args.sections else None,
                         apply_currency_cv=not args.no_currency_cv))
        crate = write_crate(record, args.dest)
    except Exception as exc:  # loud: TransformationError taxonomy + CrateError
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    print(f"crate: {crate}")
    print(f"zip:    {zip_crate(crate)}")
    parity = record["evidence"]["parity"]
    print(f"parity: {parity['verdict']} "
          f"({parity['deviation_count']} deviation(s))")
    for engine, checks in record["evidence"]["structural"].items():
        print(f"structural {engine}: {checks['passed']}/{checks['total']} passed")
    return EXIT_OK


def cmd_crate_verify(args: argparse.Namespace) -> int:
    """Re-execute a recorded round trip from the crate alone and print the
    loud verdict (FEAT-018 / CF2-014-T02-S01). Exit 0 = REPRODUCIBLE."""
    try:
        result = verify_crate(args.crate)
    except Exception as exc:  # loud: CrateError taxonomy
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    print(result.render())
    # Persist the verdict as crate provenance (Phase 3): the transformation
    # board folds it into the transformation's verify history.
    verification_path = Path(args.crate) / "provenance" / "verification.json"
    verification_path.write_text(json.dumps({
        "verdict": result.verdict,
        "crate": Path(args.crate).name,
        "reasons": result.reasons,
        "deviation_count": len(result.deviations),
    }, indent=2) + "\n")
    # Announce the verification on the bus (Phase 3 wiring): sockets can now
    # follow the transformation's verify status without polling the crate
    # tree. Best-effort and opt-in — without KAFKA_BOOTSTRAP_SERVERS the
    # CLI stays a pure offline verifier.
    bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
    if bootstrap:
        try:
            from regimo_core.lib.bus import BusClient
            bus = BusClient(bootstrap_servers=bootstrap)
        except Exception as exc:  # no bus — stay a pure verifier
            print(f"bus unavailable, verification not announced: {exc}")
            bus = None
        announce_verification(Path(args.crate), client=bus)
    return EXIT_OK if result.ok else EXIT_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rdmo-questionary",
        description="Manage the EDO questionaries (OEP / KIT / Dublin-Core) "
        "on a running RDMO — FEAT-010.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--rdmo-app",
        type=Path,
        default=None,
        help="Path to the RDMO instance (default: auto-detected).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the ORM payloads instead of executing them (for "
        "add-project: evaluate feasibility only, never create the project).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="Show variants and install state.")
    p_list.set_defaults(func=cmd_list)

    p_add = sub.add_parser("add", help="Import a variant into RDMO.")
    p_add.add_argument("variant", nargs="+", help="variant key(s)")
    p_add.set_defaults(func=cmd_add)

    p_remove = sub.add_parser("remove", help="Delete a variant from RDMO.")
    p_remove.add_argument("variant", nargs="+", help="variant key(s)")
    p_remove.set_defaults(func=cmd_remove)

    p_preview = sub.add_parser("preview", help="Render a variant from source XML.")
    p_preview.add_argument("variant", nargs="?", help="variant key (all if omitted)")
    p_preview.set_defaults(func=cmd_preview)

    p_add_project = sub.add_parser(
        "add-project",
        help="Drop a DOI into a catalog: feasibility verdict + project "
        "creation (--dry-run evaluates only).",
    )
    p_add_project.add_argument(
        "doi", nargs="?", default=DEFAULT_DOI,
        help=f"DOI to drop in (default: {DEFAULT_DOI})")
    p_add_project.add_argument(
        "--catalog", choices=[v.key for v in all_variants()],
        help="target catalog variant (default: first installed; required "
        "with --dry-run)")
    p_add_project.add_argument(
        "--doi-json", type=Path, default=None,
        help="cached DataCite JSON for the DOI (offline mode)")
    p_add_project.add_argument(
        "--owner", default="admin",
        help="username of the project owner (default: admin)")
    p_add_project.add_argument(
        "--force", action="store_true",
        help="create the project even when its title already exists")
    p_add_project.add_argument(
        "--xml-out", type=Path, default=None,
        help="where to write the project XML export (default: "
        "infrastructure/fixtures/rdmo/doi-<doi>.<variant>.project.xml)")
    p_add_project.set_defaults(func=cmd_add_project)

    p_transforms = sub.add_parser(
        "transforms",
        help="List discovered linkml-map transformation specifications "
        "(FEAT-015). Read-only, no RDMO instance needed.")
    p_transforms.add_argument(
        "-r", "--root", action="append", default=None,
        help="root folder to scan (repeatable; default: ./transformations "
        "plus EDO_TRANSFORMATIONS_ROOTS)")
    p_transforms.set_defaults(func=cmd_transforms)

    p_transform_run = sub.add_parser(
        "transform-run",
        help="Execute a transformation spec under explicit engine selection "
        "+ parameters (FEAT-015 / CF2-012-T03-S04). Outer env only "
        "(linkml-map); no RDMO instance needed.")
    p_transform_run.add_argument(
        "spec", help="spec file path OR registry key (see `transforms`)")
    p_transform_run.add_argument(
        "--source", required=True,
        help="answers JSON dump (ground-truth format: {answers: [...]})")
    p_transform_run.add_argument(
        "--engine", choices=["auto", "bespoke", "linkml-map"], default="auto",
        help="engine selection (default: auto = sniff the spec kind; a "
        "mismatch fails loudly)")
    p_transform_run.add_argument(
        "--sections", default=None,
        help="comma-separated section subset (default: all producible)")
    p_transform_run.add_argument(
        "--no-currency-cv", action="store_true",
        help="keep RAW linkml currency codes (skip the driver-side ISO 4217 "
        "CV filter — the evaluation signal)")
    p_transform_run.add_argument(
        "-r", "--root", action="append", default=None,
        help="registry root for key resolution (repeatable; only needed "
        "when SPEC is a registry key)")
    p_transform_run.set_defaults(func=cmd_transform_run)

    p_transform_eval = sub.add_parser(
        "transform-eval",
        help="Headless evaluation harness: parity matrix + timings across "
        "engines/parameters (FEAT-015 / CF2-012-T03-S05). Outer env only; "
        "no RDMO instance needed.")
    p_transform_eval.add_argument(
        "spec", nargs="+",
        help="spec file path(s)/registry key(s) to evaluate; with a single "
        "linkml-map spec the bundled bespoke mapping is added as baseline")
    p_transform_eval.add_argument(
        "--source", required=True,
        help="answers JSON dump (ground-truth format: {answers: [...]})")
    p_transform_eval.add_argument(
        "--engine", choices=["auto", "bespoke", "linkml-map"], default="auto")
    p_transform_eval.add_argument(
        "--sections", default=None,
        help="comma-separated section subset (default: all producible)")
    p_transform_eval.add_argument(
        "--no-currency-cv", action="store_true",
        help="run the linkml engine WITHOUT the driver-side ISO 4217 CV "
        "filter (the comparison still normalises CV-equivalently)")
    p_transform_eval.add_argument(
        "--repeats", type=int, default=3,
        help="timing repetitions per case (default: 3; min/mean reported)")
    p_transform_eval.add_argument(
        "--source-label", default="seed",
        help="label for the source in the report (default: seed)")
    p_transform_eval.add_argument(
        "--json", action="store_true",
        help="machine-readable JSON report instead of the human table")
    p_transform_eval.set_defaults(func=cmd_transform_eval)

    p_roundtrip_crate = sub.add_parser(
        "roundtrip-crate",
        help="Emit a round-trip RO-Crate: run the round trip over a seed and "
        "write the self-sufficient crate (FEAT-018 / CF2-014-T01). Outer env "
        "only; no RDMO instance needed.")
    p_roundtrip_crate.add_argument(
        "spec",
        help="transformation spec (path or registry key) for the linkml-map "
        "engine; the bundled bespoke mapping runs as the baseline")
    p_roundtrip_crate.add_argument(
        "--seed", type=Path, required=True,
        help="seed answers JSON ({\"answers\": [...]})")
    p_roundtrip_crate.add_argument(
        "--dest", type=Path,
        default=Path("projecting_spaces/EDO/Artefacts/09_ROCrates"),
        help="crate home (default: the vault's 09_ROCrates)")
    p_roundtrip_crate.add_argument(
        "--sections", default=None,
        help="comma-separated section subset (default: all)")
    p_roundtrip_crate.add_argument(
        "--no-currency-cv", action="store_true",
        help="keep RAW linkml currency codes (skip the driver-side CV filter)")
    p_roundtrip_crate.set_defaults(func=cmd_roundtrip_crate)

    p_crate_verify = sub.add_parser(
        "crate-verify",
        help="Re-execute a recorded round trip from the crate alone; loud "
        "REPRODUCIBLE / NOT REPRODUCIBLE verdict (FEAT-018 / CF2-014-T02-S01). "
        "Exit 0 = reproducible.")
    p_crate_verify.add_argument(
        "crate", type=Path,
        help="crate folder (self-sufficient: repo state is never consulted)")
    p_crate_verify.set_defaults(func=cmd_crate_verify)

    p_seed = sub.add_parser(
        "seed-project",
        help="Ensure the shared seed project exists (idempotent, by title).",
    )
    p_seed.add_argument("--xml", type=Path, default=DEFAULT_XML,
                        help=f"project XML seed (default: {DEFAULT_XML})")
    p_seed.add_argument("--title", default=DEFAULT_TITLE,
                        help="project title to locate (kept after import)")
    p_seed.add_argument("--owner", default="admin",
                        help="username receiving the owner membership")
    p_seed.set_defaults(func=cmd_seed_project)

    p_exporters = sub.add_parser(
        "exporters",
        help="Manage the detected *-exporter plugins (list/install/remove).",
    )
    p_exporters.add_argument(
        "exporters_command", choices=["list", "install", "remove"],
        help="action on the detected exporters")
    p_exporters.add_argument(
        "key", nargs="?", default=None,
        help="exporter folder key (required for install/remove; "
        "e.g. madmp-exporter)")
    p_exporters.set_defaults(func=cmd_exporters)

    p_tui = sub.add_parser("tui", help="Launch the interactive Textual UI.")
    p_tui.set_defaults(func=cmd_tui)

    p_domain = sub.add_parser(
        "domain",
        help="Generate the standard RDMO domain (pivot layer) from an "
        "RDMO attributes XML export: LinkML schema (convert) or interactive "
        "tree/preview/save TUI (tui). No RDMO instance needed.")
    domain_sub = p_domain.add_subparsers(dest="domain_command", required=True)

    p_domain_convert = domain_sub.add_parser(
        "convert",
        help="convert an attributes XML export to LinkML YAML")
    p_domain_convert.add_argument(
        "input", nargs="?",
        default="schema/domains/rdmo/attributes.xml",
        help="attributes XML export (default: schema/domains/rdmo/"
             "attributes.xml)")
    p_domain_convert.add_argument(
        "-o", "--output", default=None,
        help="output path (default: rdmo.linkml.yaml next to the input)")
    p_domain_convert.add_argument(
        "--id", default="https://w3id.org/edo/domains/rdmo",
        help="schema id (default: %(default)s)")
    p_domain_convert.add_argument(
        "--name", default="rdmo-schema",
        help="schema name (default: %(default)s)")
    p_domain_convert.set_defaults(func=cmd_domain_convert)

    p_domain_tui = domain_sub.add_parser(
        "tui", help="interactive terminal UI (tree, preview, save)")
    p_domain_tui.add_argument(
        "input", nargs="?", default="schema/domains/rdmo/attributes.xml",
        help="attributes XML export (default: schema/domains/rdmo/"
             "attributes.xml)")
    p_domain_tui.add_argument(
        "-o", "--output", default=None,
        help="save target (default: rdmo.linkml.yaml next to the input)")
    p_domain_tui.set_defaults(func=cmd_domain_tui)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
