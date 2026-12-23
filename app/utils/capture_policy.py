"""Capture policy shared by interactive capture and persisted generation."""
from calendar import monthrange
from datetime import date, timedelta


def address(field, part):
    cfg = field.configuracion_json or {}
    if hasattr(field, "tipo_input"):
        validate_pilot_field(field.llave_jinja, field.tipo_input, field.tipo_persona, cfg, field.roles_aplica)
    scope = cfg.get("scope", "persona")
    owners = {"persona": part.persona_id, "participacion": part.id,
              "proyecto": part.proyecto_id, "documento": part.id}
    if scope == "relacion":
        selector = cfg.get("relation_selector")
        matches = [r.id for r in part.padres if selector and r.tipo_relacion == selector]
        if len(matches) != 1:
            raise ValueError("Se requiere una relación entrante inequívoca")
        owners[scope] = matches[0]
    if scope not in owners:
        raise ValueError("Ámbito no editable")
    return scope, owners[scope], field.llave_jinja


def editable(config, permission, unlocked=False):
    mode = config.get("edit_mode", "normal")
    return permission and (mode == "normal" or (mode == "visual" and unlocked is True))


def read_capture(db, part, fields):
    from app.models.database import CaptureRevision
    result, revisions = {}, {}
    for field in fields:
        scope, owner, key = address(field, part)
        if key in revisions:
            raise ValueError(f"Campo ambiguo: {key}")
        last = db.query(CaptureRevision).filter_by(
            scope=scope, owner=owner, name=key
        ).order_by(CaptureRevision.version.desc()).first()
        revisions[key] = last.version if last else 0
        if scope == "persona":
            if key in (part.persona.datos_json or {}):
                result[key] = part.persona.datos_json[key]
        elif last:
            result[key] = last.value
    return result, revisions


def save_capture(db, part, fields, submitted, actor, permission, unlocked, *, prefill=False, expected=None):
    from app.models.database import CaptureRevision
    from app.utils.dynamic_fields import field_is_visible
    if not permission or (prefill and actor.tipo_usuario != "SuperAdmin"):
        raise PermissionError("Sin permiso")
    # Lock the legacy JSON owner before merging concurrent writes on PostgreSQL.
    db.refresh(part.persona, attribute_names=["datos_json"], with_for_update=True)
    current, versions = read_capture(db, part, fields)
    if expected is not None and expected != versions:
        raise ValueError("El expediente cambió. Recargue antes de guardar.")
    allowed = {f.llave_jinja: f for f in fields}
    changes = []
    for key, value in submitted.items():
        field = allowed[key]
        cfg = field.configuracion_json or {}
        scope, owner, _ = address(field, part)
        if prefill:
            if key in current or cfg.get("prefill") is not True or value in (None, "", []):
                continue
        elif not editable(cfg, permission, key in unlocked):
            raise PermissionError(key)
        if scope == "proyecto" and actor.tipo_usuario != "SuperAdmin" and (
            actor.tipo_usuario != "Admin" or part.proyecto not in actor.proyectos_admin
        ):
            raise PermissionError(key)
        if not field_is_visible(cfg, {**current, **submitted}):
            continue
        if key not in current or current[key] != value:
            changes.append(CaptureRevision(
                scope=scope, owner=owner, name=key, version=versions[key]+1,
                previous=current.get(key), value=value, actor_id=actor.id,
                source="precarga" if prefill else "captura"))
    for rev in changes:
        if rev.scope == "persona":
            part.persona.datos_json = {**(part.persona.datos_json or {}), rev.name: rev.value}
        db.add(rev)
    return len(changes)


def expiration(config, metadata, today):
    """Return inclusive last valid date or None for evidence without a rule."""
    issue = metadata.get("issued")
    expiry = metadata.get("expires")
    issued = date.fromisoformat(issue) if issue else None
    end = date.fromisoformat(expiry) if expiry else None
    if issued and (issued > today or (end and issued > end)):
        raise ValueError("Emisión inválida")
    rule = config.get("validity")
    if rule is None:
        days = config.get("vigencia")
        if days not in (None, ""):
            rule = {"days": days}
    if rule is None:
        return end
    if rule == "printed":
        if not end:
            raise ValueError("Falta vencimiento impreso")
        return end
    if not issued or not isinstance(rule, dict) or len(rule) != 1:
        raise ValueError("Falta emisión o regla de vigencia")
    unit, count = next(iter(rule.items()))
    if type(count) is not int or count <= 0 or unit not in ("months", "days"):
        raise ValueError("Regla de vigencia indeterminada")
    if unit == "days":
        limit = issued + timedelta(days=count)
    else:
        y, m = divmod(issued.month - 1 + count, 12)
        year, month = issued.year + y, m + 1
        limit = date(year, month, min(issued.day, monthrange(year, month)[1]))
    return min(limit, end) if end else limit


def evidence_problem(config, doc, today):
    if not doc or not doc.ruta_archivo or doc.estatus != "Cargado":
        return "ausente"
    try:
        end = expiration(config, doc.metadata_json or {}, today)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return "vigencia indeterminada"
    return "vencida" if end and end < today else None


def validate_pilot_field(key, kind, entity, cfg, roles):
    fiscal = {"regfis_pf": "Fisica", "regfis_pm": "Moral"}
    if key.lower() in fiscal:
        if entity != fiscal[key.lower()] or (cfg.get("visible_if") or {}).get("field") == "persona":
            raise ValueError("Aplicar el tipo fiscal directamente, sin controlador persona")
    if key in ("transaccional_aportaciones_mensual", "transaccional_decrementos_mensual"):
        rule = cfg.get("visible_if") or {}
        names = roles.split(",") if isinstance(roles, str) else roles
        families = ("fideicomitente", "comitente", "fideicomisario")
        if not names or any(not any(role.strip().lower() == f or role.strip().lower().startswith(f+" ")
                                    for f in families) for role in names):
            raise ValueError("Roles transaccionales sin correspondencia")
        if (cfg.get("scope") != "participacion" or not roles or not cfg.get("required")
                or rule.get("field") in (None, "", "hiden") or not isinstance(rule.get("equals"), str)
                or not rule["equals"].strip()):
            raise ValueError("Falta ámbito, roles o rango superior confirmado")
    if key in ("grado_estudios", "empresa_antiguedad", "antiguedad_empresa", "antiguedad_particular"):
        if kind != "Texto":
            raise ValueError("Se requiere texto libre")
    if key in ("conyuge", "nombre_conyuge", "estado_civil_regimen") and not cfg.get("visible_if"):
        raise ValueError("Falta condición de vínculo aplicable al formulario")


def render_values(fields, values):
    from app.utils.dynamic_fields import field_is_visible
    result = {}
    for field in fields:
        key = field.llave_jinja
        if key not in values or not field_is_visible(field.configuracion_json or {}, values):
            continue
        result[key] = values[key]
        alias = {"regfis_pf": "regFis_pf", "regfis_pm": "regFis_pm"}.get(key)
        if alias:
            if alias in values:
                raise ValueError("Alias fiscal ambiguo")
            result[alias] = values[key]
    return result


def renewed_metadata(previous, previous_path, filename, dates):
    metadata = dict(previous or {})
    history = list(metadata.pop("history", []))
    history.append({**metadata, "path": previous_path})
    return {**metadata, **dates, "history": history, "nombre_original": filename}
