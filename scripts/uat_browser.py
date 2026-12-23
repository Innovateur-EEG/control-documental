"""UAT read-only browser pilot. No application imports, storage credentials or writes."""
import argparse
import csv
import getpass
import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

MATRIX = [
  [
    "U01",
    "Acceso, arranque frío/caliente",
    "Login listo, rol correcto, sin excepción visible; repetir navegación",
    "auto"
  ],
  [
    "U02",
    "Roles y ámbitos",
    "Tablero global previsto para Admin, configuración y directorio solo SuperAdmin, Usuario sin pestañas admin; filtro por proyecto requiere fixture",
    "partial"
  ],
  [
    "U03",
    "Asignaciones y descendientes",
    "Comparar IDs sintéticos esperados; estado vacío si no hay asignaciones",
    "manual"
  ],
  [
    "U04",
    "Solo lectura",
    "Controles edición desactivados; backend rechaza intento con fixture aislada",
    "manual"
  ],
  [
    "U05",
    "Perfiles superpuestos",
    "Resolver reglas de perfil y campos sin duplicación",
    "feature-only"
  ],
  [
    "U06",
    "Asignación / bloqueo",
    "Verificar accesos y generación por participación/perfil",
    "feature-only"
  ],
  [
    "U07",
    "Campos condicionales",
    "Ocultar, conservar y recuperar datos según reglas",
    "manual"
  ],
  [
    "U08",
    "Opciones dependientes",
    "Rechazar valor dependiente obsoleto",
    "manual"
  ],
  [
    "U09",
    "Persistencia / feedback",
    "Guardar fixture y confirmar tras recarga",
    "manual"
  ],
  [
    "U10",
    "Evidencia inicial / reemplazo",
    "Subir fixture y validar primera acción y reemplazo",
    "manual"
  ],
  [
    "U11",
    "Fallo y rollback",
    "Inyectar fallo aislado, comprobar ausencia de registro parcial",
    "manual"
  ],
  [
    "U12",
    "Paquete y plantillas",
    "Generación completa o fallo cerrado ante plantilla ausente",
    "manual"
  ],
  [
    "U13",
    "Descarga / regenerar",
    "Versionar y descargar fixture; comprobar persistencia",
    "manual"
  ],
  [
    "U14",
    "Firmados / historial",
    "Conservar firmado y reiniciar únicamente fixture",
    "manual"
  ],
  [
    "U15",
    "Envío / recepción",
    "Verificar transición de entrega y restricciones",
    "manual"
  ],
  [
    "U16",
    "Revocación aislada",
    "Revocar solo acceso sintético y revalidar",
    "manual"
  ],
  [
    "U17",
    "Escalabilidad",
    "Medir navegación por rol y comparar escenarios 10/40/100 campos",
    "partial"
  ]
]
ROLES = ("SuperAdmin", "Admin", "Usuario")
BASE_MAIN = "2245f59146526d994234ce62a5aa8f5d6c7cb262"
METRICS = ("ttfb_ms", "dom_ms", "load_ms")

def now():
    return datetime.now(timezone.utc).isoformat()

def origin(value):
    u = urlsplit(value)
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password:
        raise ValueError("Target must be HTTP(S), without credentials")
    if u.query or u.fragment:
        raise ValueError("Target must not include query or fragment")
    if u.scheme == "http" and u.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Non-local target must use HTTPS")
    return (u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80))

def validate_target(url, allowed, confirmed):
    if not confirmed or not url or not allowed or origin(url) != origin(allowed):
        raise ValueError("Explicit, matching TEST target and confirmation required")
    return url

def percentile(values, q):
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(q * len(values)) - 1)]

def summaries(rows):
    groups = {}
    for row in rows:
        if row["elapsed_ms"] is not None and row["status"] == "pass":
            key = (row["role"], row["step"], row["mode"])
            groups.setdefault(key, []).append(row["elapsed_ms"])
    return [dict(role=k[0], step=k[1], mode=k[2], n=len(v),
                 p50_ms=round(statistics.median(v), 1),
                 p95_approx_ms=round(percentile(v, .95), 1))
            for k, v in sorted(groups.items())]

def result(case, role, step, mode, expected, observed, status, elapsed_ms=None):
    return dict(timestamp_utc=now(), scenario=case, role=role, step=step,
                mode=mode, expected=expected, observed=observed, status=status,
                elapsed_ms=elapsed_ms)

def write_reports(directory, payload):
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with (directory / "results.csv").open("w", newline="", encoding="utf-8-sig") as f:
        rows = payload["results"]
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def credentials(role):
    prefix = "CD_UAT_" + role.upper()
    email = os.environ.get(prefix + "_EMAIL") or getpass.getpass(role + " test email: ")
    password = os.environ.get(prefix + "_PASSWORD") or getpass.getpass(role + " test password: ")
    if not email or not password:
        raise ValueError("Test credentials absent")
    return email, password

def probe(ui, text, role="heading"):
    loc = ui.get_by_role(role, name=text, exact=False)
    loc.first.wait_for(state="visible")

def cases_for_role(r, browser, args, counters, rows, nav):
    ctx = browser.new_context()
    page = ctx.new_page()
    ui = page.main_frame
    def console(msg):
        if msg.type == "error":
            counters["console_error"] += 1
    page.on("console", console)
    page.on("pageerror", lambda _: counters.__setitem__("page_error", counters["page_error"] + 1))
    page.on("requestfailed", lambda _: counters.__setitem__("request_failed", counters["request_failed"] + 1))
    def response(resp):
        if resp.status >= 500:
            counters["http_5xx"] += 1
        elif resp.status >= 400:
            counters["http_4xx"] += 1
    page.on("response", response)
    def route_handler(route):
        req_url = route.request.url
        # Prevent credential transmission to a redirected or external HTTP origin.
        if req_url.startswith(("https://", "http://")):
            raw = urlsplit(req_url)
            target = raw.scheme + "://" + raw.netloc
            try:
                if origin(target) != origin(args.url):
                    route.abort()
                    counters["external_blocked"] += 1
                    return
            except ValueError:
                route.abort()
                return
        route.continue_()
    page.route("**/*", route_handler)
    page.set_default_timeout(args.timeout * 1000)
    def measure(case, step, mode, expected, action):
        t = time.perf_counter()
        status, observed = "pass", "Expected UI observed"
        try:
            action()
            if ui.get_by_text("Error crítico en el sistema", exact=False).first.is_visible():
                raise AssertionError("critical error")
            if ui.locator('[data-testid="stException"]').count():
                raise AssertionError("exception widget")
        except Exception as exc:
            status, observed = ("fail" if isinstance(exc, AssertionError) else "error"), type(exc).__name__
        rows.append(result(case, r, step, mode, expected, observed, status,
                           round((time.perf_counter()-t)*1000, 1)))
        return status == "pass"
    try:
        def open_login():
            nonlocal ui
            page.goto(args.url, wait_until="domcontentloaded")
            if origin(page.url.split("?")[0].split("#")[0]) != origin(args.url):
                raise ValueError("Cross-origin redirect")
            deadline = time.monotonic() + args.timeout
            while time.monotonic() < deadline:
                for f in page.frames:
                    try:
                        if origin(f.url.split("?")[0].split("#")[0]) == origin(args.url) and f.get_by_role("button", name="Ingresar", exact=True).is_visible():
                            ui = f
                            return
                    except Exception:
                        pass
                page.wait_for_timeout(250)
            raise TimeoutError("same-origin login frame unavailable")
        if not measure("U01", "login_form", "cold_context", "Login form visible", open_login):
            return
        data = page.evaluate("""() => {const n = performance.getEntriesByType('navigation')[0]; return n ? {ttfb_ms:n.responseStart-n.startTime,dom_ms:n.domContentLoadedEventEnd-n.startTime,load_ms:n.loadEventEnd-n.startTime}:{};}""")
        nav.append(dict(role=r, **{k: round(data[k], 1) if data.get(k) is not None else None for k in METRICS}))
        # Auth only: never change password if the app requires it.
        email, pwd = credentials(r)
        def login():
            ui.get_by_text("Correo electrónico", exact=True).wait_for()
            ui.get_by_role("textbox").first.fill(email)
            ui.locator('input[type="password"]').fill(pwd)
            ui.get_by_role("button", name="Ingresar", exact=True).click()
            ui.get_by_role("button", name="Salir", exact=True).wait_for()
            ui.get_by_text("Rol: " + r, exact=False).first.wait_for()
        if not measure("U01", "login", "cold_context", "Authenticated expected role", login):
            return
        def role_assert():
            if r == "Usuario":
                probe(ui, "Mis Expedientes")
                if ui.get_by_role("tab", name="Configuración", exact=False).count():
                    raise AssertionError("admin tab present")
            else:
                ui.get_by_role("tab", name="Configuración", exact=False).click()
                probe(ui, "Gestión de Proyectos")
                has = ui.get_by_role("tab", name="Variables y Evidencias", exact=False).count()
                if bool(has) != (r == "SuperAdmin"):
                    raise AssertionError("role configuration")
                ui.get_by_role("tab", name="Estructura y Accesos", exact=False).click()
                if r == "SuperAdmin":
                    probe(ui, "Directorio de Usuarios y Accesos")
                elif ui.get_by_role("heading", name="Directorio de Usuarios y Accesos", exact=False).count():
                    raise AssertionError("unexpected user directory")
        measure("U02", "role_visibility", "interaction", "Expected role-specific navigation", role_assert)
        if r != "Usuario":
            for _ in range(args.samples):
                def tab(name, heading):
                    ui.get_by_role("tab", name=name, exact=False).click()
                    probe(ui, heading)
                measure("U17", "tab_tablero", "warm", "Tablero heading visible", lambda: tab("Tablero", "Tablero de Avance Documental"))
                measure("U17", "tab_expedientes", "warm", "Expedientes heading visible", lambda: tab("Mis Expedientes", "Mis Expedientes"))
                measure("U17", "tab_config", "warm", "Configuration tab and projects subtab visible",
                        lambda: (ui.get_by_role("tab", name="Configuración", exact=False).click(),
                                 ui.get_by_role("tab", name="Proyectos", exact=False).click(),
                                 probe(ui, "Gestión de Proyectos")))
        else:
            rows.append(result("U17", r, "navigation", "warm", "Comparable navigation", "No admin tabs for this role", "skip"))
    finally:
        ctx.close()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default=os.environ.get("CD_UAT_URL"))
    p.add_argument("--allowed-target", default=os.environ.get("CD_UAT_ALLOWED_TARGET"))
    p.add_argument("--confirm-test-target", action="store_true")
    p.add_argument("--target-sha", required=True, help="Operator verified deployment commit")
    p.add_argument("--roles", nargs="+", choices=ROLES, default=["SuperAdmin"])
    p.add_argument("--samples", type=int, choices=range(1, 21), default=5)
    p.add_argument("--timeout", type=int, choices=range(5, 121), default=30)
    p.add_argument("--out", type=Path, required=True, help="New directory outside checkout")
    p.add_argument("--headed", action="store_true")
    a = p.parse_args()
    validate_target(a.url, a.allowed_target, a.confirm_test_target)
    if a.out.exists():
        p.error("Report directory already exists")
    checkout = Path(__file__).resolve().parent.parent
    if a.out.resolve().is_relative_to(checkout):
        p.error("Report directory must be outside the checkout")
    from playwright.sync_api import sync_playwright
    rows, nav = [], []
    counters = dict(console_error=0, page_error=0, request_failed=0, http_4xx=0, http_5xx=0, external_blocked=0)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not a.headed, channel=os.environ.get("CD_UAT_BROWSER_CHANNEL") or None)
        try:
            for role in a.roles:
                try:
                    cases_for_role(role, browser, a, counters, rows, nav)
                except Exception as exc:
                    rows.append(result("U01", role, "session", "cold_context", "Safe session completed", type(exc).__name__, "error"))
        finally:
            browser.close()
    for role in a.roles:
        for case, title, expected, coverage in MATRIX:
            if coverage != "auto":
                note = "Manual fixture/UAT needed"
                if coverage == "feature-only":
                    note = "Feature-only; not supported by verified deployed main" if a.target_sha == BASE_MAIN else "Feature availability unverified; manual UAT needed"
                elif coverage == "partial":
                    note = "Automated navigation/visibility only; fixture assertions not implemented"
                rows.append(result(case, role, title, "manual", expected, note, "skip"))
    payload = dict(target_sha=a.target_sha, target_sha_source="operator supplied; not independently verified by harness",
                   timestamp_utc=now(), read_only=True, results=rows, timing_summary=summaries(rows),
                   navigation=nav, event_counts=counters, matrix=MATRIX,
                   limitations=["No browser screenshots, console content, response bodies or raw URLs recorded",
                                "No server CPU/RAM, query counts, fixture writes or app performance instrumentation",
                                "Cold context is not proof of cold server; warm tab switches are not server round trips"])
    write_reports(a.out, payload)
    print("Report saved; counts:", {s: sum(r["status"]==s for r in rows) for s in ("pass","fail","skip","error")})
    return 1 if any(r["status"] in ("error", "fail") for r in rows) else 0

if __name__ == "__main__":
    raise SystemExit(main())
