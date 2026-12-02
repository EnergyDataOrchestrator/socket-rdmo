"""Traceability matrix for the maDMP export mapping — provenance for every leaf.

Extracted from the walkthrough validation procedure
(the standalone walkthrough validator, since deleted) so it can run as
part of the test suite instead of as a standalone script:

- :func:`trace_matrix` walks the mapping spec and traces every leaf lookup:
  does the RDMO attribute exist in the catalog, is it answered, what did the
  renderer resolve, and does the resolved value appear in the export?
- :func:`export_gaps` lists answered values that did *not* make it into the
  export (candidate mapping gaps, the walkthrough "Group 6" input).
- :func:`summarize_rows` aggregates the row statuses.
- :func:`render_report` renders the whole validation run as the markdown
  ``validation-report.md`` (summary, traceability matrix, candidate gaps,
  structural checks) — the artifact writer of the former standalone validator.

The RDMO model access is injected via two small callables so the logic is
testable without an RDMO installation (see `tests/test_traceability.py`);
the live test (`tests/test_live_trace.py`) wires the real models in.

Row statuses (mutually exclusive, in this precedence):

- ``PATH-MISSING-IN-CATALOG`` — the attribute does not exist in the RDMO
  domain (mapping points nowhere; usually a register item).
- ``NOT-ANSWERED`` — attribute exists, but the project has no answer.
- ``RESOLVED-EMPTY`` — answered, but the renderer resolved it to ``None``
  (e.g. an option map without a matching key).
- ``NOT-IN-OUTPUT`` — resolved, but the value does not appear in the export
  (a real regression).
- ``OK`` — answered, resolved and present in the export.
"""

from __future__ import annotations

import json


def iter_leaf_specs(node, location="mapping"):
    """Yield ``(location, spec)`` for every leaf spec carrying a lookup."""
    if isinstance(node, list):
        for i, item in enumerate(node):
            yield from iter_leaf_specs(item, f"{location}[{i}]")
    elif isinstance(node, dict):
        if any(k in node for k in ("attribute", "project_field", "base_attribute")):
            yield location, node
            return  # leaf specs do not nest further lookups
        for key, value in node.items():
            yield from iter_leaf_specs(value, f"{location}/{key}")


def _get_rdmo_providers():
    """Lazily wire the RDMO model access (needs django.setup())."""
    from rdmo.domain.models import Attribute
    from rdmo.projects.models import Value

    def attribute_exists(path):
        return Attribute.objects.filter(path=path).exists()

    def answered_values(project, path):
        return list(
            Value.objects.filter(project=project, snapshot=None,
                                 attribute__path=path)
            .select_related("option"))

    return attribute_exists, answered_values


def person_paths(spec):
    """Expand a person spec (base_attribute) into the (slot, path, option_map) leaves.

    ``base_attribute`` may be a single path or a list of candidate paths (the
    contact spec falls back from the catalog's data_management questions to
    project/coordination for DOI-based projects); every candidate is traced so
    the fallback answers show up as OK instead of as phantom gaps
    (CF1-009-T05, register #24).
    """
    base = spec["base_attribute"]
    candidates = base if isinstance(base, list) else [base]
    name_suffix = spec.get("name_suffix", "name")
    mbox_suffix = spec.get("mbox_suffix", "mbox")
    identifier_suffix = spec.get("identifier_suffix", "identifier")
    rows = []
    for candidate in candidates:
        rows.extend([
            ("name", f"{candidate}/{name_suffix}", None),
            ("mbox", f"{candidate}/{mbox_suffix}", None),
            ("identifier", f"{candidate}/{identifier_suffix}", None),
            ("identifier_type", f"{candidate}/{identifier_suffix}_type",
             "person_id_type_options"),
        ])
    return rows


def trace_matrix(export, dmp, mapping,
                 attribute_exists=None, answered_values=None):
    """Trace every mapping-spec leaf through catalog -> answer -> render -> export.

    ``attribute_exists(path) -> bool`` and ``answered_values(project, path)
    -> [value, ...]`` default to the live RDMO models; tests inject fakes.
    Each value needs ``.text`` and (optionally) ``.option.uri_path``.
    """
    if attribute_exists is None or answered_values is None:
        attribute_exists, answered_values = _get_rdmo_providers()

    dmp_text = json.dumps(dmp, ensure_ascii=False)
    rows = []

    def answered(path):
        return answered_values(export.project, path) if path else []

    def row(location, kind, path, option_map=None, set_index=0, label="", leaf=None):
        exists = attribute_exists(path) if path else False
        values = answered(path)
        texts = [v.text for v in values if v.text]
        option_uri_paths = [v.option.uri_path for v in values if v.option and v.option.uri_path]

        resolved = None
        try:
            if leaf is not None:
                if "options" in leaf:
                    resolved = export.resolve_option(leaf, set_index=set_index)
                else:
                    resolved = export.resolve(leaf, set_index=set_index)
            else:
                spec = {"attribute": path}
                if option_map is not None:
                    resolved = export.resolve_option(
                        {"attribute": path, "options": option_map}, set_index=set_index)
                else:
                    resolved = export.resolve(spec, set_index=set_index)
        except Exception as exc:  # report, don't die
            resolved = f"<error: {exc}>"

        # presence in the rendered output: the resolved term/value as string.
        # Booleans are exported by the renderer as "yes"/"no", so compare in
        # that (quoted, JSON-value) form instead of the raw True/False.
        if isinstance(resolved, bool):
            display = "yes" if resolved else "no"
            present = f'"{display}"' in dmp_text
        else:
            present = bool(resolved is not None and
                           (isinstance(resolved, (int, float)) or str(resolved)) and
                           (json.dumps(resolved, ensure_ascii=False, default=str).strip('"') in dmp_text
                            or str(resolved) in dmp_text))

        status = "OK"
        if not exists:
            status = "PATH-MISSING-IN-CATALOG"
        elif not values:
            status = "NOT-ANSWERED"
        elif resolved is None:
            status = "RESOLVED-EMPTY"
        elif not present:
            status = "NOT-IN-OUTPUT"

        rows.append({
            "mapping_location": location,
            "kind": kind,
            "label": label,
            "rdmo_path": path,
            "option_map": option_map or "",
            "in_catalog": exists,
            "answered": bool(values),
            "answer_texts": texts[:5],
            "answer_option_uris": option_uri_paths[:5],
            "resolved": resolved,
            "in_output": present,
            "status": status,
        })

    dmp_spec = mapping.get("dmp", {})

    # title (template or attribute), created/modified (project fields)
    title_spec = dmp_spec.get("title", {})
    if "attribute" in title_spec:
        row("dmp/title", "attribute", title_spec["attribute"])
    else:
        rows.append({
            "mapping_location": "dmp/title", "kind": "template",
            "label": title_spec.get("template", ""), "rdmo_path": "(project title)",
            "in_catalog": "", "answered": "", "answer_texts": [],
            "answer_option_uris": [], "resolved": dmp.get("title"),
            "in_output": "title" in dmp,
            "status": "OK" if "title" in dmp else "NOT-IN-OUTPUT",
        })
    for key in ("created", "modified"):
        spec = dmp_spec.get(key, {})
        if "project_field" in spec:
            rows.append({
                "mapping_location": f"dmp/{key}", "kind": "project_field",
                "label": spec["project_field"], "rdmo_path": f"project.{spec['project_field']}",
                "in_catalog": "", "answered": "", "answer_texts": [],
                "answer_option_uris": [], "resolved": dmp.get(key),
                "in_output": key in dmp,
                "status": "OK" if key in dmp else "NOT-IN-OUTPUT",
            })

    # contact + contributor person specs
    contact_spec = dmp_spec.get("contact")
    if contact_spec:
        for slot, path, option_map in person_paths(contact_spec):
            row(f"dmp/contact/{slot}", "person", path, option_map)
    for i, spec in enumerate(dmp_spec.get("contributor", [])):
        set_note = f" (set: {spec['set']})" if spec.get("set") else ""
        for slot, path, option_map in person_paths(spec):
            row(f"dmp/contributor[{i}]/{slot}{set_note}", "person", path, option_map)

    # cost specs
    for i, spec in enumerate(dmp_spec.get("cost", [])):
        row(f"dmp/cost[{i}] \"{spec.get('title')}\"", "cost", spec.get("attribute"))

    # funding (CF1-009-T05, register #24): the funder leaves were exported
    # all along but not traced — the missing trace rows made the answered
    # funder/{id,name} values look like export gaps
    funding_spec = dmp_spec.get("funding") or {}
    funder_spec = funding_spec.get("funder") or {}
    funder_name = funder_spec.get("name") or {}
    if "attribute" in funder_name:
        row("dmp/funding/funder/name", "attribute", funder_name["attribute"])
    funder_id = funder_spec.get("funder_id") or {}
    funder_id_identifier = funder_id.get("identifier") or {}
    if "attribute" in funder_id_identifier:
        row("dmp/funding/funder/funder_id/identifier", "attribute",
            funder_id_identifier["attribute"])
    funder_id_type = funder_id.get("type") or {}
    if "attribute" in funder_id_type:
        row("dmp/funding/funder/funder_id/type", "attribute-option",
            funder_id_type["attribute"], funder_id_type.get("options"))

    # dmp_id identifier spec — generated (no catalog path; gap register #6)
    dmp_id_spec = dmp_spec.get("dmp_id") or {}
    dmp_id_out = dmp.get("dmp_id") or {}
    for slot in ("identifier", "type"):
        spec = dmp_id_spec.get(slot)
        if not spec:
            continue
        if "generated" in spec or "fixed" in spec:
            kind = "generated" if "generated" in spec else "fixed"
            detail = spec.get("generated") or spec.get("fixed")
            extra = f" (seed: {spec['seed']})" if spec.get("seed") else ""
            rows.append({
                "mapping_location": f"dmp/dmp_id/{slot}", "kind": kind,
                "label": f"{detail}{extra}", "rdmo_path": f"({kind})",
                "in_catalog": "", "answered": "", "answer_texts": [],
                "answer_option_uris": [], "resolved": dmp_id_out.get(slot),
                "in_output": slot in dmp_id_out,
                "status": "OK" if slot in dmp_id_out else "NOT-IN-OUTPUT",
            })
        else:
            row(f"dmp/dmp_id/{slot}", "attribute-option",
                spec.get("attribute"), spec.get("options"))

    # language
    spec = dmp_spec.get("language")
    if spec:
        row("dmp/language", "attribute-option", spec.get("attribute"), spec.get("options"))

    # project spec
    for slot in ("start", "end", "title", "description"):
        spec = (dmp_spec.get("project") or {}).get(slot)
        if spec:
            if "project_field" in spec:
                out = (dmp.get("project") or [{}])[0]
                rows.append({
                    "mapping_location": f"dmp/project/{slot}", "kind": "project_field",
                    "label": spec["project_field"],
                    "rdmo_path": f"project.{spec['project_field']}",
                    "in_catalog": "", "answered": "", "answer_texts": [],
                    "answer_option_uris": [], "resolved": out.get(slot),
                    "in_output": slot in out,
                    "status": "OK" if slot in out else "NOT-IN-OUTPUT",
                })
            else:
                row(f"dmp/project/{slot}", "attribute",
                    spec.get("attribute"), spec.get("options"))

    # dataset fields
    fields = (mapping.get("dataset") or {}).get("fields", {})
    for name, spec in fields.items():
        if name in ("dataset_id", "distribution"):
            continue
        if isinstance(spec, list):  # security_and_privacy
            for i, sub in enumerate(spec):
                row(f"dataset/fields/{name}[{i}] \"{sub.get('title')}\"",
                    "attribute", sub.get("attribute"))
        elif name == "metadata":
            # collection question: one trace row per answered collection
            # element (CF1-009-T03, register #22); resolve() cannot address
            # collection_index, so the rows are hand-rolled like the template
            # rows above
            path = spec.get("attribute")
            exists = attribute_exists(path) if path else False
            values = answered(path)
            for i, v in enumerate(values):
                if not v.text:
                    continue
                present = v.text in dmp_text
                rows.append({
                    "mapping_location": f"dataset/fields/metadata[{i}]",
                    "kind": "attribute (collection)",
                    "label": "",
                    "rdmo_path": path,
                    "option_map": "",
                    "in_catalog": exists,
                    "answered": True,
                    "answer_texts": [v.text],
                    "answer_option_uris": [],
                    "resolved": v.text,
                    "in_output": present,
                    "status": "OK" if present else "NOT-IN-OUTPUT",
                })
            # unanswered or empty collection: one explicit row for visibility
            if not any(v.text for v in values):
                rows.append({
                    "mapping_location": "dataset/fields/metadata",
                    "kind": "attribute (collection)",
                    "label": "",
                    "rdmo_path": path,
                    "option_map": "",
                    "in_catalog": exists,
                    "answered": bool(values),
                    "answer_texts": [v.text for v in values if v.text][:5],
                    "answer_option_uris": [],
                    "resolved": None,
                    "in_output": False,
                    "status": "NOT-ANSWERED" if not values else "RESOLVED-EMPTY",
                })
        elif isinstance(spec, dict):
            row(f"dataset/fields/{name}", "attribute-option",
                spec.get("attribute"), spec.get("options"), leaf=spec)

    # dataset_id identifier spec
    for slot in ("identifier", "type", "fallback_identifier"):
        spec = (fields.get("dataset_id") or {}).get(slot)
        if spec:
            row(f"dataset/fields/dataset_id/{slot}", "attribute-option",
                spec.get("attribute"), spec.get("options"))

    # distributions (during / after)
    distribution = fields.get("distribution", {})
    for phase in ("during", "after"):
        for name, spec in (distribution.get(phase) or {}).items():
            if name == "title":
                continue
            row(f"dataset/fields/distribution/{phase}/{name}",
                "attribute-option", spec.get("attribute"), spec.get("options"),
                leaf=spec)
            # the after-host fallback candidate gets its own trace row
            # (CF1-009-T04, register #24)
            fallback = (spec.get("fallback") or {}) if isinstance(spec, dict) else {}
            if "attribute" in fallback:
                row(f"dataset/fields/distribution/{phase}/{name}/fallback",
                    "attribute-option", fallback.get("attribute"),
                    fallback.get("options"), leaf=fallback)

    return rows


def export_gaps(dmp, ground_truth, rows, option_map_keys=()):
    """Answered values that did not make it into the export (candidate gaps).

    A value may be exported *transformed* (e.g. an option map turns
    'Yes, externally for everyone' into 'open'), in which case a verbatim-text
    check would false-positive. The trace matrix is authoritative: if its row
    for the path reports ``in_output``, the answer made it out.
    """
    exported_paths = {r["rdmo_path"] for r in rows if r["in_output"]}
    mapped_paths = {r["rdmo_path"] for r in rows}
    gaps = []
    for a in ground_truth["answers"]:
        if not a["text"] or a["attribute"] in exported_paths:
            continue
        if a["attribute"] in mapped_paths:
            note = "MAPPED-BUT-MISSING-IN-OUTPUT"
        else:
            note = "no mapping spec (not part of the maDMP export)"
        if a.get("option") and a["option"] not in option_map_keys:
            note += " | option not in any option map"
        gaps.append({**a, "note": note})
    return gaps


def summarize_rows(rows):
    """Count rows per status."""
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return counts


def _display(value):
    """Render a resolved value for a markdown table cell (single line)."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value).replace("\n", " ").replace("|", "\\|")


def render_report(*, run_stamp, project_id, project_title, rows, gaps, checks,
                  ui_identity=None, note=None):
    """Render a validation run as the ``validation-report.md`` markdown.

    ``rows`` / ``gaps`` come from :func:`trace_matrix` / :func:`export_gaps`,
    ``checks`` is the raw check list of ``validation.structural_checks``.
    ``ui_identity`` optionally notes the UI-export comparison
    (``"IDENTICAL"`` / ``"DIFFERENT"`` / ``"not compared"``); ``note`` adds
    a provenance remark to the summary (e.g. archived-answers provenance).
    """
    lines = [
        f"# maDMP export validation report — project {project_id} \"{project_title}\"",
        "",
        f"*Run:* {run_stamp} · *plugin:* deployed `rdmo_madmp.exports.MaDMPExport`"
        " · *mapping:* `src/rdmo_madmp_exporter/data/madmp-export.mapping.yaml`",
        "",
        "## Summary",
        "",
        f"- mapping-spec rows: {len(rows)}",
    ]
    for status, count in sorted(summarize_rows(rows).items()):
        lines.append(f"- `{status}`: {count}")
    lines += [
        f"- answered-but-not-exported values: {len(gaps)}",
        f"- structural checks: {sum(1 for c in checks if c['ok'])}/{len(checks)} passed",
        f"- UI export vs. offline render: {ui_identity or 'not compared'}",
    ]
    if note:
        lines.append(f"- provenance: {note}")
    lines += [
        "## Traceability matrix (mapping spec -> RDMO -> maDMP)",
        "",
        "| location | rdmo path | in catalog | answered | resolved | in output | status |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['mapping_location']}` | `{r['rdmo_path']}`"
            f" | {r['in_catalog']} | {r['answered']}"
            f" | `{_display(r['resolved'])}` | {r['in_output']} | **{r['status']}** |"
        )
    lines += [
        "",
        "## Answered but not exported (candidate gaps)",
        "",
        "| attribute | set_index | text | note |",
        "|---|---|---|---|",
    ]
    for g in sorted(gaps, key=lambda g: (g["attribute"], g.get("set_index", 0))):
        lines.append(
            f"| `{g['attribute']}` | {g.get('set_index', 0)}"
            f" | {_display(g['text'])} | {_display(g.get('note', ''))} |"
        )
    lines += [
        "",
        "## Structural checks (madmp-lightmodel conformance)",
        "",
        "| check | ok | detail |",
        "|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| {c['check']} | {'yes' if c['ok'] else 'NO'}"
            f" | {_display(c.get('detail', ''))} |"
        )
    lines += [
        "",
        "Note: the plugin emits the full RDA maDMP shape (contributor, cost,"
        " project, …); `madmp-lightmodel.yaml` is the EDO target subset, so"
        " unknown top-level keys are expected and not flagged here.",
        "",
    ]
    return "\n".join(lines)
