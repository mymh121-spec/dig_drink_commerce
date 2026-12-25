"""Optional local browser smoke test. Requires Playwright and Chrome. Uses synthetic data only."""

import json
import threading
from contextlib import closing
from datetime import date
from decimal import Decimal
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from dig_drink_commerce import engine
from dig_drink_commerce.adapters import customs, freellmapi, rates, world
from dig_drink_commerce.adapters.releases import RELEASES
from dig_drink_commerce.comparison import Offer
from dig_drink_commerce.server import make_server
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store


def check(page, origin):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.set_default_timeout(5000)
    page.goto(origin)
    expect(page.locator(".item")).to_have_count(3)
    expect(page.locator("#engine")).to_contain_text(engine.backend())
    Path(".build").mkdir(exist_ok=True)
    page.screenshot(path=".build/desktop.png", full_page=True)
    page.locator('[data-tab="rare"]').click()
    expect(page.locator(".item")).to_have_count(24)
    expect(page.locator("#budget")).to_have_value("1500000")
    for country, count in zip(
        ("일본", "대만", "프랑스", "미국", "이탈리아", "스페인", "독일", "영국", "네덜란드"),
        (2, 2, 3, 4, 1, 1, 1, 6, 4),
        strict=True,
    ):
        page.locator("#marketCountry").select_option(country)
        expect(page.locator(".item")).to_have_count(count)
        expect(page.locator(".release")).to_contain_text(country)
        expect(page.locator("#list")).not_to_contain_text("null병")
    expect(page.locator(".release")).to_contain_text("국내 견적 없음")
    expect(page.locator(".release a").first).to_have_attribute(
        "href", "https://shop.whiskybase.com/us/service/shipping-rates/"
    )
    page.locator("#marketCountry").select_option("")
    page.locator("#targetRange").check()
    expect(page.locator(".item")).to_have_count(0)
    page.locator("#targetRange").uncheck()
    page.locator("#gap").check()
    page.locator("#kind").select_option("독립병입")
    expect(page.locator(".item")).to_have_count(8)
    page.locator("#kind").select_option("온라인 한정판")
    expect(page.locator(".item")).to_have_count(6)
    page.locator("#seller").select_option("Whisky-Online Shop")
    expect(page.locator(".item")).to_have_count(3)
    page.locator("#search").fill("102130")
    expect(page.locator(".item")).to_have_count(1)
    page.locator("#newOffer").click()
    expect(page.locator("[name=cask]")).to_have_value("102130")
    expect(page.locator("[name=abv]")).to_have_value("52.5")
    expect(page.locator("[name=ml]")).to_have_value("750")
    expect(page.locator("[name=method]")).to_have_value("픽업")
    expect(page.locator("[name=tax_mode]")).to_have_value("manual")
    expect(page.locator("[name=tax_mode] option[value=personal]")).to_be_disabled()
    expect(page.locator("[name=tax_mode] option[value=full]")).to_be_disabled()
    page.locator("#close").click()
    page.locator('[data-tab="pick"]').click()
    page.locator("#seller").select_option("키햐")
    expect(page.locator(".item")).to_have_count(4)
    page.locator('[data-id="gamhongro-40"]').click()
    expect(page.locator("#spec option")).to_contain_text("360mL")
    page.locator("#seller").select_option("술담화")
    expect(page.locator(".item")).to_have_count(2)
    expect(page.locator("#spec option")).to_contain_text("400mL")
    page.locator('[data-id="solsongju-13"]').click()
    expect(page.locator(".storeList a")).to_have_count(2)
    page.locator('[data-tab="pick"]').click()
    expect(page.locator("#seller")).to_have_value("")
    check_extensions(page)
    page.locator("#journals").set_input_files(
        [{"name": "notes.txt", "mimeType": "text/plain", "buffer": "가상 기록\n바닐라 향이 좋았다.".encode()}]
    )
    expect(page.locator("[data-link]")).to_have_count(1)
    page.locator("#apply").click()
    expect(page.locator(".item")).to_have_count(1)
    local = page.locator(".prices").filter(has_text="데일리샷").first
    local.locator("summary").click()
    local.locator("[data-quote]").click()
    form = page.locator("#form")
    form.locator("[name=price]").fill("55000")
    for name in ["available", "korea_delivery_or_pickup"]:
        form.locator("[name=" + name + "]").select_option(label="예")
    form.locator("[name=confirmed]").check()
    form.locator("[type=submit]").click()
    expect(page.locator("#detail")).to_contain_text("55,000원")
    expect(page.locator(".trend")).to_contain_text("55,000원")
    expect(page.locator(".channel")).to_contain_text("국내가 291,820원 저렴")
    page.locator("#budget").fill("54999")
    page.locator("#budget").press("Tab")
    expect(page.locator("#detail")).to_contain_text("예산 초과")
    page.locator("#target").click()
    form.locator("[name=target]").fill("55000")
    form.locator("[type=submit]").click()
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
    expect(page.locator(".channel")).to_contain_text("직구가 8,200원 저렴")
    check_channel_summary(page)
    page.locator("#taste").click()
    form.locator("[name=liked]").fill("무화과")
    form.locator("[name=disliked]").fill("무거운 질감")
    form.locator("[type=submit]").click()
    expect(page.locator("[data-edit]")).to_have_count(1)
    page.locator('[data-tab="pick"]').click()
    expect(page.locator("#list")).to_contain_text("레드브레스트")
    page.locator('[data-tab="log"]').click()
    page.locator("[data-edit]").click()
    form.locator("[name=liked]").fill("서양배")
    form.locator("[type=submit]").click()
    expect(page.locator("#detail")).to_contain_text("정정 전")
    page.locator('[data-tab="pick"]').click()
    expect(page.locator("#list")).to_contain_text("글렌피딕")
    expect(page.locator("#list")).not_to_contain_text("레드브레스트")
    page.set_viewport_size({"width": 390, "height": 850})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=".build/narrow.png", full_page=True)
    page.locator('[data-id="glenfiddich-12"]').click()
    demo = json.loads((Path(__file__).resolve().parents[1] / "examples/matched-offers.json").read_bytes())
    for row in demo:
        row["observed"] = date.today().isoformat()
    page.locator("#json").set_input_files(
        {"name": "matched.json", "mimeType": "application/json", "buffer": json.dumps(demo).encode()}
    )
    expect(page.locator(".channel")).to_contain_text("국내가 15,200원 저렴")
    expect(page.locator(".channel")).to_contain_text("가상 견적")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1366, "height": 960})
    page.locator("#detail").screenshot(path=".build/channel.png")
    assert not errors, errors


def check_channel_summary(page):
    def summary(*quotes):
        return page.evaluate("rows => channelSummary(rows)", list(quotes))

    local = {"currency": "KRW", "method": "픽업", "total_krw": 55000, "comparable": True}
    overseas = {"currency": "USD", "method": "직배송", "total_krw": 55000, "comparable": True}
    assert "총액이 같아요" in summary(local, overseas)
    assert "직구 총액 미확인" in summary(local, {**overseas, "total_krw": None, "comparable": False})
    assert not summary(local, {**overseas, "total_krw": None, "available": False, "comparable": False})
    assert not summary({**local, "total_krw": None, "comparable": False}, overseas)
    assert not summary(local, {**overseas, "source": "가상", "comparable": False})
    assert "가상 견적" in summary({**local, "source": "가상"}, {**overseas, "source": "가상"})


def check_extensions(page):
    page.locator("#filters").click()
    page.locator("#ai summary").click()
    page.locator("#apiKey").fill("qa-placeholder")
    with patch.object(freellmapi, "_request", return_value={"data": [{"id": "auto"}]}):
        page.locator("#checkAI").click()
        expect(page.locator("#aiStatus")).to_contain_text("모델 1개")
    page.locator("#query").fill("14만원 위스키 중 바닐라")
    proposal = {"category": "위스키", "budget_krw": 140000, "include": ["바닐라"], "exclude": []}
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(proposal)}}]}
    with patch.object(freellmapi, "_request", return_value=reply):
        page.locator("#analyze").click()
        expect(page.locator("#limit")).to_have_value("140000")
    with patch.object(freellmapi, "_request", return_value={}):
        page.locator("#analyze").click()
        expect(page.locator("#aiStatus")).to_contain_text("형식")
    expect(page.locator("#limit")).to_have_value("140000")
    expect(page.locator("#budget")).to_have_value("1500000")
    page.locator("#applyFilter").click()
    expect(page.locator("#apiKey")).to_have_count(0)
    expect(page.locator("#budget")).to_have_value("140000")
    expect(page.locator("#list")).to_contain_text("탐나불린")
    page.locator("#clearFilter").click()
    page.locator('[data-tab="pick"]').click()
    page.locator('[data-id="tamnavulin-sherry-cask"]').click()
    page.locator(".prices summary").nth(1).click()
    page.locator('[data-quote="1"]').click()
    form = page.locator("#form")
    form.locator("[name=tax_mode]").select_option("personal")
    form.locator("[name=currency]").select_option("USD")
    for name, value in {
        "shipping": "20",
        "price": "150",
        "krw_per_unit": "1100",
        "extras_krw": "700",
    }.items():
        form.locator(f"[name={name}]").fill(value)
    with patch.object(
        customs, "fetch_rates", return_value={"rates": {"USD": "1000"}, "day": date.today().isoformat()}
    ):
        page.locator("#fetchCustoms").click()
        expect(form.locator("[name=customs_rate]")).to_have_value("1000")
    page.locator("#previewTax").click()
    expect(page.locator("#taxResult")).to_contain_text("159,120원")
    form.locator("[name=tax_confirmed]").check()
    form.locator("[name=shipping]").fill("21")
    expect(form.locator("[type=submit]")).to_be_disabled()
    form.locator("[name=shipping]").fill("20")
    page.locator("#previewTax").click()
    form.locator("[name=tax_confirmed]").check()
    for name in ["available", "korea_delivery_or_pickup"]:
        form.locator(f"[name={name}]").select_option(label="예")
    form.locator("[name=confirmed]").check()
    form.locator("[type=submit]").click()
    expect(page.locator("#detail")).to_contain_text("346,820원")
    expect(page.locator("#detail")).to_contain_text("159,120원")


def check_forwarding(page, store):
    item = next(r for r in RELEASES.values() if r.seller == world.US)
    store.save(
        [
            Offer(
                item.bottle,
                item.seller,
                "USD",
                Decimal(140),
                None,
                None,
                None,
                True,
                None,
                item.url,
                date.today(),
                1,
                "현지 판매",
                "미국",
                "해외 공개 페이지",
                confirmed=False,
            )
        ]
    )
    page.locator('[data-tab="rare"]').click()
    page.locator("#marketCountry").select_option("미국")
    page.locator("#search").fill(item.cask)
    with patch.object(
        rates, "refresh", return_value={"USD": rates.Rate(Decimal(1400), date.today(), "테스트")}
    ):
        page.locator("#refreshFx").click()
        expect(page.locator(".amount")).to_contain_text("196,000원")
    expect(page.locator(".money")).to_contain_text("140 USD")
    expect(page.locator(".money")).to_contain_text("총액 보류")
    page.locator(".prices summary").click()
    page.locator(".prices [data-quote]").click()
    form = page.locator("#form")
    expect(form.locator("[name=method]")).to_have_value("배대지")
    expect(form.locator("[name=tax_mode]")).to_have_value("manual")
    expect(form.locator("[name=tax_mode] option[value=personal]")).to_be_disabled()
    for name, value in {"region": "가상 배송대행지", "shipping": "35", "extras_krw": "185000"}.items():
        form.locator(f"[name={name}]").fill(value)
    for name in ["available", "korea_delivery_or_pickup"]:
        form.locator(f"[name={name}]").select_option(label="예")
    form.locator("[name=confirmed]").check()
    form.locator("[type=submit]").click()
    expect(page.locator(".amount")).to_contain_text("430,000원")
    page.locator("#targetRange").check()
    expect(page.locator(".item")).to_have_count(1)


def check_minima(page, origin):
    """Inspect actual list ordering, a change of size, and the no-winner state."""
    page.goto(origin)
    page.locator('[data-tab="all"]').click()
    product = page.locator('[data-id="glenfiddich-12"]')
    product.click()
    template = json.loads(
        (Path(__file__).resolve().parents[1] / "examples/matched-offers.json").read_bytes()
    )[0]

    def quote(name, price, **fields):
        return {
            **template,
            "seller": name,
            "price": price,
            "url": "https://example.org/" + str(price),
            "sample": False,
            "observed": date.today().isoformat(),
            "note": "화면 검증용 예시",
            **fields,
        }

    def load(rows):
        page.locator("#json").set_input_files(
            {"name": "prices.json", "mimeType": "application/json", "buffer": json.dumps(rows).encode()}
        )
        expect(page.locator("#updates")).to_contain_text(f"견적 {len(rows)}건 반영")

    pending = [
        quote("품절 매장", 1, available=False),
        quote("배송 확인 전", 10, korea_delivery_or_pickup=None),
        quote("예시", 100, sample=True),
        quote("운임 미확인", 200, shipping=None),
    ]
    valid = [
        quote("기본판", 90000),
        quote("소용량", 7000, ml=50, product_name="글렌피딕 12년 50mL"),
        quote("다른 병입판", 63000, edition="Reserve"),
        quote("다른 상품", 77000, product_name="탐나불린 셰리 캐스크", edition="Sherry Cask Edition"),
    ]
    load(pending + valid)
    for order in ("low", "sticker"):
        page.locator("#sort").select_option(order)
        expect(page.locator(".item").first).to_have_attribute("data-id", "tamnavulin-sherry-cask")
        expect(product.locator(".amount")).to_contain_text("90,000원")
        expect(product).to_contain_text("700mL")
        expect(page.locator(".minimum")).to_contain_text("최저 총액 90,000원")
        expect(page.locator(".minimum")).to_contain_text("품절")
        expect(page.locator(".minimum")).to_contain_text("수령 미확인")
        expect(page.locator(".prices").filter(has_text="예시").last).to_contain_text("가상 견적")
    page.locator("#sort").select_option("low")
    page.screenshot(path=".build/matching.png", full_page=True)
    for size, amount in (("50mL", "7,000원"), ("Reserve", "63,000원"), ("700mL", "90,000원")):
        option = page.locator("#spec option").filter(has_text=size).first
        page.locator("#spec").select_option(option.get_attribute("value"))
        expect(product.locator(".amount")).to_have_text("최저 총액 " + amount)
        expect(page.locator(".minimum b")).to_have_text("최저 총액 " + amount)
        expected = "tamnavulin-sherry-cask" if size == "700mL" else "glenfiddich-12"
        expect(page.locator(".item").first).to_have_attribute("data-id", expected)
    load(pending)
    for order in ("low", "sticker"):
        page.locator("#sort").select_option(order)
        expect(page.locator(".minimum b")).to_have_text("최저 총액 보류")
        expect(product.locator(".amount")).not_to_contain_text("원")
        expect(page.locator(".trend")).to_contain_text("이력 · ")
    page.set_viewport_size({"width": 390, "height": 850})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check_barcodes(page, origin):
    page.set_viewport_size({"width": 1366, "height": 960})
    page.goto(origin)
    page.locator("#barcode").click()
    field = page.locator("#gtin")
    hits = page.locator("[data-hit]")

    def lookup(code):
        field.fill(code)
        field.press("Enter")

    lookup("5010327000177")
    expect(page.locator("#error")).to_contain_text("검증 숫자")
    lookup("10851460002205")
    expect(hits).to_be_disabled()
    expect(page.locator("#barcodeResults")).to_contain_text("포장 단위")
    if find_spec("zxingcpp") and find_spec("PIL"):
        import zxingcpp as zx
        from PIL import Image

        code = zx.create_barcode("5060210709570", zx.BarcodeFormat.EAN13)
        png = BytesIO()
        Image.fromarray(zx.write_barcode_to_image(code, scale=4)).save(png, format="PNG")
        page.locator("#barcodePhoto").set_input_files(
            {"name": "label.png", "mimeType": "image/png", "buffer": png.getvalue()}
        )
    else:
        lookup("5060210709570")
    expect(field).to_have_value("05060210709570")
    expect(hits).to_contain_text("16/182")
    page.locator("#dialog").screenshot(path=".build/gtin.png")
    hits.click()
    expect(page.locator(".item.selected")).to_have_attribute("data-id", "kilchoman-lmdw-16-182")
    expect(page.locator("#detail")).to_contain_text("05060210709570")
    page.locator("#barcode").click()
    lookup("96385074")
    expect(page.locator("#barcodeResults")).to_contain_text("미등록")
    page.locator("#close").click()
    page.locator("#manageCodes").click()
    expect(page.locator("#linkGtin")).to_be_disabled()
    page.locator("#verifyGtin").check()
    page.locator("#linkGtin").click()
    expect(page.locator("#detail")).to_contain_text("00000096385074 · 내 연결")
    page.set_viewport_size({"width": 390, "height": 850})
    page.locator("#barcode").click()
    lookup("96385074")
    expect(hits).to_contain_text("내 연결")
    assert page.locator("#dialog").evaluate("el => el.scrollWidth <= el.clientWidth")
    hits.click()
    page.locator("#manageCodes").click()
    page.once("dialog", lambda prompt: prompt.accept())
    page.locator("[data-unlink]").click()
    expect(page.locator("#updates")).to_contain_text("해제")
    expect(page.locator("#detail")).not_to_contain_text("내 연결")


if __name__ == "__main__":
    store = Store()
    with make_server(Session(store)) as server, sync_playwright() as playwright:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 960})
            check(page, f"http://127.0.0.1:{server.server_port}")
            check_forwarding(page, store)
            assert "qa-placeholder" not in "\n".join(store.db.iterdump())
            with closing(Store()) as db, make_server(Session(db)) as other:
                threading.Thread(target=other.serve_forever, daemon=True).start()
                try:
                    check_minima(page, f"http://127.0.0.1:{other.server_port}")
                    check_barcodes(page, f"http://127.0.0.1:{other.server_port}")
                finally:
                    other.shutdown()
            browser.close()
            print("Chrome smoke test passed")
        finally:
            server.shutdown()
            store.close()
