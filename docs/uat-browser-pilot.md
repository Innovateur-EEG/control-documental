# Pre-release UAT / performance pilot

## Boundaries
This standalone browser harness is an operator-directed **read-only** pilot, not a complete UAT suite. It never launches the application locally, connects to Supabase directly, reads .env/.secret, uploads, clicks a data-save button, downloads files or changes passwords. It blocks cross-origin HTTP(S) browser requests. Use **only** an explicitly confirmed ephemeral synthetic environment. The deployed app itself runs schema verification/migrations at startup; the operator must confirm the target before visiting it. The provided SHA is operator-supplied metadata, not proof of the server's deployment. Current baseline: main `2245f59146526d994234ce62a5aa8f5d6c7cb262` (dependency hotfix); the existing Windows feature checkout `feat/participation-profiles` at `6fb0a0c82d823b85cb9c978af53e1994e7e68592` differs. Don't sync or switch the existing checkout for this pilot; use separate approved checkout.

No write scenarios automated. Future writes require an explicit per-run opt-in, a dedicated fixture prefix such as `UAT_<run-id>_`, isolated synthetic records on an independently verified disposable target, ownership checks and a cleanup plan restricted to the created IDs. Never modify/revoke an existing record. No automation against production.

## Windows commands (after separate approved checkout)
From the separate checkout, using an existing Python env:
```powershell
python -B -m unittest discover -s tests -p test_uat_browser.py
python -B -c "import playwright.sync_api; print('Playwright available')"
```
If missing, request installation approval first, preferably in separate environment. Playwright and a matching Chromium installation must be present; do not install on the shared checkout:
```powershell
python -m pip install playwright
python -m playwright install chromium
```
Use the verified test URL supplied by the operator, not hard-coded here:
```powershell
$env:CD_UAT_URL = 'https://YOUR-VERIFIED-TEST.streamlit.app/'
$env:CD_UAT_ALLOWED_TARGET=$env:CD_UAT_URL
$report=Join-Path $env:TEMP ('cd-uat-'+[guid]::NewGuid().ToString('N'))
python -B -m scripts.uat_browser --confirm-test-target --target-sha 2245f59146526d994234ce62a5aa8f5d6c7cb262 --roles SuperAdmin --samples 5 --headed --out $report
```
Role credentials are requested interactively (password masked). Optionally provide `CD_UAT_SUPERADMIN_EMAIL`, `CD_UAT_SUPERADMIN_PASSWORD` and equivalents `ADMIN`, `USUARIO` as env vars, never in command history or files. Test accounts must already exist and not require password change. Never commit logs; report output must be outside checkout. Add roles in the command only when their synthetic credentials are verified. Deployed main global roles are SuperAdmin, Admin and Usuario; Gestor denotes a view, and Revisor is not a global role. Project profile coverage is distinct. Exit 1 if any actual automated step errors; skips aren't a pass. If the screen requires temporary password reset, stop and provision an approved synthetic account separately.

## Hosted Streamlit and existing browser
On Windows with existing Microsoft Edge, set `$env:CD_UAT_BROWSER_CHANNEL = 'msedge'` before running. No separate Chromium download is required. The isolated pilot used Playwright 1.60.0. Both credential prompts are masked. The login selector searches only same-origin frames; verify that the hosted app frame is on the confirmed test origin. On Streamlit Community Cloud, if the outer hosting shell is slow or the frame is not ready, the operator may use its verified direct embedded app URL (same origin, observed path `/~/+/`) while keeping the confirmed target origin in `CD_UAT_ALLOWED_TARGET`. This exercises the real app, excluding shell loading overhead; record which URL shape was used. Do not use unverified iframe URLs.

## UAT matrix (17 scenarios)

| ID | Scope | Expected | Automation coverage |
|---|---|---|---|
| U01 | Acceso, arranque frío/caliente | Login listo, rol correcto, sin excepción visible; repetir navegación | auto |
| U02 | Roles y ámbitos | Tablero global previsto para Admin, configuración y directorio solo SuperAdmin, Usuario sin pestañas admin; filtro por proyecto requiere fixture | partial |
| U03 | Asignaciones y descendientes | Comparar IDs sintéticos esperados; estado vacío si no hay asignaciones | manual |
| U04 | Solo lectura | Controles edición desactivados; backend rechaza intento con fixture aislada | manual |
| U05 | Perfiles superpuestos | Resolver reglas de perfil y campos sin duplicación | feature-only |
| U06 | Asignación / bloqueo | Verificar accesos y generación por participación/perfil | feature-only |
| U07 | Campos condicionales | Ocultar, conservar y recuperar datos según reglas | manual |
| U08 | Opciones dependientes | Rechazar valor dependiente obsoleto | manual |
| U09 | Persistencia / feedback | Guardar fixture y confirmar tras recarga | manual |
| U10 | Evidencia inicial / reemplazo | Subir fixture y validar primera acción y reemplazo | manual |
| U11 | Fallo y rollback | Inyectar fallo aislado, comprobar ausencia de registro parcial | manual |
| U12 | Paquete y plantillas | Generación completa o fallo cerrado ante plantilla ausente | manual |
| U13 | Descarga / regenerar | Versionar y descargar fixture; comprobar persistencia | manual |
| U14 | Firmados / historial | Conservar firmado y reiniciar únicamente fixture | manual |
| U15 | Envío / recepción | Verificar transición de entrega y restricciones | manual |
| U16 | Revocación aislada | Revocar solo acceso sintético y revalidar | manual |
| U17 | Escalabilidad | Medir navegación por rol y comparar escenarios 10/40/100 campos | partial |

For guided manual UAT fill: fixture ID(s) / role / setup / action / expected / observed / pass-fail-skip / severity / elapsed / trace ID. Severity P0 security/blocked critical flow, P1 incorrect behavior or significant latency, P2 cosmetic. Fixture examples: synthetic empty, direct and inherited assignment, read-only, hidden fields, dependent options, 10/40/100-field forms, synthetic attachments, test-only signed package. No real client content.

## Performance
Report JSON and CSV record scenario, expected/observed, pass/skip/error, role, timestamps UTC, elapsed ms, and summaries p50/p95 approximate (nearest rank, sample count). A fresh browser context gives cold **client** startup, not guaranteed cold backend. Tab click → visible heading measures UX latency (client-only tab switches may be fast even if a Streamlit rerun is slow). Record server hibernation separately if known. Login measured once per role; navigation timings are browser document metrics, not Streamlit websocket timings. Choose same SHA, same fixture, browser and network for comparative tests. Use >=20 samples for useful p95; a five-sample p95 is simply max. Global redacted event counters include console errors, page exceptions, HTTP4xx/5xx, request failures and blocked external calls; no headers, messages, payloads, URLs, screenshots or HAR files. Counters are run-level; per-step stream of events or request/query counts requires further instrumentation. Local CPU/RAM and server metrics are not implemented: optionally collect scoped process CPU/RAM using Windows Task Manager or Get-Process, timestamp UTC. Hosted cloud resource logs need provider authorization; local CPU measures browser only in cloud trial. For query counts use reviewed SQLAlchemy instrumentation in test-only app, no SQL parameters or sensitive fields in logs. No production instrumentation in this PR.

Next: guided UAT of data paths and actual observed performance before automating writes, not a release approval.
