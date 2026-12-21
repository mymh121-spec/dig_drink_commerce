"""Synthetic public product pages. No network or user data required."""

import json
import unittest
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from dig_drink_commerce.adapters import drink, market
from dig_drink_commerce.adapters.offers import parse_row
from dig_drink_commerce.adapters.releases import GLEN, ONLINE, RELEASES, WB
from dig_drink_commerce.comparison import evaluate
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, key


def page(r):
    title = f"<h1>{r.title}</h1>"
    if r.seller == WB:
        data = {"item_id": 1234, "item_name": r.title, "currency": "EUR", "price": 85}
        event = json.dumps({"items": [data], "currency": "EUR", "value": 85})
        return f"""<a href="https://www.whiskybase.com/whiskies/whisky/{r.wbid}"></a>
            {title}<p>Matured in a hogshead. {r.abv_tenths / 10}%</p>
            <span>€85,00</span><span>Incl. tax</span>
            <button data-vid="1234" data-title="{r.title}" data-url="{r.url}" data-onstock="true"
            data-available="true" data-stocklevel="1">Add to cart</button>
            <script>gtag('event', 'view_item', {event});</script>"""
    info = {
        "@type": "Offer",
        "price": "88.50",
        "priceCurrency": "GBP",
        "url": r.url + "?variant=123",
        "availability": "https://schema.org/InStock",
    }
    product = {
        "@type": "Product",
        "name": r.title,
        "url": r.url,
        "offers": [info] if r.seller == GLEN else info,
    }
    if r.seller == GLEN:
        spec = f"<button>Add to basket</button><p>{r.outturn} bottles and bottled at a cask strength of {r.abv_tenths / 10}% ABV</p>"
    else:
        spec = f"<button>Add to cart</button><p>{r.ml // 10}cl / {r.abv_tenths / 10}%</p><dt>Cask number</dt><dd>{r.cask}</dd>"
    return f"""{title}<p>£88.50 GBP</p><span>Sold out</span>{spec}
            <script type="application/ld+json">{json.dumps(product)}</script>"""


def read(r, html=None):
    return market.read_overseas(r.seller, (r.bottle, r.title, r.url), html or page(r), date.today())


def domestic(r, **fields):
    return {
        **asdict(r.bottle),
        "seller": "테스트 매장",
        "method": "픽업",
        "region": "가상 지점",
        "currency": "KRW",
        "price": 99900,
        "url": "https://example.org/price",
        "shipping": 0,
        "extras_krw": 0,
        "available": True,
        "korea_delivery_or_pickup": True,
        "confirmed": True,
        "observed": date.today().isoformat(),
        **fields,
    }


class ReleaseTests(unittest.TestCase):
    def test_discovery_without_journal_or_key(self):
        store = Store()
        self.addCleanup(store.close)
        s = Session(store)
        s.store.save([read(r) for r in RELEASES.values() if r.seller in (WB, GLEN, ONLINE)])
        state = s.view(10000000)
        self.assertEqual(state["overseas_count"], 28)
        items = [p for p in state["items"] if p["release"]]
        self.assertEqual(len(items), 24)
        for p in items:
            r = RELEASES[p["id"]]
            self.assertEqual(drink.match(p["name"]).catalog_id, r.id)
            self.assertEqual(drink.match(p["original"]).catalog_id, r.id)
            self.assertEqual(market.storefronts()[r.bottle], {r.seller: r.url})
            self.assertEqual(p["release"]["domestic"], False)
            if r.seller not in (WB, GLEN, ONLINE):
                continue
            self.assertTrue(p["release"]["shipping_url"].startswith("https://"))
            self.assertEqual(len(p["bottles"]), 1)
            b = p["bottles"][0]
            self.assertFalse(b["history"])
            self.assertIsNone(b["rows"][0]["total_krw"])
            self.assertTrue(b["rows"][0]["available"])
            self.assertIsNone(b["rows"][0]["korea_delivery_or_pickup"])
            self.assertIsNone(b["rows"][0]["shipping"])

    def test_whiskybase_record_price_and_availability(self):
        r = next(x for x in RELEASES.values() if x.seller == WB)
        raw = page(r)
        self.assertEqual(read(r).price, Decimal(85))
        self.assertFalse(read(r, raw.replace('stocklevel="1"', 'stocklevel="0"')).available)
        self.assertIsNone(read(r, raw.replace("Add to cart", "Unavailable")).available)
        for src, repl in [
            (r.wbid, "9999999"),
            ("€85,00", "€86,00"),
            ("EUR", "USD"),
            (f"{r.abv_tenths / 10}%", "45%"),
        ]:
            with self.subTest(field=src), self.assertRaises(ValueError):
                read(r, raw.replace(src, repl))

    def test_shopify_hidden_badge_and_ambiguous_stock(self):
        for r in (r for r in RELEASES.values() if r.seller in {GLEN, ONLINE}):
            raw = page(r)
            self.assertTrue(read(r).available)
            self.assertIsNone(read(r, raw.replace("Add to", "Notify")).available)
            sold = read(r, raw.replace("InStock", "OutOfStock"))
            self.assertFalse(sold.available)
            self.assertEqual(evaluate(r.bottle, sold, 1000000).status, "품절")
            for src, repl in [
                ("GBP", "EUR"),
                ("£88.50", "£1.00"),
                (r.url, "https://example.org"),
                (f"{r.abv_tenths / 10}%", "45%"),
            ]:
                with self.subTest(seller=r.seller, field=src), self.assertRaises(ValueError):
                    read(r, raw.replace(src, repl))

    def test_single_cask_identity(self):
        first, second = [r for r in RELEASES.values() if r.producer == "WhistlePig"]
        self.assertNotEqual(key(first.bottle), key(second.bottle))
        for field, value in (
            ("cask", second.cask),
            ("cask", ""),
            ("ml", 50),
            ("abv_tenths", second.abv_tenths),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse_row(domestic(first, **{field: value}))
        for src, repl in [("75cl", "5cl"), (f"<dd>{first.cask}", f"<dd>{second.cask}")]:
            with self.assertRaises(ValueError):
                read(first, page(first).replace(src, repl))
        g = next(r for r in RELEASES.values() if r.seller == GLEN)
        with self.assertRaises(ValueError):
            read(g, page(g).replace(f"{g.outturn} bottles", f"1{g.outturn} bottles"))

    def test_domestic_filter_tracks_only_matching_real_quotes(self):
        store = Store()
        self.addCleanup(store.close)
        s = Session(store)
        a, b = [r for r in RELEASES.values() if r.producer == "WhistlePig"]
        for opts, expected in [({"sample": True}, False), ({"confirmed": False}, False), ({}, True)]:
            s.imported = [parse_row(domestic(a, **opts))]
            view = {p["id"]: p["release"] for p in s.view(150000)["items"]}
            self.assertEqual(view[a.id]["domestic"], expected)
            self.assertFalse(view[b.id]["domestic"])

    def test_bad_listing_does_not_hide_siblings(self):
        from io import BytesIO
        from urllib.response import addinfourl

        def fetch(url, timeout):
            r = next(r for r in RELEASES.values() if r.url == url)
            html = "<h1>Changed product</h1>" if r.cask == "102222" else page(r)
            return addinfourl(BytesIO(html.encode()), {}, url, 200)

        with patch.object(market, "urlopen", fetch), patch.object(market.time, "sleep"):
            rows, errors = market._refresh_shop(ONLINE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(errors), 1)
        self.assertIn("102222", errors[0])
