import json
import threading
import unittest
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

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
