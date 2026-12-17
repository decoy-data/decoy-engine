"""Frozen `sequential_hash` disposition entries, captured from the code BEFORE the fpe-key
slice (base 4f20e1c5) with the hash stand-in kernel. The FK-key generalization must leave a hash
key's scalar, REMAP and inherited entries identical in value, order and multiplicity.
"""

from __future__ import annotations

from typing import Any

BASELINE: dict[str, list[dict[str, Any]]] = {
    "chain-PRESERVE": [
        {"table": "A", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "B",
            "column": "k",
            "path": "fk_inherited",
            "parent": "A.k",
        },
        {
            "table": "C",
            "column": "k",
            "path": "fk_inherited",
            "parent": "B.k",
        },
    ],
    "chain-REMAP": [
        {"table": "A", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "A", "column": "k", "path": "fk_remap", "executed_backend": "rust_companion"},
        {"table": "B", "column": "k", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "B",
            "column": "k",
            "path": "fk_inherited",
            "parent": "A.k",
        },
        {
            "table": "C",
            "column": "k",
            "path": "fk_inherited",
            "parent": "B.k",
        },
    ],
    "diamond-PRESERVE": [
        {"table": "R", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "L", "column": "lid", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "M", "column": "mid", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "L",
            "column": "k",
            "path": "fk_inherited",
            "parent": "R.k",
        },
        {
            "table": "M",
            "column": "k",
            "path": "fk_inherited",
            "parent": "R.k",
        },
        {
            "table": "D",
            "column": "lk",
            "path": "fk_inherited",
            "parent": "L.lid",
        },
        {
            "table": "D",
            "column": "mk",
            "path": "fk_inherited",
            "parent": "M.mid",
        },
    ],
    "diamond-REMAP": [
        {"table": "R", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "L", "column": "lid", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "M", "column": "mid", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "R", "column": "k", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "L",
            "column": "k",
            "path": "fk_inherited",
            "parent": "R.k",
        },
        {
            "table": "M",
            "column": "k",
            "path": "fk_inherited",
            "parent": "R.k",
        },
        {
            "table": "D",
            "column": "lk",
            "path": "fk_inherited",
            "parent": "L.lid",
        },
        {
            "table": "D",
            "column": "mk",
            "path": "fk_inherited",
            "parent": "M.mid",
        },
    ],
    "multi-PRESERVE": [
        {"table": "P1", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P2", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "X",
            "column": "ref",
            "path": "fk_inherited",
            "parent": "P1.k",
        },
        {
            "table": "X",
            "column": "ref",
            "path": "fk_inherited",
            "parent": "P2.k",
        },
    ],
    "multi-REMAP": [
        {"table": "P1", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P2", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P1", "column": "k", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "X",
            "column": "ref",
            "path": "fk_inherited",
            "parent": "P1.k",
        },
        {
            "table": "X",
            "column": "ref",
            "path": "fk_inherited",
            "parent": "P2.k",
        },
    ],
    "selfref-PRESERVE": [
        {"table": "E", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "E",
            "column": "mgr",
            "path": "fk_inherited",
            "parent": "E.id",
        },
    ],
    "selfref-REMAP": [
        {"table": "E", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "E", "column": "id", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "E",
            "column": "mgr",
            "path": "fk_inherited",
            "parent": "E.id",
        },
    ],
    "junction-PRESERVE": [
        {"table": "A", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "B", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "J",
            "column": "a",
            "path": "fk_inherited",
            "parent": "A.id",
        },
        {
            "table": "J",
            "column": "b",
            "path": "fk_inherited",
            "parent": "B.id",
        },
    ],
    "junction-REMAP": [
        {"table": "A", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "B", "column": "id", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "A", "column": "id", "path": "fk_remap", "executed_backend": "rust_companion"},
        {"table": "B", "column": "id", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "J",
            "column": "a",
            "path": "fk_inherited",
            "parent": "A.id",
        },
        {
            "table": "J",
            "column": "b",
            "path": "fk_inherited",
            "parent": "B.id",
        },
    ],
    "composite-PRESERVE": [
        {"table": "P", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P", "column": "j", "path": "scalar", "executed_backend": "rust_companion"},
        {
            "table": "C",
            "column": "k",
            "path": "fk_inherited",
            "parent": "P.k",
        },
        {
            "table": "C",
            "column": "j",
            "path": "fk_inherited",
            "parent": "P.j",
        },
    ],
    "composite-REMAP": [
        {"table": "P", "column": "k", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P", "column": "j", "path": "scalar", "executed_backend": "rust_companion"},
        {"table": "P", "column": "k", "path": "fk_remap", "executed_backend": "rust_companion"},
        {"table": "P", "column": "j", "path": "fk_remap", "executed_backend": "rust_companion"},
        {
            "table": "C",
            "column": "k",
            "path": "fk_inherited",
            "parent": "P.k",
        },
        {
            "table": "C",
            "column": "j",
            "path": "fk_inherited",
            "parent": "P.j",
        },
    ],
}
