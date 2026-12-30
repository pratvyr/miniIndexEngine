# mini-index-engine

A tiny in-memory database engine in pure Python (stdlib only), built to
understand what a real database is actually doing when it says "using
index". Typed tables, primary keys, hash + sorted secondary indexes
written from scratch, a cost-based query planner with `EXPLAIN`,
snapshot transactions with rollback, and JSON persistence.

I'm a 2nd-year ECE student at DTU; most of my projects are embedded
(ESP32/Arduino), and this one is me going the other direction — the
software/CS side. No SQL parser: queries are Python predicate objects,
because I wanted to spend the effort on indexes and the planner, not on
parsing strings.

## Quick start

```bash
PYTHONPATH=src python3 -m mini_index          # demo with EXPLAIN output
PYTHONPATH=src python3 -m mini_index --repl   # tiny interactive shell
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 benchmarks/benchmark.py 20000
```

## Usage

```python
from mini_index import Database, Eq, Gt, Between

db = Database()
db.create_table(
    "students",
    [("roll", "int"), ("name", "str"), ("branch", "str"),
     ("cgpa", "float"), ("city", "str", True)],   # True = nullable
    primary_key="roll",
    indexes={"branch": "hash", "cgpa": "sorted", "city": "hash"},
)
db.insert("students", {"roll": 1, "name": "Aarav", "branch": "ECE",
                       "cgpa": 8.7, "city": "Delhi"})
# ... more inserts ...

rows = db.query("students", Eq("branch", "ECE") & Gt("cgpa", 8.0))
print(db.explain("students", Eq("branch", "ECE") & Gt("cgpa", 8.0)))

with db.transaction():          # rolls back automatically on exception
    db.update("students", 1, {"cgpa": 9.0})

db.save("students.json")
db2 = Database.load("students.json")   # indexes rebuilt on load
```

Real output from the demo (`python3 -m mini_index`, 10 demo rows):

```
== ECE students with cgpa > 8.0 ==
Table: students (10 rows)
Predicate: (branch = 'ECE' AND cgpa > 8.0)
Strategy: sorted_index on column 'cgpa'
Estimated rows touched: 1.0
Why: AND: cheapest indexable part drives, rest are filters (range on sorted index (selectivity guessed at 10%))
  {'roll': 1, 'name': 'Aarav', 'branch': 'ECE', 'cgpa': 8.7, 'city': 'Delhi'}
  {'roll': 5, 'name': 'Rohan', 'branch': 'ECE', 'cgpa': 9.1, 'city': 'Gurgaon'}
  {'roll': 8, 'name': 'Tara', 'branch': 'ECE', 'cgpa': 8.4, 'city': 'Delhi'}
  (3 row(s))
```

Interesting bit: for that AND query the planner picked the *sorted*
index on `cgpa`, not the hash index on `branch`, because its estimate
(10% of 10 rows = 1) beat the hash estimate (10 rows / 4 branches =
2.5). The other predicate then runs as a filter. That's exactly the
kind of choice `EXPLAIN` exists to make visible.

## How it works

```
src/mini_index/
  database.py   tables registry, query/explain, transactions, save/load
  table.py      typed columns, row dict keyed by PK, index maintenance
  indexes.py    HashIndex + SortedIndex (blocked sorted list), from scratch
  planner.py    cost model, strategy choice, candidate-PK generation
  predicate.py  Eq/Gt/Gte/Lt/Lte/Between/And/Or, composable with & and |
  config.py     EngineConfig (block size, scan threshold, log level)
  errors.py     one EngineError base class, specific subclasses
  cli.py        demo + REPL
```

- **Storage**: rows in a dict keyed by primary key → PK lookup is
  average O(1). Results are always returned sorted by PK so output
  doesn't depend on which access path the planner picked.
- **Hash index**: `value -> set of PKs`. Equality only, average O(1).
- **Sorted index**: a blocked sorted list of `(value, pk)` entries —
  basically the leaf level of a B+ tree. Blocks of ~64 entries with a
  directory of block starts; inserts shift at most one block, range
  scans walk only overlapping blocks. Duplicate values are fine
  because the PK breaks ties.
- **Planner**: estimates rows touched (PK eq = 1, index eq =
  rows/distinct, range = a guessed 10%) and refuses an index when the
  estimate is ≥ 50% of the table — at that point scanning is cheaper.
  `AND` uses its cheapest indexable part and filters the rest; `OR`
  uses an index union only if *every* branch is indexable. Whatever
  path is chosen, rows are still checked against the full predicate,
  so a bad estimate can hurt speed but never correctness.
- **Transactions**: snapshot = deep copy of all tables on `BEGIN`;
  rollback swaps it back (indexes included). Simple and correct, but
  O(database size) to start — a real engine uses an undo log/WAL.
- **Persistence**: JSON with schema + rows; indexes are rebuilt on
  load instead of stored twice. Save goes through a temp file +
  `os.replace` so a crash mid-save doesn't corrupt the old file.
- **Types**: `int` / `float` / `str` / `bool`, checked on insert,
  update, and in predicates (`Eq("cgpa", "high")` raises instead of
  silently matching nothing). `True` is rejected for `int` columns
  even though Python thinks bool is an int. Ints are accepted (and
  coerced) for `float` columns.

## Complexity

n = rows, k = rows returned, d = distinct values in indexed column,
b = sorted-index block size (64), i = number of indexes on the table.

| Operation | Cost | Notes |
|---|---|---|
| PK lookup | O(1) avg | dict |
| Insert (no indexes) | O(1) avg | validation is O(columns) |
| Insert (with indexes) | O(i · b) worst | hash add O(1) avg; sorted add shifts ≤ 1 block (~2b) |
| Update / delete | O(i · b) worst | only changed indexed columns are touched |
| Equality via hash index | O(1 + k) avg | plus result sort O(k log k) |
| Equality/range via sorted index | O(n/b + k) | skips non-overlapping blocks; a B-tree directory would make the search O(log n) |
| Full scan | O(n) | |
| Planner | O(predicate size) | estimates only, no data touched |
| Transaction begin | O(n · tables) | deep-copy snapshot — the known weak spot |
| Save / load | O(n) | load also rebuilds indexes: O(n · i · b) worst |
| Memory | O(n · (1 + i)) | each index stores one entry per non-null row |

Index trade-off in one line: every index makes some reads much faster
and *every* write a bit slower, plus memory. Indexing a low-cardinality
column (like a boolean) is usually pointless — the planner here will
refuse to use it, which the tests check.

## Benchmarks (measured, not made up)

`benchmarks/benchmark.py 20000` on my machine, Python 3.12.3,
2026-12-30, best-of-repeats, 20,000 generated student rows
(8 branches, 10 cities, cgpa uniform 5.0–10.0):

```
insert 20,000 rows, no secondary indexes :    50.487 ms
insert 20,000 rows, 3 secondary indexes  :   117.129 ms  (2.32x)
equality branch=ECE (2,454 hits) full scan :     2.653 ms
equality branch=ECE (2,454 hits) hash index:     1.307 ms  (2.0x faster)
range cgpa 9.5-10.0 (2,052 hits) full scan  :     3.165 ms
range cgpa 9.5-10.0 (2,052 hits) sorted idx :     1.502 ms  (2.1x faster)
range cgpa 9.9-10.0 (402 hits) full scan  :     2.490 ms
range cgpa 9.9-10.0 (402 hits) sorted idx :     0.260 ms  (9.6x faster)
PK lookup x2,000                          :     0.742 ms
update indexed column x1,000               :     2.426 ms
```

Honest reading: when a query returns ~10% of the table, the index only
buys ~2× because copying/sorting result rows dominates. When it's
selective (~2%), the sorted index is ~9.6× faster than scanning. And
writes pay for all of it: 2.32× slower inserts with 3 indexes. Your
numbers will differ — run the script.

## Tests

51 unit tests, all passing (`python3 -m unittest discover -s tests`):
CRUD + type/duplicate/missing errors, both indexes directly (including
randomised insert/delete staying sorted), planner strategy choices
(including refusing a low-cardinality index), index consistency after
update/delete, compound AND/OR, transactions (commit, rollback,
nested-transaction rejection), and JSON round-trip with corrupt-file
handling.

## Limitations / TODO

- No SQL parser, no joins, no aggregation, no `ORDER BY`/`LIMIT`
  (results are PK-sorted). Predicate objects only.
- Snapshot transactions are O(database) to begin; no concurrency, no
  locking, single process, everything in RAM.
- Range selectivity is a flat 10% guess — histograms would fix the
  planner's blind spot.
- Sorted index directory search is O(number of blocks) for the skip
  check; a real B-tree (internal nodes) is the obvious next step.
- Primary keys can't be changed in place (delete + insert).
- Persistence is whole-database JSON, not a WAL; no crash recovery
  beyond atomic file replace.
- TODO: `NOT` predicate, composite indexes, `EXPLAIN ANALYZE`-style
  actual-vs-estimated rows, undo-log transactions.

## License

MIT — see [LICENSE](LICENSE).
