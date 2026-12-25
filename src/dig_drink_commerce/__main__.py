"""Local demo with synthetic tasting notes and price observations."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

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


def report(state, price_order=False, seller=None, rare=False, country=None, gtin=None):
    rare = rare or bool(country)
    print("처리 엔진 ·", state["engine"])
    print(("가상 시음 · " if state["sample"] else "") + state["summary"])
    for warning in state["errors"]:
        print(warning)
    if state["message"]:
        print(state["message"])
    if not seller and not rare and not gtin and not state["picks"]:
        print("선호 근거 부족 · 긍정적으로 평가한 향미가 필요합니다.")
    for code, rate in state["rates"].items():
        print(
            f"{code} 1단위 = {rate['rate']}원 · {rate['source']} {rate['day']}",
            "참고용" if rate["failed"] else "",
        )

    def cost(item):
        return min(
            (r["total_krw"] for b in item["bottles"] for r in b["rows"] if r["comparable"]),
            default=float("inf"),
        )

    items = {x["id"]: x for x in state["items"]}
    picks = [items[x] for x in state["picks"]]
    if seller:
        picks = []
        for item in items.values():
            bottles = [
                dict(b, rows=[r for r in b["rows"] if r["seller"] == seller])
                for b in item["bottles"]
                if seller in b["stores"]
            ]
            if bottles:
                picks.append(dict(item, bottles=bottles))
    if rare:
        picks = [p for p in (picks if seller else items.values()) if p["release"]]
        if country:
            picks = [p for p in picks if p["release"]["market"] == country]
        picks.sort(key=lambda p: (p["release"]["domestic"], state["markets"].index(p["release"]["market"])))
    if gtin:
        candidates = picks if (seller or rare) else items.values()
        picks = [
            dict(item, bottles=[b]) for item in candidates for b in item["bottles"] if gtin in b["barcodes"]
        ]
        print(f"GTIN {gtin} · 후보 {len(picks)}건")
        if not gtin.startswith("0"):
            print("포장 단위 확인 필요 · 한 병 자동 연결 제외")
        if len(picks) > 1:
            print("같은 번호의 후보가 여러 개입니다. 출시판과 배치·캐스크를 대조하세요.")
    if price_order:
        # A miniature or a different cask must not set the position of another bottle.
        picks = [dict(item, bottles=[b]) for item in picks for b in item["bottles"]] + [
            item for item in picks if not item["bottles"]
        ]
        picks.sort(key=cost)
    for item in picks:
        subtitle = seller or (
            item["release"]["seller"]
            if rare
            else ", ".join(dict.fromkeys(r["term"] for r in item["reasons"] if r["positive"]))
        )
        print("\n" + item["name"] + (" · " + subtitle if subtitle else ""))
        if release := item["release"]:
            domestic = "있음" if release["domestic"] else "없음"
            count = f" · {release['outturn']}병 한정" if release["outturn"] else ""
            print(
                f"  {release['market']} · {release['route']} · {release['kind']}{count} · 앱 내 국내 견적 {domestic}"
            )
            if release["shipping_url"]:
                print("  판매처 배송 안내", release["shipping_url"])
        if not item["bottles"]:
            print("  견적 없음")
        for bottle in item["bottles"]:
            print(
                " ",
                bottle["edition"],
                bottle["ml"],
                "mL",
                bottle["abv_tenths"] / 10,
                "%",
                bottle["bottles"],
                "병",
                bottle["vintage"],
                bottle["batch"],
                bottle["cask"],
            )
            if bottle["barcodes"]:
                print("    GTIN", ", ".join(bottle["barcodes"]))
            if gtin and not gtin.startswith("0"):
                continue
            winner = next((r for r in bottle["rows"] if r["comparable"]), None)
            if winner:
                print(f"    최저 총액 {winner['total_krw']:,}원 · {winner['seller']} · {winner['region']}")
            elif bottle["rows"]:
                print("    최저 총액 보류")
            if rare and not any(r["source"] == "해외 공개 페이지" for r in bottle["rows"]):
                print("   조회 필요", item["url"])
            elif seller and not bottle["rows"]:
                print("   조회 필요", bottle["stores"][seller])
            if (trend := bottle["trend"]) and not seller:
                print(f"    관측일 {trend['days']}개 · 일별 최저가 범위 {trend['low']:,}~{trend['high']:,}원")
            for row in bottle["rows"]:
                total = row["total_krw"]
                print(
                    " ",
                    row["seller"],
                    "가상 견적" if row["source"] == "가상" else "",
                    row["region"],
                    row["price"],
                    row["currency"],
                    f"상품가 약 {row['price_krw']:,}원" if row["price_krw"] is not None else "",
                    (f"일반 배송비 {row['shipping']:,}원" if row["shipping"] is not None else "배송비 미확인")
                    if row["method"] == "국내 택배"
                    else row["method"],
                    row["status"],
                    f"{total:,}원 · 100mL당 {row['per_100ml']:,}원" if total is not None else "총액 보류",
                )
                if tax := row["tax"]:
                    print(
                        f"    예상 세금 {tax['total']:,}원 · 관세 {tax['duty']:,}원 · 주세 {tax['liquor']:,}원 · 교육세 {tax['education']:,}원 · 부가세 {tax['vat']:,}원"
                    )
                elif allow := row.get("allowance"):
                    extra = (
                        f" · 최소 주세 등 {allow['min_tax_krw']:,}원 반영 후 운임·수수료 한도 {allow['after_tax_krw']:,}원"
                        if allow["after_tax_krw"] is not None
                        else ""
                    )
                    print(
                        f"    손익분기 참고 ({allow['ceiling_kind']} {allow['ceiling_krw']:,}원 기준) · 총 여유 {allow['gross_krw']:,}원{extra}"
                    )
                print("   ", row["observed"], row["url"])


def report_watches(state):
    items = {x["id"]: x["name"] for x in state["items"]}
    notices = state["notices"]
    if not notices:
        print("새 목표가 알림 없음")
        return
    for n in notices:
        b = json.loads(n["spec"])
        name = items.get(b["catalog_id"], b["catalog_id"])
        print(
            f"[목표가 도달] {name} · {b['edition']} {b['ml']}mL · {n['total']:,}원 (목표 {n['target']:,}원) · {n['seller']}"
        )


def main():
    from .adapters import barcodes, rates
    from .adapters.market import storefronts
    from .adapters.offers import parse_offers
    from .adapters.releases import COUNTRIES
    from .service import Session
    from .storage import Store, default_db

    parser = argparse.ArgumentParser(description="시음 기록으로 추천받은 한 병의 구매 비용 비교")
    parser.add_argument("--budget", type=int, default=1_500_000, help="한 병 예산(원)")
    parser.add_argument("--journal", nargs="+", type=Path, help="읽을 TXT·MD 파일")
    parser.add_argument("--offers", type=Path, help="UTF-8 견적 JSON")
    parser.add_argument("--market", action="store_true", help="출처와 함께 추천 상품 표시")
    parser.add_argument("--rare", action="store_true", help="해외 한정판과 현지 제품 표시")
    parser.add_argument("--country", choices=COUNTRIES, help="해외 탐색에서 판매 국가 선택")
    parser.add_argument("--gtin", type=barcodes.normalize, help="바코드 번호로 등록된 병입판 검색")
    parser.add_argument(
        "--open-facts", action="store_true", help="선택한 바코드를 Open Food Facts 공개 DB에서 조회"
    )
    parser.add_argument("--fx", action="store_true", help="상품 조회 없이 환율만 갱신")
    parser.add_argument("--fx-trend", action="store_true", help="30일 전 환율과 현재 환율 비교")
    parser.add_argument("--refresh", action="store_true", help="고정된 공개 상품과 환율 조회")
    parser.add_argument("--check-watches", action="store_true", help="로컬 DB의 목표가 도달 여부만 점검")
    parser.add_argument(
        "--seller",
        choices=sorted({seller for stores in storefronts().values() for seller in stores}),
        help="터미널에서 해당 판매처의 등록 상품만 표시",
    )
    parser.add_argument("--price-order", action="store_true", help="한 병 예상 총액순")
    parser.add_argument("--ui", action="store_true", help="로컬 PC 화면 시작")
    parser.add_argument("--no-open", action="store_true", help="브라우저 자동 실행 생략")
    parser.add_argument("--port", type=int, default=0, help="로컬 포트, 기본값은 자동")
    parser.add_argument("--db", type=Path, help="별도 SQLite 파일 경로")
    args = parser.parse_args()
    if not 0 < args.budget <= 10**10 or not 0 <= args.port <= 65535:
        parser.error("예산과 포트를 확인하세요.")
    if args.open_facts and not args.gtin:
        parser.error("--open-facts는 --gtin과 함께 사용하세요.")
    if not any(
        (
            args.ui,
            args.journal,
            args.offers,
            args.refresh,
            args.market,
            args.rare,
            args.country,
            args.gtin,
            args.open_facts,
            args.fx,
            args.fx_trend,
            args.check_watches,
            args.price_order,
            args.db,
            args.seller,
        )
    ):
        return demo(args.budget)
    store = Store(args.db or (default_db() if (args.ui or args.check_watches) else ":memory:"))
    try:
        session = Session(store)
        session.initial_budget = args.budget
        if args.journal:
            session.load(args.journal)
        if args.refresh or args.check_watches:
            session.update()
        elif args.fx:
            session.update_rates()
        if args.offers:
            try:
                session.imported, errors = parse_offers(args.offers.read_bytes(), session.barcode_index())
                session.errors.extend(errors)
            except OSError:
                parser.error("견적 파일을 읽을 수 없습니다.")
        if args.open_facts:
            info = barcodes.lookup_open_facts(args.gtin)
            if info["found"]:
                size = f" · {info['ml']}mL" if info["ml"] else ""
                abv = f" · {info['abv_tenths'] / 10:g}%" if info["abv_tenths"] else ""
                print(
                    f"[Open Food Facts 참고] {info['brand']} {info['name']}{size}{abv} · {info['source_url']}".strip()
                )
            else:
                print(f"[Open Food Facts] 미등록 번호 · {info['source_url']}")
        if args.fx_trend:
            cached, _ = store.rates()
            trend = rates.compare_history(cached)
            print(f"[환율 {trend['days']}일 비교 · 기준 {trend['target_day']}]")
            for row in trend["items"]:
                print(
                    f"  {row['code']} 현재 {row['current']}원 ({row['day']}) · 이전 {row['past']}원 ({row['past_day']}) · 변동 {row['diff']}원 ({row['pct']:+.2f}%)"
                )
            if not any((args.ui, args.market, args.rare, args.country, args.gtin, args.seller, args.journal)):
                return
        if args.check_watches:
            return report_watches(session.view(args.budget))
        if args.ui:
            from .server import serve

            return serve(session, not args.no_open, args.port)
        report(session.view(args.budget), args.price_order, args.seller, args.rare, args.country, args.gtin)
    finally:
        store.close()


if __name__ == "__main__":
    main()
