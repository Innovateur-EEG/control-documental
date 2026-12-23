"""Offline DOCX/XLSX Jinja inventory and dry-run manifest. Never import the app or database."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

from jinja2 import Environment, meta, nodes
from jinja2.exceptions import TemplateError
import openpyxl

from scripts.template_scope_contract import META, reconcile

SCHEMA_VERSION = "1.1"
BASE_SHA = "2245f59146526d994234ce62a5aa8f5d6c7cb262"
SYSTEM = {"nombre": "Persona.razon_social_nombre", "rfc": "Persona.rfc"}
CUSTOM_FILTERS = {"mark", "mark_not", "prefix"}
TYPES = {"Texto", "Fecha", "Número", "Opciones", "Selección única", "Selección múltiple", "Casilla"}
FIELDS = {"nombre_mostrar", "llave_jinja", "tipo_input", "opciones_json", "tipo_persona",
          "roles_aplica", "regla_validacion", "configuracion_json"}
MAX_BYTES = 25 * 1024 * 1024
MAX_UNZIPPED = 120 * 1024 * 1024
MAX_CELLS = 200_000
KEY = re.compile(r"^[^\W\d]\w*$", re.UNICODE)
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TAG = re.compile(r"\{\{|\{%|\{#")
STRUCTURAL = re.compile(r"\{%-?(?:p|tr|tc|r)\s+")
UNSUPPORTED = (nodes.Getattr, nodes.Getitem, nodes.Call, nodes.FilterBlock, nodes.Include,
               nodes.Import, nodes.FromImport, nodes.Extends, nodes.Macro, nodes.For, nodes.Assign)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def validate_zip(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Input above size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            items = z.infolist()
            if len(items) > 3000 or sum(i.file_size for i in items) > MAX_UNZIPPED:
                raise ValueError("OOXML expanded size or entry count exceeds limit")
            if any(i.flag_bits & 1 for i in items):
                raise ValueError("Encrypted OOXML not supported")
    except zipfile.BadZipFile as exc:
        raise ValueError("Not a valid OOXML package") from exc

def docx_units(data):
    # OOXML paragraphs include table cells and are reconstructed across adjacent runs.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = sorted(n for n in z.namelist()
                         if re.fullmatch(r"word/(?:document|header\d+|footer\d+)\.xml", n))
        if "word/document.xml" not in members:
            raise ValueError("Missing main Word document part")
        for member in members:
            root = ET.fromstring(z.read(member))
            pieces = []
            for i, p in enumerate(root.iter(WORD_NS + "p"), 1):
                text = "".join(t.text or "" for t in p.iter(WORD_NS + "t"))
                if TAG.search(text):
                    pieces.append((f"{member}:p{i}", text.replace("\n", " ")))
            if pieces:
                yield pieces, []

def xlsx_units(data):
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    count = 0
    try:
        for s in wb.worksheets:
            if s.max_row and s.max_column and s.max_row * s.max_column > MAX_CELLS:
                raise ValueError("Worksheet dimensions exceed limit")
            for row in s.iter_rows():
                for cell in row:
                    count += 1
                    if count > MAX_CELLS:
                        raise ValueError("Workbook cell count exceeds limit")
                    value = cell.value
                    if not isinstance(value, str) or not TAG.search(value):
                        continue
                    loc = f"{s.title}!{cell.coordinate}"
                    if cell.data_type == "f":
                        # Current Excel renderer may accidentally interpolate formulas because
                        # formulas are strings; never propose fields from these automatically.
                        yield [], [{"location": loc, "kind": "formula-jinja-review"}]
                    else:
                        issues = []
                        if "{{" not in value or "}}" not in value:
                            issues.append({"location": loc, "kind": "excel-renderer-does-not-process-standalone-block"})
                        yield [(loc, value.replace("\n", " "))], issues
    finally:
        wb.close()

def inspect_units(units, initial_issues):
    if not units:
        return [], initial_issues
    env = Environment()
    for f in CUSTOM_FILTERS:
        env.filters[f] = lambda *a, **k: None  # parse only; never render
    lines = [STRUCTURAL.sub("{% ", text) for _, text in units]
    locations = [loc for loc, _ in units]
    issues = list(initial_issues)
    occurrences = []
    def place(n):
        return locations[min(max(n-1, 0), len(locations)-1)]
    def parse(src, offset=0):
        try:
            ast = env.parse(src)
        except TemplateError as exc:
            issues.append({"location": place((getattr(exc, "lineno", 1) or 1)+offset), "kind": "syntax-error"})
            return
        unknown_filters = {n.name for n in ast.find_all(nodes.Filter) if n.name not in env.filters}
        # meta compiles parse tree, not execute: placeholders support inventory of unknown filters.
        for f in unknown_filters:
            env.filters[f] = lambda *a, **k: None
        unknown_tests = {n.name for n in ast.find_all(nodes.Test) if n.name not in env.tests}
        for t in unknown_tests:
            env.tests[t] = lambda *a, **k: False
        try:
            external = meta.find_undeclared_variables(ast)
        except TemplateError:
            issues.append({"location": place(1+offset), "kind": "unsupported-ast"})
            return
        def walk(n, conditional=False, optional=False, complex_expr=False, filters=()):
            loc = place(n.lineno+offset)
            if isinstance(n, UNSUPPORTED):
                complex_expr = True
                issues.append({"location": loc, "kind": "complex-" + type(n).__name__.lower()})
            if isinstance(n, nodes.If):
                conditional = True
            if isinstance(n, nodes.Filter):
                filters = (*filters, n.name)
                optional = optional or n.name in {"default", "d"}
                if n.name in unknown_filters:
                    complex_expr = True
                    issues.append({"location": loc, "kind": "unknown-filter:" + n.name})
            if isinstance(n, nodes.Test):
                optional = optional or n.name in {"defined", "undefined"}
                if n.name in unknown_tests:
                    complex_expr = True
                    issues.append({"location": loc, "kind": "unknown-test:" + n.name})
            if isinstance(n, nodes.Name) and n.ctx == "load" and n.name in external:
                occurrences.append(dict(key=n.name, location=loc, conditional=conditional,
                                        optional_reference=optional, complex_expression=complex_expr,
                                        filters=sorted(set(filters))))
            for child in n.iter_child_nodes():
                if isinstance(n, nodes.If) and child is n.test:
                    walk(child, True, optional, complex_expr, filters)
                else:
                    walk(child, conditional, optional, complex_expr, filters)
        walk(ast)
    # Parse entire Word part so conditions spanning paragraphs and loop-local identifiers resolve.
    joined = "\n".join(lines)
    try:
        env.parse(joined)
    except TemplateError:
        # Recover independently valid text fragments, but flag the malformed source.
        issues.append({"location": locations[0], "kind": "part-syntax-error"})
        for i, line in enumerate(lines):
            parse(line, i)
    else:
        parse(joined)
    unique = {json.dumps(x, sort_keys=True): x for x in occurrences}
    unique_issues = {json.dumps(x, sort_keys=True): x for x in issues}
    return list(unique.values()), list(unique_issues.values())

def extract(data, suffix):
    validate_zip(data)
    if suffix == ".docx":
        iterator = docx_units(data)
    elif suffix == ".xlsx":
        iterator = xlsx_units(data)
    else:
        raise ValueError("Expected DOCX or XLSX")
    refs, issues = [], []
    try:
        for units, initial in iterator:
            r, e = inspect_units(units, initial)
            refs.extend(r)
            issues.extend(e)
    except (ET.ParseError, KeyError, OSError) as exc:
        raise ValueError("Invalid or unsupported OOXML content") from exc
    return refs, issues

def field_valid(record, field_key):
    # Only actual field schema; no automatic IDs/profile columns on deployed main.
    if not isinstance(record, dict) or set(record) - FIELDS:
        return False
    if record.get("llave_jinja") != field_key:
        return False
    if not all(isinstance(record.get(k), str) and record[k].strip() for k in ("nombre_mostrar", "tipo_persona")):
        return False
    if record.get("tipo_input") not in TYPES:
        return False
    if not isinstance(record.get("roles_aplica", []), list):
        return False
    if not isinstance(record.get("opciones_json", []), list):
        return False
    if not isinstance(record.get("configuracion_json", {}), dict):
        return False
    return True

def dictionary_rows(data, suffix):
    if len(data) > MAX_BYTES:
        raise ValueError("Dictionary exceeds size limit")
    if suffix == ".json":
        value = json.loads(data.decode("utf-8-sig"))
        rows = value.get("fields") if isinstance(value, dict) else value
    elif suffix == ".csv":
        rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
        for row in rows:
            for k in ("current", "desired"):
                row[k] = json.loads(row[k]) if row.get(k) else None
    else:
        raise ValueError("Dictionary must be JSON or CSV")
    if not isinstance(rows, list):
        raise ValueError("Dictionary must contain a fields array")
    grouped = defaultdict(list)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("llave_jinja"), str) or not KEY.fullmatch(row["llave_jinja"]):
            raise ValueError("Dictionary contains an invalid key")
        if set(row) - ({"llave_jinja", "current", "desired", "profile_candidate"} | META):
            raise ValueError("Unexpected dictionary property")
        p = row.get("profile_candidate")
        if p is not None and not isinstance(p, str):
            raise ValueError("profile_candidate must be an explicit label or null")
        normalized = dict(llave_jinja=row["llave_jinja"], current=row.get("current"),
                          desired=row.get("desired"), profile_candidate=p or None,
                          **{k: row[k] for k in META if k in row})
        if normalized not in grouped[row["llave_jinja"]]:
            grouped[row["llave_jinja"]].append(normalized)
    return grouped

def classify(key, entries, references):
    if key in SYSTEM:
        if entries:
            return "system", "conflict", None, "System key already reserved; audit possible datos_json collision"
        return "system", "reuse", None, SYSTEM[key]
    if len(entries) > 1:
        return "capture_candidate", "conflict", None, "Multiple divergent dictionary entries; scope must be resolved"
    if not entries:
        return "unclassified", "unknown", None, "No explicit dictionary mapping; do not infer field type/profile"
    row = entries[0]
    cur, des = row["current"], row["desired"]
    profile = row["profile_candidate"]
    if (cur is not None and not field_valid(cur, key)) or (des is not None and not field_valid(des, key)):
        return "capture_candidate", "conflict", profile, "Invalid or incomplete field schema"
    if any(x["complex_expression"] for x in references):
        return "capture_candidate", "conflict", profile, "Complex expression requires manual review"
    if cur is None and des is None:
        return "capture_candidate", "unknown", profile, "No current or desired configuration"
    if cur is None:
        return "capture", "create", profile, "Explicit desired definition only; not approved operation"
    if des is None or cur == des:
        return "capture", "reuse", profile, "Current dictionary definition; not live DB evidence"
    return "capture", "update", profile, "Explicit desired differs from current; human approval needed"

def manifest(sources, dictionary, dictionary_hash):
    grouped = defaultdict(list)
    source_reports = []
    for filename, data, suffix in sources:
        digest = sha(data)
        refs, issues = extract(data, suffix)
        source_reports.append(dict(file=filename, sha256=digest, format=suffix, issues=issues))
        for ref in refs:
            grouped[ref["key"]].append(dict(source=filename, source_sha256=digest, **ref))
    dictionary_issues = reconcile(dictionary)
    suggestions = []
    for key, refs in sorted(grouped.items()):
        unique = {json.dumps(r, sort_keys=True): r for r in refs}
        refs = list(unique.values())
        entries = dictionary.get(key, [])
        classification, action, profile, reason = classify(key, entries, refs)
        entry = entries[0] if len(entries) == 1 else {}
        blockers = dictionary_issues.get(key, [])
        if blockers:
            classification, action, reason = "capture_candidate", "conflict", "; ".join(blockers)
        elif entry.get("alias_of") is not None:
            if any(ref["complex_expression"] for ref in refs):
                classification, action, reason = "capture_candidate", "conflict", "Complex alias expression requires manual review"
            else:
                classification, action, reason = "alias", "reuse", "Explicit canonical alias; review only"
        suggestions.append(dict(llave_jinja=key, classification=classification, proposal=action,
                                scope=entry.get("scope"), alias_of=entry.get("alias_of"),
                                profiles=entry.get("profiles"), relation_selector=entry.get("relation_selector"),
                                profile_candidate=profile, reason=reason,
                                current=entry.get("current"), desired=entry.get("desired"),
                                required=None, references=refs))
    return dict(schema_version=SCHEMA_VERSION, baseline_sha=BASE_SHA, dry_run=True,
                dictionary_sha256=dictionary_hash, sources=source_reports, suggestions=suggestions,
                dictionary_issues=dictionary_issues,
                warnings=["No DB/Storage inspection or writes; dictionary is operator-supplied",
                          "Field type/required/options/profile never inferred from template text",
                          "Issue 16: only nombre/rfc confirmed renderer seeds; other system fields remain unresolved",
                          "PerfilParticipacion not in baseline schema; profile_candidate is review metadata"])

def prepare_seed_candidates(data, approved_keys):
    """Export seed-shaped candidates, never authorize or perform database writes.

    Only an explicitly selected independent legacy-Persona field can pass;
    existing rows must be preserved on any later staging apply.
    """
    selected = set(approved_keys)
    results = []
    seen = set()
    known_config = {"section", "order", "help", "required", "default", "visible_if",
                    "options_map", "placeholder", "max_chars", "min_value", "max_value", "step"}
    for item in data["suggestions"]:
        key = item["llave_jinja"]
        if key not in selected:
            continue
        seen.add(key)
        reasons = []
        proposal = item["proposal"]
        record = item.get("desired") if proposal == "create" else item.get("current")
        if proposal not in {"create", "reuse"} or item["classification"] != "capture":
            reasons.append("not_independent_capture_create_or_reuse")
        if item.get("scope") != "persona" or item.get("alias_of") is not None:
            reasons.append("requires_scope_or_alias_decision")
        if item.get("profiles") or item.get("profile_candidate") or item.get("relation_selector"):
            reasons.append("requires_profile_or_relation_support")
        if key in data.get("dictionary_issues", {}):
            reasons.append("dictionary_issue")
        if not field_valid(record, key) or set(record or {}) != FIELDS:
            reasons.append("incomplete_seed_record")
        else:
            config = record["configuracion_json"]
            if record["tipo_persona"] not in {"Ambas", "Fisica", "Moral"}:
                reasons.append("unsupported_person_type")
            if record["roles_aplica"] or record["regla_validacion"] not in (None, "", "ninguna"):
                reasons.append("requires_role_or_validation_review")
            if (set(config) - known_config or config.get("required") is not False
                    or not isinstance(config.get("section"), str) or not config["section"].strip()
                    or config.get("visible_if") is not None or config.get("options_map") is not None):
                reasons.append("requires_config_or_dependency_review")
            if (any(config.get(k) is not None for k in
                    ("default", "placeholder", "max_chars", "min_value", "max_value", "step"))
                    or ("order" in config and (type(config["order"]) is not int or config["order"] < 0))
                    or ("help" in config and not isinstance(config["help"], str))
                    or any(not isinstance(v, (str, int, float)) or isinstance(v, bool)
                           for v in record["opciones_json"])
                    or (record["tipo_input"] in {"Opciones", "Selección única", "Selección múltiple"}
                        and not record["opciones_json"])):
                reasons.append("requires_widget_or_options_review")
        row = dict(llave_jinja=key, status="held" if reasons else "candidate",
                   reasons=reasons, proposed_action=proposal)
        if not reasons:
            row["values"] = record
        results.append(row)
    for key in sorted(selected - seen):
        results.append(dict(llave_jinja=key, status="held", reasons=["key_not_in_manifest"],
                            proposed_action=None))
    return dict(dry_run=True, writes_authorized=False, baseline_sha=data["baseline_sha"],
                dictionary_sha256=data["dictionary_sha256"], entries=results,
                warning="Candidates are offline snapshots. Verify live staging rows, identity and exact definitions before any insert. Never overwrite existing rows.")

def excel_safe(value):
    value = "" if value is None else str(value)
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value

def write_manifest(output, data):
    output.mkdir(parents=True, exist_ok=False)
    (output/"manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if "seed_candidates" in data:
        (output/"seed-candidates.json").write_text(json.dumps(data["seed_candidates"], ensure_ascii=False, indent=2), encoding="utf-8")
    with (output/"fields.csv").open("w", encoding="utf-8-sig", newline="") as f:
        cols = ["llave_jinja", "classification", "proposal", "scope", "alias_of", "profile_candidate", "reason", "references"]
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        for row in data["suggestions"]:
            writer.writerow({k: excel_safe(len(row[k]) if k=="references" else row[k]) for k in cols})

def read_bounded(path):
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Missing input or above size limit")
    return path.read_bytes()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--template", type=Path, action="append", required=True, help="Explicit authorized DOCX/XLSX; no directories")
    p.add_argument("--dictionary", type=Path, required=True, help="Explicit offline JSON/CSV dictionary")
    p.add_argument("--out", type=Path, required=True, help="New directory outside checkout")
    p.add_argument("--confirm-authorized-inputs", action="store_true", help="Confirm explicit input files are approved; no discovery")
    p.add_argument("--seed-key", action="append", default=[], help="Explicitly reviewed key to export as a dry-run seed candidate; repeat for multiple keys")
    a = p.parse_args()
    if not a.confirm_authorized_inputs:
        p.error("Explicit approval of the input files is required")
    checkout = Path(__file__).resolve().parent.parent
    if a.out.exists() or a.out.resolve().is_relative_to(checkout):
        p.error("Output must be a new directory outside checkout")
    if len(a.template) > 20:
        p.error("At most 20 templates per run")
    try:
        raw = read_bounded(a.dictionary)
        dictionary = dictionary_rows(raw, a.dictionary.suffix.lower())
        inputs = [(t.name, read_bounded(t), t.suffix.lower()) for t in a.template]
        data = manifest(inputs, dictionary, sha(raw))
        if a.seed_key:
            data["seed_candidates"] = prepare_seed_candidates(data, a.seed_key)
        write_manifest(a.out, data)
    except (ValueError, OSError, TemplateError, zipfile.BadZipFile) as exc:
        p.error(type(exc).__name__ + ": input or manifest invalid; inspect authorized files")
    print("Dry run:", len(data["suggestions"]), "unique keys; no DB/Storage writes")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
