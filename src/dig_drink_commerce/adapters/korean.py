"""Fixed Korean storefront listings. Different package sizes never share a price history."""

import os
import re
import ssl
import subprocess
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError

from ..comparison import Bottle, Offer
from . import barcodes
from .releases import BOTTLES

KIHYA = "키햐"
DAMHWA = "술담화"
PICKUP = "픽업"
DELIVERY = "국내 택배"
SOL = Bottle("solsongju-13", "솔송주", 375, 130)
GAM360 = Bottle("gamhongro-40", "감홍로", 360, 400)
GAM400 = Bottle("gamhongro-40", "감홍로", 400, 400)
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Listing:
    seller: str
    bottle: Bottle
    title: str
    code: str
    method: str = DELIVERY

    @property
    def url(self):
        if self.seller == KIHYA:
            return "https://m.kihya.com/goods/goods_view.php?goodsNo=" + self.code
        return "https://www.sooldamhwa.com/damhwaMarket/detail/" + self.code


LISTINGS = {
    KIHYA: (
        Listing(KIHYA, BOTTLES[0], "탐나불린 셰리 캐스크", "1000014619", PICKUP),
        Listing(KIHYA, BOTTLES[2], "글렌피딕 12년", "1000015010", PICKUP),
        Listing(KIHYA, SOL, "솔송주 13도 375ml (박흥선 식품명인)", "1000006807"),
        Listing(KIHYA, GAM360, "[조선3대명주] 감홍로 40도 360ml (이기숙 명인)", "1000018886"),
    ),
    DAMHWA: (
        Listing(DAMHWA, SOL, "솔송주", "93"),
        Listing(DAMHWA, GAM400, "감홍로", "1264"),
    ),
}


def _windows_fetch(listing):
    """Use Windows' certificate chain builder. No shell, user curl config or redirects."""
    if listing not in LISTINGS[KIHYA]:
        raise ValueError("상품 주소 확인 필요")
    path = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
    try:
        result = subprocess.run(
            [
                str(path),
                "-q",
                "--silent",
                "--fail",
                "--max-time",
                "8",
                "--proto",
                "=https",
                "--max-filesize",
                str(MAX_BYTES),
                "--write-out",
                "%{http_code}",
                listing.url,
            ],
            capture_output=True,
            check=False,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError from None
    if result.stdout[-3:] in (b"403", b"429"):
        raise HTTPError(listing.url, int(result.stdout[-3:]), "접근 제한", None, None)
    if result.returncode or not result.stdout.endswith(b"200"):
        raise OSError("키햐 연결 실패")
    return result.stdout[:-3]


def fetch(listing, opener):
    if listing not in LISTINGS[listing.seller]:
        raise ValueError("상품 주소 확인 필요")
    try:
        with opener(listing.url, timeout=8) as response:
            if response.geturl() != listing.url:
                raise ValueError("주소 변경")
            raw = response.read(MAX_BYTES + 1)
    except URLError as exc:
        if (
            os.name != "nt"
            or listing.seller != KIHYA
            or not isinstance(exc.reason, ssl.SSLCertVerificationError)
        ):
            raise
        raw = _windows_fetch(listing)
    if len(raw) > MAX_BYTES:
        raise ValueError("페이지 용량 초과")
    return raw.decode()


def _won(s):
    return int(s.replace(",", ""))


def _kihya(listing, text, price):
    # The navigation, suggestions and reviews can all mention unrelated products and stock.
    front, marker, rest = text.partition("필수정보")
    detail = front.rsplit(listing.title, 1)
    if not marker or len(detail) != 2 or len(detail[1]) > 1300:
        raise ValueError("본문 상품명 변경")
    body = detail[1]
    prices = re.findall(r"(?<![\d,])([\d,]+)\s*원(?!\s*\()", body.split("픽업 매장")[0])
    if not prices or _won(prices[-1]) != price:
        raise ValueError("판매가 불일치")
    stock_out = "품절" in body
    if listing.method == PICKUP:
        if "매장픽업 주문" not in body:
            raise ValueError("픽업 확인 필요")
        return rest[:110], None, stock_out
    if "택배 주문" not in body:
        raise ValueError("택배 확인 필요")
    shown = re.search(r"([\d,]+)\s*원\s*\(조건부배송\)", body)
    fee = re.search(
        r"금액별배송비\s*0원 이상\s*~\s*([\d,]+)원 미만\s*([\d,]+)원\s*([\d,]+)원 이상\s*~\s*0원", rest[:260]
    )
    shipping = None
    if shown and fee and _won(fee[1]) == _won(fee[3]) > 0:
        expected = 0 if price >= _won(fee[1]) else _won(fee[2])
        if expected == _won(shown[1]):
            shipping = expected
    return rest[:110], shipping, stock_out


def _damhwa(listing, text, price, offer):
    front, marker, rest = text.partition("상품정보")
    if not marker or listing.title + " 판매가격" not in front:
        raise ValueError("본문 상품명 변경")
    body = front.split("판매가격")[-1]
    prices = re.findall(r"([\d,]+)\s*원", body)
    if not prices or _won(prices[-1]) != price:
        raise ValueError("판매가 불일치")
    details = offer.get("shippingDetails") or {}
    rate = details.get("shippingRate") or {}
    value = rate.get("value")
    shipping = None
    fee = re.search(r"([\d,]+)\s*원\s*\(([\d,]+)(만?)원 이상 무료배송\)", rest.partition("배송정보")[2][:170])
    if (
        fee
        and rate.get("currency") == "KRW"
        and type(value) is int
        and details.get("shippingDestination", {}).get("addressCountry") == "KR"
    ):
        limit = _won(fee[2]) * (10000 if fee[3] else 1)
        if limit > 0 and value == (0 if price >= limit else _won(fee[1])):
            shipping = value
    return rest[:110], shipping, "품절" in body


def read(listing, page, today):
    items = [p for p in page.products if p.get("name") == listing.title]
    if len(items) != 1:
        raise ValueError("제품명 변경")
    product = items[0]
    offer = product["offers"]
    price = offer["price"]
    if (
        offer.get("@type") != "Offer"
        or offer["url"] != listing.url
        or offer["priceCurrency"] != "KRW"
        or type(price) is not int
        or not 0 < price < 10**9
    ):
        raise ValueError("상품 주소 또는 가격 변경")
    text = " ".join(page.lines)
    if listing.seller == KIHYA:
        spec, shipping, sold_out = _kihya(listing, text, price)
    else:
        spec, shipping, sold_out = _damhwa(listing, text, price, offer)
    bottle = listing.bottle
    abv = re.escape(f"{bottle.abv_tenths / 10:g}")
    abv_pattern = rf"도수\s*{abv}(?:\.0+)?\s*%" if bottle.abv_tenths % 10 == 0 else rf"도수\s*{abv}0*\s*%"
    if not re.search(rf"용량\s*{bottle.ml}\s*ml\b", spec, re.IGNORECASE) or not re.search(abv_pattern, spec):
        raise ValueError("규격 변경")
    stock = {"InStock": True, "OutOfStock": False, "SoldOut": False}.get(
        str(offer.get("availability")).split("/")[-1]
    )
    pickup = listing.method == PICKUP
    return Offer(
        bottle,
        listing.seller,
        "KRW",
        Decimal(price),
        None if shipping is None else Decimal(shipping),
        Decimal(1),
        0,
        False if sold_out else stock,
        None if pickup else True,
        listing.url,
        today,
        1,
        listing.method,
        "매장 미선택" if pickup else "일반 지역",
        "공개 페이지",
        "원화",
        note=(
            "전국 상품 표시가 · 방문할 매장의 재고와 수령 조건을 확인한 뒤 지점 견적을 입력하세요."
            if pickup
            else "일반 지역 한 병 배송 기준 · 제주·도서산간 등 지역 추가 요금과 별도 쿠폰 제외"
        ),
        included=True,
        gtin=barcodes.from_fields(product, offer),
    )
