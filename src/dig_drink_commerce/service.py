"""Shared CLI and desktop operations. Refresh only sends fixed product and FX queries."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date, datetime

from . import engine
from .adapters import barcodes, customs, market, rates
from .adapters.drink import Journal, catalog, example
from .adapters.offers import parse_offers, parse_row
from .adapters.releases import COUNTRIES, RELEASES
from .comparison import Bottle, batch, group_quotes
from .storage import key


def _observation_order(row):
    return (
        row.observed or date.min,
        datetime.fromisoformat(row.checked_at).timestamp() if row.checked_at else 0,
    )


def _quote_key(row):
    return row.bottle, row.seller, row.region, row.method, market.listing_key(row.url)


def _priority(row):
    # When timestamps tie, explicit unavailability wins, followed by an outstanding check.
    flags = (row.available, row.korea_delivery_or_pickup)
    return _observation_order(row), False in flags, None in flags


def _supersedes(new, old):
    if new.source != old.source and "공개 페이지" in (new.source, old.source):
        if new.source == "공개 페이지" and new.blocked and not old.blocked:
            return False
        if old.source == "공개 페이지" and old.blocked and not new.blocked:
            return True
        if new.observed == old.observed and bool(new.checked_at) != bool(old.checked_at):
            new_unavail = False in (new.available, new.korea_delivery_or_pickup)
            old_unavail = False in (old.available, old.korea_delivery_or_pickup)
            if new_unavail != old_unavail:
                return new_unavail
            return new.source == "직접 입력"
    return _priority(new) >= _priority(old)


def _current_quotes(rows):
    current = {}
    for row in rows:
        # Demo data and overseas previews must never replace a user's confirmed quote.
        kind = row.source if row.source in ("해외 공개 페이지", "가상") else "견적"
        ident = _quote_key(row), kind
        old = current.get(ident)
        if old is None or _supersedes(row, old):
            current[ident] = row
    sold = {
        (r.bottle, market.listing_key(r.url)): r
        for r in current.values()
        if r.source == "해외 공개 페이지"
        and r.available is False
        and r.observed is not None
        and not r.blocked
        and 0 <= (date.today() - r.observed).days <= r.valid_days
    }
    for row in current.values():
        if mismatch := market.listing_mismatch(row.bottle, row.url):
            yield replace(row, blocked=mismatch)
            continue
        listing = sold.get((row.bottle, market.listing_key(row.url)))
        if listing and row.source == "직접 입력" and _observation_order(listing) >= _observation_order(row):
            yield replace(row, blocked="판매처 품절 · 재고 재확인")
            continue
        yield row


def _price_row(offer, result, failed):
    data = vars(offer).copy()
    data.pop("bottle")
    converted = rates.display_krw(offer, failed)
    comparable = result.total_krw is not None and offer.source not in ("가상", "참고 자료")
    # Public foreign listings may still be browsed by sticker price before delivery is confirmed.
    preview = (
        offer.source == "해외 공개 페이지"
        and offer.available is not False
        and offer.korea_delivery_or_pickup is not False
        and offer.bottle.bottles == 1
        and not offer.blocked
        and offer.observed is not None
        and 0 <= (date.today() - offer.observed).days <= offer.valid_days
    )
    sticker = offer.price if offer.currency == "KRW" else converted
    return {
        **data,
        **vars(result),
        "price_krw": converted,
        "comparable": comparable,
        "sticker_krw": sticker if comparable or preview else None,
    }


class Session:
    def __init__(self, store):
        self.store = store
        self.initial_budget = 1_500_000
        self.journal = Journal()
        self.imported = []
        self.errors = []
        self.message = ""
        self.sample = not bool(store.entries())
        self.preview = None

    def load(self, files):
        self.journal = Journal().load(files)
        self.sample = False

    def barcode_index(self):
        return market.barcode_index(self.store.offers(), self.store.barcode_links())

    def quotes(self, index=None):
        saved = self.store.offers()
        prices, failed = self.store.rates()
        index = index or market.barcode_index(saved, self.store.barcode_links())
        current = []
        for row in _current_quotes([*saved, *self.imported]):
            if row.gtin and not row.blocked:
                if not row.gtin.startswith("0"):
                    row = replace(row, blocked="포장 단위 확인 필요")
                elif row.bottle not in index.by_code.get(row.gtin, {}):
                    row = replace(row, blocked="바코드 연결 재확인")
            current.append(row)
        urls = {(row.bottle, row.url) for row in current if row.source != "가상"}
        refs = [r for r in market.reference_pairs() if (r.bottle, r.url) not in urls]
        return [rates.apply_rate(row, prices, failed) for row in [*current, *refs]]

    def update_rates(self, refreshed=None):
        if refreshed is None:
            refreshed = rates.refresh()
            self.message = f"환율 {len(refreshed)}종 갱신 · 상품 표시가는 이전 조회 기준"
            self.errors = []
        cached, _ = self.store.rates()
        # A slower fallback provider must not replace a newer valid observation.
        refreshed = {
            code: cached[code] if code in cached and rate.day < cached[code].day <= date.today() else rate
            for code, rate in refreshed.items()
        }
        self.store.set_rates(refreshed)
        missing = set(rates.CODES) - set(refreshed)
        if missing:
            self.errors.append("환율 갱신 실패 · " + ", ".join(sorted(missing)))

    def update(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            overseas = pool.submit(market.refresh_overseas)
            domestic = pool.submit(market.refresh_domestic)
            refreshed = rates.refresh()
            local, errors = domestic.result()
            foreign, warnings = overseas.result()
        live = local + foreign
        self.errors = errors + warnings
        self.update_rates(refreshed)
        existing = self.store.offers()
        live_urls = {(l.source, l.seller, l.url) for l in live}
        live_exact = {(l.url, l.region) for l in live}
        obsolete = [
            r
            for r in existing
            if r.source in ("공개 페이지", "해외 공개 페이지")
            and (r.source, r.seller, r.url) in live_urls
            and (r.url, r.region) not in live_exact
        ]
        stale = [
            replace(r, blocked="조회 실패 · 이전 참고가")
            for r in existing
            if r.source in ("공개 페이지", "해외 공개 페이지")
            and (r.source, r.seller, r.url) not in live_urls
            and r.blocked != "조회 실패 · 이전 참고가"
        ]
        self.store.save([*stale, *live], remove=obsolete)
        counts = " · ".join(
            f"{name} {sum(r.seller == name for r in local)}건" for name in ("데일리샷", "키햐", "술담화")
        )
        self.message = (
            f"국내 {len(local)}건 ({counts}) · 해외 {len(foreign)}건 · 환율 {len(refreshed)}종 갱신"
        )

    def action(self, request):
        op = request["op"]
        self.message = ""
        if op == "preview":
            files = [(f["name"], base64.b64decode(f["data"], validate=True)) for f in request["files"]]
            self.preview = Journal().load(files)
        elif op == "apply":
            if self.preview is None:
                raise ValueError("먼저 파일을 선택하세요.")
            for index, pid in request.get("links", {}).items():
                record = self.preview.records[int(index)]
                product = catalog()[pid] if pid else None
                record.key = product.key if product else None
                record.linked_product = product
            self.preview.unlinked = sum(r.key is None for r in self.preview.records)
            self.journal = self.preview
            self.preview = None
            self.sample = False
        elif op == "cancel":
            self.preview = None
        elif op == "reset":
            self.journal = Journal()
            self.preview = None
            self.sample = not bool(self.store.entries())
        elif op == "offers":
            incoming, self.errors = parse_offers(request["data"], self.barcode_index())
            if incoming or not self.errors:
                self.imported = incoming
                self.message = f"견적 {len(self.imported)}건 반영 · 유효 가격 이력은 이 PC에 보관합니다."
            else:
                self.message = "가져온 행이 없어 이전 견적을 유지합니다."
        elif op == "save":
            row = parse_row(request["row"], self.barcode_index())
            if row.source == "가상":
                raise ValueError("가상 자료는 직접 저장할 수 없습니다.")
            if not row.checked_at and row.observed == date.today():
                row = replace(row, checked_at=datetime.now().astimezone().isoformat(timespec="microseconds"))
            self.store.save([row])
            self.imported = [x for x in self.imported if _quote_key(x) != _quote_key(row)]
            self.message = "견적을 이 PC에 저장했습니다."
        elif op == "refresh":
            self.update()
        elif op == "fx":
            self.update_rates()
        elif op == "dismiss":
            self.store.dismiss(int(request["id"]))
        elif op in ("watch", "taste", "link_gtin", "unlink_gtin"):
            spec = request["spec"]
            bottle = Bottle(**json.loads(spec))
            if bottle.catalog_id not in catalog() or spec != key(bottle):
                raise ValueError("제품 규격을 다시 선택하세요.")
            if op in ("link_gtin", "unlink_gtin"):
                gtin = barcodes.normalize(request["gtin"])
                link = op == "link_gtin"
                if link:
                    index = self.barcode_index()
                    candidates = index.by_code.get(gtin, {})
                    if not gtin.startswith("0") or bottle.bottles != 1:
                        raise ValueError("포장 단위 코드는 한 병에 연결할 수 없습니다.")
                    if any(b.ml != bottle.ml or b.bottles != bottle.bottles for b in candidates):
                        raise ValueError("기존 바코드와 용량 또는 병 수가 다릅니다.")
                    products = catalog()
                    if any(
                        products[b.catalog_id].producer != products[bottle.catalog_id].producer
                        for b in candidates
                    ):
                        raise ValueError("다른 생산자의 제품에 등록된 바코드입니다.")
                    if bottle in candidates:
                        raise ValueError("이미 이 규격에 연결된 바코드입니다.")
                    if request.get("confirmed") is not True:
                        raise ValueError("라벨과 선택한 병의 규격을 확인하세요.")
                    supported = set(market.storefronts()) | {
                        o.bottle
                        for o in self.quotes(index)
                        if o.source == "직접 입력" and o.confirmed and not o.blocked
                    }
                    if bottle not in supported:
                        raise ValueError("등록된 상품이나 규격을 확인한 견적을 먼저 선택하세요.")
                self.store.set_barcode(bottle, gtin, link)
                self.message = (
                    "이 PC에 바코드 연결을 저장했습니다." if link else "이 PC의 바코드 연결을 해제했습니다."
                )
            elif op == "watch":
                self.store.watch(bottle, request["target"])
                self.message = "목표가 저장" if request["target"] else "관심 해제"
            else:
                self.store.taste(
                    bottle, request["day"], request["liked"], request["disliked"], request.get("id")
                )
                self.sample = False
                self.message = "시음 평가를 반영했습니다. 추천 근거와 시음 내역을 확인하세요."
        elif op != "view":
            raise ValueError("지원하지 않는 작업입니다.")
        return self.view(request.get("budget", self.initial_budget))

    def view(self, budget):
        if type(budget) is not int or not 1 <= budget <= 10**10:
            raise ValueError("예산은 원 단위 양의 정수로 입력하세요.")
        index = self.barcode_index()
        quotes = self.quotes(index)
        results = batch(quotes, budget)
        grouped = group_quotes(quotes)
        self.store.observe(quotes, results=results)
        journal = example() if self.sample else self.journal
        feedback = self.store.feedback()
        picks = journal.suggestions(feedback)
        reasons = {
            s.product.catalog_id: [
                {
                    "term": r.term,
                    "text": r.passage,
                    "positive": r.positive,
                    "day": r.tasting.note.tasted_on,
                    "drink": r.tasting.note.drink,
                }
                for r in s.reasons
            ]
            for s in picks
        }
        tasted = {r.key for r in journal.records + feedback if r.key}
        items = []
        saved_specs = [
            Bottle(**json.loads(r[0]))
            for r in self.store.db.execute(
                "SELECT spec FROM watches UNION SELECT spec FROM tastings UNION SELECT spec FROM history"
            )
        ]
        links = market.storefronts()
        fx, failed = self.store.rates()
        usd = fx.get("USD")
        usd_rate = (
            usd.rate if usd and "USD" not in failed and 0 <= (date.today() - usd.day).days <= 7 else None
        )
        specs = list(dict.fromkeys([*links, *(q.bottle for q in quotes), *saved_specs, *index.by_bottle]))
        by_product = {}
        for spec in specs:
            by_product.setdefault(spec.catalog_id, []).append(spec)
        for pid, product in catalog().items():
            bottles = []
            release = RELEASES.get(pid)
            special = None
            for b in by_product.get(pid, []):
                rows = [_price_row(quotes[i], results[i], failed) for i in grouped.get(b, [])]
                rows.sort(key=lambda x: (not x["comparable"], x["source"] == "가상", x["total_krw"] or 0))
                local_min = next(
                    (
                        r["total_krw"]
                        for r in rows
                        if r["comparable"] and r["currency"] == "KRW" and r["method"] in ("픽업", "국내 택배")
                    ),
                    None,
                )
                ceiling_krw = local_min if local_min is not None else budget
                ceiling_kind = "국내 최저가" if local_min is not None else "한 병 예산"
                for r in rows:
                    if (
                        b.bottles == 1
                        and r["total_krw"] is None
                        and r["price_krw"] is not None
                        and not r["blocked"]
                        and r["available"] is not False
                        and r["korea_delivery_or_pickup"] is not False
                        and r["method"] in ("직배송", "배대지", "현지 판매")
                        and r["source"] != "참고 자료"
                    ):
                        r["allowance"] = customs.breakeven_allowance(
                            r["price_krw"], b.ml, product.category, ceiling_krw, ceiling_kind, usd_rate
                        )
                    else:
                        r["allowance"] = None
                if release and b == release.bottle:
                    special = release.summary(rows)
                bottles.append(
                    dict(
                        **asdict(b),
                        spec=key(b),
                        stores=links.get(b, {}),
                        barcodes=index.by_bottle.get(b, {}),
                        can_link=b.bottles == 1
                        and (
                            b in links
                            or any(
                                r["confirmed"] and not r["blocked"] and r["source"] == "직접 입력"
                                for r in rows
                            )
                        ),
                        rows=rows,
                        **self.store.tracking(key(b)),
                    )
                )
            items.append(
                {
                    "id": pid,
                    "release": special,
                    "name": product.korean_name,
                    "original": product.name,
                    "producer": product.producer,
                    # The upstream tasting evidence also describes a separate 750 mL release.
                    "description": "생산자는 솔송주 13도의 특징으로 솔향을 꼽는다."
                    if pid == "solsongju-13"
                    else product.evidence,
                    "url": product.url,
                    "tags": product.flavor_tags,
                    "reasons": reasons.get(pid, []),
                    "tasted": product.key in tasted,
                    "bottles": bottles,
                    "category": product.category,
                    "country": product.country,
                }
            )
        return {
            "engine": engine.backend(),
            "markets": COUNTRIES,
            "currencies": rates.CODES,
            "domestic_count": len(market.DOMESTIC) + sum(map(len, market.korean.LISTINGS.values())),
            "overseas_count": sum(map(len, market.LISTINGS.values())),
            "tariffs": customs.TARIFF_GUIDE,
            "budget": budget,
            "day": date.today().isoformat(),
            "items": items,
            "picks": list(reasons),
            "summary": journal.summary(),
            "sample": self.sample,
            "errors": [*self.journal.errors, *self.errors],
            "preview": None
            if self.preview is None
            else {
                "summary": self.preview.summary(),
                "errors": self.preview.errors,
                "records": [
                    {
                        "name": r.note.drink,
                        "day": r.note.tasted_on,
                        "matched": r.linked_product.catalog_id if r.linked_product else "",
                    }
                    for r in self.preview.records
                ],
            },
            "entries": self.store.entries(),
            "notices": self.store.notices(),
            "message": self.message,
            "rates": {
                code: dict(
                    **asdict(value), failed=code in failed or not 0 <= (date.today() - value.day).days <= 7
                )
                for code, value in fx.items()
            },
        }
