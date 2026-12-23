"""Populate the minimum dynamic-field configuration required by the base template.

Safe to run repeatedly. Does not create sample users, companies, or business records.
Run with: mise run db-seed
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session
from app.models.database import ConfiguracionCampos, SessionLocal


BASE_FIELDS = [
    {
        "nombre_mostrar": "Nombre / Razón Social",
        "llave_jinja": "nombre",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Ambas",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos generales", "order": 10, "help": "", "required": True, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "RFC",
        "llave_jinja": "rfc",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Ambas",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos generales", "order": 20, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "Dirección Registrada",
        "llave_jinja": "direccion",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Ambas",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos generales", "order": 30, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "Teléfono de Contacto",
        "llave_jinja": "telefono",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Ambas",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos generales", "order": 40, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "Fecha de Constitución",
        "llave_jinja": "fecha_const",
        "tipo_input": "Fecha",
        "opciones_json": [],
        "tipo_persona": "Moral",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos específicos", "order": 10, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "Notario Público",
        "llave_jinja": "notario",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Moral",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos específicos", "order": 20, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "CURP",
        "llave_jinja": "curp",
        "tipo_input": "Texto",
        "opciones_json": [],
        "tipo_persona": "Fisica",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos específicos", "order": 10, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
    {
        "nombre_mostrar": "Estado Civil",
        "llave_jinja": "estado_civil",
        "tipo_input": "Opciones",
        "opciones_json": ["Soltero/a", "Casado/a", "Divorciado/a", "Viudo/a", "Unión libre"],
        "tipo_persona": "Fisica",
        "roles_aplica": [],
        "regla_validacion": None,
        "configuracion_json": {"section": "Datos específicos", "order": 20, "help": "", "required": False, "default": None, "visible_if": None, "options_map": None},
    },
]


def seed_database(session: Session) -> int:
    """Insert missing baseline fields; preserve existing administrator configuration."""
    inserted = 0
    for values in BASE_FIELDS:
        existing = (
            session.query(ConfiguracionCampos)
            .filter(
                ConfiguracionCampos.llave_jinja == values["llave_jinja"],
                ConfiguracionCampos.tipo_persona == values["tipo_persona"],
            )
            .first()
        )
        if existing is None:
            session.add(ConfiguracionCampos(**values))
            inserted += 1
    session.commit()
    return inserted


def preview_pilot(session, snapshots):
    """Read-only, dependency-ordered diff of reviewed ORM snapshots.

    FK values must already be mapped to destination ids. Never expose user data.
    """
    from app.models.database import Base
    from collections import Counter
    from sqlalchemy import select
    identities = {
        "proyectos": ("nombre",),
        "usuarios": ("email",),
        "personas": ("tipo", "rfc"),
        "participaciones": ("proyecto_id", "persona_id", "rol"),
        "jerarquia_participaciones": ("padre_id", "hijo_id", "tipo_relacion"),
        "configuracion_campos": ("llave_jinja", "tipo_persona"),
        "perfiles_participacion": ("nombre",),
        "participacion_perfil": ("participacion_id", "perfil_id"),
        "plantillas_formato": ("nombre",),
        "perfil_plantilla_formato": ("perfil_id", "plantilla_id"),
        "configuracion_evidencias": ("nombre_evidencia", "tipo_persona"),
        "usuario_persona_gestor": ("usuario_id", "persona_id"),
    }
    if set(snapshots) - set(identities):
        raise ValueError("Tabla no admitida")
    report = []
    with session.no_autoflush:
        for name, keys in identities.items():
            if name not in snapshots:
                continue
            table = Base.metadata.tables[name]
            rows = snapshots[name]
            def identity(row):
                return tuple(row.get(k) for k in keys)
            counts = Counter(identity(r) for r in rows)
            for index, row in enumerate(rows, 1):
                if set(row) - set(table.c.keys()) or "password_hash" in row:
                    raise ValueError("Columnas no admitidas")
                key = identity(row)
                action = "conflict"
                if all(key) and counts[key] == 1:
                    where = [table.c[k] == row[k] for k in keys]
                    found = session.execute(select(*[table.c[k] for k in row]).where(*where)).mappings().all()
                    if len(found) == 1 and all(found[0][k] == v for k, v in row.items()):
                        action = "reuse"
                    elif not found and name != "usuarios" and "id" not in row:
                        action = "create"
                        for fk in table.foreign_keys:
                            value = row.get(fk.parent.name)
                            if not session.scalar(select(fk.column).where(fk.column == value)):
                                action = "unresolved_fk"
                report.append({"table": name, "row": index, "action": action})
    return report


def main() -> None:
    if sys.argv[1:] == ["--dry-run"]:
        import json
        session = SessionLocal()
        try:
            print(json.dumps(preview_pilot(session, {"configuracion_campos": BASE_FIELDS})))
        finally:
            session.rollback()
            session.close()
        return
    if sys.argv[1:]:
        raise SystemExit("Uso: seed_db.py [--dry-run]")
    session = SessionLocal()
    try:
        inserted = seed_database(session)
        print(f"Database seed complete. Added {inserted} baseline field(s); existing configuration was preserved.")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
