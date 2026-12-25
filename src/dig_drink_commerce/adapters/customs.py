"""One-bottle Korean personal import estimates. Monetary inputs are never sent to KCS."""

import re
from datetime import date
from decimal import Decimal
from http.client import HTTPException
from urllib.error import HTTPError

from .. import engine
from . import volumes
from ._http import open_no_redirect as urlopen
from .drink import catalog

KCS = "https://www.customs.go.kr/kcs/ad/tax/BuyTaxCalculation.do?mi=2853"
CODES = ("USD", "EUR", "GBP", "JPY", "TWD")
SPIRITS = {"위스키", "진", "럼", "일반 증류주", "리큐르"}
# Basic tariff option in the KCS calculator, not a preferential or guaranteed applied rate.
BASIC = {"위스키": 30, "와인": 30}
TARIFF_GUIDE = {
    "위스키": {
        "hs": "2208.30",
        "presets": (
            {"label": "기본 20%", "pct": "20"},
            {"label": "계산기 30%", "pct": "30"},
            {"label": "한·영/EU/미 FTA 0%", "pct": "0"},
        ),
    },
    "진": {
        "hs": "2208.50",
        "presets": ({"label": "기본 20%", "pct": "20"}, {"label": "한·영/EU/미 FTA 0%", "pct": "0"}),
    },
    "럼": {
        "hs": "2208.40",
        "presets": ({"label": "기본 20%", "pct": "20"}, {"label": "협정세율 0%", "pct": "0"}),
    },
    "리큐르": {
        "hs": "2208.70",
        "presets": ({"label": "기본 20%", "pct": "20"}, {"label": "협정세율 0%", "pct": "0"}),
    },
    "일반 증류주": {
        "hs": "2208.90",
        "presets": (
            {"label": "기본 20%", "pct": "20"},
            {"label": "계산기 30%", "pct": "30"},
            {"label": "협정세율 0%", "pct": "0"},
        ),
    },
    "와인": {
        "hs": "2204.21",
        "presets": (
            {"label": "기본 15%", "pct": "15"},
            {"label": "계산기 30%", "pct": "30"},
            {"label": "한·EU/미/칠레 FTA 0%", "pct": "0"},
        ),
    },
    "맥주": {
        "hs": "2203.00",
        "presets": ({"label": "기본 30%", "pct": "30"}, {"label": "한·EU/미/영 FTA 0%", "pct": "0"}),
    },
    "약주": {
        "hs": "2206.00",
        "presets": ({"label": "기본 15%", "pct": "15"}, {"label": "기타 발효주 30%", "pct": "30"}),
    },
}


def parse_rates(text):
    rates = {"KRW": "1"}
    for code in CODES:
        values = set(
            re.findall(
                rf'^\s*xList\["{code}"\]\s*=\s*"([0-9]{{1,6}}(?:\.[0-9]{{1,6}})?)"\s*;', text, re.MULTILINE
            )
        )
        if code == "TWD" and not values:
            continue
        if len(values) != 1 or Decimal(next(iter(values))) <= 0:
            raise ValueError("관세청 환율 표기가 변경됐습니다. 직접 입력하세요.")
        rates[code] = values.pop()
    return rates


def fetch_rates():
    try:
        with urlopen(KCS, timeout=8) as response:
            if response.geturl() != KCS:
                raise ValueError("관세청 주소 변경 · 직접 입력하세요.")
            rates = parse_rates(response.read(500_000).decode())
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            raise ValueError("관세청 주소 변경 · 직접 입력하세요.") from None
        raise ValueError("관세청 연결 실패 · 과세환율을 직접 입력하세요.") from None
    except (HTTPException, OSError, UnicodeError):
        raise ValueError("관세청 연결 실패 · 과세환율을 직접 입력하세요.") from None
    # The public calculator does not supply a machine-readable effective date.
    return {"day": date.today().isoformat(), "rates": rates}


def _amount(value, label, zero=False):
    if re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,6})?", str(value)):
        amount = Decimal(str(value))
        if amount > 0 or zero:
            return amount
    raise ValueError(f"{label}을 확인하세요.")


def prepare(row, catalog_id=None):
    """Recalculate from primary inputs, ignoring any client-provided tax result."""
    if row.get("method") != "직배송" or row.get("region") not in ("한국", "대한민국", "KR"):
        raise ValueError("국내로 직배송할 때만 계산합니다. 배송 국가에 대한민국을 입력하세요.")
    if row.get("included", False) is not False or row.get("tax_mode") not in ("personal", "full"):
        raise ValueError("세금이 포함되지 않은 견적만 계산합니다.")
    if type(row.get("bottles", 1)) is not int or row.get("bottles", 1) != 1:
        raise ValueError("한 병 견적만 지원합니다.")
    try:
        ml = volumes.extract_row_ml(row)
    except (TypeError, ValueError):
        raise ValueError("한 병의 용량을 확인하세요.") from None
    pid = row.get("catalog_id") if catalog_id is None else catalog_id
    if pid not in catalog():
        raise ValueError("제품을 확인하세요.")
    category = catalog()[pid].category
    currency = row.get("currency")
    if currency not in (*CODES, "KRW"):
        raise ValueError("상품 통화를 확인하세요.")
    fx = _amount(row.get("customs_rate"), "상품 과세환율")
    usd = _amount(row.get("customs_usd"), "달러 과세환율")
    if (currency == "USD" and usd != fx) or (currency == "KRW" and fx != 1):
        raise ValueError("USD 또는 KRW 과세환율이 일치하지 않습니다.")
    checked = date.fromisoformat(row.get("tax_day") or "")
    price = _amount(row.get("price"), "물품 가격")
    freight = _amount(row.get("shipping"), "구분된 국제운임과 보험료 합계", zero=True)
    entered = row.get("duty_pct")
    if entered in ("", None):
        entered = None
    rate = _amount(entered, "확인한 관세율", zero=True) if entered is not None else BASIC.get(category)
    return (price, freight, fx, usd, rate, ml, category, row["tax_mode"], checked, entered)


def _python(price, freight, fx, usd, rate, ml, category, mode):
    # Compare before truncation. Separated international freight only joins the customs base.
    relief = mode == "personal" and ml <= 1000 and price * fx <= 150 * usd
    base = int((price + freight) * fx)
    if not base or price + freight >= 10**9:
        raise ValueError("과세가격 범위를 확인하세요.")
    if rate is None and not relief:
        raise ValueError("이 주종은 확인한 관세율을 입력하세요.")
    if rate is not None and rate > 100:
        raise ValueError("0~100% 범위의 관세율을 입력하세요.")
    duty = 0 if relief else int(Decimal(base) * rate / 100)
    if category == "맥주":
        if ml >= 8000:
            raise ValueError("8L 이상 맥주는 과세 조건을 별도로 확인하세요.")
        liquor = ml * 885700 // 1_000_000
        education_pct = 30
    elif category in SPIRITS:
        liquor = (base + duty) * 72 // 100
        education_pct = 30
    elif category in ("약주", "와인"):
        liquor = (base + duty) * 30 // 100
        education_pct = 0 if category == "약주" else 10
    else:
        raise ValueError("세금 자동 계산을 지원하지 않는 주종입니다.")
    education = liquor * education_pct // 100
    vat = 0 if relief else (base + duty + liquor + education) // 10
    return relief, base, duty, liquor, education, vat, duty + liquor + education + vat


def _native_args(job):
    price, freight, fx, usd, rate, ml, category, mode, _, _ = job
    return (
        str(price),
        str(freight),
        str(fx),
        str(usd),
        None if rate is None else str(rate),
        ml,
        category,
        mode == "personal",
    )


def calculate(jobs):
    if engine.core is not None:
        return engine.core.taxes([_native_args(job) for job in jobs])
    results = []
    for job in jobs:
        try:
            results.append((_python(*job[:8]), None))
        except ValueError as exc:
            results.append((None, str(exc)))
    return results


def breakdown(job, result):
    _, _, fx, usd, rate, _, category, mode, checked, entered = job
    values, error = result
    if error:
        raise ValueError(error)
    relief, base, duty, liquor, education, vat, total = values
    return {
        "category": category,
        "mode": mode,
        "day": checked.isoformat(),
        "fx": str(fx),
        "usd": str(usd),
        "relief": relief,
        "base": base,
        "entered": str(entered) if entered is not None else "",
        "duty_pct": "0" if relief else str(rate),
        "duty": duty,
        "liquor": liquor,
        "education": education,
        "vat": vat,
        "total": total,
    }


def estimate(row):
    job = prepare(row)
    return breakdown(job, calculate([job])[0])


def breakeven_allowance(sticker_krw, ml, category, ceiling_krw, ceiling_kind, usd_rate=None):
    """Reference-only headroom before international freight and forwarding fees."""
    if type(sticker_krw) is not int or sticker_krw <= 0 or type(ceiling_krw) is not int or ceiling_krw <= 0:
        return None
    gross = ceiling_krw - sticker_krw
    min_tax = None
    after_tax = None
    relief = None
    if usd_rate is not None and usd_rate > 0 and 0 < sticker_krw < 10**9:
        assumed_duty = Decimal(BASIC.get(category, 20))
        try:
            relief, _, _, _, _, _, min_tax = _python(
                Decimal(sticker_krw),
                Decimal(0),
                Decimal(1),
                usd_rate,
                assumed_duty,
                ml,
                category,
                "personal",
            )
            after_tax = gross - min_tax
        except ValueError:
            min_tax = None
    return {
        "ceiling_krw": ceiling_krw,
        "ceiling_kind": ceiling_kind,
        "sticker_krw": sticker_krw,
        "gross_krw": gross,
        "min_tax_krw": min_tax,
        "after_tax_krw": after_tax,
        "relief": relief,
    }
