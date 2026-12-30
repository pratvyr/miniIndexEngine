"""Query predicates: small immutable objects that can test a row.

    Eq("branch", "ECE") & Gt("cgpa", 8.0)
    Eq("city", "Delhi") | Eq("city", "Noida")
    Between("age", 18, 25)

``&`` builds And, ``|`` builds Or. The planner inspects the same objects
to decide whether an index can answer (part of) the query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Union


@dataclass(frozen=True)
class Eq:
    column: str
    value: Any

    def matches(self, row: dict) -> bool:
        return row.get(self.column) == self.value

    def __and__(self, other: "Predicate") -> "And":
        return And((self, other))

    def __or__(self, other: "Predicate") -> "Or":
        return Or((self, other))

    def __repr__(self) -> str:
        return f"{self.column} = {self.value!r}"


@dataclass(frozen=True)
class _Compare:
    column: str
    value: Any
    op: str = "?"

    def matches(self, row: dict) -> bool:
        cell = row.get(self.column)
        if cell is None:
            return False
        try:
            if self.op == ">":
                return cell > self.value
            if self.op == ">=":
                return cell >= self.value
            if self.op == "<":
                return cell < self.value
            return cell <= self.value
        except TypeError:
            return False

    def __and__(self, other: "Predicate") -> "And":
        return And((self, other))

    def __or__(self, other: "Predicate") -> "Or":
        return Or((self, other))

    def __repr__(self) -> str:
        return f"{self.column} {self.op} {self.value!r}"


def Gt(column: str, value: Any) -> _Compare:
    return _Compare(column, value, ">")


def Gte(column: str, value: Any) -> _Compare:
    return _Compare(column, value, ">=")


def Lt(column: str, value: Any) -> _Compare:
    return _Compare(column, value, "<")


def Lte(column: str, value: Any) -> _Compare:
    return _Compare(column, value, "<=")


@dataclass(frozen=True)
class Between:
    column: str
    low: Any
    high: Any

    def matches(self, row: dict) -> bool:
        cell = row.get(self.column)
        return cell is not None and self.low <= cell <= self.high

    def __and__(self, other: "Predicate") -> "And":
        return And((self, other))

    def __or__(self, other: "Predicate") -> "Or":
        return Or((self, other))

    def __repr__(self) -> str:
        return f"{self.column} BETWEEN {self.low!r} AND {self.high!r}"


@dataclass(frozen=True)
class And:
    parts: tuple

    def matches(self, row: dict) -> bool:
        return all(p.matches(row) for p in self.parts)

    def __and__(self, other: "Predicate") -> "And":
        return And(self.parts + (other,))

    def __or__(self, other: "Predicate") -> "Or":
        return Or((self, other))

    def __repr__(self) -> str:
        return "(" + " AND ".join(repr(p) for p in self.parts) + ")"


@dataclass(frozen=True)
class Or:
    parts: tuple

    def matches(self, row: dict) -> bool:
        return any(p.matches(row) for p in self.parts)

    def __and__(self, other: "Predicate") -> "And":
        return And((self, other))

    def __or__(self, other: "Predicate") -> "Or":
        return Or(self.parts + (other,))

    def __repr__(self) -> str:
        return "(" + " OR ".join(repr(p) for p in self.parts) + ")"


Predicate = Union[Eq, _Compare, Between, And, Or]
Leaf = Union[Eq, _Compare, Between]


def columns_used(pred: Predicate) -> set[str]:
    if isinstance(pred, (And, Or)):
        used: set[str] = set()
        for part in pred.parts:
            used |= columns_used(part)
        return used
    return {pred.column}
