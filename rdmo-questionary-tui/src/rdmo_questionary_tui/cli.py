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
* ``tui``          — launch the interactive Textual terminal UI.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from . import orm_ops, preview
from .rdmo_bridge import HostRdmoConnection, RdmoConnection, run_in_host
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


def cmd_tui(args: argparse.Namespace) -> int:
    from .tui import QuestionaryApp

    app = QuestionaryApp(rdmo_app=args.rdmo_app, dry_run=args.dry_run)
    app.run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rdmo-questionary-tui",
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
        help="Print the ORM payloads instead of executing them.",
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

    p_tui = sub.add_parser("tui", help="Launch the interactive Textual UI.")
    p_tui.set_defaults(func=cmd_tui)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
