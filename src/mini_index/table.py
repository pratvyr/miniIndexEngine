"""Typed table storage.

Rows live in a dict keyed by primary key, so point lookup by PK is
average O(1). Secondary indexes map column values back to PKs; every
insert/update/delete maintains them in the same breath, which is the
whole point (and the whole cost) of having indexes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from .errors import (
    ColumnNotFoundError,
    DuplicatePrimaryKeyError,
    EngineError,
    RowNotFoundError,
    SchemaError,
    TypeMismatchError,
)
from .indexes import make_index

# Column type name -> Python types accepted. bool is checked before int
# because bool is a subclass of int in Python and True is not a CGPA.
_TYPE_CHECKS = {
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: (isinstance(v, (int, float)) and not isinstance(v, bool)),
    "str": lambda v: isinstance(v, str),
    "bool": lambda v: isinstance(v, bool),
}


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # "int" | "float" | "str" | "bool"
    nullable: bool = False

    def __post_init__(self) -> None:
        if self.type not in _TYPE_CHECKS:
            raise SchemaError(
                f"column {self.name!r}: unknown type {self.type!r} "
                f"(expected one of {sorted(_TYPE_CHECKS)})"
            )

    def check(self, value: Any) -> Any:
        """Validate one value, returning the stored form (int -> float)."""
        if value is None:
            if self.nullable:
                return None
            raise TypeMismatchError(f"column {self.name!r} is not nullable")
        if not _TYPE_CHECKS[self.type](value):
            raise TypeMismatchError(
                f"column {self.name!r} expects {self.type}, got "
                f"{type(value).__name__} ({value!r})"
            )
        return float(value) if self.type == "float" else value


class Table:
    def __init__(
        self,
        name: str,
        columns: list[Column],
        primary_key: str,
        block_size: int = 64,
    ) -> None:
        if not columns:
            raise SchemaError(f"table {name!r} needs at least one column")
        names = [c.name for c in columns]
        if len(set(names)) != len(names):
            raise SchemaError(f"table {name!r} has duplicate column names")
        if primary_key not in names:
            raise SchemaError(f"primary key {primary_key!r} is not a column of {name!r}")
        self.name = name
        self.columns: dict[str, Column] = {c.name: c for c in columns}
        self.primary_key = primary_key
        self.block_size = block_size
        self.rows: dict[Any, dict] = {}
        self.indexes: dict[str, Any] = {}  # column -> HashIndex | SortedIndex

    # -- schema helpers ----------------------------------------------------
    def column(self, name: str) -> Column:
        try:
            return self.columns[name]
        except KeyError:
            raise ColumnNotFoundError(
                f"table {self.name!r} has no column {name!r} "
                f"(columns: {', '.join(self.columns)})"
            ) from None

    def create_index(self, column: str, kind: str = "hash") -> None:
        self.column(column)
        if column == self.primary_key:
            raise SchemaError("primary key is already indexed by the row dict")
        if column in self.indexes:
            raise SchemaError(f"column {column!r} already has an index")
        index = make_index(kind, column, block_size=self.block_size)
        for pk, row in self.rows.items():
            if row[column] is not None:
                index.add(row[column], pk)
        self.indexes[column] = index

    def drop_index(self, column: str) -> None:
        if column not in self.indexes:
            raise SchemaError(f"column {column!r} has no index to drop")
        del self.indexes[column]

    # -- validation ---------------------------------------------------------
    def _validate_row(self, row: dict, *, partial: bool = False) -> dict:
        unknown = set(row) - set(self.columns)
        if unknown:
            raise ColumnNotFoundError(
                f"table {self.name!r} has no column(s): {', '.join(sorted(unknown))}"
            )
        clean: dict[str, Any] = {}
        for name, col in self.columns.items():
            if name in row:
                clean[name] = col.check(row[name])
            elif not partial:
                if name == self.primary_key or not col.nullable:
                    raise TypeMismatchError(f"missing value for column {name!r}")
                clean[name] = None
        return clean

    def check_predicate_value(self, column: str, value: Any) -> None:
        """Reject e.g. Eq('cgpa', 'high') before the planner runs."""
        col = self.column(column)
        if value is not None and not _TYPE_CHECKS[col.type](value):
            raise TypeMismatchError(
                f"predicate on {column!r} expects {col.type}, got "
                f"{type(value).__name__} ({value!r})"
            )

    # -- CRUD ----------------------------------------------------------------
    def insert(self, row: dict) -> Any:
        clean = self._validate_row(row)
        pk = clean[self.primary_key]
        if pk in self.rows:
            raise DuplicatePrimaryKeyError(
                f"table {self.name!r} already has a row with {self.primary_key}={pk!r}"
            )
        self.rows[pk] = clean
        for column, index in self.indexes.items():
            if clean[column] is not None:
                index.add(clean[column], pk)
        return pk

    def get(self, pk: Any) -> Optional[dict]:
        row = self.rows.get(pk)
        return dict(row) if row is not None else None

    def update(self, pk: Any, changes: dict) -> dict:
        if pk not in self.rows:
            raise RowNotFoundError(f"table {self.name!r} has no row with {self.primary_key}={pk!r}")
        if self.primary_key in changes and changes[self.primary_key] != pk:
            raise EngineError("changing a primary key is not supported; delete + insert instead")
        clean = self._validate_row(
            {k: v for k, v in changes.items() if k != self.primary_key}, partial=True
        )
        old = self.rows[pk]
        new = {**old, **clean}
        for column, index in self.indexes.items():
            if old[column] != new[column]:
                if old[column] is not None:
                    index.remove(old[column], pk)
                if new[column] is not None:
                    index.add(new[column], pk)
        self.rows[pk] = new
        return dict(new)

    def delete(self, pk: Any) -> dict:
        if pk not in self.rows:
            raise RowNotFoundError(f"table {self.name!r} has no row with {self.primary_key}={pk!r}")
        row = self.rows.pop(pk)
        for column, index in self.indexes.items():
            if row[column] is not None:
                index.remove(row[column], pk)
        return dict(row)

    def __len__(self) -> int:
        return len(self.rows)

    # -- (de)serialisation ---------------------------------------------------
    def schema_dict(self) -> dict:
        return {
            "name": self.name,
            "primary_key": self.primary_key,
            "columns": [
                {"name": c.name, "type": c.type, "nullable": c.nullable}
                for c in self.columns.values()
            ],
            "indexes": {col: idx.kind for col, idx in self.indexes.items()},
        }

    @classmethod
    def from_schema_dict(cls, data: dict, block_size: int = 64) -> "Table":
        columns = [Column(c["name"], c["type"], c.get("nullable", False)) for c in data["columns"]]
        table = cls(data["name"], columns, data["primary_key"], block_size=block_size)
        for column, kind in data.get("indexes", {}).items():
            table.create_index(column, kind)
        return table
