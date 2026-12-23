import unittest
from datetime import date
from types import SimpleNamespace as Row
from app.utils.capture_policy import address, editable, evidence_problem, expiration


class TestPolicy(unittest.TestCase):
    def test_modes(self):
        for mode in ("locked", "normal", "visual", "unknown"):
            self.assertFalse(editable({"edit_mode": mode}, False, True))
        self.assertFalse(editable({"edit_mode": "locked"}, True, True))
        self.assertFalse(editable({"edit_mode": "visual"}, True))
        self.assertTrue(editable({"edit_mode": "visual"}, True, True))
        self.assertTrue(editable({}, True))

    def test_owners(self):
        p = Row(id=2, persona_id=1, proyecto_id=3, padres=[])
        for scope, owner in (("persona", 1), ("participacion", 2), ("proyecto", 3)):
            f = Row(configuracion_json={"scope": scope}, llave_jinja="x")
            self.assertEqual(address(f, p), (scope, owner, "x"))
        f.configuracion_json = {"scope": "relacion", "relation_selector": "Poder"}
        with self.assertRaises(ValueError):
            address(f, p)
        p.padres.append(Row(id=4, tipo_relacion="Poder"))
        self.assertEqual(address(f, p)[1], 4)

    def test_renewal_boundary(self):
        cfg = {"validity": {"months": 3}}
        today = date(2026, 4, 30)
        doc = Row(ruta_archivo="demo", estatus="Cargado", metadata_json={})
        self.assertEqual(evidence_problem(cfg, None, today), "ausente")
        self.assertTrue(evidence_problem(cfg, doc, today))
        doc.metadata_json = {"issued": "2026-01-31"}
        self.assertEqual(expiration(cfg, doc.metadata_json, today), today)
        self.assertIsNone(evidence_problem(cfg, doc, today))
        self.assertEqual(evidence_problem(cfg, doc, date(2026, 5, 1)), "vencida")
        self.assertTrue(evidence_problem({"validity": "printed"}, doc, today))
