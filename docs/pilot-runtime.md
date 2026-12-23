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

## Ensayo de transición y generación

[CI con 137 pruebas](https://github.com/Innovateur-EEG/control-documental/actions/runs/51446844203).
Repetir con `python -m pytest -q tests/test_pilot_transition.py`.
Se construye SQLite en memoria sin las cuatro tablas nuevas y sin las
columnas nombre de usuarios ni las dos configuraciones JSON. Se conservan
todos los valores de las columnas originales, incluido un firmado ficticio,
y se comprueban las referencias. La segunda ejecución de migrate_schema
no propone cambios. Una copia previa se restaura en otra base desechable.
No hay downgrade de datos capturados después de la migración.

| Comparación sintética repetida | Resultado |
| --- | --- |
| Proyecto A, usuario existente, formato QA | 3 reusos |
| Proyecto B | 1 alta propuesta |
| Persona sin RFC | 1 conflicto |
| Participación con proyecto ajeno al conjunto | 1 FK sin resolver |

El Gestor recibe una plantilla DOCX generada en memoria. El render Jinja,
la fusión PDF y las escrituras ORM son reales. Se sustituyen el almacenamiento,
la entrada de archivo y fechas y LibreOffice. El PDF de prueba contiene una
página vacía. Se comprueba el texto antes de convertir, la omisión de valores
ocultos, el bloqueo de intentos de generación sin evidencia o con vencimiento,
la renovación y ambas rutas de evidencia. No certifica presentación bancaria,
compatibilidad PostgreSQL, políticas de acceso remoto ni entrega física.

## Lista de salida del ensayo aislado

[Último ensayo SQLite y Gestor](https://github.com/Innovateur-EEG/control-documental/actions/runs/51447074938)
con 137 pruebas. En el entorno cloud inspeccionado faltan postgres, initdb,
pg_ctl, psql y Storage local. Se identificó LibreOfficeDev 26.8 alpha mediante
`soffice --version`, pero el código Linux invoca `libreoffice`, ausente.
PostgreSQL, Storage real y conversión física quedan sin verificar.

### PostgreSQL desechable

- [ ] Usar una copia aislada del código sin archivos .env ni .secret heredados.
  Confirmar que DATABASE_URL apunta exclusivamente al clúster local desechable
  con acceso local y sin credenciales externas. Sin variables de Supabase.
  No iniciar Streamlit antes de obtener el respaldo porque migra al arrancar.
- [ ] En el clúster precargado con datos sintéticos del esquema anterior,
  confirmar que psql y el ORM usan la misma base, usuario y esquema. Detener
  el ensayo ante cualquier discrepancia. Ejemplo Bash con conexión local
  sin contraseña en la URL, carpeta de trabajo nueva y vacía para salidas.

```bash
psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1 -c "SELECT current_database(), current_user, current_schema(), current_setting('search_path'), inet_server_addr()"
pg_dump --format=custom --file=antes.dump "$DATABASE_URL"
python scripts/migrate_db.py
pg_dump --schema-only --file=primera.sql "$DATABASE_URL"
python scripts/migrate_db.py
pg_dump --schema-only --file=segunda.sql "$DATABASE_URL"
python scripts/seed_db.py --dry-run > previa1.json
python scripts/seed_db.py --dry-run > previa2.json
diff -u previa1.json previa2.json
```

- [ ] Esperar actualización inicial y después `Database schema is already up to date.`
  Comparar el DDL normalizando únicamente cabeceras y tokens aleatorios de pg_dump.
  Verificar cuatro tablas nuevas sobre la referencia sin perfiles y tres
  columnas nuevas si faltaban. Comparar filas y claves originales ordenadas
  por PK, JSON semántico, relaciones, rutas de firmados y secuencias.
  El dry run CLI solo cubre BASE_FIELDS. Para el resto usar preview_pilot
  con los identificadores resueltos y revisar cada conflicto antes de cargar.
- [ ] Probar el bloqueo de Persona con dos sesiones concurrentes y la misma
  versión inicial. Una edición obsoleta debe rechazarse sin borrar la primera.
  SQLite no acredita FOR UPDATE, search_path, permisos de esquema ni RLS.
  Revisar acceso a capture_revisions con el rol efectivo de la aplicación.
- [ ] Restaurar únicamente en otra base local vacía, comprobada y distinta,
  con `pg_restore --exit-on-error --dbname="$RESTORE_URL" antes.dump`.
  Comparar el esquema y los registros anteriores. No eliminar revisiones
  posteriores ni usar una reversión destructiva.

### Archivos, Storage y originales

- [ ] Ejecutar `python -m pytest -q tests/test_pilot_transition.py tests/test_documentos.py tests/test_evidencias.py`
  como control sintético. Para operación real aislada verificar primero el
  ejecutable que usa el sistema operativo y el bucket privado expedientes
  en un entorno local con credenciales exclusivamente desechables.
- [ ] Con `streamlit run app/main.py`, probar lector, editor y usuario sin
  asignación. Repetir ausencia, vencimiento, renovación y descarga con archivo
  ficticio. Verificar rutas y bytes, PDF legible, permanencia del firmado,
  y compensación del objeto nuevo ante fallo de persistencia. Una ruta en
  la base no acredita que exista el objeto.
- [ ] En Windows registrar SHA-256 con `Get-FileHash -Algorithm SHA256` antes
  y después. Trabajar sobre copias separadas del original y de la variante
  marcada. Registrar hoja/celda o párrafo, texto literal, marcador, ámbito,
  perfil, rol, condición y fuente. Contrastar PF, apoderados/comité y PM
  por separado con el diccionario revisado. Usar una salida nueva fuera de Git.

```powershell
python scripts/template_manifest.py --template "$Copia" --dictionary "$Diccionario" --out "$SalidaNueva" --confirm-authorized-inputs
```

- [ ] Cotejar rangos y umbral de cada importe, vínculo vigente y régimen,
  estudios, ambas antigüedades y alias fiscales. Retener discrepancias sin
  crear etiquetas. Comparar fórmulas, formatos, combinaciones, validaciones,
  área de impresión, saltos y páginas del PDF contra el original. Exigir
  ausencia de marcadores sin resolver y originales con hash idéntico.
  Guardar binarios, manifiestos locales y respaldos fuera del repositorio.
