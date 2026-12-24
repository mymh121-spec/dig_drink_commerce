"""GS1 trade item numbers narrow the candidates. They do not replace a bottle specification."""

import base64
from io import BytesIO

from .. import engine

FIELDS = {"gtin": 0, "gtin8": 8, "gtin12": 12, "gtin13": 13, "gtin14": 14, "ean": 0, "upc": 12, "barcode": 0}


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
            results = zxingcpp.read_barcodes(image.convert("L"), formats=zxingcpp.BarcodeFormat.EANUPC)
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, RuntimeError, OverflowError):
        raise ValueError("5MB·2천만 화소 이하의 JPG, PNG, WebP 사진을 확인하세요.") from None
    allowed = {zxingcpp.BarcodeFormat.EAN8, zxingcpp.BarcodeFormat.EAN13, zxingcpp.BarcodeFormat.UPCA}
    codes = {normalize(v.text) for v in results if v.format in allowed and v.valid}
    if len(codes) != 1:
        raise ValueError("EAN-8, EAN-13 또는 UPC-A 바코드 한 개만 선명하게 찍어 주세요.")
    return codes.pop()
