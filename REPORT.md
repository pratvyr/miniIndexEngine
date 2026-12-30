# Report — mini-index-engine

**Date:** 2026-12-30
**Track:** Software / Data / CS (daily engineering project)
**Author:** Pratyush Kumar (2nd-year BTech ECE, DTU)

## Objective

Build a small but honest in-memory database/index engine in pure
Python (stdlib only) to understand database internals from the inside:
typed tables with primary keys, secondary indexes implemented from
scratch, a query planner that chooses index vs full scan and can
explain itself, compound predicates, transactions with rollback, and
JSON persistence — with tests and benchmarks that report only what was
actually measured.

## Design

- **Storage** (`table.py`): rows in a dict keyed by primary key.
  Columns are typed (`int`/`float`/`str`/`bool`, optional nullable);
  values are validated on insert/update and in predicates. Bool is
  rejected for int columns; int is coerced for float columns.
  Duplicate PK, type mismatch, missing table/column/row each raise a
  specific `EngineError` subclass.
- **Indexes** (`indexes.py`): `HashIndex` (value → set of PKs,
  equality, avg O(1)) and `SortedIndex` (blocked sorted list of
  `(value, pk)` entries, block size 64 with split-on-overflow —
  effectively the leaf level of a B+ tree; supports equality and
  range). NULLs are not indexed. Every insert/update/delete maintains
  all indexes; only changed indexed columns are touched on update.
- **Predicates** (`predicate.py`): `Eq`, `Gt/Gte/Lt/Lte`, `Between`,
  composable `And`/`Or` via `&`/`|`.
- **Planner** (`planner.py`): cost estimates — PK equality 1, index
  equality rows/distinct, range a flat 10% selectivity guess. An index
  is refused when its estimate is ≥ 50% of the table (scan instead).
  AND drives from its cheapest indexable part and filters the rest;
  OR uses index union only if every branch is indexable. Candidates
  are always re-checked against the full predicate, so estimates
  affect speed, never correctness. `explain()` prints strategy,
  estimated rows, and the reason.
- **Transactions** (`database.py`): snapshot (deep copy) on begin,
  rollback restores tables and indexes together; context-manager form
  rolls back on exception. Nesting is rejected.
- **Persistence**: versioned JSON (schema + rows), indexes rebuilt on
  load, save via temp file + `os.replace`.
- **Config/logging** (`config.py`): `EngineConfig` for sorted block
  size, scan threshold, log level; `mini_index` logger.
- **CLI/demo** (`cli.py`, `examples/demo.py`): demo printing real
  EXPLAIN output and a rollback demonstration, plus a small REPL.

## Complexity analysis

n = rows, k = rows returned, b = block size (64), i = indexes/table.

| Operation | Cost |
|---|---|
| PK lookup | O(1) avg |
| Insert, no indexes | O(1) avg |
| Insert/update/delete with indexes | O(i·b) worst (sorted-index block shift) |
| Hash equality query | O(1 + k) avg (+ O(k log k) PK sort of results) |
| Sorted equality/range query | O(n/b + k) — block-skip scan; B-tree directory would give O(log n + k) |
| Full scan | O(n) |
| Transaction begin | O(total rows) deep copy — known weak spot vs undo log |
| Save/load | O(n); load rebuilds indexes |
| Memory | O(n·(1+i)) — one index entry per non-null row per index |

Trade-offs: indexes trade write speed and memory for read speed;
low-cardinality indexes (e.g. boolean) don't pay, and the planner
refuses them. The blocked sorted index trades a true B-tree's
O(log n) search for much simpler insert/delete; at this scale the
block shift (≤128 entries) is cheap.

## Tests — actual results

`PYTHONPATH=src python3 -m unittest discover -s tests` on
2026-12-30, Python 3.12.3:

```
Ran 51 tests in 0.032s
OK
```

Coverage: CRUD and error cases (duplicate PK, type mismatch incl.
bool-as-int, missing table/column/row, bad schema, PK-change
rejection), both indexes directly (duplicates, exclusive bounds,
block splits, randomised insert/delete consistency, entries stay
sorted), planner choices (PK lookup, hash, sorted range, scan for
low-cardinality and unindexed predicates, EXPLAIN content), index
consistency after update/delete, AND/OR including OR with an
unindexed branch, transactions (commit, rollback of rows+indexes+
created tables, nested rejection), persistence round-trip, index
rebuild on load, NULL round-trip, corrupt/wrong-version/missing file.
One test initially failed because it asserted the planner would use a
hash index on a 10-row/2-branch table; the planner correctly preferred
a scan there, so the test was fixed to assert the rebuilt index
objects directly.

## Benchmarks — actual results

`benchmarks/benchmark.py 20000`, 2026-12-30, Python 3.12.3, this
machine, best-of-repeats, 20,000 generated rows (8 branches,
10 cities, cgpa uniform 5.0–10.0). Indexed and unindexed engines are
asserted to return identical results before timing.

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

Interpretation: wide queries (~10% of table) gain only ~2× because
result materialisation dominates; a selective range (~2%) gains
~9.6×. Writes pay: inserts are 2.32× slower with three indexes.
Caveats: single machine, best-of-repeats, in-memory only, synthetic
uniform data — ratios are the signal, not absolute milliseconds.

## Limitations

No SQL, joins, aggregation, ORDER BY/LIMIT, or NOT predicate.
Single-process, no concurrency/locking. Snapshot transactions are
O(database) to begin. Range selectivity is a flat 10% guess (no
histograms). Sorted-index directory search is O(blocks), not
O(log n). Whole-database JSON persistence, no WAL/crash recovery.
Primary keys are immutable in place.

## Next steps

Real B-tree with internal nodes; histogram-based selectivity;
EXPLAIN ANALYZE (estimated vs actual); undo-log transactions;
composite indexes; a tiny SQL-ish parser on top of the predicate API.
