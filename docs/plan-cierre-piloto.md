# Plan de cierre — Control Documental
23 diciembre 2026. Alcance: entorno de pruebas, sin cambios en producción. Las cuatro decisiones V01–V04 están aprobadas en template-scope-pilot.md; cotejo local de antigüedades es un control de calidad, no otro stopper.

## Secuencia y puertas de aceptación
| Orden | Trabajo | Criterio | Dependencia |
|---|---|---|---|
| 1 | Conciliar PR24/25 y rama de perfiles; inventariar cambios existentes, tests y scripts de migración | Estado reproducible, sin duplicar importadores | GitHub/cloud |
| 2 | Aplicar V01–V04, alias fiscales y ámbitos Persona/participación/proyecto según el contrato | Campos literales del banco, condiciones de rol, sin requisitos inventados, sin sobrescribir datos de otra participación | 1 |
| 3 | Issue #15: precarga y tres niveles de edición reactivos, en la UI existente | Bloqueo real validado en servidor; bloqueo visual desbloqueable explícitamente si autorizado; editable normal. Probar cambios de condición y persistencia, aislamiento, roles y recarga. Solo campos configurados, sin módulo nuevo | 1–2 |
| 4 | Vigencia de evidencia: emisión, vencimiento, regla configurable, renovaciones/historial, aviso | Obligatoria ausente, vencida o no determinable impide generación/expediente completo; vigente permite. No confundir carga con emisión. Firmados preservados | 1–2 |
| 5 | Preparar y validar carga idempotente usando scripts existentes SQLAlchemy/Alembic; proyecto, usuarios existentes de prueba, perfiles, campos, plantillas, evidencias | Dry run con diff; sin duplicados, sin alterar registros ajenos. Matriz PDF → requisito → campo/evidencia → plantilla → rol | 2–4 |
| 6 | Cotejar todos los originales locales y completar marcadores Jinja directamente sobre copias de los XLSX/otros formatos, incluidos KYC PM y filtros soportados | Fuente intacta; fórmulas, estilo, combinaciones, impresión y render de muestra correctos. Confirmar antigüedad domicilio/empleo; solo escalar excepción real | PC disponible; paralelo a 2–5 |
| 7 | Integración y QA: pruebas unitarias/regresión y UAT de los tres roles, defectos y evidencia; medir desempeño esencial | Pruebas de captura, permisos, reglas reactivas y vigencia, generación y renovación; sin PII en git | 2–6 |
| 8 | Revisar PRs y objetivo Supabase de pruebas; aplicar carga y despliegue aprobado y verificar Streamlit sincronizado con rama y esquema | Proyecto completo accesible, datos test, informe diff y prueba de flujo; aviso a Emilio para UAT gráfica final | 7, revisión de merge/despliegue |

## Organización
Avanzar ahora cloud en 1–5 y pruebas sintéticas; no esperar PC ni intervención de Emilio. Paso 6 al reconectar, preservando originales; no desarrollar editor universal para trabajo puntual. No confundir validaciones de diseño con implementación. No merge ni despliegue automático de borradores: revisar evidencia y destino. Optimización separada salvo regresión bloqueante. Mantener trazabilidad en PR25, PR24 e issue #15; cerrar issues solo tras prueba. Reportar hitos y excepciones reales, no cada operación. 
