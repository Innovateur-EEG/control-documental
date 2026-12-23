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


    def test_sqlite_prefill_isolation_and_history(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from app.models.database import Base, Persona, Proyecto, Participacion, CaptureRevision
        from app.utils.capture_policy import save_capture, read_capture
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            person = Persona(tipo="Fisica", razon_social_nombre="Demo", datos_json={"x": "legacy"})
            a, b = [Participacion(persona=person, proyecto=Proyecto(nombre=n), rol="Demo")
                    for n in ("A", "B")]
            db.add_all([a, b])
            db.commit()
            f = Row(llave_jinja="x", configuracion_json={
                "scope": "participacion", "prefill": True, "edit_mode": "locked"})
            actor = Row(id=1, tipo_usuario="SuperAdmin")
            def submit(value, **kw):
                return save_capture(db, a, [f], {"x": value}, actor, True, set(), **kw)
            self.assertEqual(submit("first", prefill=True), 1)
            db.commit()
            self.assertEqual(submit("second", prefill=True), 0)
            with self.assertRaises(PermissionError):
                submit("forged")
            self.assertEqual(read_capture(db, b, [f])[0], {})
            self.assertEqual(person.datos_json["x"], "legacy")
            f.configuracion_json["edit_mode"] = "normal"
            submit("updated")
            db.commit()
            self.assertEqual(read_capture(db, a, [f]), ({"x": "updated"}, {"x": 2}))
            self.assertEqual(db.query(CaptureRevision).filter_by(version=2).one().previous, "first")
