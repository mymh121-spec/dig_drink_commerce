"""Regression cases for exact listings, separate releases and trustworthy minima."""

import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import permutations

from dig_drink_commerce.__main__ import report
from dig_drink_commerce.adapters import korean, market
from dig_drink_commerce.adapters.offers import BOTTLES, parse_offers, parse_row
from dig_drink_commerce.adapters.releases import RELEASES
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, key

TODAY = date.today()
BASE = BOTTLES[2]


def quote(bottle=BASE, seller="본품", price=90000, **changes):
    return {
        **asdict(bottle),
        "seller": seller,
        "url": "https://example.org/quote",
        "region": "서울",
        "price": price,
        "currency": "KRW",
        "method": "픽업",
        "observed": TODAY.isoformat(),
        "shipping": 0,
        "extras_krw": 0,
        "available": True,
        "confirmed": True,
        "korea_delivery_or_pickup": True,
        **changes,
    }


def spec(state, bottle=BASE):
    item = next(p for p in state["items"] if p["id"] == bottle.catalog_id)
    return next(b for b in item["bottles"] if b["spec"] == key(bottle))


def eligible(state, bottle=BASE):
    return [r["total_krw"] for r in spec(state, bottle)["rows"] if r["comparable"]]


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)
        self.session = Session(self.store)

    def load(self, rows):
        return self.session.action({"op": "offers", "data": json.dumps(rows)})

    def test_units_and_conflicting_names(self):
        rows = [
            quote(product_name="글렌피딕 12년 " + suffix)
            for suffix in [
                "700 mL",
                "７００ｍｌ",
                "70cl",
                "0.70L",
                "0,7 L",
                "0.75 L",
                "5cl",
                "700ml × 2",
                "700ml 50ml",
                "700ml 선물세트",
            ]
        ]
        rows += [quote(product_name="글렌피딕 15년"), quote(product_name="탐나불린 셰리 캐스크")]
        parsed, errors = parse_offers(json.dumps(rows))
        self.assertEqual([o.bottle for o in parsed], [BASE] * 5)
        self.assertEqual(len(errors), 7)

    def test_round_trip_official_titles_including_units(self):
        for r in RELEASES.values():
            for name in (r.name, r.title):
                row = quote(r.bottle, product_name=name, url=r.url)
                del row["catalog_id"]
                with self.subTest(name=name):
                    self.assertEqual(parse_row(row).bottle, r.bottle)
        litre = quote(ml=1000, product_name="글렌피딕 12년 1,000 mL")
        self.assertEqual(parse_row(litre).bottle.ml, 1000)
        with self.assertRaisesRegex(ValueError, "product_name"):
            parse_row({**litre, "ml": 1})

    def test_cl_and_litre_inputs_group_with_ml_and_reject_conflicts(self):
        from dig_drink_commerce.comparison import group_quotes

        variants = [
            {"volume": "70cL", "product_name": "글렌피딕 12년 70cL"},
            {"volume": "0.7L", "product_name": "글렌피딕 12년 0.7L"},
            {"volume": "0,70 ltr", "product_name": "글렌피딕 12년 0,70 ltr"},
            {"volume": "0.7 Liter", "product_name": "글렌피딕 12년 0.7 Liter"},
            {"volume": "0.7ℓ", "product_name": "글렌피딕 12년 0.7ℓ"},
            {"volume": "700㎖", "product_name": "글렌피딕 12년 700㎖"},
            {"volume": "0.7리터", "product_name": "글렌피딕 12년 0.7리터"},
            {"volume": "70센티리터", "product_name": "글렌피딕 12년 70센티리터"},
            {"volume": "7dL"},
            {"dl": 7},
            {"cl": 70},
            {"l": "0.7"},
            {"l": 0.7},
        ]
        offers = []
        for spec_fields in variants:
            row = quote(**spec_fields)
            del row["ml"]
            offers.append(parse_row(row))
        self.assertEqual(list(group_quotes(offers)), [BASE])

        sol_cl = quote(korean.SOL, cl="37.5", product_name="솔송주 37.5cL")
        del sol_cl["ml"]
        sol_l = quote(korean.SOL, l="0.375", product_name="솔송주 0.375L")
        del sol_l["ml"]
        self.assertEqual(parse_row(sol_cl).bottle, korean.SOL)
        self.assertEqual(parse_row(sol_l).bottle, korean.SOL)

        magnum = quote(l="1.75")
        del magnum["ml"]
        self.assertEqual(parse_row(magnum).bottle.ml, 1750)

        for bad in [
            quote(ml=700, volume="75cL"),
            quote(ml=700, cl=75),
            quote(ml=700, l="0.75"),
            {**{k: v for k, v in quote().items() if k != "ml"}, "volume": "700.5mL"},
            {**{k: v for k, v in quote().items() if k != "ml"}, "volume": "0.0005L"},
            {**{k: v for k, v in quote().items() if k != "ml"}, "volume": "6 x 330ml"},
            {**{k: v for k, v in quote().items() if k != "ml"}, "volume": "70cl + 5cl"},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_row(bad)

    def test_strength_in_alias_and_ambiguous_barrel(self):
        good = quote(korean.GAM360, product_name="감홍로 40도 360ml")
        self.assertEqual(parse_row(good).bottle, korean.GAM360)
        with self.assertRaisesRegex(ValueError, "product_name"):
            parse_row({**good, "abv_tenths": 430})
        with self.assertRaisesRegex(ValueError, "product_name"):
            parse_row(quote(RELEASES["whistlepig-rye-102222"].bottle, product_name="휘슬피그 10년 라이"))

    def test_registered_bottle_cannot_borrow_another_url(self):
        x, y = korean.GAM360, korean.GAM400
        for a, b in ((x, y), (y, x), (BASE, replace(BASE, ml=50)), (BASE, replace(BASE, edition="Reserve"))):
            url = next(iter(market.storefronts()[a].values()))
            for decorated in (url, url + "#details", url + ("&" if "?" in url else "?") + "utm_source=demo"):
                with self.subTest(url=decorated), self.assertRaisesRegex(ValueError, "규격 불일치"):
                    parse_row(quote(b, url=decorated))
                self.assertEqual(parse_row(quote(a, url=decorated)).bottle, a)
        self.assertNotEqual(
            market.listing_key(korean.LISTINGS[korean.KIHYA][0].url),
            market.listing_key(korean.LISTINGS[korean.KIHYA][1].url),
        )
        # Default :443 port and password-only userinfo must not bypass URL checks.
        with_port = market.storefronts()[x][korean.KIHYA].replace(
            "https://m.kihya.com", "https://m.kihya.com:443"
        )
        with self.assertRaisesRegex(ValueError, "규격 불일치"):
            parse_row(quote(y, url=with_port))
        with self.assertRaisesRegex(ValueError, "url"):
            parse_row(quote(BASE, url="https://:secret@example.org/quote"))

    def test_legacy_mismatch_cannot_alert_or_set_a_minimum(self):
        wrong = replace(
            parse_row(quote(korean.GAM400)), url=market.storefronts()[korean.GAM360][korean.KIHYA]
        )
        self.store.save([wrong])
        self.store.watch(korean.GAM400, 100000)
        view = self.session.view(100000)
        row = spec(view, korean.GAM400)["rows"][0]
        self.assertIn("규격 불일치", row["status"])
        self.assertIsNone(row["total_krw"])
        self.assertFalse(view["notices"])
        self.assertFalse(spec(view, korean.GAM400)["history"])
        self.assertEqual(self.store.offers(), [wrong])

    def test_two_whistlepig_barrels_with_similar_names(self):
        a, b = [r for r in RELEASES.values() if r.producer == "WhistlePig"]
        self.store.watch(a.bottle, 150000)
        view = self.load(
            [
                quote(a.bottle, price=260000, product_name=a.name),
                quote(b.bottle, price=125000, product_name=b.title),
                quote(a.bottle, price=2000, product_name=b.title),
                quote(a.bottle, price=1000, url=b.url),
                quote(a.bottle, price=500, cask=b.cask),
            ]
        )
        self.assertEqual(len(view["errors"]), 3)
        self.assertEqual(eligible(view, a.bottle), [260000])
        self.assertEqual(eligible(view, b.bottle), [125000])
        self.assertFalse(view["notices"])

    def test_one_changed_field_does_not_lower_the_target_total(self):
        variants = [
            replace(BASE, **change)
            for change in [
                {"edition": "Special Reserve"},
                {"ml": 50},
                {"ml": 750},
                {"abv_tenths": 430},
                {"batch": "002"},
                {"vintage": "2021"},
                {"cask": "015"},
                {"bottles": 2},
            ]
        ]
        self.store.watch(BASE, 50000)
        view = self.load([quote()] + [quote(b, price=1000) for b in variants])
        self.assertFalse(view["errors"])
        self.assertEqual(eligible(view), [90000])
        self.assertFalse(view["notices"])
        self.assertEqual(spec(view)["trend"]["low"], 90000)
        self.assertEqual(eligible(view, variants[-1]), [])
        for bottle in variants[:-1]:
            self.assertEqual(eligible(view, bottle), [1000])

    def test_only_real_complete_quotes_rank_even_when_demo_shares_identity(self):
        invalid = [
            {"available": False},
            {"available": None},
            {"korea_delivery_or_pickup": False},
            {"korea_delivery_or_pickup": None},
            {"shipping": None},
            {"extras_krw": None},
            {"confirmed": False},
            {"observed": (TODAY - timedelta(days=8)).isoformat()},
        ]
        rows = [quote(seller=str(i), price=500, **fields) for i, fields in enumerate(invalid)]
        rows += [
            quote(),
            quote(price=100, sample=True),
            quote(seller="택배", method="국내 택배", price=88000, shipping=3000),
        ]
        self.store.watch(BASE, 89999)
        for data in [rows, rows[::-1]]:
            view = self.load(data)
            self.assertEqual(eligible(view), [90000, 91000])
            self.assertFalse(view["notices"])
            self.assertEqual(spec(view)["trend"]["low"], 90000)
            self.assertEqual(
                [r["seller"] for r in spec(view)["rows"] if r["sticker_krw"] is not None], ["본품", "택배"]
            )

    def test_sold_out_public_listing_blocks_older_forwarding_quote_only_for_same_url(self):
        r = next(x for x in RELEASES.values() if x.seller == "Single Cask Nation")
        offer = parse_row(quote(r.bottle, seller=r.seller, price=90000, method="배대지", url=r.url))
        sold = replace(offer, source="해외 공개 페이지", method="현지 판매", available=False, confirmed=False)
        self.store.save([sold])
        self.store.watch(r.bottle, 100000)
        self.session.imported = [
            offer,
            replace(offer, url="https://example.org/other", price=Decimal(125000)),
        ]
        state = self.session.view(150000)
        self.assertEqual(eligible(state, r.bottle), [125000])
        self.assertFalse(state["notices"])
        self.assertEqual(spec(state, r.bottle)["trend"]["low"], 125000)
        self.store.save([replace(sold, available=True)])
        self.assertEqual(eligible(self.session.view(150000), r.bottle), [90000, 125000])

    def test_duplicate_stock_order(self):
        d = TODAY.isoformat()
        old = quote(checked_at=d + "T09:00:00+09:00")
        sold = quote(available=False, checked_at=d + "T11:00:00+09:00")
        for pair in permutations([old, sold]):
            self.assertFalse(eligible(self.load(pair)))
        for pair in permutations([quote(), quote(available=False)]):
            self.assertFalse(eligible(self.load(pair)))
        for pair in permutations([quote(), quote(korea_delivery_or_pickup=None)]):
            self.assertFalse(eligible(self.load(pair)))
        later = quote(price=95000, checked_at=d + "T12:00:00+09:00")
        self.assertEqual(eligible(self.load([later, sold])), [95000])

    def test_saving_delivery_does_not_replace_pickup(self):
        self.load([quote()])
        state = self.session.action({"op": "save", "row": quote(method="국내 택배", shipping=3000)})
        self.assertEqual(eligible(state), [90000, 93000])

    def test_same_day_manual_save_and_import_beat_public_listing(self):
        earlier = datetime.combine(TODAY, datetime.min.time()).astimezone().isoformat(timespec="seconds")
        url = market.storefronts()[korean.SOL][korean.DAMHWA]
        public = replace(
            parse_row(
                quote(
                    korean.SOL,
                    seller=korean.DAMHWA,
                    region="일반 지역",
                    method="국내 택배",
                    price=9000,
                    shipping=None,
                    url=url,
                    checked_at=earlier,
                )
            ),
            source="공개 페이지",
        )
        manual_payload = quote(
            korean.SOL,
            seller=korean.DAMHWA,
            region="일반 지역",
            method="국내 택배",
            price=9000,
            shipping=2500,
            url=url,
        )
        self.store.save([public])
        state = self.session.action({"op": "save", "row": manual_payload})
        self.assertEqual(eligible(state, korean.SOL), [11500])
        saved_manual = next(r for r in self.store.offers() if r.source == "직접 입력")
        self.assertTrue(saved_manual.checked_at)

        # JSON-imported manual quote without checked_at should not be hidden by a same-day public row.
        self.store.db.execute("DELETE FROM offers")
        self.store.save([public])
        self.assertEqual(eligible(self.load([manual_payload]), korean.SOL), [11500])
        # A failed public refresh must never hide an unblocked manual quote.
        self.store.save([replace(public, blocked="조회 실패 · 이전 참고가")])
        self.assertEqual(eligible(self.load([manual_payload]), korean.SOL), [11500])
        # Explicit sold-out on a same-day public page still wins over an untimestamped import.
        self.store.save([replace(public, available=False)])
        self.assertEqual(eligible(self.load([manual_payload]), korean.SOL), [])

        # A newer UI save after an earlier sold-out overseas listing must not stay blocked.
        r = next(x for x in RELEASES.values() if x.seller == "Single Cask Nation")
        sold_row = replace(
            parse_row(quote(r.bottle, seller=r.seller, price=90000, method="배대지", url=r.url)),
            source="해외 공개 페이지",
            method="현지 판매",
            available=False,
            confirmed=False,
            checked_at=earlier,
        )
        self.store.save([sold_row])
        restocked = self.session.action(
            {"op": "save", "row": quote(r.bottle, seller=r.seller, price=90000, method="배대지", url=r.url)}
        )
        self.assertEqual(eligible(restocked, r.bottle), [90000])

    def test_cli_price_order_keeps_miniature_separate(self):
        view = self.load(
            [
                quote(),
                quote(price=10, sample=True),
                quote(price=1, seller="품절", available=False),
                quote(replace(BASE, ml=50), price=6000),
                quote(BOTTLES[0], price=78000),
            ]
        )
        view["picks"] = [BASE.catalog_id, BOTTLES[0].catalog_id]
        out = io.StringIO()
        with redirect_stdout(out):
            report(view, price_order=True)
        text = out.getvalue()
        self.assertLess(text.index("최저 총액 6,000원"), text.index("최저 총액 78,000원"))
        self.assertLess(text.index("최저 총액 78,000원"), text.index("최저 총액 90,000원"))
        self.assertNotIn("최저 총액 10원", text)
        self.assertIn("가상 견적", text)
