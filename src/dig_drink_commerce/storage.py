"""Local-only quote history and explicit tasting feedback. No imported journal text is stored."""

import json
import os
import sqlite3
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from ddc_drink_core.discovery import Tasting, flavor_key
from ddc_drink_core.notebook import Note

from . import engine
from .adapters.drink import catalog
from .adapters.rates import Rate
from .comparison import Bottle, Offer, batch


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def key(bottle):
    return encode(asdict(bottle))


def unpack(raw):
    data = json.loads(raw)
    data["bottle"] = Bottle(**data["bottle"])
    for name in ("price", "shipping", "krw_per_unit"):
        if data[name] is not None:
            data[name] = Decimal(data[name])
    for name in ("observed", "rate_day"):
        if data[name]:
            data[name] = date.fromisoformat(data[name])
    return Offer(**data)


def history_trend(observations):
    """Latest twelve observed days for this spec, one minimum per observed day."""
    rows = [(r["day"], r["total"]) for r in observations]
    if not rows:
        return None
    if engine.core is not None:
        days, low, high, last, delta = engine.core.history(rows)
    else:
        lows = {}
        for day, total in rows:
            lows[day] = min(lows.get(day, total), total)
        values = [lows[d] for d in sorted(lows)]
        days, low, high, last = len(values), min(values), max(values), values[-1]
        delta = last - values[-2] if days > 1 else None
    return {"days": days, "low": low, "high": high, "latest": last, "change": delta}


def default_db():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "dig_drink_commerce" / "private.sqlite3"


class Store:
    def __init__(self, path=":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS offers(identity TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS rates(code TEXT PRIMARY KEY, data TEXT NOT NULL, failed INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS barcode_links(
          spec TEXT NOT NULL,gtin TEXT NOT NULL,PRIMARY KEY(spec,gtin));
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,spec TEXT NOT NULL,
          seller TEXT NOT NULL,total INTEGER NOT NULL,day TEXT NOT NULL,source TEXT NOT NULL,
          UNIQUE(spec,seller,total,day,source));
        CREATE TABLE IF NOT EXISTS watches(spec TEXT PRIMARY KEY,target INTEGER NOT NULL,triggered INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY,spec TEXT,seller TEXT,total INTEGER,target INTEGER,
          created TEXT DEFAULT CURRENT_TIMESTAMP,seen INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS tastings(id INTEGER PRIMARY KEY,spec TEXT,day TEXT,liked TEXT,disliked TEXT);
        CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,tasting_id INTEGER,old_data TEXT,changed TEXT DEFAULT CURRENT_TIMESTAMP);
        """)

    def close(self):
        self.db.close()

    def _offer_id(self, row):
        return encode([key(row.bottle), row.seller, row.region, row.method, row.url, row.source])

    def save(self, offers, remove=()):
        with self.db:
            for old in remove:
                self.db.execute("DELETE FROM offers WHERE identity=?", (self._offer_id(old),))
            for row in offers:
                self.db.execute(
                    "INSERT OR REPLACE INTO offers VALUES (?,?)", (self._offer_id(row), encode(asdict(row)))
                )

    def offers(self):
        return [unpack(row[0]) for row in self.db.execute("SELECT data FROM offers ORDER BY rowid")]

    def barcode_links(self):
        return [
            (Bottle(**json.loads(spec)), gtin)
            for spec, gtin in self.db.execute("SELECT spec,gtin FROM barcode_links ORDER BY rowid")
        ]

    def set_barcode(self, bottle, gtin, linked):
        sql = (
            "INSERT OR IGNORE INTO barcode_links (spec,gtin) VALUES (?,?)"
            if linked
            else "DELETE FROM barcode_links WHERE spec=? AND gtin=?"
        )
        with self.db:
            self.db.execute(sql, (key(bottle), gtin))

    def set_rates(self, rates):
        with self.db:
            self.db.execute("UPDATE rates SET failed=1")
            for code, value in rates.items():
                self.db.execute("INSERT OR REPLACE INTO rates VALUES(?,?,0)", (code, encode(asdict(value))))

    def rates(self):
        rates, failed = {}, set()
        for code, raw, err in self.db.execute("SELECT * FROM rates"):
            v = json.loads(raw)
            rate = Decimal(v["rate"])
            if rate.as_tuple().exponent > 0:
                rate = rate.quantize(Decimal(1))
            rates[code] = Rate(rate, date.fromisoformat(v["day"]), v["source"])
            if err:
                failed.add(code)
        return rates, failed

    def watch(self, bottle, target):
        spec = key(bottle)
        if type(target) is not int or not 0 <= target <= 10**10:
            raise ValueError("목표가를 확인하세요.")
        with self.db:
            if not target:
                self.db.execute("DELETE FROM watches WHERE spec=?", (spec,))
            else:
                self.db.execute(
                    """INSERT INTO watches(spec,target) VALUES(?,?) ON CONFLICT(spec)
                    DO UPDATE SET target=excluded.target,triggered=0 WHERE watches.target<>excluded.target""",
                    (spec, target),
                )

    def observe(self, offers, today=None, *, results=None):
        """Apply FCC's one-shot threshold rule to the cheapest eligible row per exact spec."""
        winners = {}
        if results is None:
            offers = list(offers)
            results = batch(offers, 1, today)
        keys = {}
        with self.db:
            for row, result in zip(offers, results, strict=True):
                if row.source in ("가상", "참고 자료") or not row.observed:
                    continue
                total = result.total_krw
                if total is None:
                    continue
                if row.bottle not in keys:
                    keys[row.bottle] = key(row.bottle)
                spec = keys[row.bottle]
                seller = f"{row.seller} · {row.region}"
                self.db.execute(
                    "INSERT OR IGNORE INTO history(spec,seller,total,day,source) VALUES(?,?,?,?,?)",
                    (spec, seller, total, row.observed.isoformat(), row.url),
                )
                if spec not in winners or total < winners[spec][0]:
                    winners[spec] = total, seller
            for spec, (total, seller) in winners.items():
                changed = self.db.execute(
                    "UPDATE watches SET triggered=1 WHERE spec=? AND triggered=0 AND target>=?", (spec, total)
                )
                if changed.rowcount:
                    self.db.execute(
                        """INSERT INTO notices(spec,seller,total,target)
                     SELECT spec,?,?,target FROM watches WHERE spec=?""",
                        (seller, total, spec),
                    )

    def tracking(self, spec):
        watch = self.db.execute("SELECT target,triggered FROM watches WHERE spec=?", (spec,)).fetchone()
        history = self.db.execute(
            "SELECT day,seller,total,source FROM history WHERE spec=? ORDER BY day DESC,id DESC LIMIT 12",
            (spec,),
        )
        daily = self.db.execute(
            "SELECT day, MIN(total) AS total FROM history WHERE spec=? GROUP BY day ORDER BY day DESC LIMIT 12",
            (spec,),
        )
        observations = [dict(r) for r in history]
        return {
            "trend": history_trend(daily),
            "target": watch[0] if watch else None,
            "triggered": bool(watch and watch[1]),
            "history": observations,
        }

    def notices(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM notices WHERE seen=0 ORDER BY id DESC")]

    def dismiss(self, ident):
        with self.db:
            self.db.execute("UPDATE notices SET seen=1 WHERE id=?", (ident,))

    def taste(self, bottle, day, liked, disliked, ident=None):
        if bottle.catalog_id not in catalog() or date.fromisoformat(day) > date.today():
            raise ValueError("제품이나 날짜를 확인하세요.")
        likes, dislikes = (
            list(dict.fromkeys(x.strip() for x in v.split(",") if x.strip())) for v in (liked, disliked)
        )
        if not (likes or dislikes) or len(liked) + len(disliked) > 500:
            raise ValueError("향미를 1~500자 이내로 입력하세요.")
        if set(map(flavor_key, likes)) & set(map(flavor_key, dislikes)):
            raise ValueError("같은 향미에 상반된 평가가 있습니다.")
        data = (key(bottle), day, ", ".join(likes), ", ".join(dislikes))
        with self.db:
            if ident is None:
                return self.db.execute(
                    "INSERT INTO tastings(spec,day,liked,disliked) VALUES(?,?,?,?)", data
                ).lastrowid
            old = self.db.execute("SELECT * FROM tastings WHERE id=?", (ident,)).fetchone()
            if not old or old["spec"] != key(bottle):
                raise ValueError("정정할 시음 기록을 확인하세요.")
            self.db.execute(
                "INSERT INTO revisions(tasting_id,old_data) VALUES(?,?)", (ident, encode(dict(old)))
            )
            self.db.execute("UPDATE tastings SET spec=?,day=?,liked=?,disliked=? WHERE id=?", (*data, ident))
            return ident

    def entries(self):
        result = []
        for row in self.db.execute("SELECT * FROM tastings ORDER BY day DESC,id DESC"):
            old = self.db.execute(
                "SELECT old_data FROM revisions WHERE tasting_id=? ORDER BY id DESC LIMIT 1", (row["id"],)
            ).fetchone()
            result.append(dict(row, previous=json.loads(old[0]) if old else None))
        return result

    def feedback(self):
        result = []
        products = catalog()
        for row in self.entries():
            spec = json.loads(row["spec"])
            p = products.get(spec["catalog_id"])
            if p is None:
                continue
            body = f"선호 {row['liked'] or '없음'} / 아쉬움 {row['disliked'] or '없음'}"
            record = Tasting(
                Note(row["day"], p.name, body, spec["edition"]), "직접 시음", key=p.key, note_id=row["id"]
            )
            for field, label in (("liked", "좋았음"), ("disliked", "아쉬웠음")):
                record.feedback.extend((x, "느꼈음", label) for x in row[field].split(", ") if x)
            result.append(record)
        return result
