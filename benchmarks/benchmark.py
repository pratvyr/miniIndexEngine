"""Benchmark: what do indexes actually buy, and what do they cost?

    PYTHONPATH=src python3 benchmarks/benchmark.py [rows]

Generates deterministic student-like rows, then times (best of repeats):
insert with vs without secondary indexes, equality query via hash index
vs full scan, range query via sorted index vs full scan, PK lookup,
and update of an indexed column. Numbers are this-machine-only --
re-run it on yours before quoting them.
"""

from __future__ import annotations

import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mini_index import Between, Database, Eq  # noqa: E402

BRANCHES = ["ECE", "CSE", "ME", "EE", "CE", "IT", "AE", "BT"]
CITIES = ["Delhi", "Noida", "Gurgaon", "Jaipur", "Pune", "Lucknow",
          "Mumbai", "Indore", "Patna", "Surat"]


def make_rows(n: int) -> list[dict]:
    rng = random.Random(20261230)
    return [
        {"roll": i, "name": f"student-{i}", "branch": rng.choice(BRANCHES),
         "cgpa": round(rng.uniform(5.0, 10.0), 2), "city": rng.choice(CITIES)}
        for i in range(n)
    ]


def build(rows: list[dict], indexed: bool) -> Database:
    db = Database()
    db.create_table(
        "students",
        [("roll", "int"), ("name", "str"), ("branch", "str"),
         ("cgpa", "float"), ("city", "str")],
        primary_key="roll",
        indexes={"branch": "hash", "cgpa": "sorted", "city": "hash"} if indexed else None,
    )
    for row in rows:
        db.insert("students", row)
    return db


def time_best(fn, repeats: int = 5) -> float:
    best = float("inf")
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def ms(seconds: float) -> str:
    return f"{seconds * 1000:9.3f} ms"


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20_000
    rows = make_rows(n)
    print(f"dataset: {n:,} rows, branches={len(BRANCHES)}, cities={len(CITIES)}")
    print(f"python: {sys.version.split()[0]}")

    t_plain = time_best(lambda: build(rows, indexed=False), repeats=3)
    t_indexed = time_best(lambda: build(rows, indexed=True), repeats=3)
    print(f"insert {n:,} rows, no secondary indexes : {ms(t_plain)}")
    print(f"insert {n:,} rows, 3 secondary indexes  : {ms(t_indexed)}"
          f"  ({t_indexed / t_plain:.2f}x)")

    plain = build(rows, indexed=False)
    indexed = build(rows, indexed=True)
    # Sanity: both engines must agree before we time anything.
    assert plain.query("students", Eq("branch", "ECE")) == \
        indexed.query("students", Eq("branch", "ECE"))
    assert plain.query("students", Between("cgpa", 9.5, 10.0)) == \
        indexed.query("students", Between("cgpa", 9.5, 10.0))

    hits_eq = indexed.count("students", Eq("branch", "ECE"))
    t_scan_eq = time_best(lambda: plain.query("students", Eq("branch", "ECE")))
    t_idx_eq = time_best(lambda: indexed.query("students", Eq("branch", "ECE")))
    print(f"equality branch=ECE ({hits_eq:,} hits) full scan : {ms(t_scan_eq)}")
    print(f"equality branch=ECE ({hits_eq:,} hits) hash index: {ms(t_idx_eq)}"
          f"  ({t_scan_eq / t_idx_eq:.1f}x faster)")

    hits_range = indexed.count("students", Between("cgpa", 9.5, 10.0))
    t_scan_r = time_best(lambda: plain.query("students", Between("cgpa", 9.5, 10.0)))
    t_idx_r = time_best(lambda: indexed.query("students", Between("cgpa", 9.5, 10.0)))
    print(f"range cgpa 9.5-10.0 ({hits_range:,} hits) full scan  : {ms(t_scan_r)}")
    print(f"range cgpa 9.5-10.0 ({hits_range:,} hits) sorted idx : {ms(t_idx_r)}"
          f"  ({t_scan_r / t_idx_r:.1f}x faster)")

    # A selective range (~2% of rows) is where an index really earns it;
    # the wide queries above spend most of their time copying result rows.
    hits_narrow = indexed.count("students", Between("cgpa", 9.9, 10.0))
    t_scan_n = time_best(lambda: plain.query("students", Between("cgpa", 9.9, 10.0)))
    t_idx_n = time_best(lambda: indexed.query("students", Between("cgpa", 9.9, 10.0)))
    print(f"range cgpa 9.9-10.0 ({hits_narrow:,} hits) full scan  : {ms(t_scan_n)}")
    print(f"range cgpa 9.9-10.0 ({hits_narrow:,} hits) sorted idx : {ms(t_idx_n)}"
          f"  ({t_scan_n / t_idx_n:.1f}x faster)")

    t_pk = time_best(lambda: [indexed.get("students", i) for i in range(0, n, 10)])
    print(f"PK lookup x{n // 10:,}                          : {ms(t_pk)}")

    def updates() -> None:
        for i in range(0, 1000):
            indexed.update("students", i, {"cgpa": 5.0 + (i % 50) / 10.0})
    print(f"update indexed column x1,000               : {ms(time_best(updates))}")
    print("\nnote: best-of-repeats on one machine; treat ratios as the signal,")
    print("not the absolute milliseconds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
