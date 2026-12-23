# Piloto de conciliación y alta de plantillas · PR #25

## Qué se implementó

El manifiesto 1.1 admite en JSON `scope` (persona, participacion, relacion, proyecto, documento, sistema), `alias_of` (llave canónica explícita), `profiles` (candidatos, no autorización) y `relation_selector` (define qué relación representa el dato). Reporta reuso, alta o cambio propuestos, conflictos y desconocidos. Valida estructura de roles, perfiles, etiquetas de sección/pestaña, reglas conocidas y referencias/ciclos del grafo propuesto. Los problemas de diccionario aparecen aun cuando la llave no esté en los marcadores del lote. El CSV sigue admitido para snapshots simples; usar JSON para perfiles. Los alias no modifican plantillas ni se ejecutan. Colisiones con nombre/rfc no se corrigen solas. No se escribe en la app, BD o almacenamiento.

El contrato sintético en memoria distingue cuenta de acceso (gestor, lector, externo), Persona PF/PM y su Participación. Comprueba reutilización de PF, porcentajes distintos por intervención, miembro de comité solo para su rol/perfil, poder ligado a relación PF→PM y rechazos de accesos no asignados. Documento y evidencia son tokens, no archivos subidos. No son pruebas de autenticación, de interfaz ni de persistencia real.

## Modelo y experiencia administrativa propuestos, no activados

Reutilizar ConfiguracionCampos para llave, etiqueta, tipo, opciones y alcance PF/PM/rol. Reutilizar configuracion_json para orden, sección, ayuda, restricciones de widget, required, visible_if y options_map. Definir aparte el ámbito durable y bindings de plantilla, versionados: captura común en Persona; porcentaje/cargo/miembro en Participación; poder y contraparte en Relación; datos comunes del expediente en Proyecto; evidencia y fechas en Documento; Sistema de solo lectura. Conservar renderer y almacenamiento legacy para campos no reclasificados; no mover históricos ni sobreescribir firmados. El perfil controla plantillas y secciones, no amplía autorización. Mantener la UX de Gestor y no incorporar la rama de perfiles entera.

Editor SuperAdmin propuesto: Carga → Mapeo y diff → Reglas → Vista previa → Activación. Carga crea borrador; Mapeo muestra evidencia por marcador y deja resolver alta/reuso/alias/conflicto; Reglas permite títulos, etiquetas, pestañas y dependencias; Vista previa reproduce el Gestor para PF/PM, roles y perfiles sintéticos. Activación explícita y auditada: conflictos resueltos, pruebas satisfactorias y reversión a versión anterior; nunca por cargar. La validación real de condiciones con visibilidad cruzada por tipo, rol y perfil queda en UAT.

## Evidencia y pendientes de conciliación

- QA25 R2, resultado comunicado: 61/71 campos conciliados, 96 registros idempotentes. Pendientes: controlador `persona` de regímenes fiscales PF/PM; condición `hiden` de dos importes; dependencias estado civil/régimen/cónyuge; sección y obligatoriedad de grado de estudios; unidades, ámbito y validación de antigüedades. No inferir. Cruce de 214 asociaciones: 129 evidencias, 75 plantillas/originales por verificar y 10 autocertificaciones externas.
- Evidencia reportada en rama independiente de perfiles `6fb0a0c`: 116 pruebas y AppTest/SQLite aislado acreditaron parte de permisos, captura PF y generación DOCX. No cubrió PDF/carga/firmado real ni porcentaje PM. Dos brechas permanecen: evidencia obligatoria pendiente no bloquea generación y `Persona.datos_json` comparte cualquier campo dinámico entre participaciones. Esto no acredita la UI de PR #25.

## Vigencia: brecha y criterios UAT

La configuración `vigencia` existente es texto de ayuda; fecha de carga/actualización no es fecha de emisión ni determina vencimiento. La validación de antigüedad de campos Fecha no aplica a evidencias. Propuesta: guardar emisión y vencimiento explícito o calculado según regla confirmada. Distinguir días y meses calendario, aniversario y cierre de año, y sin vigencia; no inferir plazos legales. En un caso estructural se reportaron 34 bloques con comprobante de domicilio de tres meses e identificación vigente; vigencia anual queda como hipótesis desactivada.

Registrar estado faltante/vigente/próximo/vencido/no determinable. Una evidencia requerida que no cumpla su regla no debe habilitar generación; pedir renovación sin borrar historial ni cambiar firmados. Fixtures UAT: fecha tope y día posterior para 90 días y tres meses calendario (fin de mes y febrero), vencimiento anual/fin de año, vigencia explícita, sin vigencia, fecha de emisión desconocida y reenvío con fecha de carga diferente. Acordar inclusividad del límite y umbral de “próximo” antes de activar. Este PR documenta la brecha; no cambia el gate ni implementa la política temporal.

## Pruebas y puerta de siguiente fase

Para el alcance offline ejecutar `python -B -m unittest discover -s tests -p "test_template*.py"`. UAT aún pendiente en app/BD/Storage descartables: login Gestor de lectura/edición/no asignado, captura PF/PM y relación con contraparte, cambios de rol/perfil, vista previa y diff sin persistencia, documento y evidencia reales solo sintéticos, bloqueo por requisito faltante/vencido y preservación de firmados. Decidir transición legacy antes de migrar. No autoriza alta, publicación, migración ni fusión.
