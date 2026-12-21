"""One bottle per offer. A missing cost cannot make a price look cheaper."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from ddc_drink_core.catalog import rounded_won
from ddc_fcc_pricing.offer_pricing import krw_from_amount


@dataclass(frozen=True)
class Bottle:
    catalog_id: str
    edition: str
    ml: int
    abv_tenths: int
    vintage: str = ""
    batch: str = ""
    cask: str = ""
    bottles: int = 1

    def __post_init__(self):
        if type(self.bottles) is not int or self.bottles < 1:
            raise ValueError("병 수를 확인하세요.")
        if not self.catalog_id.strip() or not self.edition.strip():
            raise ValueError("제품 ID와 출시판이 필요합니다.")
        if type(self.ml) is not int or self.ml <= 0:
            raise ValueError("용량을 확인하세요.")
        if type(self.abv_tenths) is not int or not 0 < self.abv_tenths <= 1000:
            raise ValueError("도수는 0.1% 단위의 양의 정수로 입력하세요.")


@dataclass(frozen=True)
class Offer:
    bottle: Bottle
    seller: str
    currency: str
    price: Decimal
    shipping: Decimal | None
    krw_per_unit: Decimal | None
    extras_krw: int | None
    available: bool | None
    korea_delivery_or_pickup: bool | None
    url: str = ""
    observed: date | None = None
    valid_days: int = 7
    method: str = "픽업"
    region: str = ""
    source: str = "가상"
    rate_source: str = ""
    rate_day: date | None = None
    note: str = ""
    included: bool = False
    confirmed: bool = True
    blocked: str = ""
    checked_at: str = ""
    tax: dict | None = None


@dataclass(frozen=True)
class Result:
    seller: str
    status: str
    total_krw: int | None = None
    per_100ml: int | None = None


def evaluate(target: Bottle, offer: Offer, budget: int, today: date | None = None) -> Result:
    """Submit only the foreign subtotal and conversion rate to FCC."""
    if type(budget) is not int or budget <= 0:
        raise ValueError("예산은 원 단위 양의 정수여야 합니다.")
    seller = offer.seller
    if offer.bottle != target:
        return Result(seller, "규격 불일치")
    if target.bottles != 1:
        return Result(seller, "묶음 · 비교 제외")
    if offer.source == "해외 공개 페이지":
        if offer.blocked:
            return Result(seller, offer.blocked)
        if not offer.observed or not 0 <= ((today or date.today()) - offer.observed).days <= offer.valid_days:
            return Result(seller, "가격 재확인")
        return Result(
            seller,
            "품절"
            if offer.available is False
            else "재고 미확인"
            if offer.available is None
            else "출시판·배송 확인",
        )
    if not offer.confirmed or any(
        any(token in x.strip().lower() for token in ("?", "미상", "미확인", "unknown", "미지정"))
        for x in (target.edition, target.vintage, target.batch, target.cask)
    ):
        return Result(seller, "출시판 확인 필요")
    if offer.blocked:
        return Result(seller, offer.blocked)
    today = today or date.today()
    if offer.observed and not 0 <= (today - offer.observed).days <= offer.valid_days:
        return Result(seller, "가격 재확인")
    if offer.rate_day and not 0 <= (today - offer.rate_day).days <= 7:
        return Result(seller, "환율 재확인")
    if offer.tax and date.fromisoformat(offer.tax["day"]) != today:
        return Result(seller, "과세환율 재확인")
    if offer.available is not True:
        return Result(seller, "품절" if offer.available is False else "재고 미확인")
    if offer.korea_delivery_or_pickup is not True:
        return Result(seller, "수령 불가" if offer.korea_delivery_or_pickup is False else "수령 미확인")
    if offer.shipping is None or offer.extras_krw is None or offer.krw_per_unit is None:
        return Result(seller, "비용 미확인")
    if offer.currency not in {"KRW", "USD", "EUR", "GBP", "JPY"} or (
        offer.currency == "KRW" and offer.krw_per_unit != 1
    ):
        raise ValueError("지원하는 통화와 원화 환율을 확인하세요.")
    for value in (offer.price, offer.shipping, offer.krw_per_unit):
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value < 0
            or value >= 10**9
            or value.as_tuple().exponent < -6
        ):
            raise ValueError("금액과 환율은 9자리 이하, 소수점 6자리 이내의 음이 아닌 수여야 합니다.")
    if not offer.price or not offer.krw_per_unit or type(offer.extras_krw) is not int or offer.extras_krw < 0:
        raise ValueError("상품가와 환율은 양수, 부대비용은 0원 이상의 정수여야 합니다.")
    subtotal = offer.price + offer.shipping
    converted = krw_from_amount(format(subtotal, "f"), format(offer.krw_per_unit, "f"))
    if not converted or int(converted) <= 0:
        raise ValueError("원화 환산 범위를 확인하세요.")
    total = int(converted) + offer.extras_krw + (offer.tax["total"] if offer.tax else 0)
    unit_price = rounded_won(Fraction(total * 100, target.ml))
    return Result(seller, "예산 이내" if total <= budget else "예산 초과", total, unit_price)


def compare(target: Bottle, offers: list[Offer], budget: int) -> list[Result]:
    results = [evaluate(target, offer, budget) for offer in offers]
    return sorted(results, key=lambda row: (row.total_krw is None, row.total_krw or 0, row.seller))
