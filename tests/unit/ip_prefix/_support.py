"""Cases shared by the `ip_prefix` plan tests."""

from __future__ import annotations

from typing import Any


class _Int(int):
    pass


V4, V6 = "keep_bits_v4", "keep_bits_v6"
GOOD = {V4: 16, V6: 48}

GOOD_OPTIONS: list[dict[str, int]] = [GOOD, {V4: 0, V6: 0}, {V4: 24, V6: 64}]

# (provider_config, the fault `keep_problem` names, the key `keep_problem_key` names)
BAD_OPTIONS: list[tuple[Any, str, str | None]] = [
    *[
        ({**GOOD, key: value}, "keep_invalid", key)
        for key in (V4, V6)
        for value in (None, True, False, 16.0, 24.0, "16", "24", -1, [16], {"a": 1}, _Int(16))
    ],
    ({**GOOD, V4: 25}, "keep_invalid", V4),
    ({**GOOD, V4: 32}, "keep_invalid", V4),
    ({**GOOD, V6: 65}, "keep_invalid", V6),
    ({**GOOD, V6: 128}, "keep_invalid", V6),
    ({V6: 48}, "keep_invalid", V4),
    ({V4: 16}, "keep_invalid", V6),
    ({}, "keep_invalid", V4),
    ({**GOOD, "extra": 1}, "option_unknown", None),
    ({"keep": 16}, "option_unknown", V4),
    (None, "keep_invalid", None),
    ("16", "keep_invalid", None),
    ([V4, V6], "keep_invalid", None),
]

KEEP = "plan.ip_prefix_keep_invalid"
OPTION = "plan.ip_prefix_option_unknown"
SETTING = "plan.ip_prefix_setting_unsupported"
NESTED = "plan.ip_prefix_unsupported_in_nested"
RELATIONSHIP = "plan.ip_prefix_relationship_key_unsupported"
NAMESPACE_REQUIRED = "plan.ip_prefix_requires_namespace"
CONTAINER = "plan.config_container_invalid"
CONTAINER_AT = "tables[0].columns[0].provider_config"
AT = "tables.users.columns.ip"
POLICIES = ("preserve", "warn", "remap", "fail")


def column(name: str = "ip", strategy: str = "ip_prefix", **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name, "strategy": strategy, "namespace": "ns"}
    if strategy == "ip_prefix":
        entry["provider_config"] = dict(GOOD)
    entry.update(extra)
    return entry


def job(*columns: dict[str, Any]) -> dict[str, Any]:
    """A config of one masked table `users`."""
    return {
        "sources": {"users": {"type": "file", "format": "csv", "path": "/dev/null"}},
        "tables": [{"name": "users", "columns": list(columns)}],
    }


def tables(relationships: list[tuple], **by_table: list[dict[str, Any]]) -> dict[str, Any]:
    """A config of several tables joined by `(parent, parent_cols, child, child_cols, policy)`."""
    return {
        "sources": {
            name: {"type": "file", "format": "csv", "path": "/dev/null"} for name in by_table
        },
        "tables": [{"name": name, "columns": cols} for name, cols in by_table.items()],
        "relationships": [
            {
                "parent": {"table": p, "columns": list(pc)},
                "children": [{"table": c, "columns": list(cc)}],
                "orphan_policy": policy,
            }
            for p, pc, c, cc, policy in relationships
        ],
    }


def pair(parent: dict[str, Any], child: dict[str, Any], policy: str) -> dict[str, Any]:
    return tables([("p", ["ip"], "c", ["ip"], policy)], p=[parent], c=[child])


Case = tuple[str, dict[str, Any], str, str]


def _keep_cases() -> list[Case]:
    cases = []
    for config, fault, key in BAD_OPTIONS:
        code = KEEP if fault == "keep_invalid" else OPTION
        named = fault == "keep_invalid" and key is not None
        path = f"{AT}.provider_config.{key}" if named else f"{AT}.provider_config"
        if config is not None and type(config) is not dict:
            code, path = CONTAINER, CONTAINER_AT  # the container rule reads the config first
        cases.append((f"option {config!r}", job(column(provider_config=config)), code, path))
    no_options = column()
    del no_options["provider_config"]
    cases.append(("no provider_config", job(no_options), KEEP, f"{AT}.provider_config"))
    return cases


def _setting_cases() -> list[Case]:
    values: dict[str, Any] = {
        "vault": True,
        "allow_collisions": True,
        "scale": 2.0,
        "pool_size": 10,
        "backend_type": "faker",
        "error_policy": "quarantine",
        "output_format": "%Y",
        "sentinel_to_null": ["x"],
        "when": "ip == 'x'",
    }
    cases = [
        (f"column {key}", job(column(**{key: value})), SETTING, f"{AT}.{key}")
        for key, value in values.items()
    ]
    unique = job(column(cardinality_mode="unique"))
    cases.append(("cardinality unique", unique, SETTING, f"{AT}.cardinality_mode"))
    cases.append(("unknown column key", job(column(later=1)), SETTING, f"{AT}.later"))
    return cases


def _namespace_cases() -> list[Case]:
    bare = column()
    del bare["namespace"]
    return [("no namespace", job(bare), NAMESPACE_REQUIRED, f"{AT}.namespace")]


def _nested_cases() -> list[Case]:
    single = column(
        strategy="nested",
        provider_config={"target": "$.a", "strategy": "ip_prefix", "strategy_config": GOOD},
    )
    rules = column(
        strategy="nested",
        provider_config={
            "rules": [
                {"target": "$.a", "strategy": "redact"},
                {"target": "$.b", "strategy": "ip_prefix", "strategy_config": GOOD},
            ]
        },
    )
    return [
        ("nested single", job(single), NESTED, f"{AT}.provider_config.strategy"),
        ("nested rules", job(rules), NESTED, f"{AT}.provider_config.rules[1].strategy"),
    ]


def _relationship_cases() -> list[Case]:
    child_end, parent_end = "tables.c.columns.ip.strategy", "tables.p.columns.ip.strategy"
    from_parent = {"name": "ip", "strategy": "from_parent"}
    cases: list[Case] = []
    for policy in POLICIES:
        shapes = [
            ("both ends", column(), column(), child_end),
            ("child hash", column(), column(strategy="hash"), parent_end),
            ("child passthrough", column(), column(strategy="passthrough"), parent_end),
            ("child from_parent", column(), from_parent, parent_end),
            ("parent hash", column(strategy="hash"), column(), child_end),
        ]
        cases += [
            (f"{name}, {policy}", pair(parent, child, policy), RELATIONSHIP, at)
            for name, parent, child, at in shapes
        ]
    composite = tables(
        [("p", ["id", "ip"], "c", ["id", "ip"], "preserve")],
        p=[column("id", "hash"), column()],
        c=[column("id", "hash"), column(strategy="hash")],
    )
    cases.append(("composite second position", composite, RELATIONSHIP, parent_end))
    self_ref = tables(
        [("t", ["ip"], "t", ["gateway"], "preserve")],
        t=[column(), column("gateway", "from_parent")],
    )
    cases.append(("self reference", self_ref, RELATIONSHIP, "tables.t.columns.ip.strategy"))
    return cases


ACCEPTED_JOBS: list[tuple[str, dict[str, Any]]] = [
    ("16 and 48", job(column())),
    ("the longest prefixes", job(column(provider_config={V4: 24, V6: 64}))),
    ("nothing kept", job(column(provider_config={V4: 0, V6: 0}))),
    ("reuse and deterministic", job(column(cardinality_mode="reuse", deterministic=True))),
    (
        "defaults spelled out",
        job(
            column(
                cardinality_mode=None,
                deterministic=False,
                provider=None,
                scale=None,
                coherent_with=[],
                vault=False,
                allow_collisions=False,
                when=None,
            )
        ),
    ),
    (
        "payload of a parent and of a child",
        tables(
            [("p", ["id"], "c", ["id"], "remap")],
            p=[column("id", "hash"), column()],
            c=[column("id", "hash"), column()],
        ),
    ),
    ("no ip_prefix", pair(column(strategy="hash"), column(strategy="passthrough"), "remap")),
]

REFUSED_JOBS: list[Case] = [
    *_keep_cases(),
    *_setting_cases(),
    *_namespace_cases(),
    *_nested_cases(),
    *_relationship_cases(),
]
