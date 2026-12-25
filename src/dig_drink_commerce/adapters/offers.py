"""Validate offers separately. A bad seller row never invalidates a sibling."""

import json
import re
import unicodedata
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from ..comparison import Bottle, Offer
from . import barcodes, customs, market, rates
from .drink import catalog, match_names
from .releases import BOTTLES, RELEASES

__all__ = ["BOTTLES", "CURRENCIES", "parse_offers", "parse_row"]

CURRENCIES = ("KRW", *rates.CODES)
VOLUME = re.compile(r"(?<![\d.,])([0-9]{1,6}(?:[.,][0-9]{1,3})?)\s*(ml|cl|l)$", re.IGNORECASE | re.ASCII)
STRENGTH = re.compile(r"(?<![\d.,])([0-9]{1,3}(?:[.,][0-9]{1,2})?)\s*(?:도|%)$")


def _millilitres(volume):
    digits, unit = volume[1].replace(",", "."), volume[2].lower()
    if unit == "ml" and "." in digits:
        # An integer mL field cannot represent fractions. Accept grouped thousands explicitly.
        if not re.fullmatch(r"[1-9][0-9]{0,2}\.[0-9]{3}", digits):
            return None
        return int(digits.replace(".", ""))
    return Decimal(digits) * {"ml": 1, "cl": 10, "l": 1000}[unit]


def _resolve(rows):
    # Only a trailing, explicitly labelled volume can be omitted from a product alias.
    inputs = {}
    full_names = {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or "product_name" not in row:
            continue
        raw = row["product_name"]
        name = unicodedata.normalize("NFKC", raw).strip() if isinstance(raw, str) and len(raw) <= 300 else ""
        volume = VOLUME.search(name)
        if volume:
            if _millilitres(volume) != row.get("ml"):
                continue
            full_names[i] = name
            name = name[: volume.start()].rstrip()
        # Keep the strength in the alias. A known name such as 감홍로 40도 also asserts the ABV.
        strength = STRENGTH.search(name)
        if strength and Decimal(strength[1].replace(",", ".")) * 10 != row.get("abv_tenths"):
            full_names.pop(i, None)
            continue
        inputs[i] = name
    resolved = dict(zip(inputs, match_names(inputs.values()), strict=True)) if inputs else {}
    # A registered title can itself end in "0,7l". Never resolve two different aliases by guesswork.
    if full_names:
        for i, pid in zip(full_names, match_names(full_names.values()), strict=True):
            if pid:
                resolved[i] = pid if resolved[i] in (None, pid) else None
    return resolved


def _parse(row, resolved, index):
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

    gtin = barcodes.from_fields(row)
    if "product_name" in row:
        if not resolved or row.get("catalog_id", resolved) != resolved:
            raise ValueError("product_name")
        pid = resolved
    elif "catalog_id" in row or not gtin:
        pid = string("catalog_id")
    else:
        pid = None
    fields = {
        "edition": string("edition"),
        "ml": integer("ml", 100000),
        "abv_tenths": integer("abv_tenths", 1000),
        "vintage": string("vintage", ""),
        "batch": string("batch", ""),
        "cask": string("cask", ""),
        "bottles": integer("bottles", 100, 1),
    }
    bottle = index.resolve(gtin, fields, pid) if gtin else Bottle(pid, **fields)
    pid = bottle.catalog_id
    if pid not in catalog():
        raise ValueError("catalog_id")
    if "whiskybase_id" in row:
        wb = string("whiskybase_id").upper().removeprefix("WB")
        if not wb or pid not in RELEASES or RELEASES[pid].wbid != wb:
            raise ValueError("Whiskybase ID 불일치 또는 미등록")
    if pid in RELEASES and bottle != RELEASES[pid].bottle:
        raise ValueError("등록된 한정판의 출시판·빈티지·캐스크·용량·도수와 일치해야 합니다.")
    method = string("method")
    if method not in ("픽업", "직배송", "국내 택배", "배대지"):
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
    job = None
    if row.get("tax_mode", "manual") != "manual":
        if not flag("tax_confirmed", False):
            raise ValueError("세액과 과세환율 확인이 필요합니다.")
        day("tax_day")
        job = customs.prepare(row, catalog_id=pid)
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
            or u.username is not None
            or u.password is not None
            or "\\" in url
            or any(ch.isspace() for ch in url)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("url") from None
    if mismatch := market.listing_mismatch(bottle, url):
        raise ValueError(mismatch)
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
        gtin=gtin,
    ), job


def parse_row(row, index=None):
    offer, job = _parse(row, _resolve([row]).get(0), index or market.barcode_index())
    if job is not None:
        result = customs.calculate([job])[0]
        return replace(offer, tax=customs.breakdown(job, result))
    return offer


def parse_offers(raw, index=None):
    try:
        data = json.loads(raw, parse_float=Decimal)
    except (ValueError, UnicodeError, RecursionError):
        return [], ["견적 JSON을 읽을 수 없습니다."]
    if not isinstance(data, list) or len(data) > 2000:
        return [], ["견적은 2,000행 이내의 JSON 배열로 입력하세요."]
    resolved = _resolve(data)
    index = index or market.barcode_index()
    offers, errors, jobs = {}, {}, {}
    for i, row in enumerate(data):
        try:
            offer, job = _parse(row, resolved.get(i), index)
            offers[i] = offer
            if job is not None:
                jobs[i] = job
        except (TypeError, ValueError, KeyError, InvalidOperation) as exc:
            errors[i] = str(exc)
    if jobs:
        for i, result in zip(jobs, customs.calculate(jobs.values()), strict=True):
            try:
                offers[i] = replace(offers[i], tax=customs.breakdown(jobs[i], result))
            except ValueError as exc:
                errors[i] = str(exc)
                del offers[i]
    return list(offers.values()), [f"견적 {i + 1}행 · {errors[i]} 확인 필요" for i in sorted(errors)]
