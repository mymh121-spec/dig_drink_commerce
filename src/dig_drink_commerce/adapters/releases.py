"""Fixed single-cask releases. No uploaded URLs or tasting notes are queried."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from ddc_drink_core.catalog import Product

from ..comparison import Bottle, Offer
from . import barcodes, volumes, world

# Standard releases shared by the Korean shops and the international listings.
BOTTLES = [
    Bottle("tamnavulin-sherry-cask", "Sherry Cask Edition", 700, 400),
    Bottle("redbreast-lustau", "Lustau Edition", 700, 460),
    Bottle("glenfiddich-12", "Our Original Twelve", 700, 400),
]

WB = "Whiskybase Shop"
GLEN = "The GlenAllachie"
ONLINE = "Whisky-Online Shop"
SHIPPING = {
    WB: "https://shop.whiskybase.com/us/service/shipping-rates/",
    GLEN: "https://shop.theglenallachie.com/pages/shipping-costs-and-information",
    ONLINE: "https://www.whisky-online.com/pages/delivery-information-international",
    world.FR: "https://www.whisky.fr/en/dispatch-delivery",
    world.US: "https://singlecasknation.com/policies/shipping-policy",
}
SELLER_COUNTRIES = {
    **{seller: data[0] for seller, data in world.MARKETS.items()},
    WB: "네덜란드",
    GLEN: "영국",
    ONLINE: "영국",
}
COUNTRIES = tuple(dict.fromkeys(SELLER_COUNTRIES.values()))
CHECKED = "2026-12-21"


@dataclass(frozen=True)
class Release:
    id: str
    seller: str
    url: str
    title: str
    name: str
    producer: str
    country: str
    edition: str
    vintage: str
    cask: str
    ml: int
    abv_tenths: int
    outturn: int | None
    wbid: str
    description: str
    flavors: list[str]
    gtin: str = ""

    @property
    def bottle(self):
        return Bottle(self.id, self.edition, self.ml, self.abv_tenths, self.vintage, cask=self.cask)

    @property
    def kind(self):
        if self.seller in (WB, world.US):
            return "독립병입"
        if self.seller == world.ES:
            return "현지 제품"
        return "지역 한정판" if self.seller in world.MARKETS else "온라인 한정판"

    def product(self):
        return Product(
            name=self.title,
            korean_name=self.name,
            producer=self.producer,
            country=self.country,
            category="위스키",
            catalog_id=self.id,
            evidence=self.description,
            tags=(self.kind, "싱글 캐스크") if self.cask else (self.kind,),
            flavor_tags=tuple(self.flavors),
            url=self.url,
            checked_on=CHECKED,
        )

    def summary(self, rows):
        # Only a matching, confirmed, non-demo domestic listing changes the classification.
        domestic = any(
            r["source"] not in ("가상", "참고 자료")
            and not r["blocked"]
            and r["method"] in ("국내 택배", "픽업")
            and r["currency"] == "KRW"
            and r["confirmed"]
            for r in rows
        )
        return {
            "kind": self.kind,
            "seller": self.seller,
            "outturn": self.outturn,
            "domestic": domestic,
            "market": SELLER_COUNTRIES[self.seller],
            "route": world.MARKETS[self.seller][2] if self.seller in world.MARKETS else "직배송",
            "shipping_url": SHIPPING.get(self.seller, ""),
            "spec_url": f"https://www.whiskybase.com/whiskies/whisky/{self.wbid}" if self.wbid else "",
        }


RELEASES = {r["id"]: Release(**r) for r in json.loads(Path(__file__).with_name("releases.json").read_bytes())}


def _whiskybase(r, html, lines):
    # The size and cask fields in the static template are blank. Bind the reviewed
    # specification to the exact Whiskybase record and check the shop's visible ABV.
    if (
        re.findall(r'href="https://www\.whiskybase\.com/whiskies/whisky/(\d+)"', html) != [r.wbid]
        or not re.search(rf"(?<![\d.]){re.escape(str(r.abv_tenths / 10))}(?:%|$)", lines[1])
        or lines[3] != "Incl. tax"
    ):
        raise ValueError("Whiskybase 규격 확인 필요")
    # Read the public product metadata as data only, never run page scripts.
    events = re.findall(r"gtag\('event', 'view_item', ([^\n]+?)\);", html)
    if len(events) != 1:
        raise ValueError("상품 메타데이터 확인 필요")
    event = json.loads(events[0], parse_float=Decimal)
    (item,) = event["items"]
    value = str(item["price"])
    if (
        item["item_name"] != r.title
        or item["currency"] != "EUR"
        or event["currency"] != "EUR"
        or event["value"] != item["price"]
        or not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", value)
    ):
        raise ValueError("제품 또는 통화 변경")
    price = Decimal(value)
    if price <= 0 or lines[2] != f"€{price:.2f}".replace(".", ","):
        raise ValueError("표시가 불일치")
    flags = set()
    for button in re.findall(r"<button\b[^>]{0,2000}>", html):
        attrs = dict(re.findall(r'data-([\w-]+)="([^"]*)"', button))
        if attrs.get("url") == r.url and attrs.get("vid") == str(item["item_id"]):
            if attrs.get("title") != r.title:
                raise ValueError("제품명 변경")
            if "false" in (attrs.get("available"), attrs.get("onstock")) or attrs.get("stocklevel") == "0":
                flags.add(False)
            elif attrs.get("available") == attrs.get("onstock") == "true" and "Add to cart" in lines[:10]:
                flags.add(True)
    stock = False if False in flags or "Out of stock" in lines[:12] else True if True in flags else None
    return "EUR", price, stock, "네덜란드 세금 포함 표시가 · 결제 시 현지 세금과 중량별 운임을 확인하세요."


def _shopify(r, products, lines, today):
    (product,) = products
    if product.get("name") != r.title or product.get("url") != r.url:
        raise ValueError("상품명 또는 주소 변경")
    offers = product["offers"]
    (offer,) = offers if isinstance(offers, list) else [offers]
    value = str(offer["price"])
    if (
        offer["@type"] != "Offer"
        or offer["url"].partition("?")[0] != r.url
        or offer["priceCurrency"] != "GBP"
        or not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", value)
        or (offer.get("priceValidUntil") and offer["priceValidUntil"] < today.isoformat())
    ):
        raise ValueError("가격 정보 확인 필요")
    price = Decimal(value)
    if price <= 0 or f"£{price:.2f} GBP" not in lines[:10]:
        raise ValueError("표시가 불일치")
    strength = f"{r.abv_tenths / 10:.1f}%"
    if r.seller == GLEN:
        # The distillery identifies each bottling by cask number, ABV and outturn.
        pattern = rf"\b{r.outturn} bottles and bottled at a cask strength of {re.escape(strength)} ABV\b"
        if not any(re.search(pattern, line) for line in lines):
            raise ValueError("병입 수량 또는 도수 변경")
        action = "Add to basket"
    else:
        if not any(volumes.matches_slash_spec(line, r.ml, strength) for line in lines) or not any(
            lines[i : i + 2] == ["Cask number", r.cask] for i in range(len(lines))
        ):
            raise ValueError("캐스크 또는 규격 변경")
        action = "Add to cart"
    stock = {"InStock": True, "OutOfStock": False, "SoldOut": False}.get(
        str(offer.get("availability")).split("/")[-1]
    )
    # Shopify also includes a hidden 'Sold out' badge on available products.
    if stock and action not in lines[:35]:
        stock = None
    if str(offer.get("inventoryLevel")) == "0":
        stock = False
    return "GBP", price, stock, "영국 표시가 · 한국 배송지 선택 후 현지 세금과 국제 운임을 확인하세요."


def _code(release, html, page):
    if release.seller == world.DE:
        # Whiskyzone's review widgets include many unrelated data-gtin values.
        values = re.findall(r'<meta\s+itemprop="gtin13"\s+content="([^"]+)"', html)
        return barcodes.from_fields(*({"gtin13": v} for v in values))
    if release.seller in (world.IT, WB):
        return ""
    # Both retail readers already require a single matching product and a single offer.
    (product,) = page.products
    offers = product["offers"]
    return barcodes.from_fields(product, offers[0] if isinstance(offers, list) else offers)


def read(release, html, page, today):
    if release.seller in world.MARKETS:
        country, currency, method, note = world.MARKETS[release.seller]
        price, stock = world.read(release, html, page, today)
        return Offer(
            release.bottle,
            release.seller,
            currency,
            price,
            None,
            None,
            None,
            stock,
            None,
            release.url,
            today,
            1,
            method,
            "대한민국" if method == "직배송" else country,
            "해외 공개 페이지",
            note=note,
            confirmed=False,
            gtin=_code(release, html, page),
        )
    lines = page.lines[page.heading : page.heading + 130] if page.heading is not None else []
    if len(lines) < 4 or lines[0] != release.title:
        raise ValueError("제품명 변경")
    currency, price, available, note = (
        _whiskybase(release, html, lines)
        if release.seller == WB
        else _shopify(release, page.products, lines, today)
    )
    return Offer(
        release.bottle,
        release.seller,
        currency,
        price,
        None,
        None,
        None,
        available,
        None,
        release.url,
        today,
        1,
        "직배송",
        "대한민국",
        "해외 공개 페이지",
        note=note,
        confirmed=False,
        gtin=_code(release, html, page),
    )
