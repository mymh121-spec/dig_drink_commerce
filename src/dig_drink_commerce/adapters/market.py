"""Three fixed product pairs. Never fetch an imported URL or derive a request from a journal."""

import json
import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import urlopen

from ..comparison import Offer
from .offers import BOTTLES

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


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.products = []
        self.ignore = False
        self.schema = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.ignore = True
            self.schema = tag == "script" and dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.ignore = self.schema = False

    def handle_data(self, data):
        if self.schema:
            try:
                obj = json.loads(data)
            except ValueError:
                return
            if isinstance(obj, dict) and obj.get("@type") == "Product":
                self.products.append(obj)
        if not self.ignore and data.strip():
            self.lines.append(" ".join(data.split()))


def read_daily(index, html, today):
    page = Page()
    page.feed(html)
    item = next((p for p in page.products if p.get("name") == NAMES[index]), None)
    if not item:
        raise ValueError("상품 없음 또는 제품명 변경")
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
    if not re.search(r"용량\s*700\s*ml\b", details) or not re.search(
        rf"도수\s*{bottle.abv_tenths // 10}(?:\.0)?\s*%", details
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
    )


def refresh_domestic():
    offers, errors = [], []
    for i, url in enumerate(DOMESTIC):
        try:
            with urlopen(url, timeout=8) as response:
                if response.geturl().split("?")[0] != url.split("?")[0]:
                    raise ValueError("주소 변경")
                html = response.read(2_000_000).decode("utf-8")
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
