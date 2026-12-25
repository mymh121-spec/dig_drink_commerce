"""Validate regional listings against local-language retail pages. No checkout automation."""

import re
from datetime import date
from decimal import Decimal
from urllib.parse import unquote

from . import volumes

JP = "Shinanoya"
TW = "Plus9"
DJ = "DJ9"
FR = "La Maison du Whisky"
US = "Single Cask Nation"
IT = "Old Rum & More"
ES = "Destilerías Líber"
DE = "Whiskyzone"

# Seller market and production country are independent. Only FR publishes a Korean route here.
MARKETS = {
    JP: (
        "일본",
        "JPY",
        "현지 판매",
        "일본 내 배송 상품입니다. 주류 배송대행 가능 여부와 내륙 운임을 확인하세요.",
    ),
    TW: (
        "대만",
        "TWD",
        "현지 문의",
        "대만 현지 문의 가격입니다. 한국 배송 및 온라인 판매는 확인되지 않았습니다.",
    ),
    DJ: (
        "대만",
        "TWD",
        "현지 문의",
        "주류는 온라인 결제 대상이 아닙니다. 재고와 수령 조건은 매장에 문의하세요.",
    ),
    FR: (
        "프랑스",
        "EUR",
        "직배송",
        "한국 배송 안내가 있습니다. 해당 병의 최종 판매가와 운임은 별도 확인하세요.",
    ),
    US: (
        "미국",
        "USD",
        "현지 판매",
        "미국 내 배송만 지원합니다. 해당 주의 수령 조건과 주류 배송대행 허용 여부를 확인하세요.",
    ),
    IT: (
        "이탈리아",
        "EUR",
        "현지 판매",
        "이탈리아 판매가입니다. 한국행 배송 가능 여부와 실제 운임은 미확인입니다.",
    ),
    ES: (
        "스페인",
        "EUR",
        "현지 판매",
        "스페인 현지 세금 포함 가격입니다. 한국행 배송 조건은 별도 확인하세요.",
    ),
    DE: ("독일", "EUR", "현지 판매", "독일 현지 세금 포함 가격입니다. 한국행 배송 조건은 별도 확인하세요."),
}


def _require(value):
    if not value:
        raise ValueError("판매 페이지의 규격·가격 또는 재고 표기가 달라졌습니다.")


def _amount(raw):
    _require(re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", str(raw)))
    price = Decimal(str(raw))
    _require(price > 0)
    return price


def _canonical(html, url):
    _require(re.findall(r'<link rel="canonical" href="([^"]+)"', html) == [url])


def _stock(stock, available, sold=False):
    if stock is False or sold:
        return False
    return True if stock is True and available else None


def _offer(r, page, today):
    (product,) = page.products
    _require(" ".join(product["name"].split()) == r.title)
    offer = product["offers"]
    _require(offer["@type"] == "Offer" and offer["priceCurrency"] == MARKETS[r.seller][1])
    if r.seller != JP:
        _require(unquote(offer["url"].partition("?")[0]) == unquote(r.url))
    if offer.get("priceValidUntil"):
        _require(date.fromisoformat(offer["priceValidUntil"]) >= today)
    stock = {"InStock": True, "OutOfStock": False, "SoldOut": False}.get(
        str(offer.get("availability")).split("/")[-1]
    )
    if str(offer.get("inventoryLevel")) == "0":
        stock = False
    return _amount(offer["price"]), stock


def _japan(r, html, lines, price, stock):
    _canonical(html, r.url)
    i = lines.index(r.title)
    block = lines[i : i + 200]
    pos = block.index("価格：")
    _require(block[pos + 1 : pos + 4] == ["税込", f"{price:,}", "円"])
    _require(f"{r.abv_tenths / 10:.1f}% vol." in block)
    size = block[block.index("Volume(容量)") + 1]
    # The Teeling page abbreviates the volume as '700m'. WB 271772 confirms this exact cask.
    _require(
        volumes.parse_single_volume(size) == r.ml
        or (r.wbid == "271772" and r.ml == 700 and size == "700m" and "#29134" in block)
    )
    return _stock(
        stock,
        "カートに入れる" in block[:30],
        any(x in block[:30] for x in ("SOLD OUT", "売り切れ", "在庫数：0")),
    )


def _local_euro(r, html, lines):
    _canonical(html, r.url)
    _require(lines[0] == r.title)
    if r.seller == IT:
        # Use the current amount rather than the crossed-out previous price.
        (cents,) = re.findall(r'"product":\{"id":3997,[^{}]{0,180}"priceCents":(\d+),"currency":"EUR"', html)
        price = _amount(Decimal(cents) / 100)
        detail = lines[: lines.index("Prodotti correlati") if "Prodotti correlati" in lines else 22]
        _require(
            volumes.has_volume_line(detail[1:], r.ml) and f"{r.abv_tenths / 10}%".replace(".", ",") in detail
        )
        amounts = [detail[i + 1] for i, x in enumerate(detail[:-1]) if x == "€"]
        _require(amounts and amounts[-1] == f"{price:.2f}".replace(".", ","))
        sold = "Esaurito" in detail or "Non disponibile" in detail
        return price, _stock(True, "Aggiungi al carrello" in detail, sold)
    (amount,) = re.findall(r'<meta itemprop="price"\s+content="([^"]+)"', html)
    price = _amount(amount)
    _require(re.search(r'<meta itemprop="priceCurrency"\s+content="EUR"', html))
    _require(f"{price:.2f} €".replace(".", ",") in lines[:5] and volumes.has_volume_line(lines[1:8], r.ml))
    (status,) = re.findall(r'<link itemprop="availability" href="https?://schema.org/(\w+)"', html)
    return price, _stock({"InStock": True, "OutOfStock": False}.get(status), "In den Warenkorb" in lines[:25])


def read(r, html, page, today):
    seller = r.seller
    lines = page.lines[page.heading : page.heading + 110] if page.heading is not None else []
    _require(lines)
    if seller in (IT, DE):
        return _local_euro(r, html, lines)
    price, stock = _offer(r, page, today)
    if seller == JP:
        return price, _japan(r, html, page.lines, price, stock)
    if seller in (TW, DJ):
        _require(r.title in lines[:2] and price == int(price))
        if seller == TW:
            _require(f"$ {price:,}" in lines[:10] and volumes.leading_volume_ml(lines[2]) == r.ml)
            _require(f"{r.abv_tenths / 10:g}°" in lines[:25] and "立即詢價" in lines[:15])
        else:
            _require(next((x for x in lines[:14] if x.startswith("NT$")), None) == f"NT${int(price):,}")
            _require(
                any(volumes.has_labeled_volume(x, "容量", r.ml) for x in lines)
                and f"酒精濃度:{r.abv_tenths / 10:g}%" in lines
            )
            _require("酒精類商品不能直接購買" in lines[:10])
        return price, False if stock is False else None
    _require(lines[0] == r.title)
    if seller == FR:
        _require(f"{r.abv_tenths / 10:g}%" in lines[:6] and volumes.has_volume_line(lines[1:6], r.ml))
        _require(
            f"{price:.2f} €" in lines[:10]
            and re.search(rf"(?:n°|#)\s*{re.escape(r.cask)}(?![\w/])", " ".join(lines))
        )
        stock = _stock(stock, "Ajouter au panier" in lines)
    elif seller == US:
        _require(
            any(
                "|" in x and volumes.parse_single_volume(x.rsplit("|", 1)[1]) == r.ml
                for x in page.lines[: page.heading + 10]
            )
        )
        _require(f"${price:.2f}" in lines[:12])
        _require(lines[lines.index("Cask #") + 1] == r.cask)
        _require(lines[lines.index("Total Bottles") + 1] == str(r.outturn))
        _require(lines[lines.index("Abv") + 1] in (f"{r.abv_tenths / 10:g}%", f"{r.abv_tenths / 10:.1f}%"))
        stock = _stock(stock, "Add to cart" in lines[:25])
    elif seller == ES:
        _require(f"{price:.2f} €".replace(".", ",") == lines[1] and "PWH027" in lines[:35])
        _require(any(f"{r.outturn} botellas de la barrica Nº {r.cask}," in line for line in lines[:35]))
        stock = _stock(stock, "Añadir a la cesta" in lines[:24] and "Disponible" in lines[:24])
    else:
        raise ValueError("지원하지 않는 판매처")
    return price, stock
