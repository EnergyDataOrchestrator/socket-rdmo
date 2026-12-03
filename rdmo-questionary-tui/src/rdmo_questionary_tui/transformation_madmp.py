"""maDMP document assembly — the driver half of the linkml-map engine.

CF2-013-T01-S02.  Generalises the driver assembly proven by the
``schema/transformations/answers__to__madmp`` harnesses (S01:
``verify_dmp_header.py``, ``verify_persons.py``, ``verify_funding.py``,
``verify_dataset_fields.py``) into engine code: the linkml-map
:class:`~rdmo_questionary_tui.transformation_linkml.LinkmlMapTransformation`
maps every answer row through its class derivations, and THIS module
assembles the resulting row objects into the maDMP document (the bespoke
``MaDMPRenderer.get_dmp`` wire form).

Division of labour (the EDO "intelligence in data, generic driver" split):

* the **map** (``map.linkml-map.yaml``) owns the row-level derivations:
  attribute paths, templates, coercions, fixed values;
* this **driver** owns the document assembly: unanswered-row filtering,
  candidate priority (contact base_attribute list), set-scoped role
  templates, CV translations via the bundled mapping's ``options``
  section, yes/no/unknown coercion, items/value-list joins, date
  normalisation, during/after distribution placement, the derived after
  ``data_access``, the ``dmp_id`` minting (uuid5 over
  ``rdmo:project:{pk}``) and the fixed ``funding_status``.

Django-free by design (outer env); the only data dependency is the bundled
``madmp-export.mapping.yaml`` — its ``options`` tables, contributor specs
and security_and_privacy titles are the CV/annotation source until those
migrate into the map (FEAT-016 / CF2-013 decisions).

Known, documented gaps (never silent):
* person ``contributor_id`` — no derivation yet (bespoke get_person would
  emit it when ``<base>/identifier`` is answered); the fixtures answer no
  person identifiers, so parity holds; a ``ContactId``-style derivation is
  a follow-up slice.
* ``certified_with`` — deliberately derivation-free (yesno widget, empty
  CV, default ``''`` → never emitted; gap register #12/#25).
* during/after ``host`` — the map binds the answer *text*; the bespoke
  during/after host specs read ``extract: value``.  Equivalent on every
  fixture (text is populated); a value-only row would be a wire-form gap.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

__all__ = [
    "AssemblyError",
    "assemble_document",
    "project_info_from",
]


class AssemblyError(Exception):
    """The assembled source cannot produce the requested document (loud)."""


#: the dataset set attribute (bespoke ``dataset.set``)
SET_ATTR = "project/dataset/id"

#: rows whose attribute starts with these prefixes are dataset-scoped
#: (grouped by ``set_index``); everything else is project-level
SET_SCOPED_PREFIXES = ("project/dataset/",)

#: uuid5 seed of the driver-minted dmp_id (bespoke ``dmp_id.identifier.seed``,
#: gap register #6) — no derivation by design
DMP_ID_SEED = "rdmo:project:{pk}"

#: after-distribution ``data_access`` is DERIVED in code (bespoke renderer):
#: "open" iff the during-project data_access is "open", else "closed"


def project_info_from(provider: Any) -> dict:
    """ProjectInfo dict from a provider exposing ``.project`` (or defaults).

    The source contract for the ``populated_from: ProjectInfo`` derivations
    (DmpHeader, ProjectMeta): the fields the bespoke ``{project_field}``
    specs read off the RDMO Project model.
    """
    project = getattr(provider, "project", None)
    if project is None:
        from .transformation_linkml import _FakeProject
        project = _FakeProject()
    return {
        "pk": getattr(project, "pk", 0),
        "title": getattr(project, "title", None),
        "description": getattr(project, "description", None),
        "created": getattr(project, "created", None),
        "updated": getattr(project, "updated", None),
    }


def _row_dict(row: dict) -> dict:
    return {
        "attribute": row.get("attribute"),
        "set_prefix": row.get("set_prefix"),
        "set_index": row.get("set_index"),
        "collection_index": row.get("collection_index"),
        "text": row.get("text"),
        "value": row.get("value"),
        "unit": row.get("unit"),
        "option": row.get("option"),
    }


def _yes_no_unknown(raw: str | None) -> str:
    """Driver semantics of bespoke ``get_bool`` + ``yes_no_unknown``."""
    if raw is None:
        return "unknown"
    return "yes" if str(raw).strip() in ("1", "true", "True", "yes") else "no"


def _split_items(raw: str | None) -> list[str]:
    """Driver semantics of bespoke ``_split_items`` (items-list textarea)."""
    if not raw:
        return []
    items = []
    for line in str(raw).splitlines():
        line = line.strip()
        if line.startswith("-"):
            line = line[1:].strip()
        if line:
            items.append(line)
    return items


class _Assembler:
    """Maps rows through the derivations and assembles the maDMP document."""

    def __init__(self, transformer, derivations: dict[str, Any],
                 rows: list[dict], options: dict):
        self.tr = transformer
        self.cd = derivations  # derivation name -> ClassDerivation
        self.rows = rows
        self.options = options

    # -- row mapping ---------------------------------------------------

    def mapped(self, row: dict, name: str) -> dict:
        obj = self.tr.map_object(_row_dict(row), source_type="AnswerRow",
                                 class_derivation=self.cd[name])
        return {k: v for k, v in obj.items() if v is not None}

    def first(self, name: str, slot: str, attr: str | None = None,
              set_index: int | None = None) -> Any:
        """First row-object carrying a non-None ``slot`` (driver filter)."""
        for row in self.rows:
            if attr is not None and row.get("attribute") != attr:
                continue
            if set_index is not None and row.get("set_index", 0) != set_index:
                continue
            obj = self.mapped(row, name)
            if obj.get(slot) is not None:
                return obj[slot]
        return None

    def collect(self, name: str, slot: str, attr: str,
                set_index: int | None = None) -> list:
        out = []
        for row in self.rows:
            if row.get("attribute") != attr:
                continue
            if set_index is not None and row.get("set_index", 0) != set_index:
                continue
            obj = self.mapped(row, name)
            if obj.get(slot) is not None:
                out.append(obj[slot])
        return out

    def cv(self, table: str, raw: Any) -> Any:
        """Translate a raw option uri_path through a bundled CV table."""
        if raw is None:
            return None
        return self.options.get(table, {}).get(raw)

    # -- document sections ----------------------------------------------

    def header(self, info: dict) -> dict:
        """title/created/modified — DmpHeader over ProjectInfo."""
        src = {"pk": info["pk"], "title": info["title"],
               "description": info["description"], "created": info["created"],
               "updated": info["updated"]}
        header = self.tr.map_object(src, source_type="ProjectInfo",
                                    class_derivation=self.cd["DmpHeader"])
        return {k: v for k, v in header.items() if v is not None}

    def project_section(self, info: dict) -> list[dict] | None:
        """dmp/project — ProjectMeta (ProjectInfo) + ProjectSchedule (rows).

        Bespoke emits the section only when BOTH start and end are answered
        (``if project_start and project_end``); title falls back to the
        project record (``{project_field: title}``).
        """
        schedule = {}
        for row in self.rows:
            obj = self.mapped(row, "ProjectSchedule")
            for key in ("start", "end"):
                if obj.get(key) is not None and key not in schedule:
                    schedule[key] = str(obj[key])[:10]
        if not schedule.get("start") or not schedule.get("end"):
            return None
        return [{
            "title": info["title"],
            "description": info["description"],
            "start": schedule["start"],
            "end": schedule["end"],
        }]

    def contact(self, candidates: list[str]) -> dict | None:
        """dmp/contact — Contact rows merged with candidate priority.

        Bespoke ``get_person``: the FIRST candidate base answering
        ``<base>/name`` anchors the person; mbox comes from the SAME base
        (later candidates never contribute).  The driver reproduces this by
        grouping Contact rows per base path in the spec's candidate order.
        """
        for base in candidates:
            name = self.first("Contact", "name", f"{base}/name")
            if name:
                entry: dict[str, Any] = {"name": name}
                mbox = self.first("Contact", "mbox", f"{base}/mbox")
                if mbox:
                    entry["mbox"] = mbox
                return entry
        return None

    def contributors(self, specs: list[dict],
                     set_texts: dict[int, str]) -> list[dict]:
        """dmp/contributor — the two person specs of the bundled mapping.

        Spec → derivation binding (base_attribute path); an unknown spec
        fails LOUDLY (AssemblyError) — never silently dropped.
        """
        binding = {
            "project/dataset/preservation/responsible_person":
                "PreservationContributor",
            "project/dataset/metadata/responsible_person":
                "MetadataContributor",
        }
        out: list[dict] = []
        for spec in specs:
            base = spec.get("base_attribute")
            if not isinstance(base, str):
                raise AssemblyError(
                    f"contributor spec base_attribute must be a single path, "
                    f"got {base!r}")
            derivation_name = binding.get(base)
            if derivation_name is None:
                raise AssemblyError(
                    f"no linkml-map derivation bound to contributor spec "
                    f"base_attribute {base!r} — extend the map + driver "
                    "binding (loud, never silent)")
            set_attr = spec.get("set")
            if set_attr:
                indexes = [index for index, _ in
                           set_elements(self.rows, set_attr)]
            else:
                indexes = [0]
            for set_index in indexes:
                name = self.first(derivation_name, "name",
                                  f"{base}/name", set_index)
                if not name:
                    continue  # bespoke get_person returns None without a name
                entry: dict[str, Any] = {"name": name}
                mbox = self.first(derivation_name, "mbox",
                                  f"{base}/mbox", set_index)
                if mbox:
                    entry["mbox"] = mbox
                role = spec.get("role_template", "")
                if "{set" in role:
                    role = role.format(
                        set=_SetElementText(set_texts.get(set_index, "")))
                entry["role"] = [role]
                out.append(entry)
        return out

    def costs(self) -> list[dict]:
        """dmp/cost — one entry per answered cost row (S03 semantics).

        The raw ``currency_code`` (unit.upper()[:3]) stays RAW here; the
        ISO 4217 CV filter is the caller's driver flag
        (:func:`transformation_run._apply_currency_cv`).
        """
        out = []
        for row in self.rows:
            obj = self.mapped(row, "Cost")
            if obj.get("value") is None or obj.get("title") is None:
                continue  # unanswered or non-cost row (driver-side filter)
            out.append(obj)
        return out

    def dmp_id(self, info: dict) -> dict:
        """dmp/dmp_id — driver-minted (uuid5 over ``rdmo:project:{pk}``,
        type urn; gap register #6).  Documented driver concern, no
        derivation by design."""
        seed = DMP_ID_SEED.format(pk=info["pk"])
        return {"identifier": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, seed)}",
                "type": "urn"}

    def funding(self) -> dict | None:
        """dmp/funding — FunderName/FunderId rows; skipped without a name.

        ``funder_id.type`` via funder_id_type_options (empty CV → the
        documented 'url' default), ``funding_status`` fixed 'granted'
        (bespoke ``{fixed: granted}``), ``grant_id: []`` (no grant
        questions, gap register).
        """
        name = self.first("FunderName", "name", "project/funder/name")
        if not name:
            return None
        funder: dict[str, Any] = {"name": name}
        identifier = self.first("FunderId", "identifier", "project/funder/id")
        if identifier:
            # bespoke: resolve_option over the SAME row's option uri_path
            # (funder_id_type_options, documented 'url' default)
            raw_option = next((row.get("option") for row in self.rows
                               if row.get("attribute") == "project/funder/id"
                               and row.get("option") is not None), None)
            funder["funder_id"] = {
                "identifier": identifier,
                "type": self.cv("funder_id_type_options", raw_option) or "url",
            }
        return {"funder": funder, "funding_status": "granted"}

    def language(self) -> str | None:
        """dmp/language — DmpLanguage option through language_options
        (empty CV → dropped, as the bespoke default ``None``)."""
        raw = self.first("DmpLanguage", "language", "project/language")
        return self.cv("language_options", raw)

    def datasets(self, set_texts: dict[int, str]) -> list[dict]:
        """dmp/dataset — one assembled dataset per set element."""
        out = []
        for set_index in sorted(set_texts):
            out.append(self._dataset(set_index, set_texts[set_index]))
        return out

    def _dataset(self, set_index: int, set_text: str) -> dict:
        ds: dict[str, Any] = {}

        qa_raw = self.first("DatasetQa", "raw",
                            "project/dataset/quality_assurance", set_index)
        qa_items = _split_items(qa_raw)
        if qa_items:
            ds["data_quality_assurance"] = qa_items

        description = self.first("DatasetDescription", "description",
                                 "project/dataset/description", set_index)
        if description:
            ds["description"] = description

        # dataset_id: explicit identifier, else the set text (type other)
        ident = self.first("DatasetIdentifier", "identifier",
                           "project/dataset/dataset_identifier", set_index)
        if ident:
            ds["dataset_id"] = {"identifier": ident, "type": "other"}
        elif set_text:
            ds["dataset_id"] = {"identifier": set_text, "type": "other"}

        # ---- during distribution ----
        during: dict[str, Any] = {"title": "Storage during the project"}
        access_url = self.first("AccessUrl", "access_url",
                                "project/dataset/storage/uri", set_index)
        if access_url:
            during["access_url"] = access_url
        da_raw = self.first("DataAccess", "option",
                            "project/dataset/sharing/yesno", set_index)
        da_cv = self.cv("data_access_options", da_raw)
        if da_cv:
            during["data_access"] = da_cv
        fmt = self.collect("DistributionFormat", "format",
                           "project/dataset/format", set_index)
        if fmt:
            during["format"] = fmt
        host_title = self.first("Host", "title",
                                "project/dataset/storage/type", set_index)
        if host_title:
            during["host"] = {"title": host_title}
        if len(during) > 1:
            ds["distribution"] = [during]

        # ---- after distribution ----
        after: dict[str, Any] = {
            "title": "Preservation after the project",
            "data_access": "open" if da_cv == "open" else "closed",
        }
        cert = (self.first("Host", "title",
                           "project/dataset/preservation/repository", set_index)
                or self.first("Host", "title",
                              "project/dataset/sharing/repository", set_index))
        if cert:
            after["host"] = {"title": cert}
        pid_raw = self.first("PidSystem", "option",
                             "project/dataset/pids/system", set_index)
        pid_cv = self.cv("pid_system_options", pid_raw)
        if pid_cv:
            after["pid_system"] = pid_cv  # bespoke wire form is the scalar
        access_url_after = self.first("AccessUrl", "access_url",
                                      "project/dataset/uri", set_index)
        if access_url_after:
            after["access_url"] = access_url_after
        lic_raw = self.first("LicenseRef", "option",
                             "project/dataset/sharing/conditions", set_index)
        lic_cv = self.cv("license_ref_options", lic_raw)
        if lic_cv:
            after["license_ref"] = lic_cv
            start = self.first("LicenseStartDate", "start_date",
                               "project/dataset/data_publication_date",
                               set_index)
            if start:
                after["license_start_date"] = start
        if len(after) > 2:
            ds.setdefault("distribution", []).append(after)

        # metadata: one entry per answered collection element — the DRIVER
        # owns the maDMP wire form (metadata_standard_id, CF1-009-T03 #22)
        metadata = self.collect("MetadataStandard", "standard",
                                "project/dataset/metadata/standards",
                                set_index)
        if metadata:
            ds["metadata"] = [{"metadata_standard_id": m} for m in metadata]

        issued = self.first("DatasetIssued", "issued",
                            "project/dataset/data_publication_date", set_index)
        if issued:
            ds["issued"] = dt.date.fromisoformat(str(issued)[:10])

        keywords = self.collect("Keyword", "keyword",
                                "project/research_question/keywords")
        if keywords:
            ds["keyword"] = keywords

        lang_raw = self.first("DatasetLanguage", "option",
                              "project/dataset/language", set_index)
        lang_cv = self.cv("language_options", lang_raw)
        if lang_cv:
            ds["language"] = lang_cv

        ds["personal_data"] = _yes_no_unknown(
            self.first("PersonalData", "raw",
                       "project/dataset/sensitive_data/personal_data_yesno/yesno",
                       set_index))
        ds["sensitive_data"] = _yes_no_unknown(
            self.first("SensitiveData", "raw",
                       "project/dataset/sensitive_data/personal_data/bdsg_3_9",
                       set_index))

        purposes = self.collect("PreservationStatement", "raw",
                                "project/dataset/preservation/purpose",
                                set_index)
        if purposes:
            ds["preservation_statement"] = "; ".join(str(v) for v in purposes)

        sp_desc = self.first("SecurityAndPrivacy", "description",
                             "project/dataset/preservation/access_authentication",
                             set_index)
        if sp_desc is not None:
            sp_title = self.first("SecurityAndPrivacy", "title")
            ds["security_and_privacy"] = [
                {"title": sp_title, "description": sp_desc}]

        ds_type = self.first("DatasetType", "type",
                             "project/dataset/type", set_index)
        if ds_type:
            ds["type"] = ds_type

        ds["title"] = set_text or f"Dataset #{set_index + 1}"
        return ds

    # -- helpers --------------------------------------------------------



def set_elements(rows: list[dict], attribute: str) -> list[tuple[int, str]]:
    """``(set_index, text)`` pairs of the set rows (bespoke ``get_set``)."""
    out: list[tuple[int, str]] = []
    for row in rows:
        if row.get("attribute") != attribute:
            continue
        text = row.get("text")
        out.append((int(row.get("set_index") or 0),
                    text if isinstance(text, str) else ""))
    return out


class _SetElementText:
    """``{set.text}``-template stand-in for the role templates."""

    def __init__(self, text: str):
        self.text = text


def assemble_document(transformer, derivations: dict[str, Any],
                      rows: list[dict], info: dict,
                      mapping: dict) -> dict:
    """Map ``rows`` through the derivations and assemble the maDMP document.

    ``derivations``: derivation name → ClassDerivation (the engine's explicit
    pickers); ``info``: ProjectInfo dict (:func:`project_info_from`);
    ``mapping``: the bundled bespoke mapping (CV ``options`` tables,
    contributor specs, security_and_privacy titles).
    """
    assembler = _Assembler(transformer, derivations, rows,
                           mapping.get("options", {}))

    set_texts = dict(set_elements(rows, SET_ATTR))

    document: dict[str, Any] = {}
    document.update(assembler.header(info))
    contact = assembler.contact(
        _contact_candidates(mapping))
    if contact:
        document["contact"] = contact
    contributors = assembler.contributors(
        mapping.get("dmp", {}).get("contributor", []), set_texts)
    if contributors:
        document["contributor"] = contributors
    costs = assembler.costs()
    if costs:
        document["cost"] = costs
    datasets = assembler.datasets(set_texts)
    if datasets:
        document["dataset"] = datasets
    document["dmp_id"] = assembler.dmp_id(info)
    funding = assembler.funding()
    if funding:
        document["funding"] = [funding]
    language = assembler.language()
    if language:
        document["language"] = language
    project = assembler.project_section(info)
    if project:
        document["project"] = project
    return document


def _contact_candidates(mapping: dict) -> list[str]:
    """Candidate order of the bespoke contact spec (data_management first).

    A plain string is treated as a single-candidate list; NO contact spec
    (bespoke: ``if contact_spec:``) yields no candidates → no section.
    """
    contact = mapping.get("dmp", {}).get("contact")
    if not contact:
        return []
    base = contact.get("base_attribute", "project/data_management")
    if isinstance(base, list):
        return list(base)
    return [base]
