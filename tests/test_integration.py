import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import ddc_drink_core
import ddc_fcc_pricing
from ddc_drink_core.catalog import load_catalog
from ddc_drink_core.discovery import Tasting, discover
from ddc_drink_core.notebook import Note

from dig_drink_commerce.__main__ import demo, sample_quotes
from dig_drink_commerce.comparison import compare, evaluate


class PackageTests(unittest.TestCase):
    def test_locked_commits(self):
        lock = json.loads((Path(__file__).parents[1] / "sources.lock.json").read_text(encoding="utf-8"))
        for package in (ddc_drink_core, ddc_fcc_pricing):
            self.assertEqual(package.UPSTREAM_COMMIT, lock[package.__name__]["commit"])

    def test_demo_offline(self):
        output = io.StringIO()
        with patch("socket.socket.connect", side_effect=AssertionError("network")), redirect_stdout(output):
            demo(150000)
        text = output.getvalue()
        self.assertIn("선호 근거 바닐라", text)
        self.assertIn("선호 근거 무화과", text)
        self.assertIn("해외 C · 비용 미확인", text)
        self.assertIn("해외 E · 예산 이내 · 146,800원", text)
        self.assertIn("국내 D · 예산 초과 · 159,000원", text)
        self.assertNotIn("연습용 시음 A", text)

    def test_already_tasted(self):
        products = load_catalog()
        tasted = next(p for p in products if p.catalog_id == "tamnavulin-sherry-cask")
        note = Note("2026-01-01", tasted.name, "바닐라 향과 무화과 향이 좋았다.")
        picks = discover(products, [Tasting(note, "sample", key=tasted.key)])
        self.assertNotIn(tasted, [pick.product for pick in picks])
        self.assertIn("redbreast-lustau", [pick.product.catalog_id for pick in picks])


class OfferTests(unittest.TestCase):
    def setUp(self):
        self.target, self.offers = next(iter(sample_quotes().items()))
        self.foreign = self.offers[1]

    def test_landed_price_and_sorting(self):
        rows = compare(self.target, self.offers[::-1], 60000)
        self.assertEqual([row.total_krw for row in rows], [58000, 61100, None])
        self.assertEqual(rows[1].per_100ml, 8729)
        self.assertEqual([row.status for row in rows], ["예산 이내", "예산 초과", "비용 미확인"])

    def test_exact_budget_and_zero_charges(self):
        offer = replace(self.foreign, shipping=Decimal(0), extras_krw=0)
        self.assertEqual(evaluate(self.target, offer, 37800).status, "예산 이내")
        self.assertEqual(evaluate(self.target, offer, 37799).status, "예산 초과")

    def test_round_once_on_subtotal(self):
        offer = replace(
            self.foreign,
            price=Decimal("5.25"),
            shipping=Decimal("5.25"),
            krw_per_unit=Decimal(1),
            extras_krw=1,
        )
        self.assertEqual(evaluate(self.target, offer, 11).total_krw, 11)

    def test_unknown_or_unavailable(self):
        for name in ("shipping", "extras_krw", "krw_per_unit", "available", "korea_delivery_or_pickup"):
            with self.subTest(name=name):
                row = evaluate(self.target, replace(self.foreign, **{name: None}), 999999)
                self.assertIsNone(row.total_krw)
                self.assertIn("미확인", row.status)
        for name in ("available", "korea_delivery_or_pickup"):
            row = evaluate(self.target, replace(self.foreign, **{name: False}), 999999)
            self.assertIsNone(row.total_krw)

    def test_mismatched_bottle(self):
        for change in ({"ml": 750}, {"edition": "2024"}, {"abv_tenths": 460}, {"catalog_id": "other"}):
            row = evaluate(replace(self.target, **change), self.foreign, 150000)
            self.assertEqual(row.status, "규격 불일치")
            self.assertIsNone(row.total_krw)

    def test_invalid_costs(self):
        for change in (
            {"price": Decimal("NaN")},
            {"shipping": Decimal("-0.1")},
            {"extras_krw": -1},
            {"krw_per_unit": Decimal(0)},
            {"currency": "KRW"},
            {"currency": "ZZZ"},
            {"price": Decimal(999999999)},
            {"price": Decimal("0.0000001")},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate(self.target, replace(self.foreign, **change), 150000)


if __name__ == "__main__":
    unittest.main()
