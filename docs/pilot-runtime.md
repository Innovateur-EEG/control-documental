# Piloto de captura en PR 25

Borrador para revisión. No activar en producción. El cambio de esquema de
`scripts/migrate_db.py` agrega `capture_revisions` al iniciar la aplicación.
Probar antes en una copia aislada. PR24 conserva su piloto UAT separado.
La rama de perfiles aporta ocho archivos y se conserva la compatibilidad
Arrow del main que sirve de base a PR25.

## Configuración del Gestor (#15)

El administrador configura cada campo en su JSON. El valor por defecto de
`scope` es `persona` para mantener la captura previa. Usar `participacion`
para los montos que cambian por contrato. `proyecto` permite escritura a
SuperAdmin o Admin del proyecto con permiso de edición en el expediente.
`relacion` exige un único vínculo entrante de tipo `relation_selector`.
`documento` refiere al paquete de esa participación según el contrato piloto,
sin separación por plantilla. Las versiones conservan fuente, actor, fecha,
valor anterior y nuevo. Los registros históricos requieren los mismos
controles de acceso que la captura. Revisar políticas RLS y ciclo de vida de
los identificadores antes de habilitar en un destino compartido.

- `edit_mode: locked` protege el valor incluso si llega una modificación forjada.
- `edit_mode: visual` requiere marcar Editar en ese campo con permiso de escritura.
- `edit_mode: normal` usa la edición habitual.
- `prefill: true` permite precarga explícita por SuperAdmin asignado con edición.
  Solo se insertan claves ausentes. El valor default solo se presenta al usuario
  hasta que confirma el formulario. Un bloqueo no otorga acceso al expediente.

## Reglas bancarias y fuentes

Conservar las opciones literales en CSV con comillas dobles si contienen comas.
Se respeta la capitalización de las claves. Las claves históricas regfis_pf y
regfis_pm pueden alimentar regFis_pf y regFis_pm durante generación, sin
duplicar registros. Retirar el controlador persona de esos campos y configurar
el tipo PF o PM. No activar configuraciones heredadas con hiden.

V01 exige roles explícitos autorizados y ámbito participación. Vincular cada
importe a su propio selector de rango mediante visible_if.field y equals con
la etiqueta superior literal. El programa no puede comprobar que esa etiqueta
sea la del banco sin la fuente. Para V02 usar equals con una etiqueta o lista
literal de categorías aplicables a cada vínculo. No compartir automáticamente
la condición del régimen con la de pareja. V03 y V04 usan Texto. Verificar
marcadores, alias, secciones y ayudas en copias de originales antes de activar.
No se han sustituido catálogos ni modificado formularios locales.

## Evidencias

En configuración JSON, `required: true` impide generar si falta el archivo
registrado o la vigencia no se puede determinar según la regla. Ejemplos
de validity son `"printed"`, `{"months":3}` o `{"days":90}`. Meses calendario
y días son distintos. Para plazos relativos se requiere emisión. Se toma el
menor vencimiento si hay fecha impresa y límite calculado. El último día se
incluye según el reloj del servidor. Sin regla ni fecha se admite evidencia
sin caducidad. Una vigencia textual heredada requiere revisión. Al renovar
se conservan la ruta anterior y sus metadatos en history. El control revisa
la referencia guardada y el estado Cargado. No comprueba la existencia física
en Storage ni certifica la autenticidad del archivo.

## Ensayo aislado

Ejecutar `python -m pytest -q` con las dependencias del proyecto.
`scripts.seed_db.preview_pilot(session, snapshots)` compara listas de filas
por tabla en orden de dependencias. Usar claves foráneas ya remapeadas y
omitir los IDs de origen. Un usuario desconocido queda en conflicto.
El informe solo muestra tabla, índice y acción. La vista previa no valida por
sí sola que una fila propuesta esté completa. `python scripts/seed_db.py --dry-run`
compara únicamente BASE_FIELDS y requiere una base inicializada autorizada.
Sin la opción, el comando histórico de seed escribe. No ejecutar sobre destino
compartido antes de validar esquema, permisos, identidad, diff y reversión.

## Evidencia CI

- [127 pruebas](https://github.com/Innovateur-EEG/control-documental/actions/runs/51445289753) tras separar el caso de precarga independiente del restringido por rol.
- [128 pruebas](https://github.com/Innovateur-EEG/control-documental/actions/runs/51445511021) con persistencia aislada y protección de precarga.
- [130 pruebas](https://github.com/Innovateur-EEG/control-documental/actions/runs/51445766229) con reglas y vista previa.
- [133 pruebas](https://github.com/Innovateur-EEG/control-documental/actions/runs/51445916189) con tres recorridos Streamlit del Gestor y SQLite.
