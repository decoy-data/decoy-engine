"""One job per strategy on each route, and a record of every keyed call a job makes."""

from __future__ import annotations

import hmac
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import _derive, _positional_prf, _purpose
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

MASK_ROOT = THROWAWAY_KEY_PROVIDER.mask_key()
ROUTE_KWARGS: dict[str, dict[str, Any]] = {
    "full_frame": {
        "execution_mode": "full_frame",
        "auto_chunk": False,
        "tuning": RunTuning(unified_slice=False),
    },
    "sequential": {"execution_mode": "sequential"},
    "chunked": {"auto_chunk": True, "chunk_size_rows": 2, "auto_chunk_threshold_rows": 1},
    "out_of_core": {"execution_mode": "out_of_core"},
}


def end_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """`hash` alone on the mask root: the set once every strategy has its own root."""
    monkeypatch.setattr(_purpose, "ROOT_STRATEGIES", frozenset({"hash"}))


def build_config(folder: Path, tables: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """`tables` maps a name to (pyarrow table, column configs)."""
    sources, targets, columns = {}, {}, []
    for name, (table, cols) in tables.items():
        path = folder / f"{name}.parquet"
        pq.write_table(table, path)
        sources[name] = {"type": "file", "format": "parquet", "path": str(path)}
        targets[name] = {
            "type": "file",
            "format": "parquet",
            "path": str(folder / f"{name}.out.parquet"),
        }
        columns.append({"name": name, "columns": cols})
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": targets,
        "tables": columns,
        **extra,
    }


def with_an_edge(tables: dict[str, Any], kwargs: dict[str, Any]) -> None:
    """The sequential and out-of-core routes need a foreign key: a passthrough one beside the job."""
    if kwargs.get("execution_mode") not in ("sequential", "out_of_core"):
        return
    if "relationships" in kwargs:
        return
    keys = pa.table({"k": ["1", "2"]})
    for name in ("edge_parent", "edge_child"):
        tables[name] = (keys, [{"name": "k", "strategy": "passthrough"}])
    kwargs["relationships"] = [
        {
            "parent": {"table": "edge_parent", "columns": ["k"]},
            "children": [{"table": "edge_child", "columns": ["k"]}],
            "orphan_policy": "preserve",
            "namespace": "edge",
        }
    ]


def run(folder: Path, tables: dict[str, Any], **kwargs: Any) -> Any:
    tables = dict(tables)
    with_an_edge(tables, kwargs)
    extra = {key: kwargs.pop(key) for key in ("relationships", "namespaces") if key in kwargs}
    config = PipelineConfig.model_validate(build_config(folder, tables, **extra)).model_dump()
    kwargs.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    return run_pipeline(
        config,
        sources={name: table for name, (table, _) in tables.items()},
        engine_version="key-purposes",
        **kwargs,
    )


@dataclass
class KeyedCalls:
    """Every `derive` frame keyed from the mask root, and what the mask root itself keys."""

    frames: list[tuple[str, bytes]] = field(
        default_factory=list
    )  # (namespace, source), from the mask root
    root_frames: list[tuple[str, bytes]] = field(default_factory=list)
    root_direct: list[bytes] = field(default_factory=list)
    direct: list[bytes] = field(default_factory=list)  # HMACs keyed by a strategy root itself
    root_positional: list[str] = field(default_factory=list)
    positional_keys: list[bytes] = field(default_factory=list)
    root_labels: list[str] = field(default_factory=list)  # strategy roots made from the mask root


def _split_frame(frame: bytes) -> tuple[str, bytes]:
    ns_len = int.from_bytes(frame[1:5], "big")
    namespace = frame[5 : 5 + ns_len].decode("utf-8")
    start = 5 + ns_len
    src_len = int.from_bytes(frame[start : start + 4], "big")
    return namespace, frame[start + 4 : start + 4 + src_len]


@contextmanager
def recording(monkeypatch: pytest.MonkeyPatch, root: bytes = MASK_ROOT) -> Iterator[KeyedCalls]:
    """Record the calls of the Python reference: the companion is hidden, so no kernel derives
    out of sight."""
    calls = KeyedCalls()
    derived_keys: set[bytes] = set()
    secret: set[bytes] = {root}  # the mask root and every key or digest derived from it
    strategy_roots: set[bytes] = set()
    root_keys: set[bytes] = set()
    real_hkdf, real_prf_hkdf, real_new = _derive.hkdf_sha256, _positional_prf.hkdf_sha256, hmac.new
    real_root_hkdf = _purpose.hkdf_sha256

    def root_hkdf(*, ikm: bytes, salt: bytes, info: bytes, length: int) -> bytes:
        if ikm == root:
            assert salt == _purpose.STRATEGY_ROOT_SALT
            calls.root_labels.append(info.decode("ascii"))
        out = real_root_hkdf(ikm=ikm, salt=salt, info=info, length=length)
        strategy_roots.add(out)
        secret.add(out)
        return out

    def hkdf(*, ikm: bytes, salt: bytes, info: bytes, length: int) -> bytes:
        out = real_hkdf(ikm=ikm, salt=salt, info=info, length=length)
        if ikm in secret:
            derived_keys.add(out)
        if ikm == root:
            root_keys.add(out)
        return out

    def prf_hkdf(*, ikm: bytes, salt: bytes, info: bytes, length: int) -> bytes:
        calls.positional_keys.append(ikm)
        if ikm == root:
            calls.root_positional.append(info[4:].decode("utf-8"))
        return real_prf_hkdf(ikm=ikm, salt=salt, info=info, length=length)

    class Mac:
        """An HMAC whose message is read at `digest`, so `copy` + `update` chains are seen."""

        def __init__(self, inner: Any, key: bytes, message: bytes) -> None:
            self._inner, self._key, self._message = inner, key, message

        def update(self, more: bytes) -> None:
            self._inner.update(more)
            self._message += bytes(more)

        def copy(self) -> Mac:
            return Mac(self._inner.copy(), self._key, self._message)

        def _note(self) -> None:
            if self._key in derived_keys:
                calls.frames.append(_split_frame(self._message))
                if self._key in root_keys:
                    calls.root_frames.append(_split_frame(self._message))
            elif self._key == root:
                calls.root_direct.append(self._message)
            elif self._key in strategy_roots:
                calls.direct.append(self._message)

        def digest(self) -> bytes:
            self._note()
            out = bytes(self._inner.digest())
            if self._key in derived_keys or self._key in strategy_roots:
                secret.add(out)  # a subkey (tokenize) keys its own frames
            return out

        def hexdigest(self) -> str:
            self._note()
            return str(self._inner.hexdigest())

    def new(key: bytes, msg: bytes | None = None, digestmod: Any = "") -> Mac:
        return Mac(real_new(key, msg, digestmod), bytes(key), bytes(msg or b""))

    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)
    monkeypatch.setattr(_derive, "hkdf_sha256", hkdf)
    monkeypatch.setattr(_positional_prf, "hkdf_sha256", prf_hkdf)
    monkeypatch.setattr(_purpose, "hkdf_sha256", root_hkdf)
    monkeypatch.setattr(hmac, "new", new)
    yield calls
    monkeypatch.undo()


def table_of(**columns: list[Any]) -> pa.Table:
    return pa.table(columns)
