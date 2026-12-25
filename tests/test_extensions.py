import json
import threading
import unittest
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.response import addinfourl

from dig_drink_commerce import engine
from dig_drink_commerce.adapters import customs, freellmapi, market, rates
from dig_drink_commerce.adapters.drink import catalog
from dig_drink_commerce.adapters.offers import BOTTLES, parse_offers, parse_row
from dig_drink_commerce.comparison import evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store

TODAY = date.today()
DAY = TODAY.isoformat()


def sample(**kwargs):
    return {
        **asdict(BOTTLES[0]),
        "seller": "예시",
        "currency": "USD",
        "price": "150",
        "shipping": "20",
        "krw_per_unit": "1100",
        "extras_krw": 700,
        "available": True,
        "korea_delivery_or_pickup": True,
        "method": "직배송",
        "region": "대한민국",
        "confirmed": True,
        "observed": DAY,
        "url": "https://example.org/bottle",
        "tax_mode": "personal",
        "tax_day": DAY,
        "customs_rate": "1000",
        "customs_usd": "1000",
        "tax_confirmed": True,
        **kwargs,
    }


class TaxTests(unittest.TestCase):
    def test_personal_threshold_separated_shipping_and_forex(self):
        row = parse_row(sample(ml=1000))
        t = row.tax
        self.assertTrue(t["relief"])
        self.assertEqual(
            (t["base"], t["duty"], t["liquor"], t["education"], t["vat"]), (170000, 0, 122400, 36720, 0)
        )
        self.assertEqual(evaluate(row.bottle, row, 1).total_krw, 187000 + 159120 + 700)
        for change in ({"ml": 1001}, {"price": "150.000001"}, {"tax_mode": "full"}):
            with self.subTest(change=change):
                self.assertEqual(parse_row(sample(**change)).tax["duty"], 51000)

    def test_foreign_currency_before_rounding(self):
        row = sample(currency="EUR", customs_rate="1500", price="100", shipping="50")
        self.assertTrue(customs.estimate(row)["relief"])
        self.assertFalse(customs.estimate({**row, "price": "100.000001"})["relief"])

    def test_tariff_does_not_remove_vat(self):
        t = parse_row(sample(price=180, duty_pct=20, tax={"total": 0})).tax
        self.assertEqual(
            (t["duty"], t["liquor"], t["education"], t["vat"], t["total"]),
            (40000, 172800, 51840, 46464, 311104),
        )
        t = parse_row(sample(price=180, duty_pct=0)).tax
        self.assertEqual((t["duty"], t["vat"]), (0, 38720))

    def test_categories(self):
        for category, ml, liquor, education in [
            ("맥주", 500, 442, 132),
            ("와인", 750, 51000, 5100),
            ("약주", 500, 51000, 0),
            ("진", 700, 122400, 36720),
        ]:
            pid = next(k for k, p in catalog().items() if p.category == category)
            row = sample(catalog_id=pid, ml=ml)
            t = customs.estimate(row)
            self.assertEqual((t["liquor"], t["education"]), (liquor, education))
            if category == "진":
                with self.assertRaises(ValueError):
                    customs.estimate({**row, "tax_mode": "full"})

    def test_fail_closed_and_no_double_charge(self):
        for change in [
            {"included": True, "extras_krw": 0},
            {"shipping": None},
            {"tax_confirmed": False},
            {"bottles": 2},
            {"customs_rate": "NaN"},
            {"customs_rate": 1234},
            {"method": "픽업"},
            {"tax_mode": "manual"},
            {"region": "미국"},
            {"tax_day": ""},
            {"duty_pct": -1},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse_row(sample(**change))
        row = parse_row(sample(extras_krw=None))
        self.assertIsNone(evaluate(row.bottle, row, 10**6).total_krw)
        rows, errors = parse_offers(json.dumps([sample(tax_confirmed=False), sample()]))
        self.assertEqual((len(rows), len(errors)), (1, 1))

    def test_tax_saved_and_recheck(self):
        store = Store()
        self.addCleanup(store.close)
        row = parse_row(sample())
        store.save([row])
        self.assertEqual(store.offers(), [row])
        store.watch(row.bottle, 350000)
        store.observe([row], TODAY + timedelta(days=1))
        self.assertFalse(store.notices())
        store.observe(store.offers(), TODAY)
        self.assertEqual(store.notices()[0]["total"], 346820)

    def test_customs_rates(self):
        page = "\n".join(f'xList["{code}"] = "8.5709";' for code in (*customs.CODES, "JPY"))
        result = customs.parse_rates(page)
        self.assertEqual(result["JPY"], "8.5709")
        self.assertEqual(result["KRW"], "1")
        for bad in (page.replace("USD", "XXX"), page + '\nxList["JPY"]="20";'):
            with self.assertRaises(ValueError):
                customs.parse_rates(bad)

    def test_tax_with_product_name_and_gtin_without_catalog_id(self):
        by_name = sample(product_name="탐나불린 셰리 캐스크 700ml")
        del by_name["catalog_id"]
        by_gtin = sample(**asdict(BOTTLES[2]), gtin="5010327000176")
        del by_gtin["catalog_id"]
        broken = sample(product_name="없는 제품")
        del broken["catalog_id"]
        rows, errors = parse_offers(json.dumps([by_name, broken, by_gtin]))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(errors), 1)
        self.assertEqual(rows[0].bottle, BOTTLES[0])
        self.assertEqual(rows[0].tax["total"], 159120)
        self.assertEqual(rows[1].bottle, BOTTLES[2])
        self.assertEqual(rows[1].tax["total"], 159120)
        missing = sample()
        del missing["catalog_id"]
        with self.assertRaises(ValueError):
            customs.estimate(missing)

    def test_breakeven_allowance_and_tariff_guide(self):
        self.assertIn("2208.30", customs.TARIFF_GUIDE["위스키"]["hs"])
        self.assertIn("2208.50", customs.TARIFF_GUIDE["진"]["hs"])
        # $140 bottle at 1,400 KRW/USD = 196,000 KRW (<= $150 relief: 93.6% liquor+edu tax = 183,456 KRW).
        under = customs.breakeven_allowance(196000, 700, "위스키", 300000, "한 병 예산", Decimal(1400))
        self.assertTrue(under["relief"])
        self.assertEqual(under["min_tax_krw"], 183456)
        self.assertEqual(under["after_tax_krw"], 300000 - 196000 - 183456)
        no_fx = customs.breakeven_allowance(196000, 700, "위스키", 300000, "국내 최저가", None)
        self.assertIsNone(no_fx["min_tax_krw"])
        self.assertEqual(no_fx["gross_krw"], 104000)

        store = Store()
        self.addCleanup(store.close)
        s = Session(store)
        store.set_rates(
            {
                "EUR": rates.Rate(Decimal(1500), TODAY, "Frankfurter"),
                "USD": rates.Rate(Decimal(1400), TODAY, "Frankfurter"),
            }
        )
        live = OverseasTests().read()
        store.save([live])
        state = s.view(300000)
        self.assertEqual(state["domestic_count"], 9)
        self.assertIn("위스키", state["tariffs"])
        item = next(p for p in state["items"] if p["id"] == live.bottle.catalog_id)
        overseas_row = next(r for r in item["bottles"][0]["rows"] if r["source"] == "해외 공개 페이지")
        self.assertIsNotNone(overseas_row["allowance"])
        self.assertEqual(overseas_row["allowance"]["ceiling_kind"], "한 병 예산")


class OverseasTests(unittest.TestCase):
    def read(self, shop=market.WHISKYSITE, detail="", change=None):
        listing = market.LISTINGS[shop][0]
        nl = shop == market.WHISKYSITE
        title = "Tamnavulin Sherry Cask 0,70 ltr 40%" if nl else "Glenfiddich 12 Year Old Whisky 40%"
        info = {
            "@type": "Offer",
            "url": listing[2],
            "price": "40.99",
            "priceCurrency": "EUR" if nl else "GBP",
            "availability": "https://schema.org/InStock",
            **(change or {}),
        }
        obj = {"@type": "Product", "name": ("Tamnavulin " if nl else "") + title, "offers": info}
        page = f'<title>{title}</title><script type="application/ld+json">{json.dumps([obj] if nl else obj)}</script><h1>{title}</h1><p>{"€40,99" if nl else "£40.99"}</p>{detail}'
        return market.read_overseas(shop, listing, page, TODAY)

    def test_schema_and_price(self):
        row = self.read()
        self.assertEqual(row.price, Decimal("40.99"))
        self.assertTrue(row.available)
        self.assertIsNone(row.shipping)
        self.assertIsNone(row.korea_delivery_or_pickup)
        self.assertIsNone(evaluate(row.bottle, row, 1000000).total_krw)
        for change in [
            {"url": "https://example.org/x"},
            {"price": "40.98"},
            {"priceCurrency": "USD"},
            {"price": "NaN"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.read(change=change)

    def test_uk_volume_strength_and_stock(self):
        row = self.read(market.WIO, "Size: 70cl ABV: 40%", {"availability": "https://schema.org/OutOfStock"})
        self.assertEqual(evaluate(row.bottle, row, 1).status, "품절")
        for detail in ("Size: 75cl ABV: 40%", "Size: 70cl ABV: 46%"):
            with self.assertRaises(ValueError):
                self.read(market.WIO, detail)

    def test_failure_preserves_manual_record_and_marks_source(self):
        store = Store()
        self.addCleanup(store.close)
        s = Session(store)
        live = self.read()
        manual = replace(parse_row(sample()), seller=live.seller, url=live.url)
        store.save([live, manual])
        with (
            patch.object(rates, "refresh", return_value={}),
            patch.object(market, "refresh_domestic", return_value=([], [])),
            patch.object(market, "refresh_overseas", return_value=([], ["실패"])),
        ):
            s.update()
        self.assertIn(manual, s.quotes())
        self.assertTrue(next(x for x in s.quotes() if x.source == live.source).blocked)

    def test_python_urlopen_blocks_redirects_and_daily_checks(self):
        seen = []

        class Redirector(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append(self.path)
                if self.path == "/start":
                    self.send_response(302)
                    self.send_header("Location", "/secret")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"secret")

        with ThreadingHTTPServer(("127.0.0.1", 0), Redirector) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{server.server_port}/start"
            try:
                with patch.object(engine, "core", None), self.assertRaises(HTTPError) as ctx:
                    market.urlopen(origin, timeout=5)
                self.assertEqual(ctx.exception.code, 302)
                with patch.object(customs, "KCS", origin), self.assertRaisesRegex(ValueError, "주소 변경"):
                    customs.fetch_rates()
                with patch.object(rates, "LATEST", origin), self.assertRaises(HTTPError):
                    rates._latest(["USD"])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(seen, ["/start", "/start", "/start"])

        def changed_query(url, *, timeout):
            return addinfourl(BytesIO(b"<html></html>"), {}, url + "?item=999999", 200)

        def oversized(url, *, timeout):
            return addinfourl(BytesIO(b"a" * 2_000_001), {}, url, 200)

        with patch.object(market, "urlopen", changed_query):
            rows, errors = market._refresh_daily()
            self.assertFalse(rows)
            self.assertTrue(all("주소 변경" in err for err in errors))
        with patch.object(market, "urlopen", oversized):
            rows, errors = market._refresh_daily()
            self.assertFalse(rows)
            self.assertEqual(len(errors), len(market.DOMESTIC))


FILTER = {"category": "위스키", "include": ["바닐라"], "exclude": ["피트"], "budget_krw": 150000}
QUERY = {
    "op": "llm_search",
    "gateway": "desktop",
    "key": "test-placeholder",
    "query": "15만원 바닐라 위스키 피트 제외",
}


class LLMTests(unittest.TestCase):
    def test_local_http_contract(self):
        calls = []

        class Gateway(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.path, self.headers.get("Authorization"), None))
                self.reply({"data": [{"id": "auto"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, self.headers.get("Authorization"), body))
                self.reply(
                    {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(FILTER)}}]}
                )

            def reply(self, payload):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

        with (
            ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as server,
            patch.dict(freellmapi.PORTS, desktop=server.server_port),
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertEqual(freellmapi.handle({**QUERY, "op": "llm_check"}), {"count": 1})
                self.assertEqual(freellmapi.handle({**QUERY, "journal": "private_note"}), FILTER)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(calls[0], ("/v1/models", "Bearer test-placeholder", None))
        path, auth, body = calls[1]
        self.assertEqual((path, auth), ("/v1/chat/completions", "Bearer test-placeholder"))
        self.assertEqual(body["messages"][1], {"role": "user", "content": QUERY["query"]})
        self.assertFalse(body["stream"])
        self.assertNotIn("test-placeholder", json.dumps(body))
        self.assertNotIn("private_note", json.dumps(body))

    def test_no_key_private_or_arbitrary_host(self):
        with patch.object(freellmapi, "_request") as send:
            for change in [
                {"key": ""},
                {"query": "test@example.org"},
                {"query": QUERY["key"]},
                {"gateway": "https://example.org"},
                {"query": r"C:\Users\example.txt"},
            ]:
                with self.assertRaises(ValueError):
                    freellmapi.handle({**QUERY, **change})
            send.assert_not_called()

    def test_malformed_timeout_and_untrusted_fields(self):
        for patch_data in [
            {"budget_krw": True},
            {"currency": "EUR"},
            {"price": 10},
            {"category": "기타"},
            {"include": ["피트"]},
            {"include": ["없는 향"]},
        ]:
            with self.assertRaises(ValueError):
                freellmapi.validate({**FILTER, **patch_data})
        for reason, body in [("length", json.dumps(FILTER)), ("stop", "{"), ("stop", "[]")]:
            with (
                patch.object(
                    freellmapi,
                    "_request",
                    return_value={"choices": [{"finish_reason": reason, "message": {"content": body}}]},
                ),
                self.assertRaises(ValueError),
            ):
                freellmapi.handle(QUERY)
        with (
            patch.object(freellmapi.HTTPConnection, "request", side_effect=TimeoutError),
            self.assertRaisesRegex(ValueError, "포트"),
        ):
            freellmapi.handle(QUERY)

    def test_server_endpoints_and_watch_cli_report(self):
        import io
        import re
        from contextlib import redirect_stdout
        from http.client import HTTPConnection

        from dig_drink_commerce.__main__ import report_watches
        from dig_drink_commerce.adapters import barcodes
        from dig_drink_commerce.server import make_server

        store = Store()
        self.addCleanup(store.close)
        session = Session(store)
        with make_server(session) as server:
            self.assertTrue(server.daemon_threads)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host = f"127.0.0.1:{server.server_port}"
            try:
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                conn.request("GET", "/", headers={"Host": host})
                res = conn.getresponse()
                html = res.read().decode()
                self.assertIn("media-src 'self' blob:", res.getheader("Content-Security-Policy"))
                token = re.search(r'<meta name="session" content="([0-9a-f]+)"', html)[1]

                headers = {
                    "Host": host,
                    "Origin": "http://" + host,
                    "X-Session": token,
                    "Content-Type": "application/json",
                }
                with patch.object(
                    barcodes,
                    "lookup_open_facts",
                    return_value={"gtin": "05010327000176", "found": True, "name": "Glenfiddich 12"},
                ):
                    conn.request(
                        "POST", "/api", json.dumps({"op": "open_facts", "gtin": "5010327000176"}), headers
                    )
                    facts = json.loads(conn.getresponse().read())
                    self.assertTrue(facts["found"])

                with patch.object(
                    rates,
                    "compare_history",
                    return_value={"days": 30, "target_day": "2026-11-25", "items": []},
                ):
                    conn.request("POST", "/api", json.dumps({"op": "fx_trend"}), headers)
                    trend = json.loads(conn.getresponse().read())
                    self.assertEqual(trend["days"], 30)
                conn.close()
            finally:
                server.shutdown()
                thread.join()

        out = io.StringIO()
        with redirect_stdout(out):
            report_watches(session.view(150000))
        self.assertIn("새 목표가 알림 없음", out.getvalue())
