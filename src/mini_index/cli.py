"""Demo + tiny REPL. `python -m mini_index` runs the demo;
`python -m mini_index --repl` drops into a small interactive shell
over the same demo data."""

from __future__ import annotations

import sys

from .database import Database
from .predicate import Between, Eq, Gt


def build_demo_db() -> Database:
    db = Database()
    db.create_table(
        "students",
        [("roll", "int"), ("name", "str"), ("branch", "str"),
         ("cgpa", "float"), ("city", "str", True)],
        primary_key="roll",
        indexes={"branch": "hash", "cgpa": "sorted", "city": "hash"},
    )
    students = [
        (1, "Aarav", "ECE", 8.7, "Delhi"), (2, "Meera", "CSE", 9.4, "Jaipur"),
        (3, "Kabir", "ECE", 7.9, "Noida"), (4, "Isha", "ME", 8.2, "Pune"),
        (5, "Rohan", "ECE", 9.1, "Gurgaon"), (6, "Sana", "CSE", 8.9, "Noida"),
        (7, "Dev", "EE", 7.4, None), (8, "Tara", "ECE", 8.4, "Delhi"),
        (9, "Nikhil", "CSE", 7.8, "Lucknow"), (10, "Ananya", "ME", 9.0, "Delhi"),
    ]
    for roll, name, branch, cgpa, city in students:
        db.insert("students", {"roll": roll, "name": name, "branch": branch,
                               "cgpa": cgpa, "city": city})
    return db


def _show(rows: list[dict]) -> None:
    for row in rows:
        print(" ", row)
    print(f"  ({len(rows)} row(s))")


def run_demo() -> None:
    db = build_demo_db()
    print("== ECE students with cgpa > 8.0 ==")
    pred = Eq("branch", "ECE") & Gt("cgpa", 8.0)
    print(db.explain("students", pred))
    _show(db.query("students", pred))

    print("\n== cgpa between 8.5 and 9.5 (sorted index range) ==")
    pred = Between("cgpa", 8.5, 9.5)
    print(db.explain("students", pred))
    _show(db.query("students", pred))

    print("\n== Delhi or Noida (index union) ==")
    pred = Eq("city", "Delhi") | Eq("city", "Noida")
    print(db.explain("students", pred))
    _show(db.query("students", pred))

    print("\n== transaction rollback demo ==")
    try:
        with db.transaction():
            db.insert("students", {"roll": 99, "name": "Ghost", "branch": "ECE",
                                   "cgpa": 10.0, "city": "Delhi"})
            print("  inside txn, roll 99 exists:", db.get("students", 99) is not None)
            raise RuntimeError("simulated failure")
    except RuntimeError:
        pass
    print("  after rollback, roll 99 exists:", db.get("students", 99) is not None)


def run_repl() -> None:  # pragma: no cover - interactive
    db = build_demo_db()
    print("mini_index REPL over demo data. Commands: tables | rows <table> | "
          "count <table> | explain-ece | quit")
    while True:
        try:
            line = input("mini> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line:
            continue
        parts = line.split()
        cmd = parts[0].lower()
        if cmd in ("quit", "exit"):
            return
        if cmd == "tables":
            print(db.table_names())
        elif cmd == "rows" and len(parts) == 2:
            try:
                _show(db.query(parts[1]))
            except Exception as exc:  # REPL should not die on a typo
                print("error:", exc)
        elif cmd == "count" and len(parts) == 2:
            try:
                print(db.count(parts[1]))
            except Exception as exc:
                print("error:", exc)
        elif cmd == "explain-ece":
            print(db.explain("students", Eq("branch", "ECE") & Gt("cgpa", 8.0)))
        else:
            print("unknown command; try: tables | rows students | count students | "
                  "explain-ece | quit")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--repl" in argv:
        run_repl()
    else:
        run_demo()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
