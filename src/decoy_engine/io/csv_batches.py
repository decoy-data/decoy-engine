"""Rows of parsed CSV pieces regrouped into record batches of one size, every column text."""

from __future__ import annotations

from collections.abc import Iterator

import pyarrow as pa


class ExactBatches:
    """Rows in, batches of exactly `size` rows out; one empty batch when no row ever came."""

    def __init__(self, size: int, names: list[str]) -> None:
        self._size = size
        self._names = names
        self._pending: list[pa.RecordBatch] = []
        self._held = 0
        self.total = 0

    def add(self, rows: pa.Table) -> Iterator[pa.RecordBatch]:
        if not rows.num_rows:
            return
        self.total += rows.num_rows
        self._held += rows.num_rows
        self._pending.extend(rows.to_batches())
        while self._held >= self._size:
            yield self._take(self._size)

    def rest(self) -> Iterator[pa.RecordBatch]:
        if not self.total:
            empty = [pa.array([], pa.string()) for _ in self._names]
            yield pa.RecordBatch.from_arrays(empty, names=self._names)
        elif self._held:
            yield self._take(self._held)

    def _take(self, count: int) -> pa.RecordBatch:
        parts: list[pa.RecordBatch] = []
        missing = count
        while missing:
            head = self._pending[0]
            if head.num_rows <= missing:
                parts.append(self._pending.pop(0))
                missing -= head.num_rows
            else:
                parts.append(head.slice(0, missing))
                self._pending[0] = head.slice(missing)
                missing = 0
        self._held -= count
        arrays = [
            parts[0].column(i)
            if len(parts) == 1
            else pa.concat_arrays([p.column(i) for p in parts])
            for i in range(len(self._names))
        ]
        return pa.RecordBatch.from_arrays(arrays, names=self._names)
