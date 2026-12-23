"""Exercise the real gestor without a network, credentials or persistent data."""
import pytest
from streamlit.testing.v1 import AppTest


@pytest.mark.parametrize("permission,unlock,valid", [
    ("Solo Lectura", True, True),
    ("Lectura y Escritura", False, False),
    ("Lectura y Escritura", True, "expired"),
    ("Lectura y Escritura", True, True),
])
def test_gestor_gates(permission, unlock, valid):
    script = """
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.models.database import (Base, Persona, Usuario, Proyecto, Participacion,
    UsuarioPersonaGestor, ConfiguracionCampos, ConfiguracionEvidencia,
    DocumentoExpediente, PerfilParticipacion, PlantillaFormato)
from app.views.gestor_view import render_gestor
import streamlit as st
engine = create_engine("sqlite://")
Base.metadata.create_all(engine)
with Session(engine) as db:
    actor = Usuario(id=1, email="qa@example.invalid", tipo_usuario="Gestor")
    person = Persona(tipo="Fisica", razon_social_nombre="QA", datos_json={"x":"demo","y":"demo"})
    db.add(UsuarioPersonaGestor(usuario=actor, persona=person, nivel_permiso=permission))
    profile = PerfilParticipacion(nombre="QA", secciones_json=["General"],
                                  plantillas=[PlantillaFormato(nombre="QA")])
    part = Participacion(id=1, persona=person, proyecto=Proyecto(nombre="QA"),
                         rol="QA", perfiles=[profile])
    db.add(part)
    for i, (k, mode) in enumerate([("x","locked"),("y","visual"),("z","normal")],1):
        db.add(ConfiguracionCampos(id=i,nombre_mostrar=k,llave_jinja=k,tipo_input="Texto",
                                   tipo_persona="Fisica",configuracion_json={"edit_mode":mode}))
    db.add(ConfiguracionEvidencia(nombre_evidencia="ID", tipo_persona="Fisica",
                                  configuracion_json={"required":True, "validity":"printed"}))
    if valid:
        db.add(DocumentoExpediente(participacion=part, categoria_documento="Evidencia_Adjunta",
              tipo_documento="ID", estatus="Cargado", ruta_archivo="demo",
              metadata_json={"expires":"2000-01-01" if valid == "expired" else "2099-01-01"}))
    db.commit()
    if unlock:
        st.session_state["unlock_field_1_1_2_0_False"] = True
    render_gestor(db, actor, st.container())
"""
    at = AppTest.from_string(f"permission={permission!r}\nunlock={unlock}\nvalid={valid!r}\n"+script).run(timeout=20)
    assert not at.exception
    disabled = {x.label:x.disabled for x in at.text_input}
    readonly = permission == "Solo Lectura"
    assert disabled["x"]
    assert disabled["y"] == (readonly or not unlock)
    assert disabled["z"] == readonly
    assert at.button(key="btn_gen_1").disabled == (readonly or valid is not True)
