import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from dig_drink_commerce.__main__ import report
from dig_drink_commerce.adapters import korean, market, rates
from dig_drink_commerce.adapters.korean import DAMHWA, KIHYA, LISTINGS
from dig_drink_commerce.comparison import evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, key

TODAY = date.today()
K_PICK, _, K_SOL, K_GAM = LISTINGS[KIHYA]
S_SOL, S_GAM = LISTINGS[DAMHWA]


def read(listing, price, shipping=0, *, modify=lambda s: s, **changes):
    name = listing.title
    bottle = listing.bottle
    offer = {
        "@type": "Offer",
        "url": listing.url,
        "priceCurrency": "KRW",
        "price": price,
        "availability": "https://schema.org/InStock",
        "shippingDetails": {
            "shippingRate": {"value": shipping, "currency": "KRW"},
            "shippingDestination": {"addressCountry": "KR"},
        },
        **changes,
    }
    product = {"@type": "Product", "name": name, "offers": offer}
    page = market.Page()
    page.feed(f'<script type="application/ld+json">{json.dumps(product)}</script>')
    if listing.seller == KIHYA:
        method = "매장픽업 주문" if listing.method == "픽업" else f"{shipping:,}원 (조건부배송) 택배 주문"
        text = f"""추천 상품 품절 1,000원 <h1>{name}</h1> 55,000 원 5 % {price:,} 원 할인쿠폰
         픽업 매장 {method} 필수정보 종류 약주 용량 {bottle.ml}ml 도수 {bottle.abv_tenths // 10}%
         금액별배송비 0원 이상 ~ 30000원 미만 3,000원 30000원 이상 ~ 0원
         지역별 추가 배송비 7,000원 추천 상품 품절"""
    else:
        text = f"""{name} 판매가격: 55,000 원 10% {price:,} 원 상품정보 도수 {bottle.abv_tenths // 10}.00%
        용량 {bottle.ml}ml 배송정보 2,500원 (4만원 이상 무료배송) 제주 및 도서산간 2,500원 추가"""
    page.feed(modify(text))
    return korean.read(listing, page, TODAY)


class KoreanShopTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)
        self.session = Session(self.store)

    def test_same_bottle_shipping_totals_and_watch(self):
        rows = [read(K_SOL, 9500, 3000), read(S_SOL, 9000, 2500)]
        self.store.save(rows)
        self.store.watch(korean.SOL, 12000)
        view = self.session.view(12000)
        item = next(p for p in view["items"] if p["id"] == "solsongju-13")
        self.assertEqual(len(item["bottles"]), 1)
        bottle = item["bottles"][0]
        self.assertEqual(set(bottle["stores"]), {KIHYA, DAMHWA})
        self.assertEqual(
            [(r["seller"], r["total_krw"], r["status"]) for r in bottle["rows"]],
            [(DAMHWA, 11500, "예산 이내"), (KIHYA, 12500, "예산 초과")],
        )
        self.assertEqual(view["notices"][0]["total"], 11500)
        self.assertTrue(all(r["tax"] is None for r in bottle["rows"]))

    def test_different_sizes_and_inclusive_free_shipping(self):
        small = read(K_GAM, 30000)
        large = read(S_GAM, 40000)
        self.assertEqual((small.bottle.ml, large.bottle.ml), (360, 400))
        self.assertEqual((small.shipping, large.shipping), (0, 0))
        self.assertEqual(evaluate(large.bottle, small, 50000).status, "규격 불일치")
        self.store.watch(large.bottle, 35000)
        self.store.observe([small, large])
        self.assertFalse(self.store.notices())
        self.assertEqual(self.store.tracking(key(large.bottle))["history"][0]["total"], 40000)

    def test_no_branch_no_alarm(self):
        row = read(K_PICK, 59000)
        self.assertTrue(row.available)
        self.assertEqual(evaluate(row.bottle, row, 100000).status, "수령 미확인")
        self.store.watch(row.bottle, 100000)
        self.store.observe([row])
        self.assertFalse(self.store.notices())

    def test_missing_disputed_and_unconfirmed(self):
        for row in (
            read(K_SOL, 9500, 0),
            read(S_SOL, 9000, 0),
            read(S_SOL, 9000, 2500, shippingDetails=None),
            read(K_SOL, 9500, 3000, availability="https://schema.org/OutOfStock"),
            read(S_SOL, 9000, 2500, availability="https://schema.org/PreOrder"),
        ):
            self.assertIsNone(evaluate(row.bottle, row, 100000).total_krw)

    def test_wrong_listing_or_schema(self):
        for listing in (K_SOL, S_SOL):
            for change in (
                {"priceCurrency": "USD"},
                {"url": "https://example.org/"},
                {"modify": lambda s: s.replace("375ml", "750ml")},
                {"modify": lambda s: s.replace("13%", "14%").replace("13.00%", "14%")},
                {"modify": lambda s: s.replace("9,500 원", "9,000 원")},
            ):
                with self.subTest(shop=listing.seller, change=change), self.assertRaises(ValueError):
                    read(listing, 9500, 3000, **change)
        # Equivalent cL / L labels on the page are accepted for the exact 375 mL bottle.
        for listing in (K_SOL, S_SOL):
            for eq in ("37.5cl", "0.375L"):
                self.assertEqual(
                    read(
                        listing,
                        9500 if listing is K_SOL else 9000,
                        3000 if listing is K_SOL else 2500,
                        modify=lambda s, eq=eq: s.replace("용량 375ml", f"용량 {eq}"),
                    ).bottle,
                    korean.SOL,
                )

    def test_only_fixed_urls_and_stop_on_limit(self):
        fetch = Mock()
        with self.assertRaises(ValueError):
            korean.fetch(replace(K_SOL, code="unregistered"), fetch)
        fetch.assert_not_called()
        with patch.object(
            market, "urlopen", side_effect=HTTPError(K_SOL.url, 429, "limit", None, None)
        ) as opener:
            rows, errors = market._refresh_domestic_shop(KIHYA)
            self.assertEqual((rows, len(errors), opener.call_count), ([], 1, 1))
            self.assertIn("429", errors[0])

    def test_failed_listing_excluded_other_seller_kept(self):
        self.store.save([read(S_SOL, 9000, 2500)])
        self.store.watch(korean.SOL, 12000)
        with (
            patch.object(
                market, "refresh_domestic", return_value=([read(K_SOL, 9500, 3000)], ["술담화 실패"])
            ),
            patch.object(market, "refresh_overseas", return_value=([], [])),
            patch.object(rates, "refresh", return_value={}),
        ):
            result = self.session.action({"op": "refresh"})
        self.assertFalse(result["notices"])
        self.assertEqual(self.store.tracking(key(korean.SOL))["history"][0]["total"], 12500)

    def test_offline_seller_report(self):
        out = io.StringIO()
        with patch("socket.socket.connect", side_effect=AssertionError("network")), redirect_stdout(out):
            report(self.session.view(150000), seller=DAMHWA)
        self.assertIn(S_GAM.url, out.getvalue())
        self.assertIn(S_SOL.url, out.getvalue())
        self.assertNotIn(K_GAM.url, out.getvalue())
