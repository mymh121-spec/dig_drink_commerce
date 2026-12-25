"""Only ISO currency codes leave the PC when a rate refresh is requested."""

import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.error import URLError

from ddc_fcc_pricing import market_rates as fcc
from ddc_fcc_pricing.offer_pricing import krw_from_amount

from ._http import open_no_redirect as urlopen

CODES = ("JPY", "TWD", "EUR", "USD", "GBP")
LATEST = "https://api.frankfurter.dev/v2/rates?base=KRW&quotes=" + ",".join(CODES)


@dataclass(frozen=True)
class Rate:
    rate: Decimal
    day: date
    source: str


def _plain_rate(amount):
    value = Decimal(amount).quantize(Decimal("0.000001")).normalize()
    return value.quantize(Decimal(1)) if value.as_tuple().exponent > 0 else value


def _parse_frankfurter_rows(rows, codes):
    if not isinstance(rows, list):
        raise TypeError("환율 목록 오류")
    result = {}
    for code in codes:
        matches = [
            r for r in rows if isinstance(r, dict) and r.get("base") == "KRW" and r.get("quote") == code
        ]
        if len(matches) != 1:
            continue
        row = matches[0]
        rate = row.get("rate")
        if (
            type(rate) in (Decimal, int)
            and Decimal(rate).is_finite()
            and Decimal("0.000000001") <= rate <= 10**6
        ):
            result[code] = {"krw_per_unit": format(Decimal(1) / rate, "f"), "rate_date": row.get("date")}
    return result


def _latest(codes):
    """Frankfurter v2 covers TWD. Convert quotes per KRW to KRW per single foreign unit."""
    with urlopen(LATEST, timeout=12) as response:
        if response.geturl() != LATEST:
            raise ValueError("환율 조회 주소 변경")
        rows = json.loads(response.read(32768), parse_float=Decimal)
    return _parse_frankfurter_rows(rows, codes)


def refresh(today=None):
    today = today or date.today()
    rates = {}
    for provider, fetch, check_newer in (
        ("Frankfurter", _latest, False),
        ("Frankfurter", fcc.frankfurter_fiat_rates, False),
        ("한국은행 ECOS", fcc.fiat_rates, today.weekday() < 5),
    ):
        # A Korean business day may already be available when a European source still shows Friday.
        wanted = [code for code in CODES if code not in rates or (check_newer and rates[code].day < today)]
        if not wanted:
            continue
        try:
            payload = fetch(wanted)
            for code in wanted:
                try:
                    day = date.fromisoformat(payload[code]["rate_date"])
                    if code in rates and day <= rates[code].day:
                        continue
                    amount = fcc.krw_per_unit(code, {"fiat": payload})
                    if (
                        amount
                        and Decimal("0.000001") <= Decimal(amount) <= Decimal(999999999)
                        and 0 <= (today - day).days <= 7
                    ):
                        rates[code] = Rate(_plain_rate(amount), day, provider)
                except (KeyError, ValueError, InvalidOperation, TypeError):
                    continue
        except (
            ValueError,
            URLError,
            OSError,
            KeyError,
            TypeError,
            HTTPException,
            InvalidOperation,
            AttributeError,
        ):
            continue
    return rates


def display_krw(offer, failed=(), today=None):
    """The sticker price is informational only, never a landed total or a watch signal."""
    if offer.currency == "KRW" or not offer.krw_per_unit or not offer.rate_day:
        return None
    if (offer.currency in failed and offer.rate_source != "수동") or not 0 <= (
        (today or date.today()) - offer.rate_day
    ).days <= 7:
        return None
    value = krw_from_amount(format(offer.price, "f"), format(offer.krw_per_unit, "f"))
    return int(value) if value and int(value) > 0 else None


def apply_rate(offer, rates, failed=()):
    if offer.currency == "KRW" or offer.rate_source == "수동":
        return offer
    value = rates.get(offer.currency)
    if not value:
        return offer
    failed_conversion = (offer.price + (offer.shipping or 0)) * value.rate <= Decimal("0.5")
    return replace(
        offer,
        krw_per_unit=value.rate,
        rate_source=value.source,
        rate_day=value.day,
        blocked=offer.blocked
        or (
            "환율 갱신 실패 · 참고용"
            if offer.currency in failed
            else "환산 범위 확인"
            if failed_conversion
            else ""
        ),
    )


def compare_history(cached=None, days=30, today=None):
    """Compare current KRW rates against Frankfurter v2 historical rates without login."""
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("비교 기간을 확인하세요.")
    today = today or date.today()
    current = dict(cached or {})
    if not current or any(not 0 <= (today - r.day).days <= 7 for r in current.values()):
        refreshed = refresh(today)
        if refreshed:
            current.update(refreshed)
    target = (today - timedelta(days=days)).isoformat()
    url = f"{LATEST}&date={target}"
    try:
        with urlopen(url, timeout=12) as response:
            if response.geturl() != url:
                raise ValueError("환율 조회 주소 변경")
            rows = json.loads(response.read(32768), parse_float=Decimal)
        past = _parse_frankfurter_rows(rows, CODES)
    except (HTTPException, URLError, OSError, UnicodeError, ValueError, TypeError, InvalidOperation):
        raise ValueError("환율 추이를 조회할 수 없습니다. 잠시 뒤 다시 시도하세요.") from None
    items = []
    for code in CODES:
        cur = current.get(code)
        old_entry = past.get(code)
        if not cur or not old_entry:
            continue
        try:
            old_day = date.fromisoformat(old_entry["rate_date"])
            old_rate = _plain_rate(old_entry["krw_per_unit"])
            if old_rate <= 0:
                continue
        except (KeyError, ValueError, TypeError, InvalidOperation):
            continue
        diff = _plain_rate(abs(cur.rate - old_rate))
        signed = -diff if cur.rate < old_rate else diff
        pct = float(((cur.rate - old_rate) * Decimal(100) / old_rate).quantize(Decimal("0.01")))
        items.append(
            {
                "code": code,
                "current": str(cur.rate),
                "day": cur.day.isoformat(),
                "source": cur.source,
                "past": str(old_rate),
                "past_day": old_day.isoformat(),
                "diff": ("+" if signed > 0 else "") + str(signed),
                "pct": pct,
            }
        )
    if not items:
        raise ValueError("환율 추이를 조회할 수 없습니다. 잠시 뒤 다시 시도하세요.")
    return {"days": days, "target_day": target, "items": items}
