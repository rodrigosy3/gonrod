from __future__ import annotations

import os
import re
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from app.core.config import Settings
from playwright.sync_api import Browser, Page, sync_playwright

JWT_REGEX = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
FORBIDDEN_WS_QUERY_KEYS = {"token", "access_token", "jwt", "authorization"}


def _resolve_base_url() -> str:
    return os.environ.get("E2E_BASE_URL", "http://localhost:8080").rstrip("/")


def _resolve_browser_channel() -> str | None:
    raw = os.environ.get("E2E_BROWSER_CHANNEL", "msedge").strip()
    if raw.lower() in {"", "none", "chromium"}:
        return None
    return raw


def _load_owner_credentials() -> tuple[str, str]:
    settings = Settings()
    username = (settings.bootstrap_owner_username or "").strip()
    password = settings.bootstrap_owner_password or ""
    if not username or not password:
        raise RuntimeError(
            "BOOTSTRAP_OWNER_USERNAME and BOOTSTRAP_OWNER_PASSWORD must be configured for E2E."
        )
    return username, password


def _api_login_headers(base_url: str, username: str, password: str) -> dict[str, str]:
    res = httpx.post(
        f"{base_url}/api/v1/auth/login",
        json={
            "username": username,
            "password": password,
            "device_label": "QA-E2E-API-Verifier",
        },
        timeout=10.0,
    )
    assert res.status_code == 200, f"Live API login failed with HTTP {res.status_code}"
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _ensure_positive_fifo_stock(base_url: str, headers: dict[str, str], bdate: str) -> None:
    """Ensure FAMILIAR has an active FIFO batch, boxes, and cheese so FIFO consumption is tested."""
    inv = httpx.get(f"{base_url}/api/v1/inventory/summary", headers=headers, timeout=10.0).json()
    fam_dough = next(d for d in inv["dough_stocks"] if d["size_code"] == "FAMILIAR")
    fam_box = next(b for b in inv["box_stocks"] if b["size_code"] == "FAMILIAR")
    cheese = next(i for i in inv["tracked_ingredients"] if i["name"] == "Queso Mozzarella")

    needed_dough = abs(min(0, fam_dough["current_stock"])) + 5
    if fam_dough["current_stock"] < 3 or not fam_dough["active_batches"]:
        r_batch = httpx.post(
            f"{base_url}/api/v1/inventory/dough-batches",
            headers=headers,
            json={
                "size_code": "FAMILIAR",
                "produced_date": bdate or date.today().isoformat(),
                "initial_qty": needed_dough,
            },
            timeout=10.0,
        )
        assert r_batch.status_code == 201

    if fam_box["current_stock"] < 3:
        needed_boxes = abs(min(0, fam_box["current_stock"])) + 10
        r_box = httpx.post(
            f"{base_url}/api/v1/inventory/boxes/movements",
            headers=headers,
            json={
                "size_code": "FAMILIAR",
                "movement_type": "RESTOCK",
                "quantity_delta": needed_boxes,
                "notes": "Reposicion preparatoria QA E2E",
            },
            timeout=10.0,
        )
        assert r_box.status_code == 201

    if cheese["current_stock"] < 500:
        needed_grams = abs(min(0, cheese["current_stock"])) + 1500
        r_molds = httpx.post(
            f"{base_url}/api/v1/inventory/ingredients/{cheese['id']}/molds",
            headers=headers,
            json={"mold_weights_grams": [needed_grams], "notes": "Molde preparatorio QA E2E"},
            timeout=10.0,
        )
        assert r_molds.status_code == 201


@pytest.fixture(scope="module")
def browser_instance() -> Any:
    channel = _resolve_browser_channel()
    with sync_playwright() as pw:
        launch_kwargs: dict[str, Any] = {"headless": True}
        if channel is not None:
            launch_kwargs["channel"] = channel
        browser: Browser = pw.chromium.launch(**launch_kwargs)
        try:
            yield browser
        finally:
            browser.close()


def _login_via_ui(page: Page, base_url: str, username: str, password: str) -> None:
    page.goto(f"{base_url}/login", wait_until="networkidle")
    page.locator("#login-username").fill(username)
    page.locator("#login-password").fill(password)
    page.locator("#login-device").fill("QA-E2E-Playwright")
    page.get_by_role("button", name="Ingresar").click()
    page.wait_for_url("**/pos", timeout=15000)
    page.get_by_role("heading", name="Pedidos / POS").wait_for(timeout=15000)


def test_critical_pos_to_cash_flow_live_pwa(browser_instance: Browser) -> None:
    """Handoff 10 Sec. 2.2: Login -> /ws -> Open S/ 50 -> TAKEOUT + Yape change -> 58mm -> Cash."""
    base_url = _resolve_base_url()
    username, password = _load_owner_credentials()
    api_headers = _api_login_headers(base_url, username, password)

    status_pre = httpx.get(
        f"{base_url}/api/v1/store/status",
        headers=api_headers,
        timeout=10.0,
    ).json()
    bdate = status_pre["business_date"]
    _ensure_positive_fifo_stock(base_url, api_headers, bdate)

    context = browser_instance.new_context(viewport={"width": 1366, "height": 768})
    page = context.new_page()
    ws_urls: list[str] = []
    page.on("websocket", lambda ws: ws_urls.append(ws.url))

    try:
        # 1. Login via UI -> verify /ws ticket handshake & zero tokens in web storage
        _login_via_ui(page, base_url, username, password)
        page.locator("[title='Sincronización en tiempo real activa']").wait_for(timeout=10000)

        assert len(ws_urls) >= 1, "Expected at least one WebSocket connection to /ws."
        for url in ws_urls:
            parsed = urlparse(url)
            assert parsed.path.endswith("/ws")
            q_params = parse_qs(parsed.query)
            lowered_keys = {k.lower() for k in q_params}
            assert lowered_keys.isdisjoint(FORBIDDEN_WS_QUERY_KEYS)
            assert "ticket" in q_params, f"Missing ticket parameter in WS URL: {url}"
            ticket_val = q_params["ticket"][0]
            assert not ticket_val.startswith("eyJ")
            assert not JWT_REGEX.match(ticket_val)

        storage_dump = page.evaluate(
            """() => ({
                local: Object.entries(window.localStorage),
                session: Object.entries(window.sessionStorage),
            })"""
        )
        for scope_name, entries in storage_dump.items():
            for key, val in entries:
                assert key == "gonrod_theme", (
                    f"Unexpected key '{key}' persisted in {scope_name}Storage"
                )
                assert not val.startswith("eyJ")
                assert not JWT_REGEX.match(val)

        cookies = context.cookies()
        refresh_cookies = [c for c in cookies if c["name"] == "gonrod_refresh_token"]
        assert len(refresh_cookies) == 1
        assert refresh_cookies[0]["httpOnly"] is True

        # 2. Open store session with S/ 50.00 via UI (tolerating pre-existing open session)
        close_btn = page.get_by_role("button", name="Cerrar tienda")
        if close_btn.is_visible():
            close_btn.click()
            page.get_by_role("button", name="Confirmar cierre").click()
            page.get_by_role("button", name="Abrir tienda").first.wait_for(timeout=10000)

        page.get_by_role("button", name="Abrir tienda").first.click()
        opening_input = page.locator("#opening-cash-input")
        opening_input.wait_for(timeout=5000)
        opening_input.fill("50.00")
        page.get_by_role("button", name="Confirmar apertura").click()
        page.get_by_role("button", name="Cerrar tienda").wait_for(timeout=10000)

        # Snapshot baseline cash & stock right after opening store with S/ 50.00
        cash_before = httpx.get(
            f"{base_url}/api/v1/cash/daily-summary?business_date={bdate}",
            headers=api_headers,
            timeout=10.0,
        ).json()
        inv_before = httpx.get(
            f"{base_url}/api/v1/inventory/summary",
            headers=api_headers,
            timeout=10.0,
        ).json()
        assert cash_before["opening_cash_amount"] == "50.00"

        dough_before = next(
            d for d in inv_before["dough_stocks"] if d["size_code"] == "FAMILIAR"
        )
        fifo_batch_before_qty = sum(b["remaining_qty"] for b in dough_before["active_batches"])
        box_before_qty = next(
            b["current_stock"] for b in inv_before["box_stocks"] if b["size_code"] == "FAMILIAR"
        )
        cheese_before_grams = next(
            i["current_stock"]
            for i in inv_before["tracked_ingredients"]
            if i["name"] == "Queso Mozzarella"
        )

        # 3. Create TAKEOUT order:
        #    2 interactions to arm TAKEOUT order (1: Para llevar, 2: Americana Familiar S/ 38.00)
        #    and verify fast-path 3rd button [Cobrar Efectivo] is immediately active (<= 3 clicks).
        page.get_by_role("radio", name="Para llevar").click()
        page.get_by_role("button", name="Americana Familiar S/ 38.00", exact=True).click()

        assert page.get_by_test_id("pos-checkout-total").inner_text().strip() == "S/ 38.00"
        box_checkbox = page.get_by_label("Incluir caja (S/ 0.00)")
        assert box_checkbox.is_checked()
        assert page.get_by_role("button", name="Cobrar Efectivo").is_enabled()

        # Apply CASH received = 50.00 with change_via_yape = 12.00
        page.get_by_role(
            "button",
            name="Pago mixto / Vuelto por Yape / Otro método",
        ).click()
        page.get_by_label("Efectivo recibido (S/)").fill("50.00")
        yape_change_input = page.get_by_label("De los cuales por Yape (S/)")
        yape_change_input.wait_for(timeout=5000)
        yape_change_input.fill("12.00")
        page.get_by_role("button", name="Confirmar cobro").click()

        # Wait for created order print ribbon with "Sin imprimir" badge
        sin_imprimir_badge = page.get_by_text("Sin imprimir", exact=True)
        sin_imprimir_badge.wait_for(timeout=10000)

        # Stub window.print to inspect live DOM & @page state during print
        page.evaluate(
            """() => {
                window.__qaPrintCaptures = [];
                window.print = () => {
                    const styleEl = document.getElementById('gonrod-dynamic-print-page');
                    const portalEl = document.querySelector('.thermal-print-portal');
                    window.__qaPrintCaptures.push({
                        bodyClasses: Array.from(document.body.classList),
                        dynamicPageCss: styleEl ? styleEl.textContent : null,
                        portalHtml: portalEl ? portalEl.innerHTML : null,
                        portalText: portalEl ? portalEl.innerText : null,
                    });
                    window.dispatchEvent(new Event('afterprint'));
                };
            }"""
        )

        # Verify 58mm Customer Note via preview -> Imprimir 58 mm (deterministic direct print)
        page.get_by_role("button", name="Vista previa 58 mm").click()
        dialog = page.get_by_role("dialog")
        dialog.wait_for(timeout=5000)
        dialog.get_by_role("button", name="Imprimir 58 mm").click()
        page.wait_for_function("() => window.__qaPrintCaptures.length >= 1", timeout=5000)
        dialog.get_by_role("button", name="Cerrar", exact=True).click()

        page.wait_for_timeout(1100)

        # Also mount Kitchen Comanda into .thermal-print-portal and verify zero prices in DOM
        page.get_by_role("button", name="Imprimir Comanda").click()
        page.locator("[data-testid='kitchen-ticket-58mm']").wait_for(
            state="attached",
            timeout=5000,
        )
        kitchen_text = page.evaluate(
            "() => document.querySelector('[data-testid=\"kitchen-ticket-58mm\"]')?.innerText ?? ''"
        )

        captures = page.evaluate("() => window.__qaPrintCaptures")
        customer_cap = captures[0]

        assert "COMANDA DE COCINA" in kitchen_text
        assert "PARA LLEVAR" in kitchen_text
        assert "1x Americana (Familiar)" in kitchen_text
        assert "S/" not in kitchen_text, "Kitchen Comanda 58mm must NOT contain prices"

        assert "printing-thermal-58mm" in customer_cap["bodyClasses"]
        assert "58mm auto" in (customer_cap["dynamicPageCss"] or "")
        assert "NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA" in customer_cap["portalText"]
        assert "38.00" in customer_cap["portalText"]
        assert "PAGADO" in customer_cap["portalText"]

        # Verify @media print CSS isolation hides #root and displays .thermal-print-portal
        page.emulate_media(media="print")
        print_visibility = page.evaluate(
            """() => {
                document.body.classList.add('printing-thermal-58mm');
                const rootEl = document.getElementById('root');
                const rootDisplay = window.getComputedStyle(rootEl).display;
                const portal = document.querySelector('.thermal-print-portal');
                const portalDisplay = portal ? window.getComputedStyle(portal).display : null;
                document.body.classList.remove('printing-thermal-58mm');
                return { rootDisplay, portalDisplay };
            }"""
        )
        page.emulate_media(media="screen")
        assert print_visibility["rootDisplay"] == "none"
        assert print_visibility["portalDisplay"] == "block"

        # Mark as printed -> "Sin imprimir" badge disappears
        page.get_by_role("button", name="Marcar impreso").click()
        sin_imprimir_badge.wait_for(state="hidden", timeout=10000)

        # 4. Navigate to Cuadre Diario (/cash) and verify cent-exact & gram-exact deltas
        page.get_by_role("link", name="Cuadre y Egresos", exact=True).click()
        page.wait_for_url("**/cash", timeout=10000)
        cash_el = page.get_by_test_id("expected-physical-cash")
        yape_el = page.get_by_test_id("expected-net-yape")
        cash_el.wait_for(timeout=10000)

        expected_cash_after = (
            Decimal(cash_before["expected_physical_cash"]) + Decimal("50.00")
        ).quantize(Decimal("0.01"))
        expected_yape_after = (
            Decimal(cash_before["expected_net_yape"]) - Decimal("12.00")
        ).quantize(Decimal("0.01"))

        assert cash_el.inner_text().strip() == f"S/ {expected_cash_after:.2f}"
        assert yape_el.inner_text().strip() == f"S/ {expected_yape_after:.2f}"

        inv_after = httpx.get(
            f"{base_url}/api/v1/inventory/summary",
            headers=api_headers,
            timeout=10.0,
        ).json()
        dough_after = next(
            d for d in inv_after["dough_stocks"] if d["size_code"] == "FAMILIAR"
        )
        fifo_batch_after_qty = sum(b["remaining_qty"] for b in dough_after["active_batches"])
        box_after_qty = next(
            b["current_stock"] for b in inv_after["box_stocks"] if b["size_code"] == "FAMILIAR"
        )
        cheese_after_grams = next(
            i["current_stock"]
            for i in inv_after["tracked_ingredients"]
            if i["name"] == "Queso Mozzarella"
        )

        assert dough_after["current_stock"] == dough_before["current_stock"] - 1
        assert fifo_batch_after_qty == fifo_batch_before_qty - 1
        assert box_after_qty == box_before_qty - 1
        assert cheese_after_grams == cheese_before_grams - 250
    finally:
        context.close()


def test_print_isolation_a4_vs_58mm_sequential_afterprint_cleanup(
    browser_instance: Browser,
) -> None:
    """Critical Check 3c.1 (Handoff 08): Sequential A4 <-> 58mm alternation cleans body & @page."""
    base_url = _resolve_base_url()
    username, password = _load_owner_credentials()

    context = browser_instance.new_context(viewport={"width": 1366, "height": 768})
    page = context.new_page()
    try:
        _login_via_ui(page, base_url, username, password)

        # 1. Print MonthlyReportPage (A4) and verify cleanup on afterprint
        page.get_by_role("link", name="Reporte Mensual", exact=True).click()
        page.wait_for_url("**/reports/monthly", timeout=10000)
        print_a4_btn = page.get_by_role("button", name="Imprimir / Guardar PDF")
        print_a4_btn.wait_for(timeout=10000)
        page.wait_for_function(
            "() => !document.querySelector('button:disabled')?.textContent?.includes('Imprimir')",
            timeout=10000,
        )

        page.evaluate(
            """() => {
                window.__printEvents = [];
                window.print = () => {
                    const styleEl = document.getElementById('gonrod-dynamic-print-page');
                    window.__printEvents.push({
                        bodyClasses: Array.from(document.body.classList),
                        dynamicPageCss: styleEl ? styleEl.textContent : null,
                    });
                    window.dispatchEvent(new Event('afterprint'));
                };
            }"""
        )
        print_a4_btn.click()
        page.wait_for_function("() => window.__printEvents.length === 1", timeout=5000)

        after_a4 = page.evaluate(
            """() => ({
                event: window.__printEvents[0],
                bodyClasses: Array.from(document.body.classList),
                styleExists: Boolean(document.getElementById('gonrod-dynamic-print-page')),
            })"""
        )
        assert "printing-report-a4" in after_a4["event"]["bodyClasses"]
        assert "printing-thermal-58mm" not in after_a4["event"]["bodyClasses"]
        assert "A4 portrait" in (after_a4["event"]["dynamicPageCss"] or "")
        assert "printing-report-a4" not in after_a4["bodyClasses"]
        assert after_a4["styleExists"] is False

        # 2. Switch to Tablero #Ticket -> Vista previa -> Imprimir 58 mm, verifying zero A4 leak
        page.wait_for_timeout(1150)
        page.get_by_role("link", name="Tablero #Ticket", exact=True).click()
        page.wait_for_url("**/tickets", timeout=10000)
        preview_btn = page.get_by_role("button", name="Vista previa").first
        preview_btn.wait_for(timeout=10000)
        preview_btn.click()

        dialog = page.get_by_role("dialog")
        dialog.wait_for(timeout=5000)
        dialog.get_by_role("button", name="Imprimir 58 mm").click()

        page.wait_for_function("() => window.__printEvents.length === 2", timeout=5000)
        after_58 = page.evaluate(
            """() => ({
                event: window.__printEvents[1],
                bodyClasses: Array.from(document.body.classList),
                styleExists: Boolean(document.getElementById('gonrod-dynamic-print-page')),
            })"""
        )
        assert "printing-thermal-58mm" in after_58["event"]["bodyClasses"]
        assert "printing-report-a4" not in after_58["event"]["bodyClasses"]
        assert "58mm auto" in (after_58["event"]["dynamicPageCss"] or "")
        assert "printing-thermal-58mm" not in after_58["bodyClasses"]
        assert after_58["styleExists"] is False
    finally:
        context.close()


def test_audit_print_timer_does_not_clobber_active_or_rapid_second_print(
    browser_instance: Browser,
) -> None:
    """Critical Check 3c.2 (Handoff 08): Rapid/async print must not be clobbered by 1000ms timer."""
    base_url = _resolve_base_url()
    username, password = _load_owner_credentials()

    context = browser_instance.new_context(viewport={"width": 1366, "height": 768})
    page = context.new_page()
    try:
        _login_via_ui(page, base_url, username, password)
        page.get_by_role("link", name="Tablero #Ticket", exact=True).click()
        page.wait_for_url("**/tickets", timeout=10000)

        preview_btn = page.get_by_role("button", name="Vista previa").first
        preview_btn.wait_for(timeout=10000)
        preview_btn.click()

        dialog = page.get_by_role("dialog")
        dialog.wait_for(timeout=5000)
        modal_print_btn = dialog.get_by_role("button", name="Imprimir 58 mm")

        # Simulate Job 1 finishing via afterprint at t=0ms, then Job 2 opening at t=500ms
        # and remaining open in print preview at t=1150ms (e.g. Android Chrome / rapid 2nd print).
        page.evaluate(
            """() => {
                window.__jobCount = 0;
                window.print = () => {
                    window.__jobCount += 1;
                    if (window.__jobCount === 1) {
                        window.dispatchEvent(new Event('afterprint'));
                    }
                };
            }"""
        )
        modal_print_btn.click()
        page.wait_for_function("() => window.__jobCount === 1", timeout=5000)

        page.wait_for_timeout(500)
        modal_print_btn.click()
        page.wait_for_function("() => window.__jobCount === 2", timeout=5000)

        page.wait_for_timeout(650)
        job2_live_state = page.evaluate(
            """() => ({
                hasThermalClass: document.body.classList.contains('printing-thermal-58mm'),
                dynamicPageCss:
                    document.getElementById('gonrod-dynamic-print-page')?.textContent ?? null,
            })"""
        )
        assert (
            job2_live_state["hasThermalClass"] is True
            and job2_live_state["dynamicPageCss"] is not None
        ), (
            "Uncancelled setTimeout(cleanup, 1000) from Job 1 stripped body.printing-thermal-58mm "
            "and #gonrod-dynamic-print-page while Job 2 print preview was still active."
        )
    finally:
        context.close()


def test_audit_direct_thermal_print_buttons_invoke_window_print(
    browser_instance: Browser,
) -> None:
    """QA-02 (Handoff 07): Post-order direct 'Imprimir Nota Cliente' on /pos must call print()."""
    base_url = _resolve_base_url()
    username, password = _load_owner_credentials()

    context = browser_instance.new_context(viewport={"width": 1366, "height": 768})
    page = context.new_page()
    try:
        _login_via_ui(page, base_url, username, password)

        # Register a quick 2-click DINE_IN order on /pos to reveal the quick-print ribbon
        page.get_by_role("button", name="Americana Personal S/ 12.00", exact=True).click()
        page.get_by_role("button", name="Cobrar Efectivo", exact=True).click()

        direct_customer_btn = page.get_by_role("button", name="Imprimir Nota Cliente", exact=True)
        direct_customer_btn.wait_for(timeout=10000)

        # Enforce standard 60 Hz (16 ms) VSync rAF cadence so the test is deterministic
        # rather than racing headless Chromium's unthrottled <1ms rAF against MessageChannel.
        page.evaluate(
            """() => {
                window.__directPrintCalls = 0;
                window.__rafScheduled = 0;
                window.__rafCancelled = 0;
                window.requestAnimationFrame = (cb) => {
                    window.__rafScheduled += 1;
                    return window.setTimeout(() => cb(performance.now()), 16);
                };
                window.cancelAnimationFrame = (id) => {
                    window.__rafCancelled += 1;
                    window.clearTimeout(id);
                };
                window.print = () => {
                    window.__directPrintCalls += 1;
                    window.dispatchEvent(new Event('afterprint'));
                };
            }"""
        )
        direct_customer_btn.click()
        page.wait_for_timeout(150)

        diag = page.evaluate(
            """() => ({
                calls: window.__directPrintCalls,
                scheduled: window.__rafScheduled,
                cancelled: window.__rafCancelled,
            })"""
        )
        assert diag["calls"] == 1, (
            "Direct click on 'Imprimir Nota Cliente' scheduled "
            f"{diag['scheduled']} rAF(s), cancelled {diag['cancelled']}, and invoked "
            f"window.print() {diag['calls']} time(s) under 60 Hz (16 ms) VSync cadence."
        )
    finally:
        context.close()

