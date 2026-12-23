"""Synthetic in-memory fixtures; no client data, DB, temp writes or network."""
import io
import json
import unittest
import zipfile

from scripts.template_manifest import dictionary_rows, extract, manifest, sha, excel_safe, prepare_seed_candidates

def package(entries):
    mem = io.BytesIO()
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return mem.getvalue()

def word_fixture():
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return package({
        "word/document.xml": f'<w:document {ns}><w:body><w:p><w:r><w:t>{{{{nom</w:t></w:r><w:r><w:t>bre}}}} {{{{nombre}}}}</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>{%p if bandera is defined %}</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>{{ ingreso | prefix("MXN") }} {{ desconocido | default("") }}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
        '<w:p><w:r><w:t>{%p endif %}</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>{{ complejo.valor | filtro_inexistente }}</w:t></w:r></w:p>'
        '</w:body></w:document>',
        "word/header1.xml": f'<w:hdr {ns}><w:p><w:r><w:t>{{{{rfc}}}}</w:t></w:r></w:p></w:hdr>',
        "word/footer1.xml": f'<w:ftr {ns}><w:p><w:r><w:t>{{{{ ingreso }}}}</w:t></w:r></w:p></w:ftr>',
    })

def excel_fixture():
    # Minimal synthetic package; avoids openpyxl's temp writer on read-only Windows.
    return package({
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Prueba" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dimension ref="A1:A3"/><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>{{ ingreso | mark_not("x") }}</t></is></c></row><row r="2"><c r="A2"><f>{{formula_variable}}</f><v>0</v></c></row><row r="3"><c r="A3" t="inlineStr"><is><t>{{ roto | }}</t></is></c></row></sheetData></worksheet>'
    })

def field(key, label="Demo"):
    return {"llave_jinja": key, "nombre_mostrar": label, "tipo_input": "Texto",
            "tipo_persona": "Fisica", "roles_aplica": ["Demo"]}

class TestManifest(unittest.TestCase):
    def test_word_and_excel_locations(self):
        wr, wi = extract(word_fixture(), ".docx")
        xr, xi = extract(excel_fixture(), ".xlsx")
        keys = {x["key"] for x in wr}
        self.assertEqual(keys, {"nombre","rfc","ingreso","bandera","desconocido","complejo"})
        self.assertTrue(any(x["key"]=="bandera" and x["conditional"] and x["optional_reference"] for x in wr))
        self.assertTrue(any(x["key"]=="desconocido" and x["optional_reference"] for x in wr))
        self.assertTrue(any(x["key"]=="rfc" and "header1" in x["location"] for x in wr))
        self.assertTrue(any(x["kind"]=="unknown-filter:filtro_inexistente" for x in wi))
        self.assertEqual({x["key"] for x in xr}, {"ingreso"})
        self.assertTrue(any(x["kind"]=="formula-jinja-review" for x in xi))
        self.assertTrue(any(x["kind"]=="syntax-error" for x in xi))
    def test_proposals_dedupe_unknown_and_reserved(self):
        rows = [
            {"llave_jinja":"ingreso","desired":field("ingreso"),"profile_candidate":"Demo Perfil"},
            {"llave_jinja":"ingreso","desired":field("ingreso"),"profile_candidate":"Demo Perfil"},
            {"llave_jinja":"bandera","current":field("bandera"),"desired":field("bandera","Nuevo")},
            {"llave_jinja":"complejo","desired":field("complejo")},
            {"llave_jinja":"rfc","desired":field("rfc")},
        ]
        raw=json.dumps(rows).encode()
        doc=word_fixture()
        m=manifest([("a.docx",doc,".docx"),("b.xlsx",excel_fixture(),".xlsx")],dictionary_rows(raw,".json"),sha(raw))
        self.assertEqual(m["sources"][0]["sha256"],sha(doc))
        result={x["llave_jinja"]:x for x in m["suggestions"]}
        self.assertEqual(result["ingreso"]["proposal"],"create")
        self.assertEqual(result["ingreso"]["profile_candidate"],"Demo Perfil")
        self.assertEqual(len(result["ingreso"]["references"]),3)
        self.assertEqual(result["bandera"]["proposal"],"update")
        self.assertEqual(result["complejo"]["proposal"],"conflict")
        self.assertEqual(result["rfc"]["proposal"],"conflict")
        self.assertEqual(result["nombre"]["proposal"],"reuse")
        self.assertEqual(result["desconocido"]["proposal"],"unknown")
        self.assertIsNone(result["desconocido"]["required"])
    def test_bad_input_and_conflicting_mapping(self):
        with self.assertRaises(ValueError):
            extract(b"not-zip", ".docx")
        with self.assertRaises(ValueError):
            dictionary_rows(b'[{"llave_jinja":"bad key"}]',".json")
        raw=json.dumps([{"llave_jinja":"ingreso","current":field("ingreso")},
                        {"llave_jinja":"ingreso","current":field("ingreso","different")}]).encode()
        m=manifest([("a.docx",word_fixture(),".docx")],dictionary_rows(raw,".json"),sha(raw))
        self.assertEqual(next(r for r in m["suggestions"] if r["llave_jinja"]=="ingreso")["proposal"],"conflict")
    def test_seed_candidates_only_explicit_independent_safe_fields(self):
        def definition(key, config):
            return {**field(key), "roles_aplica": [], "opciones_json": [], "regla_validacion": None,
                    "configuracion_json": config}
        independent = {"section": "Synthetic", "required": False}
        rows = [
            {"llave_jinja": "ingreso", "scope": "persona",
             "desired": definition("ingreso", independent)},
            {"llave_jinja": "bandera", "scope": "persona",
             "desired": definition("bandera", {**independent, "required": True})},
            {"llave_jinja": "desconocido", "scope": "participacion",
             "desired": definition("desconocido", independent)},
        ]
        raw = json.dumps(rows).encode()
        result = manifest([("a.docx", word_fixture(), ".docx")],
                          dictionary_rows(raw, ".json"), sha(raw))
        candidates = prepare_seed_candidates(result, ["ingreso", "bandera", "desconocido", "missing", "ingreso"])
        self.assertFalse(candidates["writes_authorized"])
        rows = {r["llave_jinja"]: r for r in candidates["entries"]}
        self.assertEqual(rows["ingreso"]["status"], "candidate")
        import copy
        restricted = copy.deepcopy(result)
        next(item for item in restricted["suggestions"] if item["llave_jinja"] == "ingreso")["desired"]["roles_aplica"] = ["Demo"]
        held = prepare_seed_candidates(restricted, ["ingreso"])["entries"][0]
        self.assertEqual(held["status"], "held")
        self.assertIn("requires_role_or_validation_review", held["reasons"])
        self.assertEqual(rows["ingreso"]["values"], definition("ingreso", independent))
        self.assertEqual({rows[key]["status"] for key in ("bandera", "desconocido", "missing")}, {"held"})
        self.assertTrue(all("values" not in rows[key] for key in ("bandera", "desconocido", "missing")))
        self.assertEqual(candidates, prepare_seed_candidates(result, ["missing", "desconocido", "bandera", "ingreso"]))
        self.assertNotIn("nombre", rows)

    def test_csv_and_formula_injection(self):
        raw='llave_jinja,current,desired,profile_candidate\nx,,,Demo\n'.encode()
        self.assertEqual(dictionary_rows(raw,".csv")["x"][0]["profile_candidate"],"Demo")
        self.assertEqual(excel_safe("=fake"),"'=fake")

if __name__=="__main__":
    unittest.main()
