"""Deterministic differential checks. Tests never load local account or tasting files."""

import json
import unittest
from dataclasses import asdict, replace
from datetime import date
from random import Random
from unittest.mock import patch

from ddc_drink_core.notebook import Note

from dig_drink_commerce import engine
from dig_drink_commerce.adapters import drink, market
from dig_drink_commerce.adapters.offers import BOTTLES, parse_offers, parse_row
from dig_drink_commerce.comparison import batch, group_quotes
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, encode, history_trend


def quote(**fields):
    return {
        **asdict(BOTTLES[2]),
        "price": "98.75",
        "shipping": "11",
        "currency": "EUR",
        "krw_per_unit": "1550.5",
        "extras_krw": 300,
        "region": "대한민국",
        "method": "직배송",
        "available": True,
        "korea_delivery_or_pickup": True,
        "seller": "가상 판매처",
        "confirmed": True,
        "url": "https://example.org/demo",
        "observed": date.today().isoformat(),
        **fields,
    }


def tax_row(**fields):
    return quote(
        **{
            "tax_mode": "personal",
            "tax_confirmed": True,
            "tax_day": date.today().isoformat(),
            "customs_rate": "1500.000001",
            "customs_usd": "1350",
            **fields,
        }
    )


class EngineTests(unittest.TestCase):
    def test_alias_import_and_exact_specs(self):
        aliases = [
            "글렌피딕 12년",
            "Glenfiddich 12 Years Old",
            "글렌피딕 12Y 700ML",
            "Glenfiddich Our Original Twelve",
            "Glenfiddich 12y 70cl",
        ]
        rows = []
        for alias in aliases + ["글렌피딕 12년 750ml", "글렌피딕 12년 셰리 캐스크", "글렌피딕 12년 선물세트"]:
            row = quote(product_name=alias)
            del row["catalog_id"]
            rows.append(row)
        rows.append(quote(product_name="탐나불린 셰리 캐스크"))
        offers, errors = parse_offers(json.dumps(rows))
        self.assertEqual(len(offers), 5)
        self.assertEqual(len(errors), 4)
        changes = [
            {"ml": 750},
            {"abv_tenths": 430},
            {"batch": "02"},
            {"vintage": "2019"},
            {"bottles": 2},
            {"cask": "031"},
            {"edition": "Sherry"},
        ]
        offers.extend(replace(offers[0], bottle=replace(BOTTLES[2], **v)) for v in changes)
        groups = group_quotes(offers)
        self.assertEqual(groups[BOTTLES[2]], list(range(5)))
        self.assertEqual(len(groups), 8)
        self.assertEqual(batch(offers, 200000)[9].status, "묶음 · 비교 제외")

    def test_batch_error_is_per_row(self):
        data = [tax_row(), tax_row(duty_pct=101), quote(price="nan"), tax_row(price=190, duty_pct="0")]
        offers, errors = parse_offers(json.dumps(data))
        self.assertEqual(len(offers), 2)
        self.assertIn("2행", errors[0])
        self.assertIn("3행", errors[1])
        self.assertTrue(offers[0].tax["relief"])
        self.assertFalse(offers[1].tax["relief"])
        self.assertGreater(offers[1].tax["vat"], 0)

    def test_daily_minima_not_individual_prices(self):
        data = [{"day": "2026-10-01", "total": v} for v in (40000, 50000)]
        self.assertIsNone(history_trend([]))
        self.assertIsNone(history_trend(data)["change"])
        data.extend([{"day": "2026-10-05", "total": 39000}, {"day": "2026-10-05", "total": 49000}])
        self.assertEqual(
            history_trend(data), {"low": 39000, "high": 40000, "latest": 39000, "change": -1000, "days": 2}
        )

    def test_no_network_for_view(self):
        store = Store()
        self.addCleanup(store.close)
        with patch.object(market, "urlopen", side_effect=AssertionError):
            self.assertEqual(Session(store).view(1000)["engine"], engine.backend())

    def test_nested_ignored_html_tags_python_mode(self):
        doc = (
            "<title>가격</title><h1>제목</h1>"
            "<noscript><style>hidden</style>still hidden</noscript>"
            "<svg><svg>inner</svg>outer</svg>"
            "<div>700ml</div>"
        )
        with patch.object(engine, "core", None):
            page = market.Page()
            page.feed(doc)
        self.assertEqual(page.lines, ["가격", "제목", "700ml"])
        self.assertEqual(page.heading, 1)


@unittest.skipUnless(engine.core is not None, "requires matching Rust wheel")
class NativeParity(unittest.TestCase):
    def same(self, fn):
        with patch.object(engine, "core", None):
            reference = fn()
        self.assertEqual(fn(), reference)
        return reference

    def test_tax_and_price_batch(self):
        rng = Random(42)
        ids = list(drink.catalog())
        rows = [
            tax_row(
                catalog_id=ids[i % len(ids)],
                price=f"{rng.randint(1, 700)}.{rng.randrange(1000000):06}",
                ml=rng.choice([330, 375, 700, 750, 1000, 1001]),
                shipping=str(rng.randint(0, 50)),
                duty_pct=rng.choice(["0", "7.3456", 20, 30]),
                tax_mode=rng.choice(["personal", "full"]),
            )
            for i in range(1997)
        ]
        rows += [
            quote(price="10.50", shipping=0, krw_per_unit=1),
            quote(price="11.50", shipping=0, krw_per_unit=1),
            quote(price="999999999.999999", shipping=0, krw_per_unit="999999999.999999"),
        ]
        for row in rows:
            if release := drink.RELEASES.get(row["catalog_id"]):
                row.update(asdict(release.bottle))
        raw = json.dumps(rows)

        def run():
            offers, errors = parse_offers(raw)
            self.assertEqual(errors, [])
            return ([o.tax for o in offers], batch(offers, 170000))

        with (
            patch.object(engine.core, "prices", wraps=engine.core.prices) as prices,
            patch.object(engine.core, "taxes", wraps=engine.core.taxes) as taxes,
        ):
            self.same(run)
            self.assertEqual(prices.call_count, 1)
            self.assertEqual(taxes.call_count, 1)
            self.assertEqual(len(prices.call_args.args[0]), 2000)

    def test_recommendation_feedback_and_negative_passages(self):
        j = drink.Journal()
        j.add(
            [
                Note("2026-10-01", "예제 A", "바닐라와 바나나 향이 좋았다. 무화과 향이 별로였다."),
                Note("2026-10-02", "예제 B", "바닐라 향이 좋았다. 무화과 향은 안 느껴졌다."),
                Note("2026-10-03", "예제 C", "서양배 4/5. 친구는 피트가 좋았다."),
                Note("2026-10-04", "솔송주", "솔향이 좋았다."),
            ]
        )
        j.records[1].feedback.append(("무화과", "느꼈음", "좋았음"))
        with patch.object(engine.core, "rank", wraps=engine.core.rank) as rank:
            result = self.same(lambda: [(s.product.catalog_id, s.evidence_text()) for s in j.suggestions()])
            self.assertTrue(result)
            rank.assert_called_once()
            self.assertNotIn("예제", str(rank.call_args))
            self.assertNotIn("solsongju-13", dict(result))

    def test_view_state_history_and_notifications(self):
        def run():
            store = Store()
            try:
                s = Session(store)
                s.imported = [parse_row(tax_row(seller=f"예제 {i}", price=25 + i)) for i in range(6)]
                store.watch(BOTTLES[2], 500000)
                state = s.view(150000)
                state.pop("engine")
                for notice in state["notices"]:
                    notice.pop("created")
                self.assertEqual(len(state["notices"]), 1)
                return encode(state)
            finally:
                store.close()

        self.same(run)

    def test_native_fetch_restricts_targets(self):
        self.assertEqual(
            set(engine.core.allowed_urls()), {u for v in market.storefronts().values() for u in v.values()}
        )
        for url in ("https://example.org", "http://127.0.0.1", "https://dailyshot.co/m/item/4330?unknown"):
            with self.assertRaises(ValueError):
                engine.core.fetch(url)

    def test_parsing_and_blocked_requests(self):
        doc = """<title>가격</title><h1>시음 &amp; 비교</h1><svg><svg>inner</svg>ignored</svg>
            <noscript><style>.a{}</style>still ignored</noscript><div> 700ml </div>
            <script type="application/ld+json">{"@graph":[
              {"@type":["Product","IndividualProduct"],"name":"솔송주"},
              {"@type":"ProductGroup","brand":"Glenfiddich","hasVariant":[
                {"name":"50mL","offers":{"price":7000}},
                {"@type":"Product","name":"700mL","offers":{"price":90000}}
              ]}
            ]}</script>"""

        def run():
            p = market.Page()
            p.feed(doc)
            return p.lines, p.heading, p.products

        self.same(run)
        with (
            patch.object(engine.core, "fetch", return_value=(403, b"")),
            patch.object(market, "python_open", side_effect=AssertionError),
        ):
            rows, errors = market._refresh_shop(market.WHISKYSITE)
            self.assertFalse(rows)
            self.assertEqual(len(errors), 1)
            self.assertIn("403", errors[0])
