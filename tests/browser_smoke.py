"""Run in Chrome against the actual HTML with a synthetic, offline API."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


HTML = Path(__file__).resolve().parents[1].joinpath("index.html").read_text("utf-8")
DATA = {
    "/api/session": {"authed": True, "version": "test"},
    "/api/config": {"exists": True, "panel": {}, "raw": "", "config": {
        "auth": {"type": "userpass", "userpass": {"Demo": "example"}},
        "listen": ":443",
    }},
    "/api/users/meta": {"users": {"Demo": {"note": "Test"}}},
    "/api/service": {"active": "active", "enabled": "enabled", "tls": {"mode": "domain", "days_left": 60}},
    "/api/stats": {"traffic": {}, "online": {}},
    "/api/stats/history": {"points": []},
    "/api/update": {"update_available": True, "latest": "test", "notes": "Release preview"},
    "/api/system-update": {"phase": "idle"},
    "/api/audit": {"events": []},
}


def respond(route):
    url = urlsplit(route.request.url)
    if url.hostname != "panel.invalid" or route.request.method != "GET":
        return route.abort()
    if url.path == "/":
        return route.fulfill(content_type="text/html; charset=utf-8", body=HTML)
    route.fulfill(json=DATA.get(url.path, {}))


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 850},
                            color_scheme="dark" if width > 780 else "light")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("**/*", respond)
    page.goto("https://panel.invalid/")
    expect(page.locator("#update-badge")).to_be_visible()
    expect(page.locator(".chart-svg")).to_be_visible()
    for tab in ("Обзор", "Пользователи", "Настройки панели"):
        if tab != "Обзор":
            if width <= 780:
                page.locator(".burger").click()
            page.locator("nav a").filter(has_text=tab).click()
        expect(page.locator(".top h2")).to_have_text(tab)
        if tab == "Настройки панели":
            expect(page.locator(".upd-notes")).to_have_text("Release preview")
            expect(page.locator("#body")).not_to_contain_text("Плотность интерфейса")
        if tab == "Пользователи":
            expect(page.locator("tbody tr")).to_have_count(1)
            expect(page.locator("#body")).not_to_contain_text("Импорт / экспорт")
        if tab == "Обзор" and page.locator(".tls-heading > div").bounding_box()["width"] < 210:
            errors.append(f"TLS text column too narrow at {width}px")
        actual = page.evaluate("document.documentElement.scrollWidth")
        print(width, tab, actual, flush=True)
        if actual > width:
            errors.append(f"{tab} overflows by {actual - width}px")
        if tab == "Пользователи":
            table = page.locator(".users-list")
            if table.evaluate("el => el.scrollWidth > el.clientWidth"):
                errors.append(f"User controls overflow at {width}px")
            if table.locator('input[type="text"]').first.bounding_box()["width"] < 125:
                errors.append(f"Username too narrow at {width}px")
            page.get_by_role("button", name="Параметры", exact=True).click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_contain_text("Заметка")
            expect(dialog).not_to_contain_text("Подписка")
            dialog.locator(".modal-foot").get_by_role("button", name="Закрыть", exact=True).click()
    writes = []
    page.on("request", lambda request: writes.append(request.method) if request.method == "PUT" else None)
    blocked = page.evaluate("""async () => {
        S.cfg.listen = ':8443';
        markDirty();
        let touched = false;
        const ok = await commitUsersChange(() => { touched = true; }, '', '');
        return !ok && !touched && S.dirty && S.cfg.listen === ':8443';
    }""")
    if not blocked or writes:
        errors.append("User change applied unsaved settings")
    page.close()
    return errors


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        errors = [e for width in (1366, 1024, 390, 320) for e in check(browser, width)]
        browser.close()
        assert not errors, errors
