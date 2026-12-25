"""GTIN validation, source isolation and exact-spec pricing, all offline."""

import base64
import json
import unittest
from contextlib import closing, redirect_stdout
from dataclasses import asdict, replace
from datetime import date
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.response import addinfourl

from dig_drink_commerce import engine
from dig_drink_commerce.__main__ import report
from dig_drink_commerce.adapters import barcodes, market
from dig_drink_commerce.adapters.offers import parse_offers, parse_row
from dig_drink_commerce.adapters.releases import BOTTLES, RELEASES
from dig_drink_commerce.comparison import Bottle, evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, key, unpack

GLEN = "5010327000176"
PACKAGE = "10851460002205"
LOCAL = "96385074"


def quote(**fields):
    return {
        **asdict(BOTTLES[2]),
        "seller": "예시",
        "url": "https://example.org/bottle",
        "currency": "KRW",
        "price": 97000,
        "shipping": 0,
        "extras_krw": 0,
        "method": "픽업",
        "region": "가상 지점",
        "available": True,
        "korea_delivery_or_pickup": True,
        "observed": date.today().isoformat(),
        "confirmed": True,
        **fields,
    }


class BarcodeTests(unittest.TestCase):
    def test_native_fallback_and_checksum(self):
        inputs = [
            LOCAL,
            "851460002307",
            "0 851460-002307",
            "00851460002307",
            GLEN,
            PACKAGE,
            "00000000",
            "5010327000177",
            "９６３８５０７４",
            "50103270001",
            "9638507x",
            " " * 41 + LOCAL,
            96385074,
            None,
        ]
        expected = ["00000096385074", *(["00851460002307"] * 3), "0" + GLEN, PACKAGE] + [None] * 8
        self.assertEqual(barcodes.normalize_many(inputs), expected)
        with patch.object(engine, "core", None):
            self.assertEqual(barcodes.normalize_many(inputs), expected)

    def test_fields_are_strings_and_must_agree(self):
        self.assertEqual(barcodes.from_fields({"sku": GLEN, "id": LOCAL}), "")
        self.assertEqual(barcodes.from_fields({"gtin13": GLEN}, {"gtin14": "0" + GLEN}), "0" + GLEN)
        for data in [
            {"gtin13": LOCAL},
            {"gtin": GLEN, "barcode": LOCAL},
            {"upc": GLEN},
            {"gtin": int(GLEN)},
            {"ean": ""},
        ]:
            with self.subTest(data=data), self.assertRaises((ValueError, TypeError)):
                barcodes.from_fields(data)

    def test_standard_bottle_without_name_and_partial_import(self):
        row = quote(gtin=GLEN)
        del row["catalog_id"]
        rows = [row, dict(row, product_name="글렌피딕 12년 700ml")]
        for change in (
            {"ml": 750},
            {"bottles": 2},
            {"edition": "Reserve"},
            {"batch": "68"},
            {"abv_tenths": 401},
            {"vintage": "2005"},
            {"cask": "99"},
            {"gtin": LOCAL},
            {"gtin": GLEN[:-1]},  # Still has a valid UPC-A checksum. It must not resolve as this GTIN.
            {"gtin": PACKAGE},
            {"gtin": int(GLEN)},
            {"gtin": "5010327000171"},
            {"catalog_id": BOTTLES[1].catalog_id},
            {"product_name": "탐나불린 셰리 캐스크"},
        ):
            rows.append(dict(row, **change))
        good, errors = parse_offers(json.dumps(rows))
        self.assertEqual([r.bottle for r in good], [BOTTLES[2]] * 2)
        self.assertEqual(len(errors), len(rows) - 2)
        for item in good:
            self.assertEqual(item.gtin, "0" + GLEN)
        self.assertEqual(parse_row(quote()).gtin, "")

    def test_same_code_different_batches_need_exact_label(self):
        idx = barcodes.Index()
        code = barcodes.normalize("5010739261523")
        a = Bottle("aberlour", "A'bunadh", 700, 615, batch="68")
        b = replace(a, batch="70", abv_tenths=612)
        for bottle in (a, b):
            idx.add(bottle, code, "")

        def fields(bottle):
            return {k: v for k, v in asdict(bottle).items() if k != "catalog_id"}

        self.assertEqual(len(idx.by_code[code]), 2)
        self.assertEqual(idx.resolve(code, fields(a)), a)
        self.assertEqual(idx.resolve(code, fields(b)), b)
        for vals in [dict(fields(a), batch="70"), dict(fields(a), batch=""), dict(fields(a), ml=750)]:
            with self.assertRaises(ValueError):
                idx.resolve(code, vals)
        idx.add(replace(a, catalog_id="another"), code, "")
        with self.assertRaises(ValueError):
            idx.resolve(code, fields(a))
        self.assertEqual(idx.resolve(code, fields(a), a.catalog_id), a)

    def test_reviewed_urls_and_whiskybase(self):
        index = market.barcode_index()
        self.assertEqual(len(index.by_code), 9)
        for b, code, url in market.reviewed_codes():
            self.assertIn(url, market.storefronts()[b].values())
            row = quote(**asdict(b), barcode=code)
            if code == PACKAGE:
                with self.assertRaisesRegex(ValueError, "포장"):
                    parse_row(row, index)
            else:
                self.assertEqual(parse_row(row, index).bottle, b)
        release = next(r for r in RELEASES.values() if r.wbid)
        candidate = quote(**asdict(release.bottle), whiskybase_id="WB" + release.wbid)
        self.assertEqual(parse_row(candidate).bottle, release.bottle)
        with self.assertRaisesRegex(ValueError, "Whiskybase"):
            parse_row(dict(candidate, whiskybase_id="WB000001"))

    def test_local_confirmation_persistence_removal_and_alert(self):
        spec = key(BOTTLES[2])
        request = {"op": "link_gtin", "gtin": LOCAL, "spec": spec}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "test.db"
            with closing(Store(path)) as db:
                session = Session(db)
                with self.assertRaisesRegex(ValueError, "라벨"):
                    session.action(request)
                for code in (PACKAGE, GLEN):
                    with self.assertRaises(ValueError):
                        session.action(dict(request, gtin=code, confirmed=True))
                session.action(dict(request, confirmed=True))
                with self.assertRaisesRegex(ValueError, "생산자"):
                    session.action(dict(request, spec=key(BOTTLES[1]), confirmed=True))
                session.action({"op": "save", "row": quote(gtin=LOCAL)})
                self.assertNotIn("gtin", json.loads(spec))
                row = db.offers()[0]
                old = json.loads(db.db.execute("SELECT data FROM offers").fetchone()[0])
                del old["gtin"]
                self.assertEqual(unpack(json.dumps(old)), replace(row, gtin=""))
                with self.assertRaisesRegex(ValueError, "용량"):
                    session.action(dict(request, spec=key(replace(BOTTLES[2], ml=750)), confirmed=True))
            with closing(Store(path)) as db:
                session = Session(db)
                self.assertEqual(db.barcode_links(), [(BOTTLES[2], barcodes.normalize(LOCAL))])
                self.assertEqual(evaluate(BOTTLES[2], session.quotes()[0], 150000).total_krw, 97000)
                session.action(dict(request, op="unlink_gtin"))
                state = session.action({"op": "watch", "spec": spec, "target": 100000})
                self.assertFalse(db.barcode_links())
                self.assertFalse(state["notices"])
                self.assertTrue(db.tracking(spec)["history"])
                self.assertEqual(session.quotes()[0].blocked, "바코드 연결 재확인")
                self.assertIsNone(evaluate(BOTTLES[2], session.quotes()[0], 150000).total_krw)

    def test_same_code_separate_batches_and_totals(self):
        with closing(Store()) as db:
            session = Session(db)
            rows = [quote(batch="A", price=91000), quote(batch="B", price=65000)]
            for row in rows:
                session.action({"op": "save", "row": row})
                session.action(
                    {"op": "link_gtin", "spec": key(parse_row(row).bottle), "gtin": LOCAL, "confirmed": True}
                )
            incoming = [dict(row, gtin=LOCAL) for row in rows]
            good, errors = parse_offers(json.dumps(incoming), session.barcode_index())
            self.assertFalse(errors)
            self.assertEqual([r.bottle.batch for r in good], ["A", "B"])
            self.assertIsNone(evaluate(good[0].bottle, good[1], 150000).total_krw)
            output = StringIO()
            with redirect_stdout(output):
                report(session.view(150000), gtin=barcodes.normalize(LOCAL))
            self.assertIn("후보 2건", output.getvalue())
            self.assertIn("최저 총액 91,000원", output.getvalue())
            self.assertIn("최저 총액 65,000원", output.getvalue())

    def test_package_is_reference_only(self):
        with closing(Store()) as db:
            session = Session(db)
            row = replace(parse_row(quote()), gtin=PACKAGE, source="공개 페이지")
            self.assertIsNone(evaluate(row.bottle, row, 150000).total_krw)
            db.save([row])
            self.assertIsNone(evaluate(row.bottle, session.quotes()[0], 150000).total_krw)
            output = StringIO()
            with redirect_stdout(output):
                report(session.view(150000), gtin=PACKAGE)
            self.assertIn("후보 1건", output.getvalue())
            self.assertIn("포장 단위 확인", output.getvalue())
            self.assertNotIn("최저 총액", output.getvalue())

    @unittest.skipUnless(find_spec("zxingcpp") and find_spec("PIL"), "optional photo support")
    def test_local_photos(self):
        import zxingcpp as zx
        from PIL import Image

        def encoded(image):
            buf = BytesIO()
            image.save(buf, format="PNG")
            return base64.b64encode(buf.getvalue()).decode()

        pair = Image.new("L", (600, 500), 255)
        for i, (code, fmt) in enumerate(
            [
                (GLEN, zx.BarcodeFormat.EAN13),
                (LOCAL, zx.BarcodeFormat.EAN8),
                ("851460002307", zx.BarcodeFormat.UPCA),
            ]
        ):
            photo = Image.fromarray(zx.write_barcode_to_image(zx.create_barcode(code, fmt), scale=4))
            self.assertEqual(barcodes.read_photo(encoded(photo)), barcodes.normalize(code))
            if i < 2:
                pair.paste(photo, (20, 20 + i * 240))
        for bad in ["invalid", encoded(pair), encoded(Image.new("L", (50, 50), 255))]:
            with self.assertRaises(ValueError):
                barcodes.read_photo(bad)
        # Transparent RGBA barcode photo must composite onto white instead of turning black.
        gray_bar = Image.fromarray(
            zx.write_barcode_to_image(zx.create_barcode(GLEN, zx.BarcodeFormat.EAN13), scale=4)
        )
        rgba = Image.new("RGBA", gray_bar.size, (0, 0, 0, 0))
        pixels = gray_bar.load()
        out_px = rgba.load()
        for y in range(gray_bar.height):
            for x in range(gray_bar.width):
                if pixels[x, y] < 128:
                    out_px[x, y] = (0, 0, 0, 255)
        self.assertEqual(barcodes.read_photo(encoded(rgba)), barcodes.normalize(GLEN))

    def test_open_food_facts_public_lookup_and_no_auto_confirm(self):
        payload = {
            "status": 1,
            "product": {
                "product_name": "Glenfiddich 12 Years Old",
                "brands": "Glenfiddich, William Grant",
                "quantity": "70 cl",
                "alcohol_100g": 40,
            },
        }

        def fake_open(url, timeout=6, headers=None):
            self.assertIn("User-Agent", headers or {})
            if GLEN in url:
                return addinfourl(BytesIO(json.dumps(payload).encode()), {}, url, 200)
            if "0851460002307" in url:
                raise HTTPError(url, 404, "not found", None, None)
            if "851460002307" in url:
                upc_body = {"status": 1, "product": {"product_name": "WhistlePig 10", "quantity": "0.75 L"}}
                return addinfourl(BytesIO(json.dumps(upc_body).encode()), {}, url, 200)
            raise HTTPError(url, 404, "not found", None, None)

        with patch.object(barcodes, "open_no_redirect", side_effect=fake_open) as mocked:
            with self.assertRaisesRegex(ValueError, "포장 단위"):
                barcodes.lookup_open_facts(PACKAGE)
            mocked.assert_not_called()
            found = barcodes.lookup_open_facts(GLEN)
            self.assertEqual(
                (found["found"], found["brand"], found["ml"], found["abv_tenths"], found["matched_id"]),
                (True, "Glenfiddich", 700, 400, "glenfiddich-12"),
            )
            upc = barcodes.lookup_open_facts("851460002307")
            self.assertEqual((upc["found"], upc["ml"]), (True, 750))
            missing = barcodes.lookup_open_facts(LOCAL)
            self.assertFalse(missing["found"])
        for qty, expected in [
            ("1,000 ml", 1000),
            ("0,70 ltr", 700),
            ("0.75 Liter", 750),
            ("37.5 cL", 375),
            ("70 cl (700 ml)", 700),
            ("70 cl e", 700),
            ("700ml ℮", 700),
            ("700.0 ml", 700),
            ("6 x 330 ml", None),
            ("70cl + 5cl", None),
            ("Gift pack 700 ml", None),
        ]:
            self.assertEqual(barcodes._parse_ml({"quantity": qty}), expected, qty)
