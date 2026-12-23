# Inventario de plantillas · manifest dry-run

## Alcance y seguridad
Herramienta local de lectura explícita DOCX/XLSX y diccionario sintético/offline. No importa la app, no utiliza Supabase/PostgreSQL, no abre .env/.secret, no genera documentos, no ejecuta Jinja, no escribe DB/Storage y no descubre directorios. Utilizar solo archivos sintéticos o autorizados expresamente; el operador confirma la lista de archivos. El manifest conserva referencias de llave, fuente (nombre + SHA-256), ubicación, filtros y señales condicionales, nunca texto del documento ni valores de células. El diccionario sí contiene, por diseño, las definiciones que el operador suministra: mantener salida privada y fuera del checkout. Límite 20 archivos, 25 MB por entrada, 120 MB expansión ZIP, 200k células; no macros ni PDF.

**Baseline** main `2245f59146526d994234ce62a5aa8f5d6c7cb262`. No corresponde al checkout feature local. El esquema actual contiene `PlantillaFormato`, `ConfiguracionCampos` y `ConfiguracionEvidencia`. La entidad `PerfilParticipacion` de la feature no está en main; `profile_candidate` es solo un dato de revisión, no columna de DB. Issue #16 exige estudiar condiciones de perfil y variables de sistema antes de implementar; no se cierra ni se modifica con este PR. El renderer en `gestor_view.py` crea `nombre` y `rfc` desde `Persona` y los mezcla con `datos_json`; hay riesgo de colisión (los datos posteriores pueden sobrescribir). No supone que otras variables son de sistema. No infiere tipos, required, etiquetas, perfil ni reglas del texto.

## Modelo de diccionario (JSON)
```json
{
  "fields": [{
    "llave_jinja": "ingreso",
    "current": null,
    "desired": {
       "llave_jinja": "ingreso",
       "nombre_mostrar": "Ingreso de prueba",
       "tipo_input": "Número",
       "tipo_persona": "Fisica",
       "roles_aplica": ["Demo"],
       "opciones_json": [],
       "configuracion_json": {"section": "Demo", "required": false}
    },
    "profile_candidate": "Demo Perfil"
  }]
}
```
CSV alternativo con columnas `llave_jinja,current,desired,profile_candidate`; current/desired son objetos JSON completos escapados en CSV (vacío significa null). Son instantáneas proporcionadas por operador, no evidencia de registros reales. Sugerencias agrupadas por llave; duplicados iguales se consolidan y definiciones incompatibles se marcan conflicto; más de un ámbito requiere revisión humana, no se adivina. Campos nuevos requieren definición explícita desired, no existe alta automática. Diferencias current/desired se marcan propuesta update; reuse si idénticos o solo current; unknown si no hay mapeo; conflict si definición incompleta, duplicidad divergente, colisión con variable reservada, expresión compleja. `required` del manifest siempre null, ya que una referencia condicional/default no demuestra obligatoriedad. `configuracion_json` se conserva de la entrada, no se valida totalmente semántica; revisar contra [guía](configuration/configuracion-json.md).

## Uso (Windows)
En un checkout separado aprobado, con Python, Jinja2 y openpyxl del entorno existente:
```powershell
python -B -m unittest discover -s tests -p test_template_manifest.py
python -B -m scripts.template_manifest --help
$report = Join-Path $env:TEMP ('cd-manifest-'+[guid]::NewGuid().ToString('N'))
python -B -m scripts.template_manifest --template 'C:\ruta\sintetico.docx' --template 'C:\ruta\sintetico.xlsx' --dictionary 'C:\ruta\diccionario-demo.json' --out $report --confirm-authorized-inputs
```
La salida crea exactamente un directorio nuevo: manifest.json v1.0 y fields.csv (UTF-8 BOM, neutralización de fórmulas). El CSV contiene resumen; JSON contiene ubicaciones y definiciones current/desired. Error de entrada impide completar el manifiesto; avisos de sintaxis/expresión se reportan en `sources[].issues`, revisar aun si exit 0. Ningún manifiesto es autorización de importación.

## Soporte de extracción
- DOCX: reconstrución de texto de párrafos incluyendo runs partidos, tablas/celdas, cabeceras y pies; AST Jinja por parte permite condiciones entre párrafos. Se registra posición de párrafo y parte, no contenido. No soporta texto de dibujos, notas finales, imágenes OCR, campos Word complejos, comentarios, macros, ni etiquetas partidas entre párrafos. Los tags docxtpl p/tr/tc/r se normalizan para inventario, no se ejecutan.
- XLSX: texto de células y Jinja por celda; fórmulas que contienen Jinja se señalan para revisión y se excluyen de propuestas. El renderer actual trata strings con delimitadores dobles, incluso fórmulas; no se promete corregirlo aquí. Bloques independientes sin {{ }} se avisan, no implica que el renderer los procese. Nombres de hojas y coordenadas constituyen procedencia.
- Jinja: AST para nombres externos, filtros existentes `mark`, `mark_not`, `prefix`; default/defined indican referencia posiblemente opcional, no regla de obligatoriedad. No se evalúa ninguna expresión. Loops, acceso a atributos/índices, llamados, macros, includes y filtros/tests desconocidos llevan aviso/expresión compleja; no inferir campos de estructuras. Tags con sintaxis inválida se identifican y se recuperan fragmentos válidos cuando posible. Verificar delimitadores especiales y alcance de variables, validar con plantilla original aprobada antes de interpretar.

## Puerta de aprobación antes de importar
1. Aprobar plantilla real concreta y diccionario autorizado, verificar proyectos, roles, persona, perfiles, nombres, páginas, firmas/rúbricas y formato.
2. Resolver todos los conflictos/desconocidos, revisar dependencias y colisiones; validar `configuracion_json` y sus combinaciones visible_if/options_map.
3. Confirmar versión de app, destino aislado y plan de rollback. Revisar alcance y snapshot explícito (no consultar base en este MVP).
4. Revisar manifiesto de cambios y pruebas de render con sintéticos. Solo una aprobación separada podrá autorizar una implementación futura de alta o actualización con transacciones y rollback; este comando nunca lo hace.
