"""Isolated rehearsal. No remote database, filesystem template or Storage."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

from app.models.database import (
    Base, Usuario, UsuarioPersonaGestor, Persona, Proyecto, Participacion,
    PlantillaFormato, PerfilParticipacion, DocumentoExpediente,
    ConfiguracionCampos, ConfiguracionEvidencia,
)
from scripts.migrate_db import migrate_schema
from scripts.seed_db import preview_pilot


def database():
    return create_engine("sqlite://", poolclass=StaticPool,
                         connect_args={"check_same_thread": False})


def test_populated_upgrade_restore_and_preview():
    engine = database()
    additions = {"capture_revisions", "perfiles_participacion",
                 "perfil_plantilla_formato", "participacion_perfil"}
    Base.metadata.create_all(engine, tables=[
        t for t in Base.metadata.sorted_tables if t.name not in additions])
    with Session(engine) as db:
        p = Persona(tipo="Fisica", razon_social_nombre="QA", datos_json={"x": "preserved"})
        user = Usuario(tipo_usuario="Usuario", email="qa@example.invalid")
        db.add(UsuarioPersonaGestor(usuario=user, persona=p, nivel_permiso="Solo Lectura"))
        part = Participacion(proyecto=Proyecto(nombre="A"), persona=p, rol="Demo")
        db.add(DocumentoExpediente(participacion=part, categoria_documento="Paquete",
            tipo_documento="Paquete Unificado", estatus="Firmado", ruta_archivo="old.pdf",
            metadata_json={"ruta_paquete_firmado": "old.pdf"}))
        db.add(PlantillaFormato(nombre="QA"))
        db.add(ConfiguracionCampos(nombre_mostrar="Demo", llave_jinja="x",
                                   tipo_persona="Fisica", tipo_input="Texto"))
        db.add(ConfiguracionEvidencia(nombre_evidencia="ID", tipo_persona="Fisica"))
        db.commit()
    with engine.begin() as c:
        c.exec_driver_sql("ALTER TABLE usuarios DROP COLUMN nombre")
        for table in ("configuracion_campos", "configuracion_evidencias"):
            c.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN configuracion_json")
    columns = {name: [col["name"] for col in inspect(engine).get_columns(name)]
               for name in inspect(engine).get_table_names()}

    def snapshot(target):
        with target.connect() as c:
            assert not c.exec_driver_sql("PRAGMA foreign_key_check").all()
            return {name: c.exec_driver_sql(
                f"SELECT {','.join(cols)} FROM {name} ORDER BY rowid").all()
                for name, cols in columns.items()}

    before = snapshot(engine)
    backup = database()
    with engine.connect() as source, backup.connect() as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)
    assert migrate_schema(engine)
    assert additions == set(inspect(engine).get_table_names()) - set(columns)
    assert snapshot(engine) == before
    assert not migrate_schema(engine)
    with Session(engine) as db:
        plan = {"proyectos": [{"nombre": "A"}, {"nombre": "B"}],
                "usuarios": [{"email": "qa@example.invalid"}],
                "personas": [{"tipo": "Fisica", "rfc": None}],
                "participaciones": [{"proyecto_id": 999, "persona_id": 1, "rol": "Demo"}],
                "plantillas_formato": [{"nombre": "QA"}]}
        report = preview_pilot(db, plan)
        assert report == preview_pilot(db, plan)
        assert [item["action"] for item in report] == [
            "reuse", "create", "reuse", "conflict", "unresolved_fk", "reuse"]
        assert "@example" not in str(report)
    assert snapshot(engine) == before
    # Restore to another empty database, never downgrade a live table.
    restored = database()
    with backup.connect() as source, restored.connect() as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)
    assert set(inspect(restored).get_table_names()) == set(columns)
    assert snapshot(restored) == before


def test_required_evidence_renewal_and_generation(monkeypatch):
    import streamlit as st
    from app.views import gestor_view
    from app.utils import documentos
    from datetime import date

    engine = database()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        person = Persona(tipo="Fisica", razon_social_nombre="QA",
                         datos_json={"flag": "off", "detail": "hidden"})
        actor = Usuario(id=1, email="qa@example.invalid", tipo_usuario="Gestor")
        db.add(UsuarioPersonaGestor(usuario=actor, persona=person, nivel_permiso="Lectura y Escritura"))
        profile = PerfilParticipacion(nombre="QA", secciones_json=["General"],
            plantillas=[PlantillaFormato(nombre="QA", ruta_plantilla_word="qa.docx")])
        db.add(Participacion(id=1, proyecto=Proyecto(nombre="QA"), persona=person,
                             rol="Demo", perfiles=[profile]))
        for i, key, cfg in [(1, "flag", {"edit_mode": "visual"}),
                            (2, "detail", {"visible_if": {"field": "flag", "equals": "on"}})]:
            db.add(ConfiguracionCampos(id=i, nombre_mostrar=key, llave_jinja=key,
                tipo_persona="Fisica", tipo_input="Texto", configuracion_json=cfg))
        db.add(ConfiguracionEvidencia(nombre_evidencia="QA", tipo_persona="Fisica",
            configuracion_json={"required": True, "validity": "printed"}))
        db.commit()

    template = Document()
    template.add_paragraph("{{ flag }} / {{ detail | default('omitted') }}")
    stream = BytesIO()
    template.save(stream)
    objects = {"qa.docx": stream.getvalue()}
    rendered = []

    def convert(data, ext):
        rendered.append(Document(BytesIO(data)).paragraphs[0].text)
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()

    def upload(file, path, **kwargs):
        assert path not in objects
        objects[path] = file

    bucket = SimpleNamespace(download=objects.__getitem__, upload=upload)
    monkeypatch.setattr(gestor_view, "supabase_client", SimpleNamespace(
        storage=SimpleNamespace(from_=lambda name: bucket)))
    monkeypatch.setattr(documentos, "convertir_a_pdf", convert)
    original = st.button
    script = """
import streamlit as st
from app.views.gestor_view import render_gestor
from app.models.database import Usuario
from sqlalchemy.orm import Session
with Session(st.session_state.test_engine) as db:
    render_gestor(db, db.get(Usuario, 1), st.container())
"""

    def exercise(action="", expiry=None, unlock=False, flag="off"):
        # Inject user events including a forged click on disabled generation.
        def button(*args, **kwargs):
            if kwargs.get("key") == "btn_gen_1":
                return action == "generate"
            return original(*args, **kwargs)

        file = SimpleNamespace(name="qa.pdf", type="application/pdf", getvalue=lambda: b"qa")
        at = AppTest.from_string(script)
        at.session_state["test_engine"] = engine
        at.session_state["unlock_field_1_1_1_0_False"] = unlock
        if unlock:
            at.session_state["field_1_1_1_0_False"] = flag
        with patch.object(st, "button", button), patch.object(st, "rerun", st.stop), \
             patch.object(st, "file_uploader", return_value=file), \
             patch.object(st, "date_input", side_effect=[date(1999,1,1), expiry]), \
             patch.object(st, "form_submit_button", return_value=action == "upload"):
            at.run(timeout=20)
        assert not at.exception
        assert not [e.value for e in at.error if "pendiente" not in e.value]
        return {item.label for item in at.text_input}

    live = AppTest.from_string(script)
    live.session_state["test_engine"] = engine
    live.run(timeout=20)

    def rerun():
        # AppTest 1.32 serializes formatted labels rather than raw IDs.
        for selector in live.selectbox:
            selector.select_index(0)
        live.multiselect[0].set_value([live.multiselect[0].options[0]])
        live.run(timeout=20)
        assert not live.exception

    assert live.text_input[0].disabled
    live.checkbox(key="unlock_field_1_1_1_0_False").check()
    rerun()
    assert not live.text_input[0].disabled
    live.text_input[0].input("on")
    rerun()
    assert "detail" in [x.label for x in live.text_input]
    live.text_input[0].input("off")
    rerun()
    assert "detail" not in [x.label for x in live.text_input]
    live.checkbox(key="unlock_field_1_1_1_0_False").uncheck()
    rerun()
    assert live.text_input[0].disabled

    assert "detail" not in exercise("generate")
    assert "detail" in exercise(unlock=True, flag="on")
    assert "detail" not in exercise(unlock=True, flag="off")
    exercise("upload", date(2000, 1, 1))
    exercise("generate")
    assert not rendered
    assert not any(path.startswith("paquetes/") for path in objects)
    exercise("upload", date(2099, 1, 1))
    with Session(engine) as db:
        db.query(UsuarioPersonaGestor).one().nivel_permiso = "Solo Lectura"
        db.commit()
    exercise("generate")
    exercise("upload", date(2098, 1, 1))
    assert not rendered
    assert len(objects) == 3  # template and two evidence versions
    with Session(engine) as db:
        db.query(UsuarioPersonaGestor).one().nivel_permiso = "Lectura y Escritura"
        db.commit()
    exercise("generate")
    assert rendered == ["off / omitted"]
    with Session(engine) as db:
        evidence = db.query(DocumentoExpediente).filter_by(categoria_documento="Evidencia_Adjunta").one()
        old = evidence.metadata_json["history"][0]
        assert old["expires"] == "2000-01-01"
        assert old["path"] != evidence.ruta_archivo
        assert old["path"] in objects and evidence.ruta_archivo in objects
        package = db.query(DocumentoExpediente).filter_by(categoria_documento="Paquete").one()
        assert package.estatus == "Generado"
        assert len(PdfReader(BytesIO(objects[package.ruta_archivo])).pages) == 1
