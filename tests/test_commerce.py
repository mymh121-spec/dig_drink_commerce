import base64
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from dig_drink_commerce.adapters import market, rates
from dig_drink_commerce.adapters.drink import Journal
from dig_drink_commerce.adapters.offers import BOTTLES, parse_offers, parse_row
from dig_drink_commerce.comparison import evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, key

TODAY = date.today()
DAY = TODAY.isoformat()


def fixture(**kwargs):
    return {
        **asdict(BOTTLES[1]),
        "seller": "가상 판매처",
        "currency": "USD",
        "price": "78",
        "shipping": "14",
        "krw_per_unit": "1400",
        "extras_krw": 18000,
        "available": True,
        "korea_delivery_or_pickup": True,
        "method": "직배송",
        "region": "대한민국",
        "confirmed": True,
        "observed": DAY,
        "url": "https://example.org/bottle",
        **kwargs,
    }


class JournalTests(unittest.TestCase):
    def test_ten_synthetic_notes_and_copy(self):
        files = [
            (f"기록{i}_2601{i:02d}_200000.txt", "바닐라 향이 좋았다.".encode("cp949")) for i in range(1, 10)
        ]
        files.append(
            ("file.md", "## 2026년 1월 20일 · 탐나불린 셰리 캐스크\n무화과 향이 좋았다.".encode("utf-16"))
        )
        j = Journal().load([*files, files[0], files[-1]])
        self.assertEqual((len(j.records), j.duplicates, j.unlinked), (10, 2, 9))
        self.assertEqual([x.product.catalog_id for x in j.suggestions()], [BOTTLES[1].catalog_id])

    def test_retasting_dates_and_negative_only(self):
        content = "바닐라 향이 싫었다.".encode()
        j = Journal().load([("시음_260101_200000.txt", content), ("시음_260102_150000.txt", content)])
        self.assertEqual(len(j.records), 2)
        self.assertEqual(j.suggestions(), [])
        self.assertFalse(Journal().load([("a.txt", "빛나는 새벽 같았다.".encode())]).suggestions())

    def test_preview_mapping_and_no_import_storage(self):
        store = Store()
        self.addCleanup(store.close)
        s = Session(store)
        raw = "비공개 테스트\n바닐라 향이 좋았다.".encode()
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            preview = s.action(
                {"op": "preview", "files": [{"name": "notes.txt", "data": base64.b64encode(raw)}]}
            )
            self.assertTrue(preview["sample"])
            changed = s.action({"op": "apply", "links": {"0": BOTTLES[0].catalog_id}})
            self.assertFalse(changed["picks"])
        self.assertNotIn("비공개 테스트", "\n".join(store.db.iterdump()))
        self.assertNotIn("비공개", Journal().load([("비공개.md", b"bad")]).errors[0])


class MatchingTests(unittest.TestCase):
    def test_twenty_wrong_specs_never_compete(self):
        changes = [
            {"ml": 750},
            {"ml": 500},
            {"ml": 1000},
            {"abv_tenths": 400},
            {"abv_tenths": 461},
            {"bottles": 2},
            {"bottles": 3},
            {"bottles": 6},
            {"vintage": "2022"},
            {"vintage": "2025"},
            {"vintage": "미상"},
            {"batch": "A"},
            {"batch": "B"},
            {"cask": "1"},
            {"cask": "2"},
            {"edition": "다른 출시판"},
            {"edition": "미확인"},
            {"catalog_id": "glenfiddich-12"},
            {"abv_tenths": 401, "ml": 750},
            {"batch": "A", "vintage": "2025", "cask": "22"},
        ]
        for change in changes:
            with self.subTest(change=change):
                self.assertIsNone(evaluate(BOTTLES[1], parse_row(fixture(**change)), 150000).total_krw)

    def test_ambiguous_bundle_and_missing_costs(self):
        for change in [
            {"bottles": 2},
            {"confirmed": False},
            {"vintage": "미상"},
            {"shipping": None},
            {"extras_krw": None},
            {"available": False},
            {"korea_delivery_or_pickup": None},
            {"rate_day": (TODAY - timedelta(days=8)).isoformat()},
            {"observed": (TODAY + timedelta(days=1)).isoformat()},
        ]:
            offer = parse_row(fixture(**change))
            self.assertIsNone(evaluate(offer.bottle, offer, 150000).total_krw)

    def test_bad_rows_are_isolated(self):
        rows, errors = parse_offers(
            json.dumps(
                [
                    fixture(price=-1),
                    fixture(),
                    fixture(url="file:///secret"),
                    fixture(available="yes"),
                    fixture(included=True),
                    None,
                    fixture(ml=0),
                    fixture(extras_krw=1.25),
                ]
            )
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(errors), 7)
        self.assertIn("1행 · price", errors[0])
        self.assertIn("3행 · url", errors[1])
        self.assertEqual(evaluate(BOTTLES[1], rows[0], 146799).status, "예산 초과")
        self.assertEqual(evaluate(BOTTLES[1], rows[0], 146800).status, "예산 이내")

    def test_included_zero_is_explicit(self):
        row = parse_row(fixture(shipping=0, extras_krw=None, included=True))
        self.assertEqual(evaluate(row.bottle, row, 150000).total_krw, 109200)


class MarketTests(unittest.TestCase):
    def test_fixed_sources_and_missing_shipping(self):
        refs = market.reference_pairs()
        self.assertEqual(len({r.url for r in refs}), 6)
        for b in BOTTLES:
            self.assertEqual({r.method for r in refs if r.bottle == b}, {"픽업", "직배송"})
        self.assertTrue(all(evaluate(r.bottle, r, 150000).total_krw is None for r in refs))

    def test_branch_list_price_not_national_minimum(self):
        page = """<script type="application/ld+json">{"@type":"Product","name":"탐나불린 셰리 캐스크",
          "offers":{"price":49800,"priceCurrency":"KRW","lowPrice":41000,
          "availability":"https://schema.org/InStock"}}</script>
        <p>49,800</p><p>원</p><div>판매처</div><span>스토어</span><p>가상 지점</p>
        <div>픽업일</div><span>용량 700ml</span><span>도수 40%</span>"""
        row = market.read_daily(0, page, TODAY)
        self.assertEqual((row.region, row.price), ("가상 지점", 49800))
        for data in [
            page.replace("700ml", "750ml"),
            page.replace("49,800", "41,000"),
            page.replace("40%", "43%"),
        ]:
            with self.assertRaises(ValueError):
                market.read_daily(0, data, TODAY)

    def test_currency_fallback_and_cache(self):
        def fx(codes):
            return {c: {"rate_date": DAY, "krw_per_unit": "1400"} for c in codes}

        with (
            patch.object(rates, "_latest", side_effect=OSError),
            patch.object(rates.fcc, "frankfurter_fiat_rates", side_effect=OSError),
            patch.object(rates.fcc, "fiat_rates", side_effect=fx),
        ):
            values = rates.refresh()
        self.assertEqual(values["USD"].source, "한국은행 ECOS")
        row = parse_row(fixture(krw_per_unit=None))
        applied = rates.apply_rate(row, values)
        self.assertEqual(evaluate(row.bottle, applied, 150000).total_krw, 146800)
        store = Store()
        self.addCleanup(store.close)
        store.set_rates(values)
        store.set_rates({})
        failed = rates.apply_rate(row, *store.rates())
        self.assertIsNone(evaluate(row.bottle, failed, 150000).total_krw)
        self.assertEqual(failed.krw_per_unit, 1400)
        self.assertEqual(rates.apply_rate(parse_row(fixture()), *store.rates()).rate_source, "수동")

    def test_seller_failure_does_not_erase_recommendations(self):
        store = Store()
        self.addCleanup(store.close)
        session = Session(store)
        with (
            patch.object(rates, "refresh", return_value={}),
            patch.object(market, "urlopen", side_effect=OSError),
            patch.object(market.time, "sleep"),
        ):
            view = session.action({"op": "refresh"})
        self.assertEqual(len(view["picks"]), 3)
        urls = {url for shops in market.storefronts().values() for url in shops.values()}
        self.assertEqual(len(view["errors"]), len(urls) + 1)  # one per listing and one FX warning


class HistoryTests(unittest.TestCase):
    def test_preview_price_is_never_recorded(self):
        self.store.watch(BOTTLES[1], 150000)
        state = self.s.action({"op": "offers", "data": json.dumps([fixture(sample=True)])})
        self.assertFalse(state["notices"])
        self.assertFalse(self.store.tracking(key(BOTTLES[1]))["history"])

    def test_seller_switch_blocks_obsolete_offer(self):
        row = replace(parse_row(fixture()), source="공개 페이지")
        self.store.save([row])
        with (
            patch.object(rates, "refresh", return_value={}),
            patch.object(market, "refresh_overseas", return_value=([], [])),
            patch.object(
                market,
                "refresh_domestic",
                return_value=([replace(row, region="새 지점", available=False)], []),
            ),
        ):
            self.s.update()
        self.store.watch(row.bottle, 150000)
        self.assertFalse(self.s.view(150000)["notices"])
        # Obsolete branch row for the same public URL is pruned instead of piling up forever.
        self.assertEqual([r.region for r in self.store.offers()], ["새 지점"])

    def test_unknown_catalog_id_in_legacy_db_does_not_crash_view(self):
        self.store.db.execute(
            "INSERT INTO tastings(spec,day,liked,disliked) VALUES(?,?,?,?)",
            (
                '{"abv_tenths":400,"batch":"","bottles":1,"cask":"","catalog_id":"removed-id","edition":"Old","ml":700,"vintage":""}',
                DAY,
                "바닐라",
                "",
            ),
        )
        self.assertIn("items", self.s.view(150000))

    def test_previous_rows_survive_empty_import_error(self):
        self.s.action({"op": "offers", "data": json.dumps([fixture()])})
        self.s.action({"op": "offers", "data": "[bad]"})
        self.assertTrue(self.s.errors)
        self.assertEqual(self.s.imported[0].price, 78)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "test.db"
        self.open()

    def open(self):
        self.store = Store(self.file)
        self.addCleanup(self.store.close)
        self.s = Session(self.store)

    def test_one_notification_even_after_restart(self):
        row = parse_row(fixture())
        self.store.watch(row.bottle, 146800)
        self.store.save([replace(row, price=Decimal(99))])
        self.assertFalse(self.s.view(150000)["notices"])
        self.store.save([row])
        notices = self.s.view(150000)["notices"]
        self.assertEqual(len(notices), 1)
        self.store.dismiss(notices[0]["id"])
        self.store.close()
        self.open()
        self.store.watch(row.bottle, 146800)
        self.assertFalse(self.s.view(150000)["notices"])
        self.assertEqual(len(self.store.tracking(key(row.bottle))["history"]), 2)
        self.assertTrue(self.store.tracking(key(row.bottle))["triggered"])
        self.assertEqual(self.store.entries(), [])

    def test_invalid_rows_cannot_trigger(self):
        row = parse_row(fixture())
        self.store.watch(row.bottle, 200000)
        self.store.observe(
            [
                replace(row, available=False),
                replace(row, shipping=None),
                replace(row, observed=TODAY - timedelta(days=8)),
                replace(row, bottle=replace(row.bottle, ml=750)),
            ]
        )
        self.assertFalse(self.store.notices())
        self.assertFalse(self.store.tracking(key(row.bottle))["history"])

    def test_revised_feedback_after_restart(self):
        first = self.store.taste(BOTTLES[0], DAY, "무화과", "무거운 질감")
        self.assertEqual(
            [p.product.catalog_id for p in Journal().suggestions(self.store.feedback())],
            [BOTTLES[1].catalog_id],
        )
        self.store.taste(BOTTLES[0], DAY, "서양배", "무거운 질감", first)
        self.store.close()
        self.open()
        state = self.s.view(150000)
        self.assertEqual(state["picks"], [BOTTLES[2].catalog_id])
        self.assertEqual(state["entries"][0]["previous"]["liked"], "무화과")
        self.assertEqual(state["entries"][0]["disliked"], "무거운 질감")
        self.assertFalse(state["sample"])

    def test_second_tasting_is_separate(self):
        self.store.taste(BOTTLES[0], DAY, "무화과", "")
        self.store.taste(BOTTLES[0], DAY, "", "무화과")
        self.assertEqual(len(self.store.entries()), 2)
        self.assertFalse(Journal().suggestions(self.store.feedback()))
        with self.assertRaises(ValueError):
            self.store.taste(BOTTLES[0], DAY, "무화과", "무화과")

    def test_daily_trend_not_truncated_by_same_day_rows(self):
        yesterday = TODAY - timedelta(days=1)
        prev = parse_row(fixture(seller="어제 매장", price="80", observed=yesterday.isoformat()))
        # Insert the lowest price of today first, followed by 14 higher same-day quotes.
        today_rows = [
            parse_row(fixture(seller=f"오늘 매장 {i}", price=str(70 + i), observed=DAY)) for i in range(15)
        ]
        self.store.observe([prev, *today_rows], TODAY)
        track = self.store.tracking(key(prev.bottle))
        self.assertEqual(len(track["history"]), 12)
        self.assertEqual(
            track["trend"],
            {"days": 2, "low": 135600, "high": 149600, "latest": 135600, "change": -14000},
        )
