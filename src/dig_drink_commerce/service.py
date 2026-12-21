"""Shared CLI and desktop operations. Refresh only sends fixed product and FX queries."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date

from . import engine
from .adapters import market, rates
from .adapters.drink import Journal, catalog, example
from .adapters.offers import parse_offers, parse_row
from .adapters.releases import COUNTRIES, RELEASES
from .comparison import Bottle, batch, group_quotes
from .storage import key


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

    def quotes(self):
        saved = self.store.offers()
        prices, failed = self.store.rates()
        current = {}
        for row in [*saved, *self.imported]:
            ident = (
                row.bottle,
                row.seller,
                row.region,
                row.method,
                row.url,
                row.source == "해외 공개 페이지",
            )
            if ident not in current or row.observed >= current[ident].observed:
                current[ident] = row
        urls = {(row.bottle, row.url) for row in current.values()}
        refs = [r for r in market.reference_pairs() if (r.bottle, r.url) not in urls]
        return [rates.apply_rate(row, prices, failed) for row in [*current.values(), *refs]]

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
        stale = [
            replace(r, blocked="조회 실패 · 이전 참고가")
            for r in self.store.offers()
            if r.source in ("공개 페이지", "해외 공개 페이지")
            and (r.url, r.region) not in {(l.url, l.region) for l in live}
        ]
        self.store.save([*stale, *live])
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
            incoming, self.errors = parse_offers(request["data"])
            if incoming or not self.errors:
                self.imported = incoming
                self.message = f"견적 {len(self.imported)}건 반영 · 유효 가격 이력은 이 PC에 보관합니다."
            else:
                self.message = "가져온 행이 없어 이전 견적을 유지합니다."
        elif op == "save":
            row = parse_row(request["row"])
            if row.source == "가상":
                raise ValueError("가상 자료는 직접 저장할 수 없습니다.")
            self.store.save([row])
            self.imported = [
                x
                for x in self.imported
                if (x.bottle, x.seller, x.region, x.url) != (row.bottle, row.seller, row.region, row.url)
            ]
            self.message = "견적을 이 PC에 저장했습니다."
        elif op == "refresh":
            self.update()
        elif op == "fx":
            self.update_rates()
        elif op == "dismiss":
            self.store.dismiss(int(request["id"]))
        elif op in ("watch", "taste"):
            spec = request["spec"]
            bottle = Bottle(**json.loads(spec))
            if bottle.catalog_id not in catalog() or spec != key(bottle):
                raise ValueError("제품 규격을 다시 선택하세요.")
            if op == "watch":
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
        quotes = self.quotes()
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
        specs = list(dict.fromkeys([*links, *(q.bottle for q in quotes), *saved_specs]))
        by_product = {}
        for spec in specs:
            by_product.setdefault(spec.catalog_id, []).append(spec)
        for pid, product in catalog().items():
            bottles = []
            release = RELEASES.get(pid)
            special = None
            for b in by_product.get(pid, []):
                rows = []
                for i in grouped.get(b, []):
                    data = vars(quotes[i]).copy()
                    data.pop("bottle")
                    data["price_krw"] = rates.display_krw(quotes[i], failed)
                    rows.append({**data, **vars(results[i])})
                rows.sort(key=lambda x: (x["total_krw"] is None, x["total_krw"] or 0))
                if release and b == release.bottle:
                    special = release.summary(rows)
                bottles.append(
                    dict(
                        **asdict(b),
                        spec=key(b),
                        stores=links.get(b, {}),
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
            "overseas_count": sum(map(len, market.LISTINGS.values())),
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
