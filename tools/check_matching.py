"""Offline matching audit. Optional dependencies are isolated from the desktop app."""

from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from itertools import combinations

from hypothesis import given, settings
from hypothesis import strategies as st
from rapidfuzz import fuzz

from dig_drink_commerce import engine
from dig_drink_commerce.adapters import drink, market
from dig_drink_commerce.adapters.offers import BOTTLES, parse_row
from dig_drink_commerce.comparison import Offer, compare, group_quotes


def catalog_audit():
    """Mine hard negatives without ever accepting a similarity score as a match."""
    products = list(drink.catalog().values())
    names = [(name, p.catalog_id) for p in products for name in (p.name, p.korean_name, *p.aliases)]
    actual = drink.match_names([name for name, _ in names])
    for (name, expected), found in zip(names, actual, strict=True):
        assert found == expected, (name, found, expected)
    pairs = []
    for a, b in combinations(products, 2):
        score = max(fuzz.ratio(a.name, b.name), fuzz.ratio(a.korean_name, b.korean_name))
        pairs.append((score, a.korean_name, b.korean_name))
    print(
        f"{engine.backend()} · 상품 {len(products)}종 · 이름 {len(names)}건 · 서로 다른 상품 {len(pairs)}쌍"
    )
    for score, a, b in sorted(pairs, reverse=True)[:5]:
        print(f"  {score:5.1f}  {a} / {b}")

    seen = {}
    for bottle, shops in market.storefronts().items():
        for url in shops.values():
            assert seen.setdefault(market.listing_key(url), bottle) == bottle, url
            assert not market.listing_mismatch(bottle, url)
            assert market.listing_mismatch(replace(bottle, ml=bottle.ml + 1), url)
    print(f"판매 페이지 {len(seen)}건 · 등록 용량 일치와 1mL 차이 검사 통과")


BASE = BOTTLES[2]
QUOTED = Offer(
    BASE,
    "테스트",
    "KRW",
    Decimal(90000),
    Decimal(0),
    Decimal(1),
    0,
    True,
    True,
    observed=date.today(),
    source="직접 입력",
)
RUNS = 200
audit = settings(max_examples=RUNS, database=None, derandomize=True, deadline=None)


@audit
@given(
    field=st.sampled_from(
        ["catalog_id", "edition", "ml", "abv_tenths", "vintage", "batch", "cask", "bottles"]
    ),
    number=st.integers(min_value=1, max_value=500),
    price=st.integers(min_value=1, max_value=89999),
)
def check_separate(field, number, price):
    original = getattr(BASE, field)
    changed = original + number if isinstance(original, int) else original + str(number)
    other = replace(QUOTED, bottle=replace(BASE, **{field: changed}), price=Decimal(price))
    assert len(group_quotes([QUOTED, other])) == 2
    for rows in ([QUOTED, other], [other, QUOTED]):
        first, second = compare(BASE, rows, 90000)
        assert first.total_krw == 90000 and second.total_krw is None


@audit
@given(
    available=st.sampled_from([None, False, True]),
    delivery=st.sampled_from([None, False, True]),
    shipping=st.one_of(st.none(), st.integers(0, 5000)),
    extras=st.one_of(st.none(), st.integers(0, 5000)),
    price=st.integers(min_value=1, max_value=70000),
)
def check_winner(available, delivery, shipping, extras, price):
    quote = replace(
        QUOTED,
        seller="후보",
        available=available,
        korea_delivery_or_pickup=delivery,
        price=Decimal(price),
        shipping=Decimal(shipping) if shipping is not None else None,
        extras_krw=extras,
    )
    expected = [90000]
    if available and delivery and shipping is not None and extras is not None:
        expected.insert(0, price + shipping + extras)
    for rows in ([QUOTED, quote], [quote, QUOTED]):
        assert [r.total_krw for r in compare(BASE, rows, 90000) if r.total_krw is not None] == expected


@audit
@given(
    ml=st.integers(1, 10000),
    unit=st.sampled_from(["ml", "cL", "L"]),
    comma=st.booleans(),
    offset=st.sampled_from([0, 1, -1]),
)
def check_units(ml, unit, comma, offset):
    volume = format(Decimal(ml) / {"ml": 1, "cL": 10, "L": 1000}[unit], "f")
    if comma:
        volume = volume.replace(".", ",")
    fields = {
        **asdict(BASE),
        "seller": "test",
        "region": "test",
        "method": "픽업",
        "currency": "KRW",
        "price": 100,
        "url": "https://example.org/test",
        "observed": date.today().isoformat(),
        "product_name": f"글렌피딕 12년 {volume}{unit}",
        "ml": ml + offset,
    }
    try:
        row = parse_row(fields)
    except ValueError as error:
        assert offset and str(error) == "product_name", (fields, error)
    else:
        assert offset == 0 and row.bottle.ml == ml


if __name__ == "__main__":
    catalog_audit()
    for check in (check_separate, check_winner, check_units):
        check()
        print(f"{check.__name__} · 최대 {RUNS}개 생성 사례 통과")
