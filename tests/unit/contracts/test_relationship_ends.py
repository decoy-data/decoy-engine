"""The one walk over the ends of the declared relationships."""

from __future__ import annotations

from types import SimpleNamespace

from decoy_engine.contracts.relationship_ends import relationship_ends

_LINKS = [
    {
        "parent": {"table": "orders", "columns": ["region", "id"]},
        "children": [
            {"table": "lines", "columns": ["region", "order_id"]},
            {"table": "orders", "columns": ["region", "replaces"]},
        ],
    },
    {
        "parent": {"table": "orders", "columns": ["region", "id"]},
        "children": [{"table": "notes", "columns": ["region", "order_id"]}],
    },
]
_ENDS = [
    ("orders", "region"),
    ("orders", "id"),
    ("lines", "region"),
    ("lines", "order_id"),
    ("orders", "region"),
    ("orders", "replaces"),
    ("orders", "region"),
    ("orders", "id"),
    ("notes", "region"),
    ("notes", "order_id"),
]


def test_composite_repeated_and_self_referencing_ends_come_in_declared_order() -> None:
    assert list(relationship_ends(_LINKS)) == _ENDS


def test_model_objects_give_the_same_ends_as_mappings() -> None:
    def obj(end: dict[str, object]) -> SimpleNamespace:
        return SimpleNamespace(**end)

    links = [
        SimpleNamespace(parent=obj(x["parent"]), children=tuple(map(obj, x["children"])))
        for x in _LINKS
    ]
    assert list(relationship_ends(links)) == _ENDS
