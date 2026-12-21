"""Measure the local quote view, including history, ranking and JSON encoding."""

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dig_drink_commerce.adapters.drink import catalog
from dig_drink_commerce.comparison import Bottle, Offer
from dig_drink_commerce.service import Session
from dig_drink_commerce.storage import Store, encode


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--specs", type=int, default=400)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--scan", action="store_true")
    args = parser.parse_args()
    if not (0 < args.specs <= args.rows <= 2000 and args.runs > 0):
        parser.error("Expected 1 <= specs <= rows <= 2000 and positive runs.")
    store = Store()
    session = Session(store)
    ids = list(catalog())
    specs = [Bottle(ids[i % len(ids)], f"실험 {i}", 700, 400) for i in range(args.specs)]
    session.imported = [
        Offer(
            specs[i % len(specs)],
            f"예시 매장{i // len(specs)}",
            "EUR",
            Decimal(20 + i % 80),
            Decimal("5.70"),
            Decimal("1450.08"),
            700,
            True,
            True,
            url=f"https://example.org/{i}",
            observed=date.today(),
            region="예시",
            source="직접 입력",
        )
        for i in range(args.rows)
    ]
    try:
        samples = []
        expected = encode(session.view(150000))
        for _ in range(args.runs):
            start = perf_counter()
            actual = encode(session.view(150000))
            samples.append((perf_counter() - start) * 1000)
            if actual != expected:
                raise AssertionError("inconsistent repeated view")
        print(args.rows, args.specs, len(expected.encode()))
        if not args.scan:
            print(f"median {median(samples):.2f} ms", [round(x, 2) for x in samples])
    finally:
        store.close()


if __name__ == "__main__":
    main()
