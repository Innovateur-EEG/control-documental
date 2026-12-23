import csv
import io
from app.utils.capture_policy import validate_pilot_field


def _options_csv(options):
    buffer = io.StringIO()
    csv.writer(buffer).writerow(options or [])
    return buffer.getvalue().rstrip("\r\n")


import streamlit as st
import json
import pandas as pd
import os
import re
import unicodedata
import uuid
from app.utils.entity_types import normalize_person_type, normalize_person_scope
from app.models.database import Usuario, Proyecto, Persona, Catalogo, Participacion, JerarquiaParticipacion, DocumentoExpediente, PlantillaFormato, PerfilParticipacion, ConfiguracionCampos, ConfiguracionEvidencia, UsuarioPersonaGestor, supabase_client
from app.utils.auth import generar_hash
from app.utils.gestor import EDIT_PERMISSION, descendant_participation_ids, effective_permission
from app.utils.dynamic_fields import SUPPORTED_FIELD_TYPES, validate_field_config
from sqlalchemy.orm.attributes import flag_modified


def _normalizar_tipo_persona_para_edicion(value):
    try:
        return normalize_person_type(value)
    except ValueError:
        return str(value or "")


def _format_fecha_actualizacion(doc) -> str:
    """Format a document update timestamp, tolerating missing records or timestamps."""
    fecha = getattr(doc, "fecha_actualizacion", None) if doc is not None else None
    return fecha.strftime("%Y-%m-%d %H:%M") if fecha is not None else "-"


def _storage_safe_filename(filename: str) -> str:
    """Create an ASCII-only storage filename while preserving its extension."""
    base, extension = os.path.splitext(os.path.basename(filename or "template"))
    normalized = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", normalized).strip("-.")
    return f"{normalized or 'template'}{extension.lower()}"


def render_admin(db, user_actual, is_super, tab_tablero, tab_config, mis_proyectos, mis_proy_ids):
    # =========================================================
    # --- TABLERO DE AVANCE ---
    # =========================================================
    with tab_tablero:
        st.subheader("Tablero de Avance Documental")
        st.write("Monitoreo en tiempo real del estado de los expedientes por proyecto.")
        
        
        
        # Recuperar todas las participaciones con sus documentos asociados
        participaciones = db.query(Participacion).all()
        
        if not participaciones:
            st.info("No hay participaciones asignadas en los proyectos.")
        else:
            datos_tablero = []
            for part in participaciones:
                # Buscar el documento principal (Paquete Unificado o Formato Unico)
                doc = db.query(DocumentoExpediente).filter(
                    DocumentoExpediente.participacion_id == part.id,
                    DocumentoExpediente.tipo_documento.in_(["Paquete Unificado", "Formato Unico"])
                ).first()
                
                estatus_doc = doc.estatus if doc else "No empezado"
                ultima_act = _format_fecha_actualizacion(doc)
                
                datos_tablero.append({
                    "Proyecto": part.proyecto.nombre,
                    "Entidad / Persona": part.persona.razon_social_nombre,
                    "Rol": part.rol,
                    "Estatus Documental": estatus_doc,
                    "Última Actualización": ultima_act
                })
            
            df_tablero = pd.DataFrame(datos_tablero)
            
            # Opciones de filtrado rápido
            col_f1, col_f2 = st.columns(2)
            filtro_proy = col_f1.selectbox("Filtrar por Proyecto", ["Todos"] + list(df_tablero["Proyecto"].unique()))
            filtro_estatus = col_f2.selectbox("Filtrar por Estatus", ["Todos"] + list(df_tablero["Estatus Documental"].unique()))
            
            # Aplicar filtros
            if filtro_proy != "Todos":
                df_tablero = df_tablero[df_tablero["Proyecto"] == filtro_proy]
            if filtro_estatus != "Todos":
                df_tablero = df_tablero[df_tablero["Estatus Documental"] == filtro_estatus]
            
            # Renderizar tabla coloreada según estatus (Opcional visual)
            def color_estatus(val):
                color = 'green' if val == 'Firmado y Cargado' else 'orange' if val in ['Generado', 'Actualizado'] else 'red' if val == 'No empezado' else 'black'
                return f'color: {color}'
         
        # ... (Código existente donde se renderiza la tabla del tablero de control) ...
            st.dataframe(df_tablero.style.map(color_estatus, subset=['Estatus Documental']), hide_index=True, use_container_width=True)

            # Receipt can only be recorded by the project's Admin (or SuperAdmin)
            # and only after the signed package has been physically sent.
            st.markdown("#### Recepción de paquetes enviados")
            paquetes_enviados = []
            for part_receipt in participaciones:
                doc_receipt = db.query(DocumentoExpediente).filter(
                    DocumentoExpediente.participacion_id == part_receipt.id,
                    DocumentoExpediente.tipo_documento == "Paquete Unificado",
                ).first()
                if not doc_receipt or doc_receipt.estatus not in ("Enviado Físicamente", "Recibido"):
                    continue
                es_responsable = is_super or any(
                    admin.id == user_actual.id for admin in part_receipt.proyecto.admins
                )
                if es_responsable:
                    paquetes_enviados.append((part_receipt, doc_receipt))

            if not paquetes_enviados:
                st.caption("No hay paquetes enviados pendientes de recepción para los proyectos que administras.")
            for part_receipt, doc_receipt in paquetes_enviados:
                col_info_recepcion, col_control_recepcion = st.columns([3, 2])
                col_info_recepcion.write(
                    f"**{part_receipt.proyecto.nombre}** — "
                    f"{part_receipt.persona.razon_social_nombre}"
                )
                estado_recepcion = col_control_recepcion.selectbox(
                    "Registrar recepción",
                    options=["Pendiente de recepción", "Recibido"],
                    index=1 if doc_receipt.estatus == "Recibido" else 0,
                    key=f"dashboard_receipt_{doc_receipt.id}",
                    disabled=doc_receipt.estatus == "Recibido",
                )
                if estado_recepcion == "Recibido" and doc_receipt.estatus == "Enviado Físicamente":
                    doc_receipt.estatus = "Recibido"
                    db.commit()
                    st.rerun()

        # Keep the status dashboard global, but expose individual details and exports
        # only when the user has effective read/write permission for that participation.
        if is_super:
            participaciones_revision = participaciones
        else:
            asignaciones_directas = list(user_actual.personas_asignadas) if user_actual else []
            direct_permissions = {
                assignment.persona_id: assignment.nivel_permiso
                for assignment in asignaciones_directas
            }
            personas_asignadas = set(direct_permissions)
            if personas_asignadas and mis_proy_ids:
                participaciones_directas = db.query(Participacion).filter(
                    Participacion.persona_id.in_(personas_asignadas),
                    Participacion.proyecto_id.in_(mis_proy_ids),
                ).all()
                raices_ids = [part.id for part in participaciones_directas]
                jerarquias = db.query(JerarquiaParticipacion).all()
                hierarchy_edges = [(rel.padre_id, rel.hijo_id) for rel in jerarquias]
                descendientes_ids = descendant_participation_ids(
                    raices_ids, hierarchy_edges
                )
                candidatos = db.query(Participacion).filter(
                    Participacion.proyecto_id.in_(mis_proy_ids),
                    Participacion.id.in_(set(raices_ids) | descendientes_ids),
                ).all()

                parents_by_child = {}
                for parent_id, child_id in hierarchy_edges:
                    parents_by_child.setdefault(child_id, []).append(parent_id)
                participation_persona_ids = {
                    part.id: part.persona_id for part in participaciones
                }
                participaciones_revision = [
                    part for part in candidatos
                    if effective_permission(
                        part.id,
                        part.persona_id,
                        direct_permissions,
                        parents_by_child,
                        participation_persona_ids,
                    ) == EDIT_PERMISSION
                ]
            else:
                participaciones_revision = []

        # --- NUEVA SECCIÓN WBS 3.4.2: REVISIÓN DE EXPEDIENTES Y DESCARGA ---
        st.divider()
        st.subheader("🔍 Revisión de Expedientes Individuales")
        st.write("Seleccione un participante para revisar y descargar sus archivos de forma segura.")
        
        part_opts = {p.id: f"[{p.proyecto.nombre}] {p.persona.razon_social_nombre} ({p.rol})" for p in participaciones_revision}
        if part_opts:
            part_sel_id = st.selectbox("Expediente a revisar:", options=list(part_opts.keys()), format_func=lambda x: part_opts[x])
            
            # Buscar todos los documentos de esa participación
            docs_part = db.query(DocumentoExpediente).filter_by(participacion_id=part_sel_id).all()
            
            if docs_part:
                for d in docs_part:
                    with st.container():
                        col_d1, col_d2 = st.columns([3, 1])
                        with col_d1:
                            st.write(f"**{d.tipo_documento}** ({d.categoria_documento}) - Estatus: `{d.estatus}`")
                        with col_d2:
                            if d.ruta_archivo:
                                if st.button("Generar Enlace de Descarga", key=f"btn_dl_sec_{d.id}"):
                                    try:
                                        # Genera URL que caduca en 60 segundos por máxima seguridad
                                        url_segura = supabase_client.storage.from_("expedientes").create_signed_url(d.ruta_archivo, 60)
                                        st.markdown(f"📥 [Clic para descargar (Expira en 60s)]({url_segura['signedURL']})", unsafe_allow_html=True)
                                    except Exception as e:
                                        st.error("Error al conectar con la bóveda segura.")
            else:
                st.info("Este participante aún no ha subido ningún documento ni generado formatos.")

        # --- NUEVA SECCIÓN: WBS 2.5.3 Exportación de Datos ---
        st.divider()
        st.subheader("Herramientas de Exportación")
        
        with st.expander("📥 Exportar Base de Datos (Para Combinar Correspondencia)"):
            st.write("Descarga un archivo plano (CSV) con toda la información capturada de los participantes (incluyendo campos dinámicos) para usarlo en Microsoft Word u otros sistemas.")
            
            if participaciones_revision:
                datos_export = []
                for part in participaciones_revision:
                    # Datos Relacionales Fijos
                    fila = {
                        "ID_Proyecto": part.proyecto.id,
                        "Proyecto": part.proyecto.nombre,
                        "ID_Persona": part.persona.id,
                        "Razón Social / Nombre": part.persona.razon_social_nombre,
                        "RFC": part.persona.rfc,
                        "Tipo Persona": part.persona.tipo,
                        "Rol en Proyecto": part.rol
                    }
                    
                    # Aplanar Datos Dinámicos (JSONB) y convertirlos en columnas
                    datos_dinamicos = part.persona.datos_json or {}
                    for key, value in datos_dinamicos.items():
                        fila[f"Variable_{key.upper()}"] = value
                        
                    datos_export.append(fila)
                
                df_export = pd.DataFrame(datos_export)
                # Convertir a CSV en memoria
                csv_data = df_export.to_csv(index=False).encode('utf-8-sig') # utf-8-sig asegura que Excel lea bien los acentos
                
                st.download_button(
                    label="Descargar Base de Datos (.csv)",
                    data=csv_data,
                    file_name=f"exportacion_control_documental_{pd.Timestamp.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                )
            else:
                st.info("No hay datos para exportar.")

    # =========================================================
    # --- GESTOR DINÁMICO DE PLANTILLAS ---
    # =========================================================
    with tab_config:
        if is_super:
            sub_proy, sub_estruc, sub_plantillas, sub_perfiles, sub_vars, sub_cats = st.tabs([
                "📁 Proyectos", "👥 Estructura y Accesos", "📄 Plantillas", "🧩 Perfiles", "📝 Variables y Evidencias", "📚 Catálogos"
            ])
        else:
            sub_proy, sub_estruc = st.tabs([
                "📁 Proyectos", "👥 Estructura y Accesos"
            ])
        
        # =========================================================
        # --- GESTIÓN DE PROYECTOS ---
        # =========================================================
        with sub_proy:
            st.subheader("Gestión de Proyectos")
            st.caption("SuperAdmin: edite celdas, agregue proyectos con el botón `+` o asigne administradores separando correos con comas. Admin: modifique únicamente el estatus entre Activo y Pausado.")
            
            proyectos_lista = db.query(Proyecto).all() if is_super else mis_proyectos
            
            datos_p = []
            for p in proyectos_lista:
                admins_str = ", ".join([a.email for a in p.admins]) if p.admins else ""
                datos_p.append({
                    "ID": p.id,
                    "Nombre": p.nombre,
                    "Estatus": p.estatus_general,
                    "Administradores": admins_str
                })
                
            df_p = pd.DataFrame(datos_p) if datos_p else pd.DataFrame(columns=["ID", "Nombre", "Estatus", "Administradores"])
            
            # Permisos de edición por columna
            if is_super:
                cols_bloqueadas = ["ID"]
                num_filas = "dynamic" # Permite agregar nuevas líneas con '+'
                opciones_estatus = ["Activo", "Pausado", "Concluido"]
            else:
                # Admin: solo puede editar la columna 'Estatus', y solo entre Activo y Pausado
                cols_bloqueadas = ["ID", "Nombre", "Administradores"]
                num_filas = "fixed"
                opciones_estatus = ["Activo", "Pausado"]
                
            df_p_edit = st.data_editor(
                df_p,
                num_rows=num_filas,
                hide_index=True,
                use_container_width=True,
                disabled=cols_bloqueadas,
                column_config={
                    "Estatus": st.column_config.SelectboxColumn("Estatus", options=opciones_estatus, required=True),
                    "Administradores": st.column_config.TextColumn("Administradores (Correos separados por coma)")
                },
                key="editor_proyectos_unificado"
            )
            
            if st.button("💾 Guardar Cambios en Proyectos", key="btn_save_proy_inline"):
                ids_procesados = set()
                
                for _, row in df_p_edit.iterrows():
                    val_id = row.get("ID")
                    nombre_p = row.get("Nombre")
                    estatus_p = row.get("Estatus")
                    admins_raw = row.get("Administradores")
                    
                    if pd.notna(nombre_p) and str(nombre_p).strip():
                        if pd.notna(val_id) and int(val_id) > 0:
                            # Modificar existente
                            proy_obj = db.query(Proyecto).filter(Proyecto.id == int(val_id)).first()
                            if proy_obj:
                                if is_super:
                                    proy_obj.nombre = str(nombre_p).strip()
                                proy_obj.estatus_general = estatus_p
                                
                                # Procesar administradores (Solo SuperAdmin)
                                if is_super and pd.notna(admins_raw):
                                    lista_correos = [c.strip().lower() for c in str(admins_raw).split(",") if c.strip()]
                                    admins_encontrados = db.query(Usuario).filter(Usuario.email.in_(lista_correos), Usuario.tipo_usuario.in_(["Admin", "SuperAdmin"])).all()
                                    proy_obj.admins = admins_encontrados
                                    
                                ids_procesados.add(proy_obj.id)
                        else:
                            # Alta en nueva línea (Solo SuperAdmin)
                            if is_super:
                                nuevo_proy = Proyecto(nombre=str(nombre_p).strip(), estatus_general=estatus_p or "Activo")
                                if pd.notna(admins_raw):
                                    lista_correos = [c.strip().lower() for c in str(admins_raw).split(",") if c.strip()]
                                    admins_encontrados = db.query(Usuario).filter(Usuario.email.in_(lista_correos), Usuario.tipo_usuario.in_(["Admin", "SuperAdmin"])).all()
                                    nuevo_proy.admins = admins_encontrados
                                db.add(nuevo_proy)
                                db.commit()
                                ids_procesados.add(nuevo_proy.id)
                                
                db.commit()
                st.success("Proyectos guardados exitosamente.")
                st.rerun()

        # =========================================================
        # --- ESTRUCTURA Y ACCESOS---
        # =========================================================
        with sub_estruc:
            st.subheader("Estructura Corporativa, Jerarquías y Accesos Web")
            st.write("Visualice el árbol jerárquico, gestione dependencias y administre permisos de acceso.")
            
            if not mis_proyectos:
                st.info("No hay proyectos disponibles.")
            else:
                proy_dict = {p.id: p.nombre for p in mis_proyectos}
                # 1. Filtro superior con opción 'Todos'
                opciones_proy = {"todos": "🌐 Todos los proyectos asignados"}
                opciones_proy.update(proy_dict)
                
                proy_sel = st.selectbox(
                    "Seleccione el Proyecto a visualizar:", 
                    options=list(opciones_proy.keys()), 
                    format_func=lambda x: opciones_proy[x], 
                    key="sel_proy_filtro"
                )
                
                proyectos_activos = mis_proyectos if proy_sel == "todos" else [p for p in mis_proyectos if p.id == proy_sel]
                roles_disponibles = [c.valor for c in db.query(Catalogo).filter_by(categoria="Rol_Participacion").all()]
                relaciones_disponibles = [c.valor for c in db.query(Catalogo).filter_by(categoria="Tipo_Relacion").all()]
                
                # 2. Construcción del Árbol (soporta 1 o N proyectos)
                filas_arbol = []
                parts_dict = {}
                
                for proy in proyectos_activos:
                    parts_proy = db.query(Participacion).filter(Participacion.proyecto_id == proy.id).all()
                    for p in parts_proy: parts_dict[p.id] = p
                    
                    jerarquias = db.query(JerarquiaParticipacion).filter(
                        JerarquiaParticipacion.padre_id.in_([p.id for p in parts_proy])
                    ).all()
                    
                    hijos_map = {}
                    hijos_ids_set = set()
                    for j in jerarquias:
                        if j.hijo_id in parts_dict:
                            hijos_map.setdefault(j.padre_id, []).append((parts_dict[j.hijo_id], j.tipo_relacion))
                            hijos_ids_set.add(j.hijo_id)
                            
                    raices = [p for p in parts_proy if p.id not in hijos_ids_set]
                    visitados = set()
                    
                    def recorrer(part, nivel=0, prefijo="", gestores_padre_dict=None):
                        if part.id in visitados: return
                        visitados.add(part.id)
                        
                        try:
                            tipo_limpio = normalize_person_type(part.persona.tipo)
                            icono = "🏢 " if tipo_limpio == "Moral" else "👤 "
                        except ValueError:
                            tipo_limpio = "Tipo inválido"
                            icono = "⚠️ "
                        indent = "    " * nivel
                        arbol_visual = f"{indent}{prefijo}{icono}{part.persona.razon_social_nombre}"
                        
                        # --- LECTURA SEGURA DE PERMISOS DESDE SQL ---
                        gestores_propios = part.persona.usuarios_asignados
                        
                        if gestores_propios:
                            gestores_actuales = {a.usuario.email: a.nivel_permiso for a in gestores_propios}
                            textos_usr = [f"{mail}*" if perm == "Solo Lectura" else mail for mail, perm in gestores_actuales.items()]
                            status_usr = ", ".join(textos_usr)
                        elif gestores_padre_dict:
                            gestores_actuales = gestores_padre_dict
                            textos_usr = [f"{mail}*" if perm == "Solo Lectura" else mail for mail, perm in gestores_actuales.items()]
                            status_usr = "↳ Hereda: " + ", ".join(textos_usr)
                        else:
                            gestores_actuales = {}
                            status_usr = "No asignado"
                        
                        filas_arbol.append({
                            "Sel": False,
                            "ID_Part": part.id,
                            "ID_Persona": part.persona.id,
                            "Proyecto": proy.nombre,
                            "Estructura / Jerarquía": arbol_visual,
                            "Tipo": tipo_limpio,
                            "RFC": part.persona.rfc or "",
                            "Rol": part.rol,
                            "Usuario y Permisos": status_usr,
                            "_nombre_puro": part.persona.razon_social_nombre,
                            "_proy_id": proy.id
                        })
                        
                        hijos = hijos_map.get(part.id, [])
                        for idx, (h_part, rel) in enumerate(hijos):
                            simbolo = "└── " if idx == len(hijos) - 1 else "├── "
                            recorrer(h_part, nivel + 1, simbolo, gestores_padre_dict=gestores_actuales)
                            
                    for r in raices: recorrer(r)
                    for p in parts_proy:
                        if p.id not in visitados: recorrer(p, nivel=0, prefijo="⚠️ ")

                # 3. Renderizar Tabla Árbol
                if filas_arbol:
                    df_arbol = pd.DataFrame(filas_arbol)
                    cols_mostrar = ["Sel", "ID_Part", "Proyecto", "Estructura / Jerarquía", "Tipo", "RFC", "Rol", "Usuario y Permisos"] if proy_sel == "todos" else ["Sel", "ID_Part", "Estructura / Jerarquía", "Tipo", "RFC", "Rol", "Usuario y Permisos"]
                    
                    df_edit = st.data_editor(
                        df_arbol[cols_mostrar],
                        hide_index=True,
                        use_container_width=True,
                        disabled=[c for c in cols_mostrar if c != "Sel"],
                        column_config={
                            "Sel": st.column_config.CheckboxColumn("Seleccionar", default=False),
                            "ID_Part": None
                        },
                        key=f"editor_arbol_{proy_sel}"
                    )
                    st.caption("*(Nota: Los usuarios marcados con un asterisco `*` tienen permisos de Solo Lectura).*")
                    
                    seleccionados = df_edit[df_edit["Sel"] == True]
                    
                    if not seleccionados.empty:
                        st.divider()
                        ids_part_sel = seleccionados["ID_Part"].tolist()
                        parts_objs_sel = [parts_dict[pid] for pid in ids_part_sel if pid in parts_dict]
                        
                        col_acc1, col_acc2 = st.columns(2)
                        
                        with col_acc1:
                            with st.expander("🔗 Gestionar Jerarquía / Dependencia", expanded=False):
                                proy_de_sel = parts_objs_sel[0].proyecto_id
                                pad_candidatos = {p.id: f"{p.persona.razon_social_nombre} ({p.rol})" for p in parts_dict.values() if p.proyecto_id == proy_de_sel and p.id not in ids_part_sel}
                                
                                if pad_candidatos:
                                    pad_id = st.selectbox("Subordinar bajo:", options=list(pad_candidatos.keys()), format_func=lambda x: pad_candidatos[x], key="pad_sub_sel")
                                    rel_tipo = st.selectbox("Tipo de relación:", options=relaciones_disponibles if relaciones_disponibles else ["Representa a", "Es socio de"], key="rel_sub_sel")
                                    
                                    if st.button("Establecer Dependencia"):
                                        for h_id in ids_part_sel:
                                            db.query(JerarquiaParticipacion).filter(JerarquiaParticipacion.hijo_id == h_id).delete()
                                            db.add(JerarquiaParticipacion(padre_id=pad_id, hijo_id=h_id, tipo_relacion=rel_tipo))
                                        db.commit()
                                        st.rerun()
                                st.write("---")
                                if st.button("❌ Quitar Dependencia (Hacer Raíz)"):
                                    for h_id in ids_part_sel:
                                        db.query(JerarquiaParticipacion).filter(JerarquiaParticipacion.hijo_id == h_id).delete()
                                    db.commit()
                                    st.rerun()
                                    
                        with col_acc2:
                            with st.expander("👤 Asignar / Modificar Acceso Web", expanded=False):
                                usuarios_ops = db.query(Usuario).all()
                                usr_map = {u.id: f"{u.email} ({u.tipo_usuario})" for u in usuarios_ops}
                                
                                u_id = st.selectbox("Seleccione Usuario:", options=list(usr_map.keys()), format_func=lambda x: usr_map[x], key="usr_vinc_sel")
                                permiso_sel = st.selectbox("Nivel de permiso (Atómico):", ["Lectura y Escritura", "Solo Lectura"], key="perm_hijas_sel")
                                sobreescribir = st.checkbox("Reemplazar gestores anteriores", value=True)
                                
                                col_btn_asig, col_btn_desv = st.columns([1, 1])
                                with col_btn_asig:
                                    if st.button("Vincular / Reasignar", key="btn_asig_usr"):
                                        for p_obj in parts_objs_sel:
                                            pers = p_obj.persona
                                            if sobreescribir:
                                                db.query(UsuarioPersonaGestor).filter_by(persona_id=pers.id).delete()
                                                
                                            asig_existente = db.query(UsuarioPersonaGestor).filter_by(usuario_id=u_id, persona_id=pers.id).first()
                                            if asig_existente:
                                                asig_existente.nivel_permiso = permiso_sel
                                            else:
                                                db.add(UsuarioPersonaGestor(usuario_id=u_id, persona_id=pers.id, nivel_permiso=permiso_sel))
                                                
                                            # Limpieza de basura JSON legacy
                                            d_json = dict(pers.datos_json or {})
                                            d_json.pop("permisos_usuarios", None)
                                            d_json.pop("permiso_hijas", None)
                                            pers.datos_json = d_json
                                            
                                        db.commit()
                                        st.success("Acceso y permisos actualizados.")
                                        st.rerun()
                                        
                                with col_btn_desv:
                                    if st.button("❌ Quitar Acceso", key="btn_desv_usr"):
                                        for p_obj in parts_objs_sel:
                                            db.query(UsuarioPersonaGestor).filter_by(
                                                usuario_id=u_id,
                                                persona_id=p_obj.persona.id,
                                            ).delete()
                                            d_json = dict(p_obj.persona.datos_json or {})
                                            d_json.pop("permisos_usuarios", None)
                                            d_json.pop("permiso_hijas", None)
                                            p_obj.persona.datos_json = d_json
                                        db.commit()
                                        st.success("Accesos desvinculados.")
                                        st.rerun()

                # 4. Formulario de Vinculación Rápida
                # Limit Admins to entities already within their assigned-project
                # scope, and exclude entities already linked to the target project.
                st.divider()
                with st.expander("➕ Vincular Persona / Entidad Existente al Proyecto", expanded=False):
                    if not roles_disponibles:
                        st.warning("No hay roles configurados en Catálogos. Agregue valores en 'Catálogos' antes de vincular personas.")
                    elif not proyectos_activos:
                        st.info("No hay proyectos disponibles para vincular personas.")
                    else:
                        proy_target = st.selectbox(
                            "Proyecto destino:",
                            options=[p.id for p in proyectos_activos],
                            format_func=lambda x: proy_dict.get(x, ""),
                            key="proy_target_vinculacion"
                        )
                        personas_ya_vinculadas = {
                            persona_id for (persona_id,) in db.query(Participacion.persona_id).filter(
                                Participacion.proyecto_id == proy_target
                            ).all()
                        }
                        consulta_personas = db.query(Persona)
                        if not is_super:
                            consulta_personas = consulta_personas.filter(
                                Persona.participaciones.any(
                                    Participacion.proyecto_id.in_(mis_proy_ids)
                                )
                            )
                        p_catalogo = consulta_personas.order_by(Persona.razon_social_nombre).all()
                        p_catalogo = [
                            persona for persona in p_catalogo
                            if persona.id not in personas_ya_vinculadas
                        ]

                        if not p_catalogo:
                            st.info("No hay entidades disponibles para vincular a este proyecto dentro de tu alcance.")
                        else:
                            perfiles_disponibles = db.query(PerfilParticipacion).order_by(PerfilParticipacion.nombre).all()
                            if not perfiles_disponibles:
                                st.warning("Cree al menos un perfil en Configuración > Perfiles antes de vincular participaciones.")
                            else:
                                perfiles_map = {profile.id: profile.nombre for profile in perfiles_disponibles}
                                with st.form("form_vinc_exist"):
                                    p_id_vinc = st.selectbox(
                                        "Persona / Entidad disponible:",
                                        options=[p.id for p in p_catalogo],
                                        format_func=lambda x: next(
                                            f"{p.razon_social_nombre} ({p.tipo})"
                                            for p in p_catalogo if p.id == x
                                        )
                                    )
                                    r_vinc = st.selectbox("Rol:", options=roles_disponibles)
                                    perfiles_vinc = st.multiselect(
                                        "Perfiles de la participación:",
                                        options=list(perfiles_map),
                                        format_func=lambda x: perfiles_map[x],
                                    )
                                    if st.form_submit_button("Vincular al Proyecto"):
                                        if not perfiles_vinc:
                                            st.error("Asigne al menos un perfil.")
                                        else:
                                            nueva_participacion = Participacion(
                                                proyecto_id=proy_target,
                                                persona_id=p_id_vinc,
                                                rol=r_vinc,
                                                perfiles=[profile for profile in perfiles_disponibles if profile.id in perfiles_vinc],
                                            )
                                            db.add(nueva_participacion)
                                            db.commit()
                                            st.rerun()

                # =================================================================
                # NUEVA SECCIÓN: CATÁLOGO DE PERSONAS (Editable con agregaciones)
                # =================================================================
                st.divider()
                st.markdown("### 👥 Catálogo Maestro de Entidades y Personas")
                
                # Use EXISTS rather than DISTINCT over Persona rows: datos_json is
                # PostgreSQL JSON, which does not support equality comparisons.
                personas_query = (
                    db.query(Persona).all()
                    if is_super
                    else db.query(Persona).filter(
                        Persona.participaciones.any(
                            Participacion.proyecto_id.in_(mis_proy_ids)
                        )
                    ).all()
                )
                
                datos_pers = []
                for p in personas_query:
                    p_parts = p.participaciones
                    proys_str = ", ".join(list(set([part.proyecto.nombre for part in p_parts])))
                    roles_str = ", ".join(list(set([part.rol for part in p_parts])))
                    
                    admins_asig = [a.usuario.email for a in p.usuarios_asignados if a.usuario.tipo_usuario in ["Admin", "SuperAdmin"]]
                    users_asig = [a.usuario.email for a in p.usuarios_asignados if a.usuario.tipo_usuario == "Usuario"]
                    
                    datos_pers.append({
                        "Sel": False,
                        "ID": p.id,
                        "Nombre o Razón Social": p.razon_social_nombre,
                        "RFC": p.rfc or "",
                        "Tipo": _normalizar_tipo_persona_para_edicion(p.tipo),
                        "Proyectos": proys_str,
                        "Roles": roles_str,
                        "Administrador": ", ".join(admins_asig) if admins_asig else "",
                        "Usuario": ", ".join(users_asig) if users_asig else ""
                    })
                    
                df_pers = pd.DataFrame(datos_pers) if datos_pers else pd.DataFrame(columns=["Sel", "ID", "Nombre o Razón Social", "RFC", "Tipo", "Proyectos", "Roles", "Administrador", "Usuario"])
                
                # Edición de catálogos
                cols_pers_readonly = ["ID", "Proyectos", "Roles", "Administrador", "Usuario"]
                df_pers_edit = st.data_editor(
                    df_pers,
                    hide_index=True,
                    use_container_width=True,
                    disabled=cols_pers_readonly,
                    column_config={
                        "Sel": st.column_config.CheckboxColumn("Seleccionar", default=False),
                        "ID": None,
                        "Tipo": st.column_config.SelectboxColumn("Tipo", options=["Moral", "Fisica"])
                    },
                    key="editor_personas_master"
                )
                
                col_pbtn1, col_pbtn2 = st.columns([1, 1])
                with col_pbtn1:
                    if st.button("💾 Guardar Cambios en Catálogo", key="btn_save_pers_cat"):
                        try:
                            for _, row in df_pers_edit.iterrows():
                                p_obj = db.query(Persona).filter(Persona.id == row["ID"]).first()
                                if p_obj:
                                    p_obj.razon_social_nombre = row["Nombre o Razón Social"]
                                    p_obj.rfc = row["RFC"]
                                    p_obj.tipo = normalize_person_type(row["Tipo"])
                            db.commit()
                        except ValueError as exc:
                            db.rollback()
                            st.error(f"No se guardaron los cambios: {exc}")
                        else:
                            st.success("Catálogo actualizado.")
                            st.rerun()
                        
                with col_pbtn2:
                    pers_sel_df = df_pers_edit[df_pers_edit["Sel"] == True]
                    if not pers_sel_df.empty:
                        if st.button("🗑️ Eliminar Entidades Seleccionadas", type="primary"):
                            for pid in pers_sel_df["ID"].tolist():
                                p_obj = db.query(Persona).filter(Persona.id == pid).first()
                                if p_obj:
                                    # Borrado en cascada manual por seguridad
                                    for part in p_obj.participaciones:
                                        db.query(DocumentoExpediente).filter(DocumentoExpediente.participacion_id == part.id).delete()
                                        db.query(JerarquiaParticipacion).filter((JerarquiaParticipacion.padre_id == part.id) | (JerarquiaParticipacion.hijo_id == part.id)).delete()
                                        db.delete(part)
                                    p_obj.usuarios_asignados = []
                                    db.delete(p_obj)
                            db.commit()
                            st.success("Entidades y sus relaciones eliminadas exitosamente.")
                            st.rerun()
                            
                with st.expander("➕ Alta Rápida en Catálogo (Sin asignar a proyecto)", expanded=False):
                    with st.form("form_alta_catalogo_puro"):
                        c_t1, c_t2 = st.columns(2)
                        t_p = c_t1.selectbox("Tipo", ["Moral", "Fisica"])
                        r_p = c_t2.text_input("RFC (Opcional)")
                        nom_p = st.text_input("Nombre o Razón Social")
                        if st.form_submit_button("Agregar al Catálogo Maestro") and nom_p:
                            db.add(Persona(tipo=normalize_person_type(t_p), rfc=r_p, razon_social_nombre=nom_p))
                            db.commit()
                            st.rerun()

                if is_super:
                    # =================================================================
                    # NUEVA SECCIÓN: DIRECTORIO DE USUARIOS (Editable)
                    # =================================================================
                    st.divider()
                    st.markdown("### 🔑 Directorio de Usuarios y Accesos")
                    st.write("Agregue nuevos usuarios en una fila vacía con el botón `+`, edite los existentes o seleccione casillas para eliminar / restablecer contraseña.")
                    
                    usuarios_lista = db.query(Usuario).order_by(Usuario.email).all()
                    datos_usr = []
                    for u in usuarios_lista:
                        estatus_pwd = "⚠️ Temporal" if u.debe_cambiar_password == 1 else "✅ Activa"
                        datos_usr.append({
                            "Sel": False,
                            "ID": u.id,
                            "Nombre": u.nombre or "",
                            "Correo": u.email,
                            "Teléfono": u.telefono or "",
                            "Estatus Contraseña": estatus_pwd,
                            "Rol": u.tipo_usuario
                        })
                        
                    df_usr = pd.DataFrame(datos_usr) if datos_usr else pd.DataFrame(columns=["Sel", "ID", "Nombre", "Correo", "Teléfono", "Estatus Contraseña", "Rol"])
                    
                    # Para permitir inline-creation, el correo no debe estar en la lista de bloqueados
                    cols_usr_readonly = ["ID", "Estatus Contraseña"]
                    if not is_super:
                        cols_usr_readonly.append("Rol")
                        
                    df_usr_edit = st.data_editor(
                        df_usr,
                        num_rows="dynamic", # Habilita agregar filas con '+'
                        hide_index=True,
                        use_container_width=True,
                        disabled=cols_usr_readonly,
                        column_config={
                            "Sel": st.column_config.CheckboxColumn("Seleccionar", default=False),
                            "ID": None,
                            "Nombre": st.column_config.TextColumn("Nombre del responsable"),
                            "Correo": st.column_config.TextColumn("Correo (Editable)", required=True),
                            "Rol": st.column_config.SelectboxColumn("Rol", options=["Usuario", "Admin", "SuperAdmin"], default="Usuario")
                        },
                        key="editor_usuarios_dir"
                    )
                    
                    col_ubtn1, col_ubtn2 = st.columns([1, 1])
                    with col_ubtn1:
                        if st.button("💾 Guardar Cambios en Usuarios", key="btn_save_usrs"):
                            for _, row in df_usr_edit.iterrows():
                                val_id = row.get("ID")
                                correo_u = str(row.get("Correo")).strip().lower()
                                nombre_raw = row.get("Nombre")
                                nombre_u = "" if pd.isna(nombre_raw) else str(nombre_raw).strip()
                                tel_u = row.get("Teléfono")
                                rol_u = row.get("Rol") if pd.notna(row.get("Rol")) else "Usuario"
                                
                                if correo_u and correo_u != "nan":
                                    if pd.notna(val_id) and str(val_id).strip() != "":
                                        # --- ACTUALIZAR EXISTENTE ---
                                        u_obj = db.query(Usuario).filter(Usuario.id == int(val_id)).first()
                                        if u_obj:
                                            # Actualizar correo solo si no choca con otro existente
                                            if u_obj.email != correo_u:
                                                if not db.query(Usuario).filter(Usuario.email == correo_u).first():
                                                    u_obj.email = correo_u
                                            u_obj.nombre = nombre_u or None
                                            u_obj.telefono = tel_u
                                            if is_super:
                                                u_obj.tipo_usuario = rol_u
                                    else:
                                        # --- CREAR NUEVO (Inline) ---
                                        if not db.query(Usuario).filter(Usuario.email == correo_u).first():
                                            nuevo_u = Usuario(
                                                email=correo_u,
                                                nombre=nombre_u or None,
                                                telefono=tel_u,
                                                password_hash=generar_hash("Temporal123!"),
                                                tipo_usuario=rol_u if is_super else "Usuario",
                                                debe_cambiar_password=1
                                            )
                                            db.add(nuevo_u)
                            db.commit()
                            st.success("Usuarios actualizados exitosamente.")
                            st.rerun()
                            
                    with col_ubtn2:
                        usrs_sel_df = df_usr_edit[df_usr_edit["Sel"] == True]
                        if not usrs_sel_df.empty:
                            if st.button("🗑️ Eliminar Usuarios Seleccionados", type="primary"):
                                for uid in usrs_sel_df["ID"].tolist():
                                    if pd.notna(uid):
                                        u_obj = db.query(Usuario).filter(Usuario.id == int(uid)).first()
                                        if u_obj:
                                            if u_obj.id == st.session_state['usuario_id']:
                                                st.error("No puedes eliminar tu propia sesión activa.")
                                                continue
                                                
                                            u_obj.proyectos_admin = []
                                            # Eliminamos las asignaciones de forma segura
                                            db.query(UsuarioPersonaGestor).filter_by(usuario_id=u_obj.id).delete()
                                            db.delete(u_obj)
                                db.commit()
                                st.success("Usuarios eliminados del sistema.")
                                st.rerun()
                                
                    # Reset Masivo de Contraseñas
                    if not usrs_sel_df.empty:
                        with st.expander(f"🔑 Restablecer Contraseña ({len(usrs_sel_df)} usuarios seleccionados)", expanded=True):
                            st.warning("Se sobrescribirá la contraseña actual. No olvide notificar a los usuarios.")
                            nueva_pwd_temp = st.text_input("Nueva contraseña temporal:", value="Temporal123!")
                            if st.button("Confirmar Restablecimiento Masivo", key="btn_reset_masivo_usr"):
                                for uid in usrs_sel_df["ID"].tolist():
                                    if pd.notna(uid):
                                        u_obj = db.query(Usuario).filter(Usuario.id == int(uid)).first()
                                        if u_obj:
                                            u_obj.password_hash = generar_hash(nueva_pwd_temp)
                                            u_obj.debe_cambiar_password = 1
                                db.commit()
                                st.success("Contraseñas actualizadas.")
                                st.rerun()
            
    
        if is_super:
            # =========================================================
            # -- PLANTILLAS --
            # =========================================================
            with sub_plantillas:
            
                st.subheader("Gestor Dinámico de Plantillas")
                st.write("Configure los documentos individuales (Word/Excel), a quiénes aplican y dónde deben firmar.")
                
                
                roles_disponibles = [c.valor for c in db.query(Catalogo).filter_by(categoria="Rol_Participacion").all()]
                
                with st.expander("➕ Subir y Crear Nueva Plantilla"):
                    with st.form("form_nueva_plantilla"):
                        nombre_tpl = st.text_input("Nombre del Formato (Ej. Declaración de Entidad)")
                        roles_sel = st.multiselect("Este formato aplica para los Roles:", options=roles_disponibles)
                        
                        # Carga del archivo físico
                        archivo_tpl = st.file_uploader("Subir Archivo de Plantilla (.docx, .xlsx)", type=["docx", "xlsx"])
                        
                        col_p1, col_p2 = st.columns(2)
                        paginas_tot = col_p1.number_input("Páginas Totales del Formato", min_value=1, step=1)
                        rubricar = col_p2.selectbox("¿Rubricar todas las páginas?", ["✅ Sí", "❌ No"])
                        
                        if st.form_submit_button("Subir y Crear Plantilla"):
                            if nombre_tpl and roles_sel and archivo_tpl:
                                # 1. Guardar el archivo físicamente EN SUPABASE STORAGE
                                nombre_storage = _storage_safe_filename(archivo_tpl.name)
                                ruta_guardado = f"templates/{uuid.uuid4().hex[:8]}-{nombre_storage}"
                                try:
                                    supabase_client.storage.from_("expedientes").upload(
                                        file=archivo_tpl.getvalue(),
                                        path=ruta_guardado,
                                        file_options={"content-type": archivo_tpl.type, "x-upsert": "true"}
                                    )
                                except Exception as e:
                                    st.error(f"Error subiendo archivo a la nube: {e}")
                                    st.stop()
                                    
                                # 2. Registrar en la base de datos            
                                nueva_tpl = PlantillaFormato(
                                    nombre=nombre_tpl,
                                    roles_aplica=roles_sel,
                                    paginas_totales=paginas_tot,
                                    rubricar_todas=rubricar,
                                    firmas_json=[],
                                    ruta_plantilla_word=ruta_guardado
                                )
                                db.add(nueva_tpl)
                                db.commit()
                                st.success("Plantilla creada exitosamente. Configura las firmas abajo.")
                                st.rerun()
                            else:
                                st.error("El nombre, los roles y el archivo son obligatorios.")
                                
                # Template properties are edited once per document; signature assignments are separate rows.
                plantillas = db.query(PlantillaFormato).order_by(PlantillaFormato.id).all()
                if plantillas:
                    st.write("**Configuración de plantillas:**")
                    st.caption("Edite nombre, roles aplicables y páginas totales una sola vez por documento.")
                    etiqueta_original = {f"{tpl.id} — {tpl.nombre}": tpl for tpl in plantillas}
                    df_plantillas = pd.DataFrame([
                        {
                            "ID": tpl.id,
                            "Nombre": tpl.nombre,
                            "Roles (coma)": ", ".join(tpl.roles_aplica or []),
                            "Páginas totales": tpl.paginas_totales,
                        }
                        for tpl in plantillas
                    ], columns=["ID", "Nombre", "Roles (coma)", "Páginas totales"])
                    df_plantillas_editado = st.data_editor(
                        df_plantillas,
                        hide_index=True,
                        use_container_width=True,
                        key="editor_propiedades_plantillas",
                        disabled=["ID"],
                        column_config={
                            "ID": st.column_config.NumberColumn("ID", disabled=True),
                            "Nombre": st.column_config.TextColumn("Nombre", required=True),
                            "Roles (coma)": st.column_config.TextColumn("Roles aplicables (separados por coma)", required=True),
                            "Páginas totales": st.column_config.NumberColumn("Páginas totales", min_value=1, step=1, required=True),
                        },
                    )

                    st.write("**Firmas por documento:**")
                    st.caption("Cada fila representa una firma. Agregue o elimine filas aquí; eliminar todas las filas de un documento elimina todas sus firmas.")
                    filas_firmas = []
                    for tpl in plantillas:
                        for firma in (tpl.firmas_json or []):
                            filas_firmas.append({
                                "Documento": f"{tpl.id} — {tpl.nombre}",
                                "Página firma": firma.get("pag_formato"),
                                "Tipo de firma": firma.get("tipo_firma"),
                            })
                    df_firmas = pd.DataFrame(filas_firmas, columns=[
                        "Documento", "Página firma", "Tipo de firma"
                    ])
                    df_firmas_editado = st.data_editor(
                        df_firmas,
                        num_rows="dynamic",
                        hide_index=True,
                        use_container_width=True,
                        key="editor_firmas_por_documento",
                        column_config={
                            "Documento": st.column_config.SelectboxColumn(
                                "Documento", options=list(etiqueta_original), required=True
                            ),
                            "Página firma": st.column_config.NumberColumn(
                                "Página firma", min_value=1, step=1, required=True
                            ),
                            "Tipo de firma": st.column_config.SelectboxColumn(
                                "Tipo de firma",
                                options=["Firma Simple", "Nombre y Firma", "Nombre, Firma y Huella", "Solo Rúbrica"],
                                required=True,
                            ),
                        },
                    )

                    if st.button("💾 Guardar configuración de firmas", key="guardar_firmas_tabla"):
                        try:
                            propiedades = {}
                            nombres_vistos = set()
                            for _, fila in df_plantillas_editado.iterrows():
                                tpl_id = int(fila["ID"])
                                nombre = str(fila.get("Nombre") or "").strip()
                                if not nombre:
                                    raise ValueError("El nombre del documento es obligatorio.")
                                if nombre.casefold() in nombres_vistos:
                                    raise ValueError(f"El nombre de plantilla '{nombre}' está duplicado.")
                                nombres_vistos.add(nombre.casefold())
                                roles_raw = fila.get("Roles (coma)")
                                roles = [
                                    rol.strip() for rol in str(roles_raw or "").split(",") if rol.strip()
                                ]
                                paginas_raw = fila.get("Páginas totales")
                                if pd.isna(paginas_raw) or int(paginas_raw) < 1:
                                    raise ValueError(f"El documento '{nombre}' debe tener al menos una página.")
                                propiedades[tpl_id] = {
                                    "nombre": nombre,
                                    "roles": roles,
                                    "paginas": int(paginas_raw),
                                }

                            firmas_por_tpl = {tpl.id: [] for tpl in plantillas}
                            for _, fila in df_firmas_editado.iterrows():
                                etiqueta = fila.get("Documento")
                                tpl = etiqueta_original.get(etiqueta)
                                if tpl is None:
                                    raise ValueError("Seleccione un documento válido para cada firma.")
                                pagina_raw = fila.get("Página firma")
                                tipo_raw = fila.get("Tipo de firma")
                                if pd.isna(pagina_raw) or pd.isna(tipo_raw) or not str(tipo_raw).strip():
                                    raise ValueError(f"Complete la página y el tipo de firma para '{tpl.nombre}'.")
                                pagina = int(pagina_raw)
                                paginas_doc = propiedades[tpl.id]["paginas"]
                                if pagina < 1 or pagina > paginas_doc:
                                    raise ValueError(
                                        f"La página de firma de '{propiedades[tpl.id]['nombre']}' debe estar entre 1 y {paginas_doc}."
                                    )
                                firmas_por_tpl[tpl.id].append({
                                    "pag_formato": pagina,
                                    "tipo_firma": str(tipo_raw),
                                })

                            for tpl in plantillas:
                                props = propiedades[tpl.id]
                                tpl.nombre = props["nombre"]
                                tpl.roles_aplica = props["roles"]
                                tpl.paginas_totales = props["paginas"]
                                # Every template is written, including empty lists, so removing all rows clears signatures.
                                tpl.firmas_json = firmas_por_tpl[tpl.id]
                            db.commit()
                            st.success("Configuración de plantillas y firmas guardada.")
                            st.rerun()
                        except (ValueError, TypeError, KeyError) as exc:
                            db.rollback()
                            st.error(str(exc))

                    col_delete, _ = st.columns([2, 5])
                    with col_delete:
                        plantilla_eliminar = st.selectbox(
                            "Plantilla para eliminar",
                            options=list(etiqueta_original),
                            key="plantilla_firmas_eliminar",
                        )
                        if st.button("🗑️ Eliminar plantilla seleccionada", key="eliminar_plantilla_firmas"):
                            db.delete(etiqueta_original[plantilla_eliminar])
                            db.commit()
                            st.success("Plantilla eliminada.")
                            st.rerun()

            # --- PERFILES DE PARTICIPACIÓN: CONFIGURACIÓN SUPERADMIN ---
            # =========================================================
            with sub_perfiles:
                st.subheader("Perfiles de participación")
                st.caption("Asigne a cada perfil sus documentos y secciones del formulario.")
                plantillas_perfil = db.query(PlantillaFormato).order_by(PlantillaFormato.id).all()
                opciones_plantillas_perfil = {tpl.id: f"{tpl.nombre} (#{tpl.id})" for tpl in plantillas_perfil}
                secciones_perfil = sorted({
                    str((campo.configuracion_json or {}).get("section") or "General").strip() or "General"
                    for campo in db.query(ConfiguracionCampos).all()
                })

                with st.expander("➕ Crear perfil", expanded=False):
                    with st.form("form_nuevo_perfil_participacion"):
                        nombre_perfil_nuevo = st.text_input("Nombre del perfil")
                        plantillas_perfil_nuevo = st.multiselect(
                            "Documentos asociados",
                            options=list(opciones_plantillas_perfil),
                            format_func=lambda value: opciones_plantillas_perfil[value],
                        )
                        secciones_perfil_nuevo = st.multiselect(
                            "Secciones visibles del formulario",
                            options=secciones_perfil,
                        )
                        if st.form_submit_button("Crear perfil"):
                            if not nombre_perfil_nuevo.strip():
                                st.error("El nombre del perfil es obligatorio.")
                            elif db.query(PerfilParticipacion).filter(
                                PerfilParticipacion.nombre == nombre_perfil_nuevo.strip()
                            ).first():
                                st.error("Ya existe un perfil con ese nombre.")
                            else:
                                perfil_nuevo = PerfilParticipacion(
                                    nombre=nombre_perfil_nuevo.strip(),
                                    secciones_json=secciones_perfil_nuevo,
                                    plantillas=[tpl for tpl in plantillas_perfil if tpl.id in plantillas_perfil_nuevo],
                                )
                                db.add(perfil_nuevo)
                                db.commit()
                                st.success("Perfil creado.")
                                st.rerun()

                perfiles_configurados = db.query(PerfilParticipacion).order_by(PerfilParticipacion.nombre).all()
                if not perfiles_configurados:
                    st.info("Aún no hay perfiles configurados.")
                for perfil in perfiles_configurados:
                    with st.expander(perfil.nombre, expanded=False):
                        with st.form(f"form_editar_perfil_{perfil.id}"):
                            nombre_perfil = st.text_input("Nombre", value=perfil.nombre)
                            plantillas_actuales = [tpl.id for tpl in perfil.plantillas]
                            plantillas_perfil_edit = st.multiselect(
                                "Documentos asociados",
                                options=list(opciones_plantillas_perfil),
                                default=plantillas_actuales,
                                format_func=lambda value: opciones_plantillas_perfil[value],
                            )
                            secciones_perfil_edit = st.multiselect(
                                "Secciones visibles del formulario",
                                options=secciones_perfil,
                                default=[section for section in (perfil.secciones_json or []) if section in secciones_perfil],
                            )
                            if st.form_submit_button("Guardar perfil"):
                                nombre_limpio = nombre_perfil.strip()
                                duplicado = db.query(PerfilParticipacion).filter(
                                    PerfilParticipacion.nombre == nombre_limpio,
                                    PerfilParticipacion.id != perfil.id,
                                ).first()
                                if not nombre_limpio:
                                    st.error("El nombre del perfil es obligatorio.")
                                elif duplicado:
                                    st.error("Ya existe otro perfil con ese nombre.")
                                else:
                                    perfil.nombre = nombre_limpio
                                    perfil.secciones_json = secciones_perfil_edit
                                    perfil.plantillas = [tpl for tpl in plantillas_perfil if tpl.id in plantillas_perfil_edit]
                                    db.commit()
                                    st.success("Perfil actualizado.")
                                    st.rerun()

            # --- VARIABLES Y EVIDENCIAS: TABLAS CRUD ---
            # =========================================================
            with sub_vars:
                st.subheader("Variables y evidencias")
                st.caption("Edite los valores directamente en las tablas. Use + para agregar filas; elimine filas desde el editor. Los cambios se aplican al guardar.")

                roles_disponibles = [
                    c.valor for c in db.query(Catalogo)
                    .filter_by(categoria="Rol_Participacion").all()
                ]
                tipos_persona = ["Ambas", "Fisica", "Moral"]
                tipos_campo = list(SUPPORTED_FIELD_TYPES)
                reglas_validacion = ["ninguna", "max_90_dias", "vigente_futuro"]

                # --- Campos / variables ---
                st.markdown("### Variables del formulario")
                campos_registrados = db.query(ConfiguracionCampos).order_by(
                    ConfiguracionCampos.id
                ).all()
                df_campos = pd.DataFrame([
                    {
                        "ID": c.id,
                        "Nombre": c.nombre_mostrar,
                        "Variable Jinja": c.llave_jinja,
                        "Tipo": c.tipo_input,
                        "Opciones (coma)": _options_csv(c.opciones_json),
                        "Tipo persona": c.tipo_persona,
                        "Roles (coma)": ", ".join(c.roles_aplica or []),
                        "Validación": c.regla_validacion or "ninguna",
                        "Configuración JSON": json.dumps(
                            c.configuracion_json or {}, ensure_ascii=False
                        ),
                    }
                    for c in campos_registrados
                ], columns=[
                    "ID", "Nombre", "Variable Jinja", "Tipo", "Opciones (coma)",
                    "Tipo persona", "Roles (coma)", "Validación", "Configuración JSON"
                ])

                df_campos_editado = st.data_editor(
                    df_campos,
                    num_rows="dynamic",
                    hide_index=True,
                    use_container_width=True,
                    key="variables_crud_editor",
                    disabled=["ID"],
                    column_config={
                        "ID": st.column_config.NumberColumn("ID", disabled=True),
                        "Nombre": st.column_config.TextColumn("Nombre", required=True),
                        "Variable Jinja": st.column_config.TextColumn("Variable Jinja", required=True),
                        "Tipo": st.column_config.SelectboxColumn(
                            "Tipo", options=tipos_campo, required=True
                        ),
                        "Tipo persona": st.column_config.SelectboxColumn(
                            "Tipo persona", options=tipos_persona, required=True
                        ),
                        "Validación": st.column_config.SelectboxColumn(
                            "Validación", options=reglas_validacion
                        ),
                        "Configuración JSON": st.column_config.TextColumn(
                            "Configuración JSON", width="large"
                        ),
                    },
                )
                if st.button("Guardar cambios de variables", key="guardar_variables_crud"):
                    try:
                        rows = df_campos_editado.to_dict("records")
                        existentes = {c.id: c for c in campos_registrados}
                        ids_presentes = set()
                        cambios = []
                        for numero_fila, row in enumerate(rows, start=1):
                            nombre = str(row.get("Nombre") or "").strip()
                            llave = str(row.get("Variable Jinja") or "").strip().replace(" ", "_")
                            tipo = str(row.get("Tipo") or "").strip()
                            tipo_persona = str(row.get("Tipo persona") or "").strip()
                            try:
                                tipo_persona = normalize_person_scope(tipo_persona)
                            except ValueError:
                                pass
                            opciones_txt = str(row.get("Opciones (coma)") or "").strip()
                            roles_txt = str(row.get("Roles (coma)") or "").strip()
                            regla = str(row.get("Validación") or "ninguna").strip()
                            config_txt = str(row.get("Configuración JSON") or "{}").strip() or "{}"
                            id_val = row.get("ID")
                            id_registro = None if pd.isna(id_val) else int(id_val)

                            fila_vacia = not any([
                                nombre, llave, opciones_txt, roles_txt,
                                config_txt not in ("{}", "nan", "None"),
                            ]) and not id_registro
                            if fila_vacia:
                                continue
                            if not nombre or not llave:
                                raise ValueError(f"Fila {numero_fila}: Nombre y Variable Jinja son obligatorios.")
                            if tipo not in tipos_campo:
                                raise ValueError(f"Fila {numero_fila}: Tipo de campo no válido.")
                            if tipo_persona not in tipos_persona:
                                raise ValueError(f"Fila {numero_fila}: Tipo persona no válido.")
                            if regla not in reglas_validacion:
                                raise ValueError(f"Fila {numero_fila}: Regla de validación no válida.")
                            try:
                                config_json = json.loads(config_txt)
                            except json.JSONDecodeError as exc:
                                raise ValueError(f"Fila {numero_fila}: Configuración JSON inválida ({exc.msg}).")
                            if not isinstance(config_json, dict):
                                raise ValueError(f"Fila {numero_fila}: Configuración JSON debe ser un objeto.")
                            try:
                                validate_field_config(tipo, config_json)
                                validate_pilot_field(llave, tipo, tipo_persona, config_json, roles_txt)
                                parsed_options = next(csv.reader([opciones_txt], skipinitialspace=True, strict=True), [])
                            except ValueError as exc:
                                raise ValueError(
                                    f"Fila {numero_fila}: Configuración de campo inválida ({exc})."
                                ) from exc
                            if id_registro is not None and id_registro not in existentes:
                                raise ValueError(f"Fila {numero_fila}: ID de registro desconocido.")
                            if id_registro is not None:
                                ids_presentes.add(id_registro)
                            cambios.append({
                                "id": id_registro,
                                "nombre": nombre,
                                "llave": llave,
                                "tipo": tipo,
                                "opciones": [v for v in parsed_options if v.strip()],
                                "tipo_persona": tipo_persona,
                                "roles": [v.strip() for v in roles_txt.split(",") if v.strip()],
                                "regla": regla,
                                "config": config_json,
                            })

                        llaves = [item["llave"] for item in cambios]
                        if len(llaves) != len(set(llaves)):
                            raise ValueError("Cada Variable Jinja debe ser única.")
                        for item in cambios:
                            registro = existentes.get(item["id"]) if item["id"] is not None else ConfiguracionCampos()
                            registro.nombre_mostrar = item["nombre"]
                            registro.llave_jinja = item["llave"]
                            registro.tipo_input = item["tipo"]
                            registro.opciones_json = item["opciones"]
                            registro.tipo_persona = item["tipo_persona"]
                            registro.roles_aplica = item["roles"]
                            registro.regla_validacion = item["regla"]
                            registro.configuracion_json = item["config"]
                            if item["id"] is None:
                                db.add(registro)
                        for registro_id, registro in existentes.items():
                            if registro_id not in ids_presentes:
                                db.delete(registro)
                        db.commit()
                        st.success("Variables guardadas.")
                        st.rerun()
                    except (ValueError, TypeError) as exc:
                        db.rollback()
                        st.error(str(exc))
                    except Exception as exc:
                        db.rollback()
                        st.error(f"No se pudieron guardar las variables: {exc}")

                st.caption("Opciones y roles se capturan separados por comas. La configuración JSON puede dejarse como {} si no se requieren reglas adicionales.")

                # --- Evidencias ---
                st.markdown("### Evidencias adjuntas")
                evidencias_registradas = db.query(ConfiguracionEvidencia).order_by(
                    ConfiguracionEvidencia.id
                ).all()
                df_evidencias = pd.DataFrame([
                    {
                        "ID": e.id,
                        "Nombre de evidencia": e.nombre_evidencia,
                        "Tipo persona": e.tipo_persona,
                        "Roles (coma)": ", ".join(e.roles_aplica or []),
                        "Configuración JSON": json.dumps(
                            e.configuracion_json or {}, ensure_ascii=False
                        ),
                    }
                    for e in evidencias_registradas
                ], columns=[
                    "ID", "Nombre de evidencia", "Tipo persona", "Roles (coma)",
                    "Configuración JSON"
                ])

                df_evidencias_editado = st.data_editor(
                    df_evidencias,
                    num_rows="dynamic",
                    hide_index=True,
                    use_container_width=True,
                    key="evidencias_crud_editor",
                    disabled=["ID"],
                    column_config={
                        "ID": st.column_config.NumberColumn("ID", disabled=True),
                        "Nombre de evidencia": st.column_config.TextColumn(
                            "Nombre de evidencia", required=True
                        ),
                        "Tipo persona": st.column_config.SelectboxColumn(
                            "Tipo persona", options=tipos_persona, required=True
                        ),
                        "Configuración JSON": st.column_config.TextColumn(
                            "Configuración JSON", width="large"
                        ),
                    },
                )
                if st.button("Guardar cambios de evidencias", key="guardar_evidencias_crud"):
                    try:
                        rows = df_evidencias_editado.to_dict("records")
                        existentes = {e.id: e for e in evidencias_registradas}
                        ids_presentes = set()
                        cambios = []
                        for numero_fila, row in enumerate(rows, start=1):
                            nombre = str(row.get("Nombre de evidencia") or "").strip()
                            tipo_persona = str(row.get("Tipo persona") or "").strip()
                            try:
                                tipo_persona = normalize_person_scope(tipo_persona)
                            except ValueError:
                                pass
                            roles_txt = str(row.get("Roles (coma)") or "").strip()
                            config_txt = str(row.get("Configuración JSON") or "{}").strip() or "{}"
                            id_val = row.get("ID")
                            id_registro = None if pd.isna(id_val) else int(id_val)
                            if not nombre and not roles_txt and config_txt in ("{}", "nan", "None") and not id_registro:
                                continue
                            if not nombre:
                                raise ValueError(f"Fila {numero_fila}: el nombre de evidencia es obligatorio.")
                            if tipo_persona not in tipos_persona:
                                raise ValueError(f"Fila {numero_fila}: Tipo persona no válido.")
                            if id_registro is not None and id_registro not in existentes:
                                raise ValueError(f"Fila {numero_fila}: ID de evidencia desconocido.")
                            try:
                                config_json = json.loads(config_txt)
                            except json.JSONDecodeError as exc:
                                raise ValueError(f"Fila {numero_fila}: Configuración JSON inválida ({exc.msg}).")
                            if not isinstance(config_json, dict):
                                raise ValueError(f"Fila {numero_fila}: Configuración JSON debe ser un objeto.")
                            if "vigencia" in config_json and not isinstance(config_json["vigencia"], (str, int, float, type(None))):
                                raise ValueError(f"Fila {numero_fila}: 'vigencia' debe ser texto, número o null.")
                            if id_registro is not None:
                                ids_presentes.add(id_registro)
                            cambios.append({
                                "id": id_registro,
                                "nombre": nombre,
                                "tipo_persona": tipo_persona,
                                "roles": [v.strip() for v in roles_txt.split(",") if v.strip()],
                                "config": config_json,
                            })
                        nombres = [item["nombre"].casefold() for item in cambios]
                        if len(nombres) != len(set(nombres)):
                            raise ValueError("Cada nombre de evidencia debe ser único.")

                        # Evidence documents are associated by document name, not by a foreign key.
                        # Block renames/deletions that would make existing uploads disappear from the UI.
                        for registro_id, registro in existentes.items():
                            item_actualizado = next(
                                (item for item in cambios if item["id"] == registro_id), None
                            )
                            nombre_nuevo = item_actualizado["nombre"] if item_actualizado else None
                            if nombre_nuevo != registro.nombre_evidencia:
                                evidencia_en_uso = db.query(DocumentoExpediente).filter_by(
                                    categoria_documento="Evidencia_Adjunta",
                                    tipo_documento=registro.nombre_evidencia,
                                ).first()
                                if evidencia_en_uso:
                                    raise ValueError(
                                        f"No se puede renombrar o eliminar '{registro.nombre_evidencia}' "
                                        "porque ya tiene archivos registrados. Mantenga el nombre actual "
                                        "para conservar la trazabilidad de esos archivos."
                                    )

                        for item in cambios:
                            registro = existentes.get(item["id"]) if item["id"] is not None else ConfiguracionEvidencia()
                            registro.nombre_evidencia = item["nombre"]
                            registro.tipo_persona = item["tipo_persona"]
                            registro.roles_aplica = item["roles"]
                            registro.configuracion_json = item["config"]
                            if item["id"] is None:
                                db.add(registro)
                        for registro_id, registro in existentes.items():
                            if registro_id not in ids_presentes:
                                db.delete(registro)
                        db.commit()
                        st.success("Evidencias guardadas.")
                        st.rerun()
                    except (ValueError, TypeError) as exc:
                        db.rollback()
                        st.error(str(exc))
                    except Exception as exc:
                        db.rollback()
                        st.error(f"No se pudieron guardar las evidencias: {exc}")

            # =========================================================
            # --- VARIABLES DE SISTEMA ---
            # =========================================================
            with sub_cats: 
                st.subheader("Configuración de Catálogos del Sistema")
                st.write("Edite directamente los valores, use el botón `+` en la tabla para agregar nuevos, o seleccione filas y presione Supr/Delete para eliminarlas.")
                
                
                catalogos = db.query(Catalogo).all()
                
                df_cat = pd.DataFrame([{"ID": c.id, "Categoría": c.categoria, "Valor": c.valor} for c in catalogos]) if catalogos else pd.DataFrame(columns=["ID", "Categoría", "Valor"])
                
                df_cat_edit = st.data_editor(
                    df_cat,
                    num_rows="dynamic",
                    hide_index=True,
                    use_container_width=True,
                    disabled=["ID"],
                    column_config={
                        "Categoría": st.column_config.SelectboxColumn("Categoría", options=["Rol_Participacion", "Tipo_Relacion"], required=True),
                        "Valor": st.column_config.TextColumn("Valor del Catálogo", required=True)
                    },
                    key="editor_catalogos_dinamico"
                )
                
                if st.button("💾 Guardar Cambios en Catálogos"):
                    # Identificar IDs presentes en la tabla editada
                    ids_mantenidos = set()
                    
                    for _, row in df_cat_edit.iterrows():
                        val_id = row.get("ID")
                        cat_nombre = row.get("Categoría")
                        cat_val = row.get("Valor")
                        
                        if pd.notna(cat_nombre) and pd.notna(cat_val) and str(cat_val).strip():
                            if pd.notna(val_id) and int(val_id) > 0:
                                # Registro existente: Actualizar
                                c_obj = db.query(Catalogo).filter(Catalogo.id == int(val_id)).first()
                                if c_obj:
                                    c_obj.categoria = cat_nombre
                                    c_obj.valor = str(cat_val).strip()
                                    ids_mantenidos.add(c_obj.id)
                            else:
                                # Registro nuevo (agregado con el botón +)
                                nuevo_c = Catalogo(categoria=cat_nombre, valor=str(cat_val).strip())
                                db.add(nuevo_c)
                                db.commit()
                                ids_mantenidos.add(nuevo_c.id)
                                
                    # Eliminar los que se borraron de la tabla visual
                    for c in catalogos:
                        if c.id not in ids_mantenidos:
                            db.delete(c)
                            
                    db.commit()
                    st.success("Catálogos actualizados correctamente.")
                    st.rerun()