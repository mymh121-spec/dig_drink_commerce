"""Synthetic catalog, storefront, exchange rate and forwarding checks. No network calls."""

import json
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.response import addinfourl

from dig_drink_commerce.__main__ import report
from dig_drink_commerce.adapters import market, rates, world
from dig_drink_commerce.adapters.offers import parse_row
from dig_drink_commerce.adapters.releases import COUNTRIES, RELEASES
from dig_drink_commerce.comparison import evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store

TODAY = date.today()
NEW = [r for r in RELEASES.values() if r.seller in world.MARKETS]


def fixture(r):
    offer = {
        "@type": "Offer",
        "priceCurrency": world.MARKETS[r.seller][1],
        "url": r.url,
        "availability": "https://schema.org/InStock",
        "price": "1200",
    }
    product = {"@type": "Product", "name": r.title, "offers": offer}
    strength = r.abv_tenths / 10
    lines = {
        world.JP: [
            "価格：",
            "税込",
            "1,200",
            "円",
            "カートに入れる",
            f"{strength:.1f}% vol.",
            "Volume(容量)",
            "700ml",
        ],
        world.TW: ["PX", "700ml Single Malt", "$ 1,200", "立即詢價", f"{strength:g}°"],
        world.DJ: ["NT$1,200", "酒精類商品不能直接購買", "容量 :700ml", f"酒精濃度:{strength:g}%"],
        world.FR: [f"{strength:g}%", "70cL", "1200.00 €", f"n°{r.cask}", "Ajouter au panier"],
        world.US: [
            "Whisky | 700ml",
            "$1200.00",
            "Add to cart",
            "Cask #",
            r.cask,
            "Total Bottles",
            str(r.outturn),
            "Abv",
            f"{strength:g}%",
        ],
        world.IT: [
            "70cl",
            f"{strength}%".replace(".", ","),
            "€",
            "1500,00",
            "€",
            "1200,00",
            "Aggiungi al carrello",
        ],
        world.ES: [
            "1200,00 €",
            "PWH027",
            "Añadir a la cesta",
            "Disponible",
            "720 botellas de la barrica Nº 104, 13 años",
        ],
        world.DE: ["1200,00 €", "0.7 Liter", "In den Warenkorb"],
    }[r.seller]
    raw = f'<link rel="canonical" href="{r.url}"><h1>{r.title}</h1>'
    raw += "".join(f"<p>{line}</p>" for line in lines)
    if r.seller == world.DE:
        return (
            raw
            + '<meta itemprop="price" content="1200"><meta itemprop="priceCurrency" content="EUR"><link itemprop="availability" href="https://schema.org/InStock">'
        )
    if r.seller == world.IT:
        return raw + '<script>{"product":{"id":3997,"priceCents":120000,"currency":"EUR"}}</script>'
    return raw + f'<script type="application/ld+json">{json.dumps(product)}</script>'


def read(r, html=None):
    return market.read_overseas(r.seller, (r.bottle, r.title, r.url), html or fixture(r), TODAY)


def listing(seller):
    return next(r for r in NEW if r.seller == seller)


class WorldTests(unittest.TestCase):
    def test_listing_gtin_does_not_leak_from_widgets(self):
        r = listing(world.DE)
        page = fixture(r) + '<aside data-gtin="5010327000176"></aside>'
        self.assertFalse(read(r, page).gtin)
        meta = '<meta itemprop="gtin13" content="{}">'
        self.assertEqual(read(r, page + meta.format(r.gtin)).gtin, "0" + r.gtin)
        with self.assertRaisesRegex(ValueError, "다른 바코드"):
            read(r, page + meta.format("5010327000176"))
        with self.assertRaisesRegex(ValueError, "서로 다른"):
            read(r, page + meta.format(r.gtin) + meta.format("5010327000176"))

    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)
        self.session = Session(self.store)

    def test_all_public_listings_are_previews(self):
        self.assertEqual(len(NEW), 14)
        self.assertEqual(len(market.LISTINGS), 13)
        self.assertEqual(
            COUNTRIES, ("일본", "대만", "프랑스", "미국", "이탈리아", "스페인", "독일", "네덜란드", "영국")
        )
        for r in NEW:
            with self.subTest(product=r.id):
                row = read(r)
                self.assertEqual(row.price, 1200)
                self.assertEqual(row.currency, world.MARKETS[r.seller][1])
                self.assertIs(row.available, None if r.seller in (world.TW, world.DJ) else True)
                self.assertIsNone(evaluate(r.bottle, row, 1500000).total_krw)
                self.assertFalse(row.confirmed)
                with self.assertRaises(ValueError):
                    read(r, fixture(r).replace(r.title, "Wrong release", 1))

    def test_stock_and_mismatched_listing(self):
        jp = listing(world.JP)
        self.assertFalse(read(jp, fixture(jp).replace("カートに入れる", "SOLD OUT")).available)
        for seller, old, new in [
            (world.JP, "1,200", "1,201"),
            (world.FR, "70cL", "75cL"),
            (world.TW, "TWD", "USD"),
            (world.DJ, "NT$1,200", "NT$1,000"),
            (world.US, ">807020<", ">807021<"),
            (world.IT, "120000", "150000"),
            (world.ES, "PWH027", "PWH028"),
            (world.ES, "Nº 104", "Nº 105"),
            (world.DE, "0.7 Liter", "0.5 Liter"),
        ]:
            r = listing(seller)
            with self.subTest(seller=seller), self.assertRaises(ValueError):
                read(r, fixture(r).replace(old, new))
        # Equivalent L / cL / mL notations for the same 700 mL bottle pass validation.
        for seller, old, eq in [
            (world.DE, "0.7 Liter", "0,70 L"),
            (world.FR, "70cL", "0.7L"),
            (world.JP, "700ml", "70cl"),
            (world.US, "700ml", "70cl"),
        ]:
            r = listing(seller)
            self.assertEqual(read(r, fixture(r).replace(old, eq)).bottle, r.bottle)
        de = listing(world.DE)
        with self.assertRaises(ValueError):
            read(de, fixture(de).replace("<p>0.7 Liter</p>", "<p>0.7 Liter</p><p>0.5 Liter</p>"))

    def test_krw_base_reciprocal_and_fallback(self):
        data = [
            {"base": "KRW", "quote": code, "date": TODAY.isoformat(), "rate": 0.025} for code in rates.CODES
        ]
        data[0]["rate"] = 0.1
        data[-1]["rate"] = 0
        response = addinfourl(BytesIO(json.dumps(data).encode()), {}, rates.LATEST, 200)
        with (
            patch.object(rates, "urlopen", return_value=response),
            patch.object(rates.fcc, "frankfurter_fiat_rates", return_value={}) as fallback,
            patch.object(rates.fcc, "fiat_rates", return_value={}),
        ):
            result = rates.refresh()
        fallback.assert_called_once_with(["GBP"])
        self.assertNotIn("GBP", result)
        self.assertEqual(result["TWD"].rate, 40)
        self.assertEqual(result["JPY"].rate, 10)
        self.assertEqual(str(result["TWD"].rate), "40")
        self.assertEqual(str(result["JPY"].rate), "10")

    def test_rates_format_plain_decimal_without_scientific_notation(self):
        payload = {
            "USD": {"rate_date": TODAY.isoformat(), "krw_per_unit": "1400.000000"},
            "EUR": {"rate_date": TODAY.isoformat(), "krw_per_unit": "1450.500000"},
            "JPY": {"rate_date": TODAY.isoformat(), "krw_per_unit": "10.000000"},
            "GBP": {"rate_date": TODAY.isoformat(), "krw_per_unit": "0.000001"},
            "TWD": {"rate_date": TODAY.isoformat(), "krw_per_unit": "40"},
        }
        with (
            patch.object(rates, "_latest", return_value=payload),
            patch.object(rates.fcc, "frankfurter_fiat_rates", side_effect=AssertionError),
            patch.object(rates.fcc, "fiat_rates", return_value={}),
        ):
            result = rates.refresh(TODAY)
        self.assertEqual(
            {k: str(v.rate) for k, v in result.items()},
            {"USD": "1400", "EUR": "1450.5", "JPY": "10", "GBP": "0.000001", "TWD": "40"},
        )
        self.store.set_rates(result)
        output = StringIO()
        with redirect_stdout(output):
            report(self.session.view(1500000))
        self.assertIn("USD 1단위 = 1400원", output.getvalue())
        self.assertNotIn("E+", output.getvalue())
        # Legacy scientific notation already stored in SQLite also loads cleanly.
        self.store.db.execute(
            "UPDATE rates SET data=? WHERE code='USD'",
            (json.dumps({"day": TODAY.isoformat(), "rate": "1.4E+3", "source": "Frankfurter"}),),
        )
        self.assertEqual(str(self.store.rates()[0]["USD"].rate), "1400")

    def test_newest_published_business_day_per_currency(self):
        monday = date(2026, 12, 21)
        base = {code: {"rate_date": "2026-12-18", "krw_per_unit": "10"} for code in rates.CODES}
        secondary = {
            "JPY": {"rate_date": "2026-12-21", "krw_per_unit": "9"},
            "TWD": {"rate_date": "2026-12-17", "krw_per_unit": "11"},
            "USD": {"rate_date": "2026-12-22", "krw_per_unit": "1234"},
        }
        with (
            patch.object(rates, "_latest", return_value=base),
            patch.object(rates.fcc, "frankfurter_fiat_rates", side_effect=AssertionError),
            patch.object(rates.fcc, "fiat_rates", return_value=secondary),
        ):
            result = rates.refresh(monday)
        self.assertEqual(result["JPY"].rate, 9)
        self.assertEqual(result["JPY"].source, "한국은행 ECOS")
        self.assertEqual(result["TWD"].rate, 10)
        self.assertEqual(result["USD"].day, date(2026, 12, 18))

    def test_fx_only_and_country_report(self):
        tw = listing(world.TW)
        self.store.save([read(tw), read(listing(world.JP))])
        self.store.watch(tw.bottle, 1500000)
        fx = rates.Rate(Decimal("40.501"), TODAY, "Frankfurter")
        with (
            patch.object(rates, "refresh", return_value={"TWD": fx}),
            patch.object(market, "refresh_overseas", side_effect=AssertionError),
        ):
            state = self.session.action({"op": "fx"})
        bottle = next(p for p in state["items"] if p["id"] == tw.id)["bottles"][0]
        self.assertEqual(bottle["rows"][0]["price_krw"], 48601)
        self.assertFalse(bottle["history"])
        self.assertFalse(state["notices"])
        output = StringIO()
        with redirect_stdout(output):
            report(state, country="대만")
        self.assertIn("상품가 약 48,601원", output.getvalue())
        self.assertIn("매장 문의 전용", output.getvalue())
        self.assertNotIn(world.JP, output.getvalue())
        self.assertNotIn("None병", output.getvalue())
        self.session.update_rates({"TWD": replace(fx, day=TODAY - timedelta(days=1))})
        self.assertEqual(self.store.rates()[0]["TWD"], fx)
        self.session.update_rates({})
        self.assertIsNone(
            rates.display_krw(next(r for r in self.session.quotes() if r.seller == world.TW), {"TWD"})
        )

    def test_forwarding_needs_complete_confirmed_costs(self):
        r = listing(world.US)
        fields = dict(
            **asdict(r.bottle),
            seller=r.seller,
            url=r.url,
            method="배대지",
            region="가상 배송대행지",
            currency="USD",
            price="140",
            shipping="35",
            krw_per_unit="1400",
            extras_krw=185000,
            available=True,
            confirmed=True,
            observed=TODAY.isoformat(),
            korea_delivery_or_pickup=True,
        )
        row = parse_row(fields)
        self.assertEqual(evaluate(r.bottle, row, 1500000).total_krw, 430000)
        self.assertEqual(rates.display_krw(row, {"USD"}), 196000)
        self.assertIsNone(rates.display_krw(replace(row, rate_day=TODAY - timedelta(days=8))))
        for field in ["shipping", "extras_krw", "korea_delivery_or_pickup", "available"]:
            incomplete = parse_row({**fields, field: None})
            self.assertIsNone(evaluate(r.bottle, incomplete, 1500000).total_krw)

    def test_fx_30day_public_history_comparison(self):
        current = {
            "USD": rates.Rate(Decimal(1430), TODAY, "Frankfurter"),
            "EUR": rates.Rate(Decimal(1500), TODAY, "Frankfurter"),
        }
        past_day = (TODAY - timedelta(days=30)).isoformat()
        raw_json = (
            f'[{{"base":"KRW","quote":"USD","date":"{past_day}","rate":0.0007142857142857143}},'
            f'{{"base":"KRW","quote":"EUR","date":"{past_day}","rate":0.0006666666666666666}}]'
        )
        target_url = f"{rates.LATEST}&date={past_day}"
        response = addinfourl(BytesIO(raw_json.encode()), {}, target_url, 200)
        with (
            patch.object(rates, "urlopen", return_value=response),
            patch.object(rates, "refresh", return_value={}),
        ):
            trend = rates.compare_history(current, days=30, today=TODAY)
        by_code = {x["code"]: x for x in trend["items"]}
        self.assertEqual((by_code["USD"]["past"], by_code["USD"]["diff"]), ("1400", "+30"))
        self.assertGreater(by_code["USD"]["pct"], 2.0)
        self.assertEqual((by_code["EUR"]["diff"], by_code["EUR"]["pct"]), ("0", 0.0))
