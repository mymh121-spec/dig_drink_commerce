"""Only ISO currency codes leave the PC when a rate refresh is requested."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.error import URLError

from ddc_fcc_pricing import market_rates as fcc

CODES = ("USD", "GBP", "EUR", "JPY")


@dataclass(frozen=True)
class Rate:
    rate: Decimal
    day: date
    source: str


def refresh(today=None):
    today = today or date.today()
    rates = {}
    for provider, fetch in (("Frankfurter", fcc.frankfurter_fiat_rates), ("한국은행 ECOS", fcc.fiat_rates)):
        missing = [code for code in CODES if code not in rates]
        if not missing:
            break
        try:
            payload = fetch(missing)
            for code in missing:
                try:
                    day = date.fromisoformat(payload[code]["rate_date"])
                    amount = fcc.krw_per_unit(code, {"fiat": payload})
                    if (
                        amount
                        and Decimal("0.000001") <= Decimal(amount) <= Decimal(999999999)
                        and 0 <= (today - day).days <= 7
                    ):
                        rates[code] = Rate(
                            Decimal(amount).quantize(Decimal("0.000001")).normalize(), day, provider
                        )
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
