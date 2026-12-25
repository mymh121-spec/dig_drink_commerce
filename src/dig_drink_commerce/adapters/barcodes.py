"""GS1 trade item numbers narrow the candidates. They do not replace a bottle specification."""

import base64
import json
import re
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from io import BytesIO
from urllib.error import HTTPError

from .. import engine
from ._http import open_no_redirect

FIELDS = {"gtin": 0, "gtin8": 8, "gtin12": 12, "gtin13": 13, "gtin14": 14, "ean": 0, "upc": 12, "barcode": 0}
OFF_API = "https://world.openfoodfacts.org/api/v2/product/{code}.json?fields=code,product_name,product_name_ko,product_name_en,brands,quantity,product_quantity,product_quantity_unit,alcohol_100g,nutriments"
OFF_HEADERS = {
    "User-Agent": "dig-drink-commerce/0.12.0 (+https://github.com/mymh121-spec/dig_drink_commerce)",
    "Accept": "application/json",
}
_QUANTITY = re.compile(r"([0-9]{1,6}(?:[.,][0-9]{1,3})?)\s*(ml|cl|l)\b", re.IGNORECASE | re.ASCII)


def _python_code(raw):
    digits = raw.replace(" ", "").replace("-", "")
    if (
        len(raw) > 40
        or len(digits) not in (8, 12, 13, 14)
        or not digits.isascii()
        or not digits.isdigit()
        or not int(digits)
    ):
        return None
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(reversed(digits)))
    return None if total % 10 else digits.zfill(14)


def normalize_many(raw):
    codes = [v if isinstance(v, str) and len(v) <= 40 else "" for v in raw]
    if engine.core is not None:
        return engine.core.gtins(codes)
    return [_python_code(v) for v in codes]


def normalize(value):
    code = normalize_many([value])[0]
    if code is None:
        raise ValueError("바코드 길이와 검증 숫자를 확인하세요. 8·12·13·14자리 숫자를 입력하세요.")
    return code


def from_fields(*sources):
    """Read only the selected Product and Offer, never recommended products, SKU or free text."""
    codes = set()
    for obj in sources:
        if not isinstance(obj, dict):
            continue
        for field, size in FIELDS.items():
            if field not in obj:
                continue
            raw = obj[field]
            if not isinstance(raw, str):
                raise TypeError("바코드는 앞자리 0을 포함해 문자열로 입력하세요.")
            code = normalize(raw)
            if size and len(raw.replace(" ", "").replace("-", "")) != size:
                raise ValueError(f"{field} 자릿수 불일치")
            codes.add(code)
    if len(codes) > 1:
        raise ValueError("서로 다른 바코드가 함께 표시됐습니다.")
    return next(iter(codes), "")


class Index:
    """Many-to-many lookup. A source URL is public evidence, an empty URL is a local link."""

    def __init__(self):
        self.by_code = {}
        self.by_bottle = {}

    def add(self, bottle, code, url):
        code = normalize(code)
        self.by_code.setdefault(code, {}).setdefault(bottle, url)
        self.by_bottle.setdefault(bottle, {}).setdefault(code, url)

    def resolve(self, code, fields, pid=None):
        if not code.startswith("0"):
            raise ValueError("포장 단위 확인이 필요한 GTIN-14입니다. 한 병의 바코드를 확인하세요.")
        candidates = self.by_code.get(code, {})
        if not candidates:
            raise ValueError("미등록 바코드입니다. 제품 규격을 확인해 이 PC에서 먼저 연결하세요.")
        found = [
            b
            for b in candidates
            if (not pid or b.catalog_id == pid)
            and all(getattr(b, name) == value for name, value in fields.items())
        ]
        if len(found) != 1:
            raise ValueError("바코드 후보의 제품명·출시판·용량·도수·빈티지·배치·캐스크를 확인하세요.")
        return found[0]


def read_photo(encoded):
    """Decode one retail barcode in memory, without opening an uploaded path or URL."""
    try:
        import zxingcpp
        from PIL import Image
    except (ImportError, OSError):
        raise ValueError("사진 인식 모듈이 없습니다. 번호를 입력하거나 설치 안내를 확인하세요.") from None
    if not isinstance(encoded, str) or len(encoded) > 7_000_000:
        raise ValueError("5MB 이하의 바코드 사진을 선택하세요.")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 5_000_000:
            raise ValueError
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError
            image.thumbnail((2400, 2400))
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                gray = Image.alpha_composite(canvas, rgba).convert("L")
            else:
                gray = image.convert("L")
            results = zxingcpp.read_barcodes(gray, formats=zxingcpp.BarcodeFormat.EANUPC)
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, RuntimeError, OverflowError):
        raise ValueError("5MB·2천만 화소 이하의 JPG, PNG, WebP 사진을 확인하세요.") from None
    allowed = {zxingcpp.BarcodeFormat.EAN8, zxingcpp.BarcodeFormat.EAN13, zxingcpp.BarcodeFormat.UPCA}
    codes = {c for c in normalize_many([v.text for v in results if v.format in allowed and v.valid]) if c}
    if len(codes) != 1:
        raise ValueError("EAN-8, EAN-13 또는 UPC-A 바코드 한 개만 선명하게 찍어 주세요.")
    return codes.pop()


def _parse_ml(product):
    candidates = [str(product.get("quantity") or "")]
    qty, unit = product.get("product_quantity"), product.get("product_quantity_unit")
    if qty not in (None, "") and unit:
        candidates.append(f"{qty} {unit}")
    for text in candidates:
        found = _QUANTITY.search(text)
        if not found:
            continue
        try:
            value = Decimal(found[1].replace(",", ".")) * {"ml": 1, "cl": 10, "l": 1000}[found[2].lower()]
            if value == int(value) and 1 <= int(value) <= 100000:
                return int(value)
        except InvalidOperation:
            continue
    return None


def _parse_abv_tenths(product):
    nutriments = product.get("nutriments") if isinstance(product.get("nutriments"), dict) else {}
    for raw in (product.get("alcohol_100g"), nutriments.get("alcohol_100g"), nutriments.get("alcohol")):
        if raw in (None, "") or isinstance(raw, bool):
            continue
        try:
            tenths = (Decimal(str(raw)) * 10).quantize(Decimal(1))
            if tenths.is_finite() and 1 <= int(tenths) <= 1000:
                return int(tenths)
        except InvalidOperation:
            continue
    return None


def lookup_open_facts(value):
    """Query Open Food Facts v2 with only the normalized GTIN. Never auto-confirm a spec."""
    from .drink import match

    gtin = normalize(value)
    if not gtin.startswith("0"):
        raise ValueError("포장 단위 코드는 단품 공개 DB 조회 대상이 아닙니다.")
    if gtin.startswith("000000"):
        queries = [gtin[6:]]
    elif gtin.startswith("00"):
        queries = [gtin[1:], gtin[2:]]
    else:
        queries = [gtin[1:]]
    for code in queries:
        url = OFF_API.format(code=code)
        try:
            with open_no_redirect(url, timeout=6, headers=OFF_HEADERS) as response:
                if response.geturl() != url:
                    raise ValueError("공개 바코드 DB 주소 변경")
                raw = response.read(65_537)
            if len(raw) > 65_536:
                raise ValueError("공개 바코드 DB 응답 크기 초과")
            payload = json.loads(raw)
        except HTTPError as exc:
            if exc.code == 404:
                continue
            raise ValueError("공개 바코드 DB에 연결할 수 없습니다. 직접 규격을 입력하세요.") from None
        except (HTTPException, OSError, UnicodeError, ValueError):
            raise ValueError("공개 바코드 DB에 연결할 수 없습니다. 직접 규격을 입력하세요.") from None
        if not isinstance(payload, dict) or payload.get("status") != 1:
            continue
        product = payload.get("product")
        if not isinstance(product, dict):
            continue
        name = next(
            (
                str(product.get(k)).strip()[:200]
                for k in ("product_name_ko", "product_name", "product_name_en")
                if isinstance(product.get(k), str) and product.get(k).strip()
            ),
            "",
        )
        brand = (
            str(product.get("brands")).split(",")[0].strip()[:120]
            if isinstance(product.get("brands"), str) and product.get("brands").strip()
            else ""
        )
        matched = (match(name) if name else None) or (match(f"{brand} {name}") if brand and name else None)
        return {
            "gtin": gtin,
            "found": True,
            "name": name,
            "brand": brand,
            "ml": _parse_ml(product),
            "abv_tenths": _parse_abv_tenths(product),
            "matched_id": matched.catalog_id if matched else "",
            "source_url": f"https://world.openfoodfacts.org/product/{code}",
        }
    return {
        "gtin": gtin,
        "found": False,
        "name": "",
        "brand": "",
        "ml": None,
        "abv_tenths": None,
        "matched_id": "",
        "source_url": f"https://world.openfoodfacts.org/product/{queries[0]}",
    }
