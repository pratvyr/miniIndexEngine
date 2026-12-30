"""Secondary indexes, written from scratch (stdlib only).

Two flavours, because they answer different questions:

* HashIndex   -- equality only, average O(1) lookup.
* SortedIndex -- equality *and* range queries. It is a blocked sorted
  list: entries ``(key, primary_key)`` live in sorted blocks of roughly
  ``block_size`` entries, with a directory of each block's first entry.
  That is basically the leaf level of a B+ tree without the internal
  nodes -- insert/delete shift at most one block instead of the whole
  array, and a range scan walks only the blocks that overlap the range.
  A real B-tree would make the directory search O(log n) instead of
  O(number of blocks) for the skip check; at student-project scale the
  blocked version is simpler to get right and easy to reason about.

Composite ``(key, pk)`` entries mean duplicate column values are fine:
the primary key breaks ties and makes every entry unique.
"""

from __future__ import annotations

import bisect
from collections import Counter
from typing import Any, Hashable, Iterable

from .errors import EngineError

Pk = Hashable


class HashIndex:
    """key -> set of primary keys."""

    kind = "hash"

    def __init__(self, column: str) -> None:
        self.column = column
        self._buckets: dict[Any, set[Pk]] = {}
        self._size = 0

    def add(self, key: Any, pk: Pk) -> None:
        bucket = self._buckets.setdefault(key, set())
        if pk not in bucket:
            bucket.add(pk)
            self._size += 1

    def remove(self, key: Any, pk: Pk) -> None:
        bucket = self._buckets.get(key)
        if bucket is None or pk not in bucket:
            raise EngineError(f"hash index on {self.column!r} has no entry ({key!r}, {pk!r})")
        bucket.discard(pk)
        self._size -= 1
        if not bucket:
            del self._buckets[key]

    def lookup(self, key: Any) -> list[Pk]:
        return list(self._buckets.get(key, ()))

    def range(self, low: Any, high: Any, low_inc: bool = True, high_inc: bool = True) -> list[Pk]:
        raise EngineError(f"hash index on {self.column!r} cannot answer range queries")

    @property
    def distinct(self) -> int:
        return len(self._buckets)

    def __len__(self) -> int:
        return self._size

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"HashIndex({self.column!r}, entries={self._size}, distinct={self.distinct})"


class SortedIndex:
    """Blocked sorted list of (key, pk) entries. Supports ranges."""

    kind = "sorted"

    def __init__(self, column: str, block_size: int = 64) -> None:
        self.column = column
        self.block_size = block_size
        self._blocks: list[list[tuple[Any, Pk]]] = []
        self._starts: list[tuple[Any, Pk]] = []  # first entry of each block
        self._counts: Counter = Counter()
        self._size = 0

    # -- internal helpers -------------------------------------------------
    def _block_for(self, entry: tuple[Any, Pk]) -> int:
        """Index of the block that should contain ``entry``."""
        if not self._blocks:
            return -1
        idx = bisect.bisect_right(self._starts, entry) - 1
        return max(idx, 0)

    def _split(self, idx: int) -> None:
        block = self._blocks[idx]
        mid = len(block) // 2
        right = block[mid:]
        del block[mid:]
        self._blocks.insert(idx + 1, right)
        self._starts[idx] = block[0]
        self._starts.insert(idx + 1, right[0])

    # -- public API --------------------------------------------------------
    def add(self, key: Any, pk: Pk) -> None:
        entry = (key, pk)
        if not self._blocks:
            self._blocks.append([entry])
            self._starts.append(entry)
        else:
            idx = self._block_for(entry)
            block = self._blocks[idx]
            pos = bisect.bisect_left(block, entry)
            if pos < len(block) and block[pos] == entry:
                raise EngineError(f"sorted index on {self.column!r} already has {entry!r}")
            block.insert(pos, entry)
            self._starts[idx] = block[0]
            if len(block) > 2 * self.block_size:
                self._split(idx)
        self._counts[key] += 1
        self._size += 1

    def remove(self, key: Any, pk: Pk) -> None:
        entry = (key, pk)
        idx = self._block_for(entry)
        if idx < 0:
            raise EngineError(f"sorted index on {self.column!r} is empty")
        block = self._blocks[idx]
        pos = bisect.bisect_left(block, entry)
        if pos >= len(block) or block[pos] != entry:
            raise EngineError(f"sorted index on {self.column!r} has no entry {entry!r}")
        del block[pos]
        if block:
            self._starts[idx] = block[0]
        else:
            del self._blocks[idx]
            del self._starts[idx]
        self._counts[key] -= 1
        if self._counts[key] == 0:
            del self._counts[key]
        self._size -= 1

    def lookup(self, key: Any) -> list[Pk]:
        return self.range(key, key, True, True)

    def range(
        self,
        low: Any = None,
        high: Any = None,
        low_inc: bool = True,
        high_inc: bool = True,
    ) -> list[Pk]:
        """Primary keys whose key is in [low, high] (bounds optional).

        Walks blocks in order, skipping blocks entirely outside the
        range, and bisects inside the boundary blocks.
        """
        out: list[Pk] = []
        for block in self._blocks:
            first_key, last_key = block[0][0], block[-1][0]
            if high is not None and (first_key > high or (first_key == high and not high_inc)):
                break  # blocks are sorted: nothing later can match
            if low is not None and (last_key < low or (last_key == low and not low_inc)):
                continue
            start = 0
            if low is not None:
                # (low, -inf) sentinel: pks are int/str, so probe by key
                # with a manual bisect on keys only.
                keys = [k for k, _ in block]
                start = bisect.bisect_left(keys, low) if low_inc else bisect.bisect_right(keys, low)
            for key, pk in block[start:]:
                if high is not None and (key > high or (key == high and not high_inc)):
                    break
                out.append(pk)
        return out

    @property
    def distinct(self) -> int:
        return len(self._counts)

    @property
    def block_count(self) -> int:
        return len(self._blocks)

    def entries(self) -> Iterable[tuple[Any, Pk]]:
        for block in self._blocks:
            yield from block

    def __len__(self) -> int:
        return self._size

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"SortedIndex({self.column!r}, entries={self._size}, "
            f"distinct={self.distinct}, blocks={self.block_count})"
        )


def make_index(kind: str, column: str, block_size: int = 64):
    if kind == "hash":
        return HashIndex(column)
    if kind == "sorted":
        return SortedIndex(column, block_size=block_size)
    raise EngineError(f"unknown index kind {kind!r} (expected 'hash' or 'sorted')")
