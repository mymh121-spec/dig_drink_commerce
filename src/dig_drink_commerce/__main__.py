"""Local demo with synthetic tasting notes and price observations."""

import argparse
from decimal import Decimal

from ddc_drink_core.catalog import load_catalog
from ddc_drink_core.discovery import Tasting, discover
from ddc_drink_core.notebook import Note

from .comparison import Bottle, Offer, compare


def sample_quotes():
    first = Bottle("tamnavulin-sherry-cask", "Sherry Cask Edition", 700, 400)
    second = Bottle("redbreast-lustau", "Lustau Edition", 700, 460)
    return {
        first: [
            Offer(first, "국내 A", "KRW", Decimal(58000), Decimal(0), Decimal(1), 0, True, True),
            Offer(first, "해외 B", "USD", Decimal(27), Decimal(12), Decimal(1400), 6500, True, True),
            Offer(first, "해외 C", "USD", Decimal(21), None, Decimal(1400), 6500, True, True),
        ],
        second: [
            Offer(second, "국내 D", "KRW", Decimal(159000), Decimal(0), Decimal(1), 0, True, True),
            Offer(second, "해외 E", "USD", Decimal(78), Decimal(14), Decimal(1400), 18000, True, True),
        ],
    }


def demo(budget: int):
    print(f"[가상 시음·견적] 한 병 예산 {budget:,}원 · 실시간 판매 정보가 아닙니다.")
    record = Tasting(Note("2026-01-01", "연습용 시음 A", "바닐라 향과 무화과 향이 좋았다."), "가상 기록")
    suggestions = discover(load_catalog(), [record])
    quotes = sample_quotes()
    for suggestion in suggestions:
        item = suggestion.product
        reasons = dict.fromkeys(reason.term for reason in suggestion.reasons if reason.positive)
        print(f"\n{item.korean_name} · 선호 근거 {', '.join(reasons)}")
        matching = [bottle for bottle in quotes if bottle.catalog_id == item.catalog_id]
        if not matching:
            print("  견적 없음")
        for bottle in matching:
            print(f"  {bottle.edition} · {bottle.ml}mL · {bottle.abv_tenths / 10:g}%")
            for row in compare(bottle, quotes[bottle], budget):
                cost = (
                    "" if row.total_krw is None else (f" · {row.total_krw:,}원 · 100mL당 {row.per_100ml:,}원")
                )
                print(f"  {row.seller} · {row.status}{cost}")


def main():
    parser = argparse.ArgumentParser(description="가상 시음 기록으로 추천받은 한 병의 구매 비용 비교")
    parser.add_argument("--budget", type=int, default=150000, help="한 병 예산(원)")
    args = parser.parse_args()
    if args.budget <= 0:
        parser.error("예산은 0보다 커야 합니다.")
    demo(args.budget)


if __name__ == "__main__":
    main()
