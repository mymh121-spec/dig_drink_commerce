"""Fetch only fixed listings. Neither imported quotes nor journal text enter a request."""

import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import parse_qsl, unquote, urlsplit
from urllib.response import addinfourl

from .. import engine
from ..comparison import Offer
from . import barcodes, korean, releases, volumes
from ._http import open_no_redirect as python_open
from .releases import BOTTLES

DOMESTIC = [
    "https://dailyshot.co/m/item/4330",
    "https://dailyshot.co/m/item/28963",
    "https://dailyshot.co/m/item/2329?item=303432",
]
OVERSEAS = [
    "https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/tamnavulin-whisky-distillery/41262-tamnavulin-sherry-cask-edition.html",
    "https://www.whiskyshop.com/redbreast-lustau",
    "https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/glenfiddich-whisky-distillery/40543-glenfiddich-12-years-our-original-twelve.html",
]
NAMES = ("탐나불린 셰리 캐스크", "레드 브레스트 루스타우 에디션", "글렌피딕 12년 700ml")
CHECKED = date(2026, 12, 21)


def reference_pairs():
    """Manually reviewed snapshots provide links and list prices, never alerts."""
    out = []
    for i, (branch, price, stock, shop, currency, foreign, foreign_stock) in enumerate(
        [
            ("CU 강남푸르지오점", 49800, True, "Passion for Whisky", "EUR", "29.95", True),
            ("고래맥주창고 방이점", 159000, False, "The Whisky Shop", "GBP", "73", False),
            ("단비", 79900, True, "Passion for Whisky", "EUR", "39.95", True),
        ]
    ):
        out.append(
            Offer(
                BOTTLES[i],
                "데일리샷",
                "KRW",
                Decimal(price),
                Decimal(0),
                Decimal(1),
                0,
                stock,
                True,
                DOMESTIC[i],
                CHECKED,
                7,
                "픽업",
                branch,
                "참고 자료",
                "원화",
                note="지점 표시가 · 현재 재고와 가격은 갱신 필요",
                included=True,
                blocked="참고용 · 갱신 필요",
            )
        )
        out.append(
            Offer(
                BOTTLES[i],
                shop,
                currency,
                Decimal(foreign),
                None,
                None,
                None,
                foreign_stock,
                None,
                OVERSEAS[i],
                CHECKED,
                7,
                "직배송",
                "대한민국",
                "참고 자료",
                note="해외 표시가 · 한국 배송, 배송비와 부대비용은 결제 전 별도 확인",
                blocked="참고용 · 해외 품절" if not foreign_stock else "참고용 · 한국 배송 미확인",
            )
        )
    return out


def urlopen(url, *, timeout):
    if engine.core is None:
        return python_open(url, timeout=timeout)
    status, raw = engine.core.fetch(url)
    if status != 200:
        raise HTTPError(url, status, "판매처 조회 실패", None, None)
    return addinfourl(io.BytesIO(raw), {}, url, status)


def _has_schema_type(obj, target):
    kind = obj.get("@type")
    return kind == target or (isinstance(kind, list) and target in kind)


def _collect_products(value, out):
    if isinstance(value, list):
        for item in value:
            _collect_products(item, out)
    elif isinstance(value, dict):
        if "@graph" in value:
            _collect_products(value["@graph"], out)
        if _has_schema_type(value, "ProductGroup"):
            variants = value.get("hasVariant")
            for var in variants if isinstance(variants, list) else [variants]:
                if isinstance(var, dict):
                    merged = dict(var)
                    merged.setdefault("@type", "Product")
                    for field in ("brand", "name"):
                        if field not in merged and field in value:
                            merged[field] = value[field]
                    out.append(merged)
        elif _has_schema_type(value, "Product"):
            out.append(value)
        elif "mainEntity" in value:
            _collect_products(value["mainEntity"], out)


def _abv_regex(abv_tenths):
    text = re.escape(f"{abv_tenths / 10:g}")
    return rf"도수\s*{text}(?:\.0+)?\s*%" if abv_tenths % 10 == 0 else rf"도수\s*{text}0*\s*%"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.products = []
        self.heading = None
        self._ignore_depth = 0
        self.schema = False

    def feed(self, data):
        if engine.core is None:
            return super().feed(data)
        lines, products, heading = engine.core.parse_page(data)
        if self.heading is None and heading is not None:
            self.heading = len(self.lines) + heading
        self.lines.extend(lines)
        self.products.extend(json.loads(p) for p in products)

    def handle_starttag(self, tag, attrs):
        if tag == "h1" and self.heading is None:
            self.heading = len(self.lines)
        if tag in ("script", "style", "noscript", "svg"):
            self._ignore_depth += 1
            if tag == "script":
                self.schema = dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self._ignore_depth = max(0, self._ignore_depth - 1)
            if tag == "script":
                self.schema = False

    def handle_data(self, data):
        if self.schema:
            try:
                obj = json.loads(data)
            except ValueError:
                return
            _collect_products(obj, self.products)
        if not self._ignore_depth and data.strip():
            self.lines.append(" ".join(data.split()))


def read_daily(index, html, today):
    page = Page()
    page.feed(html)
    items = [p for p in page.products if p.get("name") == NAMES[index]]
    if len(items) != 1:
        raise ValueError("상품 없음 또는 제품명 변경")
    item = items[0]
    lines = page.lines
    info = item["offers"]
    pos = lines.index("판매처")
    seller = lines[pos + 2] if lines[pos + 1] == "스토어" else lines[pos + 1]
    if len(seller) > 60 or re.search(r"\d{2,3}-\d{3,4}-\d{4}", seller):
        raise ValueError("지점 확인 필요")
    amount = info["price"]
    if type(amount) is not int or not 0 < amount < 10**9 or info["priceCurrency"] != "KRW":
        raise ValueError("금액 확인 필요")
    bottle = BOTTLES[index]
    details = " ".join(lines[pos : pos + 140]).lower()
    if not volumes.has_labeled_volume(details, "용량", bottle.ml) or not re.search(
        _abv_regex(bottle.abv_tenths), details
    ):
        raise ValueError("규격 확인 필요")
    if not re.search(rf"(?<![\d,]){amount:,}\s*원", " ".join(lines[max(0, pos - 24) : pos])):
        raise ValueError("지점 가격 불일치")
    stock = {"InStock": True, "OutOfStock": False, "SoldOut": False}.get(
        str(info.get("availability")).split("/")[-1]
    )
    if re.search(r"현재 품절|품절된 상품|품절입니다", details):
        stock = False
    return Offer(
        bottle,
        "데일리샷",
        "KRW",
        Decimal(amount),
        Decimal(0),
        Decimal(1),
        0,
        stock,
        True if "픽업" in details else None,
        DOMESTIC[index],
        today,
        1,
        "픽업",
        seller,
        "공개 페이지",
        "원화",
        note="선택 지점 표시가 · 추가 할인 미적용, 수령 전 재확인",
        included=True,
        gtin=barcodes.from_fields(item, info),
    )


def _refresh_daily():
    offers, errors = [], []
    for i, url in enumerate(DOMESTIC):
        try:
            with urlopen(url, timeout=8) as response:
                if response.geturl() != url:
                    raise ValueError("주소 변경")
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("문서 크기 초과")
            html = raw.decode("utf-8")
            now = datetime.now().astimezone()
            offers.append(
                replace(read_daily(i, html, now.date()), checked_at=now.isoformat(timespec="seconds"))
            )
        except HTTPError as exc:
            errors.append(NAMES[i] + (" · 상품 없음" if exc.code == 404 else " · 판매처 조회 실패"))
        except (OSError, HTTPException):
            errors.append(NAMES[i] + " · 판매처 연결 실패")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            errors.append(
                NAMES[i]
                + " · "
                + (
                    str(exc)
                    if type(exc) is ValueError
                    and str(exc).startswith(("상품 없음", "규격", "지점", "금액", "주소"))
                    else "상품 정보 확인 필요"
                )
            )
    return offers, errors


def _refresh_domestic_shop(shop):
    if shop == "데일리샷":
        return _refresh_daily()
    rows, errors = [], []
    for n, listing in enumerate(korean.LISTINGS[shop]):
        if n:
            time.sleep(1)
        label = f"{shop} · {listing.bottle.edition}"
        try:
            page = Page()
            page.feed(korean.fetch(listing, urlopen))
            now = datetime.now().astimezone()
            row = korean.read(listing, page, now.date())
            rows.append(replace(row, checked_at=now.isoformat(timespec="seconds")))
            if row.method == korean.DELIVERY and row.shipping is None:
                errors.append(label + " · 배송비 확인 필요")
        except HTTPError as exc:
            errors.append(label + f" · HTTP {exc.code}")
            if exc.code in (403, 429):
                break
        except (OSError, HTTPException):
            errors.append(label + " · 연결 실패")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
            errors.append(label + " · 상품 정보 재확인")
    return rows, errors


def refresh_domestic():
    offers, errors = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows, issues in pool.map(_refresh_domestic_shop, ["데일리샷", *korean.LISTINGS]):
            offers.extend(rows)
            errors.extend(issues)
    return offers, errors


WHISKYSITE = "Whiskysite.nl"
WIO = "Whisky International Online"
# A listing is only a possible match until its edition and checkout terms are confirmed.
LISTINGS = {
    WHISKYSITE: (
        (BOTTLES[0], "Tamnavulin Sherry Cask", "https://www.whiskysite.nl/en/tamnavulin-sherry-cask.html"),
        (BOTTLES[1], "Redbreast Lustau", "https://www.whiskysite.nl/en/redbreast-lustau-070-ltr-46.html"),
        (
            BOTTLES[2],
            "Glenfiddich 12 Years Old",
            "https://www.whiskysite.nl/en/glenfiddich-12-years-old.html",
        ),
    ),
    WIO: (
        (
            BOTTLES[2],
            "Glenfiddich 12 Year Old Whisky",
            "https://whiskyinternationalonline.com/products/glenfiddich-12-year-old-whisky-40",
        ),
    ),
    **{
        shop: tuple((r.bottle, r.title, r.url) for r in releases.RELEASES.values() if r.seller == shop)
        for shop in releases.SELLER_COUNTRIES
    },
}


def reviewed_codes():
    """Only codes read from the specific, already identified listing. No SKU guesses."""
    for release in releases.RELEASES.values():
        if release.gtin:
            yield release.bottle, release.gtin, release.url
    codes = {"redbreast-lustau": "5011007015787", "glenfiddich-12": "5010327000176"}
    for bottle, _, url in LISTINGS[WHISKYSITE]:
        if bottle.catalog_id in codes:
            yield bottle, codes[bottle.catalog_id], url


def barcode_index(offers=(), local=()):
    index = barcodes.Index()
    for bottle, code, url in reviewed_codes():
        index.add(bottle, code, url)
    for row in offers:
        if (
            row.gtin
            and not row.blocked
            and row.source in ("공개 페이지", "해외 공개 페이지")
            and _known_bottles().get(listing_key(row.url)) == row.bottle
        ):
            index.add(row.bottle, row.gtin, row.url)
    for bottle, code in local:
        index.add(bottle, code, "")
    return index


def storefronts():
    """Let the UI show exact supported sizes and source links even before a refresh."""
    links = {BOTTLES[i]: {"데일리샷": url} for i, url in enumerate(DOMESTIC)}
    for seller, listings in korean.LISTINGS.items():
        for listing in listings:
            links.setdefault(listing.bottle, {})[seller] = listing.url
    for seller, listings in LISTINGS.items():
        for bottle, _, url in listings:
            links.setdefault(bottle, {})[seller] = url
    return links


def listing_key(url):
    """Keep product parameters such as goodsNo and item. Ignore fragments and campaign tags."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{host}:{port}"
    else:
        netloc = host or parts.netloc.lower()
    query = tuple(
        sorted(
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
        )
    )
    return scheme, netloc, unquote(parts.path).rstrip("/"), query


@lru_cache(maxsize=1)
def _known_bottles():
    links = {listing_key(url): b for b, shops in storefronts().items() for url in shops.values()}
    links.update((listing_key(url), b) for b, url in zip(BOTTLES, OVERSEAS, strict=True))
    return links


def listing_mismatch(bottle, url):
    expected = _known_bottles().get(listing_key(url))
    if expected and bottle != expected:
        return f"판매처 주소와 규격 불일치 · {expected.edition} {expected.ml}mL {expected.abv_tenths / 10:g}%"
    return ""


def read_overseas(shop, listing, html, today):
    row = _read_overseas(shop, listing, html, today)
    if row.gtin:
        for _, code, url in reviewed_codes():
            if row.url == url and row.gtin != barcodes.normalize(code):
                raise ValueError("등록 상품과 다른 바코드 · 병입판 재확인")
    return row


def _read_overseas(shop, listing, html, today):
    bottle, name, url = listing
    page = Page()
    page.feed(html)
    if shop in releases.SELLER_COUNTRIES:
        release = releases.RELEASES[bottle.catalog_id]
        if (shop, listing) != (release.seller, (release.bottle, release.title, release.url)):
            raise ValueError("등록된 상품과 불일치")
        return releases.read(release, html, page, today)
    if page.heading is None:
        raise ValueError("제품명 누락")
    text = " ".join(page.lines[page.heading : page.heading + 120])
    strength = f"{bottle.abv_tenths / 10:g}%"
    if shop == WHISKYSITE:
        currency, symbol = "EUR", "€"
        title = f"{name} {volumes.format_dutch_ltr(bottle.ml)} {strength}"
        schema_name = name.split()[0] + " " + title
        note = "네덜란드 세금 포함 표시가 · 한국행 결제 시 현지 세금 제외 여부와 운임을 확인하세요."
    else:
        currency, symbol = "GBP", "£"
        title = schema_name = f"{name} {strength}"
        note = "영국 VAT 제외 표시가 · 한국행 판매가와 운임을 확인하세요."
        if not volumes.has_labeled_volume(text, "Size", bottle.ml) or not re.search(
            rf"ABV\s*:?\s*{re.escape(strength)}", text
        ):
            raise ValueError("규격 변경")
    items = [p for p in page.products if p.get("name") == schema_name]
    if len(items) != 1 or not text.startswith(title) or page.lines[page.heading] != title:
        raise ValueError("상품 변경")
    info = items[0]["offers"]
    if (
        info.get("@type") != "Offer"
        or info["url"].partition("?")[0] != url
        or info["priceCurrency"] != currency
    ):
        raise ValueError("주소 또는 통화 변경")
    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", str(info["price"])):
        raise ValueError("금액 확인 필요")
    price = Decimal(str(info["price"]))
    label = f"{price:.2f}"
    if currency == "EUR":
        label = label.replace(".", ",")
    displayed = text.split(title, 1)[1][:300]
    if not price or not re.search(rf"{symbol}\s*{re.escape(label)}(?!\d)", displayed):
        raise ValueError("표시가 불일치")
    if info.get("priceValidUntil") and date.fromisoformat(info["priceValidUntil"]) < today:
        raise ValueError("가격 만료")
    stock = {"InStock": True, "SoldOut": False, "OutOfStock": False}.get(
        str(info.get("availability")).split("/")[-1]
    )
    if str(info.get("inventoryLevel")) == "0":
        stock = False
    return Offer(
        bottle,
        shop,
        currency,
        price,
        None,
        None,
        None,
        stock,
        None,
        url,
        today,
        1,
        "직배송",
        "대한민국",
        "해외 공개 페이지",
        note=note,
        confirmed=False,
        gtin=barcodes.from_fields(items[0], info),
    )


def _refresh_shop(shop):
    rows, errors = [], []
    for n, listing in enumerate(LISTINGS[shop]):
        if n:
            time.sleep(2)
        bottle, name, url = listing
        release = releases.RELEASES.get(bottle.catalog_id)
        label = f"{shop} · {release.name if release else name}"
        try:
            with urlopen(url, timeout=8) as response:
                if response.geturl() != url:
                    raise ValueError("주소 변경")
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("문서 크기 초과")
            now = datetime.now().astimezone()
            row = read_overseas(shop, listing, raw.decode(), now.date())
            rows.append(replace(row, checked_at=now.isoformat(timespec="seconds")))
        except HTTPError as exc:
            errors.append(f"{label} · HTTP {exc.code}")
            if exc.code in (403, 429):
                break
        except (OSError, HTTPException):
            errors.append(f"{label} · 연결 실패")
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
            errors.append(f"{label} · 상품 정보 재확인")
    return rows, errors


def refresh_overseas():
    offers, errors = [], []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for rows, issues in pool.map(_refresh_shop, LISTINGS):
            offers.extend(rows)
            errors.extend(issues)
    return offers, errors
