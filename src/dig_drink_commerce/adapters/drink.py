"""Convert selected local journal files to in-memory dig_drink records."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ddc_drink_core import discovery as upstream
from ddc_drink_core.catalog import Product, catalog_key, load_catalog
from ddc_drink_core.discovery import Tasting, discover, read_journal
from ddc_drink_core.notebook import Note, notes_from_markdown

from .. import engine
from .releases import RELEASES


@lru_cache(maxsize=1)
def catalog():
    items = load_catalog()
    items.append(
        Product(
            name="Glenfiddich 12 Year Old",
            korean_name="글렌피딕 12년",
            producer="Glenfiddich",
            country="영국",
            category="위스키",
            catalog_id="glenfiddich-12",
            evidence="생산자 설명에서 신선한 과일과 서양배 향을 언급한다.",
            tags=("싱글몰트",),
            flavor_tags=("서양배", "과일", "pear"),
            url="https://shop.us.glenfiddich.com/products/glenfiddich-12-year-old",
            checked_on="2026-12-21",
        )
    )
    items.extend(r.product() for r in RELEASES.values())
    return {p.catalog_id: p for p in items}


@lru_cache(maxsize=1)
def aliases():
    rows = [
        (catalog_key(n), p.catalog_id)
        for p in catalog().values()
        for n in (p.name, p.korean_name, *p.aliases)
    ]
    variants = {
        "glenfiddich-12": (
            "글렌피딕 12Y",
            "Glenfiddich 12Y",
            "Glenfiddich 12 Years Old",
            "Glenfiddich Our Original Twelve",
            "Glenfiddich 12 Year Old Whisky",
        ),
        "redbreast-lustau": ("Redbreast Lustau", "레드 브레스트 루스타우"),
        "tamnavulin-sherry-cask": ("Tamnavulin Sherry Cask", "탐나불린 셰리 캐스크 에디션"),
    }
    rows.extend((catalog_key(name), pid) for pid, names in variants.items() for name in names)
    return rows


def _simple(text):
    return "".join(unicodedata.normalize("NFKC", text).lower().split())


def match_names(names):
    queries = [catalog_key(name) for name in names]
    if engine.core is not None:
        return engine.core.match_names(aliases(), queries)
    lookup = defaultdict(set)
    for alias, pid in aliases():
        lookup[_simple(alias)].add(pid)
    found = [lookup[_simple(q)] for q in queries]
    return [next(iter(ids)) if len(ids) == 1 else None for ids in found]


def match(name):
    return catalog().get(match_names([name])[0])


def _rank(products, records):
    """Preserve upstream Korean evidence extraction. Pass only tags and vote ids to Rust."""
    if engine.core is None:
        return discover(products, records)
    seen_keys = {r.key for r in records if r.key}
    names = set()
    for r in records:
        if r.key:
            continue
        note = r.note
        names.add(upstream.name_key(note.drink))
        if note.edition:
            names.add(upstream.name_key(note.drink + note.edition))
        basic = re.sub(
            r"\s*[(\[]?\s*(?:(?:빈티지\s*)?(?:19|20)\d{2}(?:년(?:판)?)?|(?:배치|batch|캐스크|cask)\s*#?\s*[\d/]+)\s*[)\]]?$",
            "",
            note.drink,
            flags=re.IGNORECASE,
        )
        names.add(upstream.name_key(basic))
    candidates = [
        p
        for p in products
        if p.key not in seen_keys
        and not any(upstream.name_key(n) in names for n in (p.name, p.korean_name, *p.aliases))
    ]
    pattern = upstream._flavor_pattern(candidates)
    signals = []
    reasons = []

    def add(key, reason):
        signals.append((key, id(reason.tasting), reason.positive))
        reasons.append(reason)

    for record in records:
        explicit = defaultdict(list)
        for feedback in record.feedback:
            explicit[upstream.flavor_key(feedback[0])].append(feedback)
        for key, entries in explicit.items():
            perceived = upstream.tasting_response(x[1] for x in entries)
            preference = upstream.tasting_response(x[2] for x in entries)
            if perceived in ("느꼈음", "미평가") and preference in ("좋았음", "아쉬웠음"):
                text = f"향미 피드백 · {perceived} · {preference}\n{record.note.body}"
                add(key, upstream.Reason(record, entries[0][0], text, preference == "좋았음"))
        if pattern:
            for positive, passage, rated in upstream.signed_passages(record.note.body):
                keys = dict.fromkeys(
                    upstream.flavor_key(m[0]) for m in pattern.finditer(catalog_key(passage))
                )
                for key in keys:
                    if key not in explicit:
                        add(key, upstream.Reason(record, key, passage, positive, rated))
    tags = [[upstream.flavor_key(t) for t in p.flavor_tags] for p in candidates]
    return [
        upstream.Suggestion(candidates[i], [reasons[j] for j in indexes])
        for i, indexes in engine.core.rank(tags, signals)
    ]


def parse_uploaded(filename, raw):
    """Browser uploads stay in memory. Undated text has no invented tasting date."""
    path = Path(filename)
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp949")
    if path.suffix.lower() == ".md":
        return notes_from_markdown(text)
    if path.suffix.lower() != ".txt":
        raise ValueError("확장자")
    stem = re.sub(r"\.txt의 사본$", "", path.stem, flags=re.IGNORECASE)
    dated = re.fullmatch(r"(.+?)_(\d{6})_\d{6}", stem)
    name = dated[1].strip() if dated else stem
    day = datetime.strptime("20" + dated[2], "%Y%m%d").date().isoformat() if dated else "날짜 미상"
    lines = text.strip().splitlines()
    if lines and (lines[0].strip() == name or name.lower() == "notes"):
        name = lines.pop(0).strip()
    body = "\n".join(lines).strip()
    return [Note(day, name, body)] if body else []


@dataclass
class Journal:
    records: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    duplicates: int = 0
    unlinked: int = 0
    _seen: set = field(default_factory=set)

    def add(self, notes):
        for note in notes:
            identity = (
                note.tasted_on,
                catalog_key(note.drink),
                " ".join(note.body.split()),
                note.edition,
                note.conditions,
            )
            if identity in self._seen:
                self.duplicates += 1
                continue
            self._seen.add(identity)
            p = match(note.drink)
            self.unlinked += int(p is None)
            self.records.append(Tasting(note, "선택한 기록", key=p.key if p else None, linked_product=p))

    def load(self, files):
        for index, item in enumerate(files, 1):
            try:
                if isinstance(item, Path):
                    if item.stat().st_size > 2_000_000:
                        raise ValueError("크기")
                    notes = (
                        read_journal(item)
                        if item.suffix.lower() == ".md"
                        else parse_uploaded(item.name, item.read_bytes())
                    )
                else:
                    notes = parse_uploaded(*item)
                if not notes:
                    raise ValueError("빈 기록")
                self.add(notes)
            except (ValueError, OSError, UnicodeError):
                self.errors.append(f"기록 {index}번 · 날짜, 확장자, 크기 또는 본문을 확인하세요.")
        return self

    def summary(self):
        return f"시음 {len(self.records)}건 · 중복 {self.duplicates}건 · 제품 미연결 {self.unlinked}건"

    def suggestions(self, feedback=()):
        return _rank(list(catalog().values()), [*self.records, *feedback])


def example():
    j = Journal()
    j.add([Note("2026-01-01", "가상 시음 A", "바닐라 향과 무화과 향이 좋았다. 서양배 향도 좋았다.")])
    return j
