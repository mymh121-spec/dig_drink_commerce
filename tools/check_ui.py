"""Optional local browser smoke test. Requires Playwright and Chrome. Uses synthetic data only."""

import json
import threading
from datetime import date
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from dig_drink_commerce.server import make_server
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store


def check(page, origin):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.set_default_timeout(5000)
    page.goto(origin)
    expect(page.locator(".item")).to_have_count(3)
    Path(".build").mkdir(exist_ok=True)
    page.screenshot(path=".build/desktop.png", full_page=True)
    page.locator("#journals").set_input_files(
        [{"name": "notes.txt", "mimeType": "text/plain", "buffer": "가상 기록\n바닐라 향이 좋았다.".encode()}]
    )
    expect(page.locator("[data-link]")).to_have_count(1)
    page.locator("#apply").click()
    expect(page.locator(".item")).to_have_count(1)
    page.locator(".prices summary").first.click()
    page.locator("[data-quote='0']").click()
    form = page.locator("#form")
    form.locator("[name=price]").fill("55000")
    for name in ["available", "korea_delivery_or_pickup"]:
        form.locator("[name=" + name + "]").select_option(label="예")
    form.locator("[name=confirmed]").check()
    form.locator("button").click()
    expect(page.locator("#detail")).to_contain_text("55,000원")
    page.locator("#budget").fill("54999")
    page.locator("#budget").press("Tab")
    expect(page.locator("#detail")).to_contain_text("예산 초과")
    page.locator("#target").click()
    form.locator("[name=target]").fill("55000")
    form.locator("button").click()
    expect(page.locator("#count")).to_have_text("1")
    page.locator("#bell").click()
    page.locator("[data-read]").click()
    expect(page.locator("#count")).to_have_text("0")
    page.locator("#close").click()
    page.locator('[data-tab="watch"]').click()
    expect(page.locator(".item")).to_have_count(1)
    data = [
        {
            "catalog_id": "tamnavulin-sherry-cask",
            "edition": "Sherry Cask Edition",
            "ml": 700,
            "abv_tenths": 400,
            "method": "직배송",
            "region": "대한민국",
            "seller": "예시 해외",
            "price": 28,
            "currency": "USD",
            "shipping": 4,
            "krw_per_unit": 1400,
            "extras_krw": 2000,
            "confirmed": True,
            "available": True,
            "korea_delivery_or_pickup": True,
            "url": "https://example.org/demo",
            "observed": date.today().isoformat(),
        }
    ]
    page.locator("#json").set_input_files(
        {"name": "offers.json", "mimeType": "application/json", "buffer": json.dumps(data).encode()}
    )
    expect(page.locator("#detail")).to_contain_text("46,800원")
    page.locator("#taste").click()
    form.locator("[name=liked]").fill("무화과")
    form.locator("[name=disliked]").fill("무거운 질감")
    form.locator("button").click()
    expect(page.locator("[data-edit]")).to_have_count(1)
    page.locator('[data-tab="pick"]').click()
    expect(page.locator("#list")).to_contain_text("레드브레스트")
    page.locator('[data-tab="log"]').click()
    page.locator("[data-edit]").click()
    form.locator("[name=liked]").fill("서양배")
    form.locator("button").click()
    expect(page.locator("#detail")).to_contain_text("정정 전")
    page.locator('[data-tab="pick"]').click()
    expect(page.locator("#list")).to_contain_text("글렌피딕")
    expect(page.locator("#list")).not_to_contain_text("레드브레스트")
    page.set_viewport_size({"width": 390, "height": 850})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=".build/narrow.png", full_page=True)
    assert not errors, errors


if __name__ == "__main__":
    store = Store()
    with make_server(Session(store)) as server, sync_playwright() as playwright:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 960})
            check(page, f"http://127.0.0.1:{server.server_port}")
            browser.close()
            print("Chrome smoke test passed")
        finally:
            server.shutdown()
            store.close()
