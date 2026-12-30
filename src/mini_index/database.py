"""Database: a named collection of tables + transactions + persistence.

Transactions use a snapshot (deep copy of all table state on BEGIN).
That is O(database size) to start, which a real engine would never do --
it would use an undo log / WAL -- but it is trivially correct, and the
README says so. Rollback = throw the working state away and put the
snapshot back, indexes included.
"""

from __future__ import annotations

import copy
import json
import os
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from .config import EngineConfig, get_logger
from .errors import (
    PersistenceError,
    TableExistsError,
    TableNotFoundError,
    TransactionError,
)
from .planner import Plan, Planner, candidate_pks
from .predicate import And, Between, Eq, Or, Predicate, _Compare, columns_used
from .table import Column, Table

FORMAT_VERSION = 1


class Database:
    def __init__(self, config: Optional[EngineConfig] = None) -> None:
        self.config = config or EngineConfig()
        self.log = get_logger(self.config)
        self.tables: dict[str, Table] = {}
        self.planner = Planner(scan_threshold=self.config.scan_threshold)
        self._snapshot: Optional[dict[str, Table]] = None

    # -- tables -------------------------------------------------------------
    def create_table(
        self,
        name: str,
        columns: list[tuple],
        primary_key: str,
        indexes: Optional[dict[str, str]] = None,
    ) -> Table:
        """columns: [("id", "int"), ("name", "str"), ("note", "str", True)]
        where the optional third item marks the column nullable.
        indexes: {"branch": "hash", "cgpa": "sorted"}"""
        if name in self.tables:
            raise TableExistsError(f"table {name!r} already exists")
        cols = [Column(c[0], c[1], c[2] if len(c) > 2 else False) for c in columns]
        table = Table(name, cols, primary_key, block_size=self.config.sorted_block_size)
        for column, kind in (indexes or {}).items():
            table.create_index(column, kind)
        self.tables[name] = table
        self.log.info("created table %s", name)
        return table

    def drop_table(self, name: str) -> None:
        self.table(name)
        del self.tables[name]

    def table(self, name: str) -> Table:
        try:
            return self.tables[name]
        except KeyError:
            raise TableNotFoundError(
                f"no table {name!r} (tables: {', '.join(self.tables) or 'none'})"
            ) from None

    def table_names(self) -> list[str]:
        return sorted(self.tables)

    # -- row operations (thin wrappers so callers need one object) ----------
    def insert(self, table: str, row: dict) -> Any:
        return self.table(table).insert(row)

    def update(self, table: str, pk: Any, changes: dict) -> dict:
        return self.table(table).update(pk, changes)

    def delete(self, table: str, pk: Any) -> dict:
        return self.table(table).delete(pk)

    def get(self, table: str, pk: Any) -> Optional[dict]:
        return self.table(table).get(pk)

    # -- queries --------------------------------------------------------------
    def _validate_predicate(self, table: Table, pred: Predicate) -> None:
        for column in columns_used(pred):
            table.column(column)  # raises ColumnNotFoundError
        if isinstance(pred, (And, Or)):
            for part in pred.parts:
                self._validate_predicate(table, part)
        elif isinstance(pred, Between):
            table.check_predicate_value(pred.column, pred.low)
            table.check_predicate_value(pred.column, pred.high)
        elif isinstance(pred, (Eq, _Compare)):
            table.check_predicate_value(pred.column, pred.value)

    def explain(self, table: str, predicate: Optional[Predicate] = None) -> str:
        tbl = self.table(table)
        if predicate is not None:
            self._validate_predicate(tbl, predicate)
        return self.planner.plan(tbl, predicate).explain()

    def plan(self, table: str, predicate: Optional[Predicate] = None) -> Plan:
        tbl = self.table(table)
        if predicate is not None:
            self._validate_predicate(tbl, predicate)
        return self.planner.plan(tbl, predicate)

    def query(
        self, table: str, predicate: Optional[Predicate] = None
    ) -> list[dict]:
        """Rows matching ``predicate``, sorted by primary key.

        Deterministic PK order is a deliberate choice: index order would
        differ per access path, which makes tests (and debugging) flaky.
        """
        tbl = self.table(table)
        if predicate is not None:
            self._validate_predicate(tbl, predicate)
        plan = self.planner.plan(tbl, predicate)
        pks = candidate_pks(tbl, plan, predicate)
        if pks is None:
            rows = list(tbl.rows.values())
        else:
            rows = [tbl.rows[pk] for pk in pks if pk in tbl.rows]
        if predicate is not None:
            rows = [r for r in rows if predicate.matches(r)]
        rows.sort(key=lambda r: r[tbl.primary_key])
        self.log.debug("query on %s via %s -> %d rows", table, plan.strategy, len(rows))
        return [dict(r) for r in rows]

    def count(self, table: str, predicate: Optional[Predicate] = None) -> int:
        return len(self.query(table, predicate))

    # -- transactions -----------------------------------------------------------
    @property
    def in_transaction(self) -> bool:
        return self._snapshot is not None

    def begin(self) -> None:
        if self.in_transaction:
            raise TransactionError("already in a transaction (nesting is not supported)")
        self._snapshot = copy.deepcopy(self.tables)
        self.log.info("transaction started (snapshot of %d table(s))", len(self.tables))

    def commit(self) -> None:
        if not self.in_transaction:
            raise TransactionError("no transaction to commit")
        self._snapshot = None
        self.log.info("transaction committed")

    def rollback(self) -> None:
        if not self.in_transaction:
            raise TransactionError("no transaction to roll back")
        self.tables = self._snapshot  # type: ignore[assignment]
        self._snapshot = None
        self.log.info("transaction rolled back")

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        """with db.transaction(): ...  -- rolls back on any exception."""
        self.begin()
        try:
            yield self
        except BaseException:
            self.rollback()
            raise
        else:
            self.commit()

    # -- persistence --------------------------------------------------------------
    def save(self, path: str) -> None:
        """Write schema + rows as JSON. Indexes are rebuilt on load --
        storing them would just be storing the same data twice."""
        payload = {
            "format_version": FORMAT_VERSION,
            "tables": [
                {
                    **tbl.schema_dict(),
                    "rows": [tbl.rows[pk] for pk in sorted(tbl.rows)],
                }
                for tbl in self.tables.values()
            ],
        }
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)  # atomic-ish: never leave a half-written db
        self.log.info("saved %d table(s) to %s", len(self.tables), path)

    @classmethod
    def load(cls, path: str, config: Optional[EngineConfig] = None) -> "Database":
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
        except FileNotFoundError:
            raise PersistenceError(f"no database file at {path!r}") from None
        except json.JSONDecodeError as exc:
            raise PersistenceError(f"{path!r} is not valid JSON: {exc}") from None
        if payload.get("format_version") != FORMAT_VERSION:
            raise PersistenceError(
                f"unsupported format_version {payload.get('format_version')!r} "
                f"(expected {FORMAT_VERSION})"
            )
        db = cls(config=config)
        for table_data in payload.get("tables", []):
            rows = table_data.pop("rows", [])
            table = Table.from_schema_dict(table_data, block_size=db.config.sorted_block_size)
            db.tables[table.name] = table
            for row in rows:
                table.insert(row)  # re-validates types, rebuilds indexes
        db.log.info("loaded %d table(s) from %s", len(db.tables), path)
        return db
