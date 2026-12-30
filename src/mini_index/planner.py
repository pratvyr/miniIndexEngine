"""Query planner: pick an access path, and be able to explain it.

Cost model (deliberately simple, like a first databases course):
  * full scan            cost = number of rows
  * PK equality          cost = 1
  * index equality       estimated rows = rows / distinct values
  * index range          estimated rows = 10% of rows (a guess; a real
                         engine keeps histograms for this)
An index is only used when its estimate is below ``scan_threshold``
of the table -- past that, walking the index plus fetching rows costs
more than just scanning. AND picks its cheapest indexable child and
filters the rest; OR uses index union only if *every* branch is
indexable, otherwise it scans (one unindexed branch ruins the union).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .predicate import And, Between, Eq, Or, Predicate, _Compare
from .table import Table

RANGE_SELECTIVITY = 0.10


@dataclass
class Plan:
    strategy: str  # pk_lookup | hash_index | sorted_index | index_union | full_scan
    table: str
    predicate: Optional[Predicate]
    estimated_rows: float
    total_rows: int
    index_column: Optional[str] = None
    detail: str = ""
    children: list["Plan"] = field(default_factory=list)

    def explain(self) -> str:
        lines = [
            f"Table: {self.table} ({self.total_rows} rows)",
            f"Predicate: {self.predicate!r}" if self.predicate else "Predicate: (none)",
            f"Strategy: {self.strategy}"
            + (f" on column {self.index_column!r}" if self.index_column else ""),
            f"Estimated rows touched: {self.estimated_rows:.1f}",
        ]
        if self.detail:
            lines.append(f"Why: {self.detail}")
        for child in self.children:
            lines.append("  branch:")
            lines.extend("    " + line for line in child.explain().splitlines())
        return "\n".join(lines)


class Planner:
    def __init__(self, scan_threshold: float = 0.5) -> None:
        self.scan_threshold = scan_threshold

    def plan(self, table: Table, predicate: Optional[Predicate]) -> Plan:
        n = len(table)
        if predicate is None:
            return Plan("full_scan", table.name, None, float(n), n,
                        detail="no predicate, every row is wanted")
        plan = self._plan_pred(table, predicate)
        if plan is None:
            return Plan("full_scan", table.name, predicate, float(n), n,
                        detail="no usable index for this predicate")
        return plan

    def _worth_it(self, table: Table, estimated: float) -> bool:
        return estimated < self.scan_threshold * max(len(table), 1)

    def _plan_pred(self, table: Table, pred: Predicate) -> Optional[Plan]:
        n = len(table)
        if isinstance(pred, Eq):
            if pred.column == table.primary_key:
                return Plan("pk_lookup", table.name, pred, 1.0, n,
                            index_column=pred.column,
                            detail="equality on primary key is a dict lookup")
            index = table.indexes.get(pred.column)
            if index is None or pred.value is None:
                return None
            est = n / max(index.distinct, 1)
            if not self._worth_it(table, est):
                return Plan("full_scan", table.name, pred, float(n), n,
                            detail=f"index on {pred.column!r} has only {index.distinct} "
                                   f"distinct value(s); est. {est:.1f} rows is not "
                                   f"better than scanning")
            return Plan(f"{index.kind}_index", table.name, pred, est, n,
                        index_column=pred.column,
                        detail=f"equality on indexed column; {index.distinct} distinct values")
        if isinstance(pred, (_Compare, Between)):
            index = table.indexes.get(pred.column)
            if index is None or index.kind != "sorted":
                return None
            est = RANGE_SELECTIVITY * n
            if not self._worth_it(table, est):
                return None
            return Plan("sorted_index", table.name, pred, est, n,
                        index_column=pred.column,
                        detail="range on sorted index (selectivity guessed at 10%)")
        if isinstance(pred, And):
            candidates = [p for p in (self._plan_pred(table, part) for part in pred.parts)
                          if p is not None and p.strategy != "full_scan"]
            if not candidates:
                return None
            best = min(candidates, key=lambda p: p.estimated_rows)
            return Plan(best.strategy, table.name, pred, best.estimated_rows, n,
                        index_column=best.index_column,
                        detail=f"AND: cheapest indexable part drives, rest are filters "
                               f"({best.detail})",
                        children=[best])
        if isinstance(pred, Or):
            branches = [self._plan_pred(table, part) for part in pred.parts]
            if any(b is None or b.strategy == "full_scan" for b in branches):
                return None
            est = sum(b.estimated_rows for b in branches if b is not None)
            if not self._worth_it(table, est):
                return None
            return Plan("index_union", table.name, pred, est, n,
                        detail="OR: every branch is indexable, union the PK sets",
                        children=[b for b in branches if b is not None])
        return None


def candidate_pks(table: Table, plan: Plan, predicate: Optional[Predicate]) -> Optional[list[Any]]:
    """PKs the access path produces, or None meaning 'scan everything'.

    Callers still filter by the full predicate afterwards -- the index
    narrows the search, it does not get the final say. That keeps AND /
    OR semantics correct even if an estimate was optimistic.
    """
    if predicate is None or plan.strategy == "full_scan":
        return None
    if plan.strategy == "index_union":
        seen: dict[Any, None] = {}
        for child in plan.children:
            for pk in candidate_pks(table, child, child.predicate) or []:
                seen.setdefault(pk, None)
        return list(seen)
    if isinstance(predicate, And):
        driver = plan.children[0]
        return candidate_pks(table, driver, driver.predicate)
    # Leaf strategies from here on.
    if plan.strategy == "pk_lookup":
        assert isinstance(predicate, Eq)
        return [predicate.value] if predicate.value in table.rows else []
    index = table.indexes[plan.index_column]  # type: ignore[index]
    if isinstance(predicate, Eq):
        return index.lookup(predicate.value)
    if isinstance(predicate, Between):
        return index.range(predicate.low, predicate.high, True, True)
    if isinstance(predicate, _Compare):
        if predicate.op == ">":
            return index.range(predicate.value, None, low_inc=False)
        if predicate.op == ">=":
            return index.range(predicate.value, None, low_inc=True)
        if predicate.op == "<":
            return index.range(None, predicate.value, high_inc=False)
        return index.range(None, predicate.value, high_inc=True)
    return None
