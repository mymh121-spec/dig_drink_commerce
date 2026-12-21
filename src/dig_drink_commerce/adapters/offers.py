"""Validate offers separately. A bad seller row never invalidates a sibling."""

import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from ..comparison import Bottle, Offer
from .customs import estimate
from .drink import catalog

CURRENCIES = ("KRW", "USD", "EUR", "GBP", "JPY")
BOTTLES = [
    Bottle("tamnavulin-sherry-cask", "Sherry Cask Edition", 700, 400),
    Bottle("redbreast-lustau", "Lustau Edition", 700, 460),
    Bottle("glenfiddich-12", "Our Original Twelve", 700, 400),
]


def parse_row(row):
    if not isinstance(row, dict):
        raise TypeError("객체")

    def string(name, default=None):
        v = row.get(name, default)
        if not isinstance(v, str) or len(v) > 600 or (default is None and not v.strip()):
            raise ValueError(name)
        return v.strip()

    def flag(name, default=None):
        v = row.get(name, default)
        if v is not None and type(v) is not bool:
            raise ValueError(name)
        return v

    def integer(name, limit, default=None, low=1):
        v = row.get(name, default)
        if type(v) is not int or not low <= v <= limit:
            raise ValueError(name)
        return v

    def money(name, default=None, zero=False):
        v = row.get(name, default)
        if v is None or v == "":
            return None
        if not re.fullmatch(r"\d{1,9}(?:\.\d{1,6})?", str(v), re.ASCII) or (
            not zero and Decimal(str(v)) == 0
        ):
            raise ValueError(name)
        return Decimal(str(v))

    def day(name):
        try:
            return date.fromisoformat(string(name))
        except ValueError:
            raise ValueError(name) from None

    pid = string("catalog_id")
    if pid not in catalog():
        raise ValueError("catalog_id")
    bottle = Bottle(
        pid,
        string("edition"),
        integer("ml", 100000),
        integer("abv_tenths", 1000),
        string("vintage", ""),
        string("batch", ""),
        string("cask", ""),
        integer("bottles", 100, 1),
    )
    method = string("method")
    if method not in ("픽업", "직배송", "국내 택배"):
        raise ValueError("method")
    c = string("currency")
    if c not in CURRENCIES or (method == "국내 택배" and c != "KRW"):
        raise ValueError("currency")
    price = money("price")
    if price is None:
        raise ValueError("price")
    shipping = money("shipping", zero=True)
    if shipping is not None and price + shipping >= 10**9:
        raise ValueError("shipping")
    rate = money("krw_per_unit", 1 if c == "KRW" else None)
    if rate and (price + (shipping or 0)) * rate <= Decimal("0.5"):
        raise ValueError("price")
    if c == "KRW" and rate != 1:
        raise ValueError("krw_per_unit")
    included = flag("included", False)
    fees = integer("extras_krw", 10**10, low=0) if row.get("extras_krw") is not None else None
    if included and fees not in (0, None):
        raise ValueError("included")
    tax = None
    if row.get("tax_mode", "manual") != "manual":
        if not flag("tax_confirmed", False):
            raise ValueError("세액과 과세환율 확인이 필요합니다.")
        day("tax_day")
        tax = estimate(row)
    elif row.get("tax") or any(
        row.get(k) not in ("", None) for k in ("customs_rate", "customs_usd", "duty_pct", "tax_day")
    ):
        raise ValueError("tax_mode")
    url = string("url")
    try:
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or not u.hostname
            or u.username
            or "\\" in url
            or any(ch.isspace() for ch in url)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("url") from None
    observed = day("observed")
    timestamp = string("checked_at", "")
    if timestamp:
        try:
            checked = datetime.fromisoformat(timestamp)
            if checked.tzinfo is None or checked.date() != observed:
                raise ValueError
        except ValueError:
            raise ValueError("checked_at") from None
    return Offer(
        bottle,
        string("seller"),
        c,
        price,
        shipping,
        rate,
        0 if included else fees,
        flag("available"),
        flag("korea_delivery_or_pickup"),
        url,
        observed,
        integer("valid_days", 30, 7, 0),
        method,
        string("region"),
        "가상" if flag("sample", False) else "직접 입력",
        "원화" if c == "KRW" else "수동" if rate else "",
        (day("rate_day") if row.get("rate_day") else observed) if c != "KRW" and rate else None,
        string("note", ""),
        bool(included),
        flag("confirmed", False) is True,
        checked_at=timestamp,
        tax=tax,
    )


def parse_offers(raw):
    try:
        data = json.loads(raw, parse_float=Decimal)
    except (ValueError, UnicodeError, RecursionError):
        return [], ["견적 JSON을 읽을 수 없습니다."]
    if not isinstance(data, list) or len(data) > 2000:
        return [], ["견적은 2,000행 이내의 JSON 배열로 입력하세요."]
    offers, errors = [], []
    for i, row in enumerate(data, 1):
        try:
            offers.append(parse_row(row))
        except (TypeError, ValueError, InvalidOperation) as exc:
            errors.append(f"견적 {i}행 · {exc} 확인 필요")
    return offers, errors
