"""INIT-RULES E1: `parse_rule_set` checks a rule file against the review's entry writer.

IR-E11 (each bad rule is refused with its area and id), IR-E12 (a rule round-trips every catalog
strategy and option) and IR-E19 (one id may name a rule in two areas).
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_core import ValidationError

from decoy_engine import strategy_catalog
from decoy_engine.config.policy import ColumnDecision, PrecedenceLevel
from decoy_engine.validation.starter_review import column_entry
from decoy_engine.validation.starter_rules import RuleSet, parse_rule_set

KIND = "decoy-rules/v1"
MARKER = "CANARY-ir-e1-5d2c"


def _doc(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": KIND, "rules": list(rules)}


def _rule(rule_id: str = "bad", select: dict[str, Any] | None = None, **decision: Any):
    return {"id": rule_id, "select": select or {"column": "x"}, **decision}


def _problems(area: str, *files: tuple[str, Any]) -> list[dict[str, Any]]:
    with pytest.raises(ValidationError) as caught:
        parse_rule_set(area, list(files))
    return list(caught.value.errors())


# -- IR-E11 --------------------------------------------------------------------------------------

BAD_RULES = [
    ("unknown strategy", _rule(strategy="nope"), "entry_invalid"),
    ("strategy not offered", _rule(strategy="formula"), "entry_invalid"),
    (
        "unknown option",
        _rule(strategy="faker", provider="person_email", provider_config={"bogus": 1}),
        "entry_invalid",
    ),
    ("unknown column member", _rule(strategy="hash", deterministic=True), "entry_invalid"),
    (
        "wrong option type",
        _rule(strategy="truncate", provider_config={"length": "3"}),
        "entry_invalid",
    ),
    ("missing required option", _rule(strategy="date_shift"), "entry_invalid"),
    ("missing required provider", _rule(strategy="faker"), "entry_invalid"),
    (
        "reserved namespace",
        _rule(strategy="hash", namespace="decoy-set-namespace-x"),
        "entry_invalid",
    ),
    ("tag key", _rule(select={"tag": "pii"}, strategy="hash"), "policy_selector_invalid"),
    (
        "logical_type key",
        _rule(select={"logical_type": "integer"}, strategy="hash"),
        "policy_selector_invalid",
    ),
    ("role key", _rule(select={"role": "parent_key"}, strategy="hash"), "policy_selector_invalid"),
    (
        "unknown classification",
        _rule(select={"classification": "nope"}, strategy="hash"),
        "policy_unknown_classification",
    ),
    ("prohibit key", {**_rule(strategy="hash"), "prohibit": []}, "policy_block_invalid"),
    ("bad id", _rule(rule_id="Bad Id", strategy="hash"), "policy_block_invalid"),
]


@pytest.mark.parametrize(("label", "rule", "code"), BAD_RULES, ids=[b[0] for b in BAD_RULES])
def test_each_bad_rule_is_refused_with_its_area(label: str, rule: dict[str, Any], code: str):
    (line,) = _problems("client", ("keys.yaml", _doc(rule)))
    assert line["type"] == code, label
    assert "area client" in line["msg"]
    assert "file keys.yaml" in line["msg"]
    assert line["loc"][:2] == ("client", "keys.yaml")
    if rule["id"] == "bad":
        assert "rule bad" in line["msg"]


def test_a_wrong_kind_a_missing_list_and_a_non_mapping_are_refused() -> None:
    for document in ({"kind": "decoy-rules/v2", "rules": []}, {"rules": []}, ["not", "a map"]):
        (line,) = _problems("global", ("a.yaml", document))[:1]
        assert line["type"] == "policy_block_invalid"
        assert "area global" in line["msg"]


def test_over_two_hundred_rules_are_refused() -> None:
    rules = [_rule(f"r{i}", {"column": f"c{i}"}, strategy="hash") for i in range(201)]
    (line,) = _problems("client", ("big.yaml", _doc(*rules)))
    assert line["type"] == "policy_block_invalid"


def test_an_id_used_twice_in_one_area_is_refused_across_files() -> None:
    good = _rule("ids", {"column": "*_id"}, strategy="hash")
    other = _rule("ids", {"column": "id"}, strategy="hash")
    (line,) = _problems("client", ("a.yaml", _doc(good)), ("b.yaml", _doc(other)))
    assert line["type"] == "policy_block_invalid"
    assert "rule ids" in line["msg"]
    assert "file b.yaml" in line["msg"]
    assert line["loc"] == ("client", "b.yaml", "rules", 0, "id")


def test_every_problem_of_an_area_is_reported_together() -> None:
    files = [
        ("a.yaml", _doc(_rule("one", strategy="nope"))),
        ("b.yaml", _doc(_rule("two", select={"tag": "t"}, strategy="hash"))),
        ("c.yaml", {"kind": "wrong", "rules": []}),
    ]
    lines = _problems("client", *files)
    assert sorted(line["type"] for line in lines) == [
        "entry_invalid",
        "policy_block_invalid",
        "policy_selector_invalid",
    ]
    assert {line["loc"][1] for line in lines} == {"a.yaml", "b.yaml", "c.yaml"}


def test_a_key_the_file_chose_and_a_value_are_not_in_the_refusal() -> None:
    schema = _doc(
        _rule("one", strategy="hash", **{MARKER: 1}),
        {**_rule("four", strategy="hash"), "why": MARKER, MARKER: MARKER},
    )
    catalog = _doc(
        _rule(
            "two",
            strategy="faker",
            provider="person_email",
            provider_config={MARKER: MARKER, "ner": {MARKER: MARKER}},
        ),
        _rule("three", strategy=MARKER),
    )
    lines = _problems("client", ("schema.yaml", schema), ("catalog.yaml", catalog))
    assert len(lines) == 4
    assert MARKER not in repr(lines)
    assert MARKER not in str(lines)


def test_a_bad_area_or_file_name_is_a_code_error() -> None:
    with pytest.raises(ValueError, match="printable"):
        parse_rule_set("client", [("bad\nname.yaml", _doc())])
    with pytest.raises(ValueError, match="printable"):
        parse_rule_set("", [])


# -- the parsed set --------------------------------------------------------------------------


def test_a_good_set_keeps_file_order_and_levels() -> None:
    first = _doc(
        _rule("ids", {"column": "*_id"}, strategy="hash", namespace="ids"),
        _rule("exact", {"table": "orders", "column": "customer_id"}, strategy="hash"),
    )
    second = _doc(
        _rule(
            "mail",
            {"classification": "email"},
            strategy="faker",
            provider="person_email",
            deterministic=True,
        )
    )
    ruleset = parse_rule_set("client", [("a.yaml", first), ("b.yaml", second)])
    assert isinstance(ruleset, RuleSet)
    assert ruleset.area == "client"
    assert [f.name for f in ruleset.files] == ["a.yaml", "b.yaml"]
    assert [r.id for r in ruleset.rules] == ["ids", "exact", "mail"]
    assert dict(ruleset.levels) == {
        "ids": PrecedenceLevel.SCOPED_PATTERN,
        "exact": PrecedenceLevel.EXACT_FIELD,
        "mail": PrecedenceLevel.EXACT_OBJECT_OR_CLASSIFICATION,
    }


def test_an_empty_file_and_no_files_are_valid() -> None:
    assert parse_rule_set("client", [("empty.yaml", _doc())]).rules == ()
    assert parse_rule_set("global", []).files == ()


# -- IR-E19 --------------------------------------------------------------------------------------


def test_same_id_in_two_areas_loads() -> None:
    rule = _rule("ids", {"column": "*_id"}, strategy="hash", namespace="ids")
    client = parse_rule_set("client", [("keys.yaml", _doc(rule))])
    shared = parse_rule_set("global", [("keys.yaml", _doc(rule))])
    assert [r.id for r in client.rules] == [r.id for r in shared.rules] == ["ids"]


# -- IR-E12 --------------------------------------------------------------------------------------

OFFERED = [info for info in strategy_catalog() if info.offer_in_wizard]


def _rule_of(info: Any, options: dict[str, Any], namespace: str | None) -> dict[str, Any]:
    """The rule file entry that says `options`, written from the catalog `location` of each."""
    rule: dict[str, Any] = {"id": "r", "select": {"column": "x"}, "strategy": info.name}
    by_name = {o.name: o for o in info.options}
    config: dict[str, Any] = {}
    for name, value in options.items():
        value = list(value) if isinstance(value, tuple) else value
        location = by_name[name].location
        if location == "column":
            rule[name] = value
        elif location == "provider_config":
            config[name] = value
        else:
            config.setdefault("ner", {})[name.removeprefix("ner_")] = value
    if config:
        rule["provider_config"] = config
    if namespace is not None:
        rule["namespace"] = namespace
    return rule


def _decision_of(entry: dict[str, Any]) -> ColumnDecision:
    return ColumnDecision.model_validate(
        {k: entry[k] for k in ColumnDecision.model_fields if k in entry}, strict=False
    )


@pytest.mark.parametrize("namespace", [None, "ids"])
@pytest.mark.parametrize("info", OFFERED, ids=[i.name for i in OFFERED])
def test_a_rule_round_trips_the_catalog(info: Any, namespace: str | None) -> None:
    options = dict(info.example_options)
    for chosen in (options, {n: v for n, v in options.items() if _required(info, n)}):
        rule = _rule_of(info, chosen, namespace)
        ruleset = parse_rule_set("client", [("keys.yaml", _doc(rule))])
        entry = column_entry(info.name, "x", options=chosen, namespace=namespace)
        want = _decision_of(entry)
        got = ruleset.rules[0].decision()
        assert got.model_copy(update={"namespace": want.namespace}) == want
        assert got.namespace == namespace


def _required(info: Any, name: str) -> bool:
    return next(o for o in info.options if o.name == name).required


def test_the_ner_options_of_the_text_strategies_round_trip() -> None:
    for info in (i for i in OFFERED if i.name in ("text_mask", "text_redact")):
        ner = {"model": "m", "entities": list(info.example_options["ner_entities"])}
        rule = {
            "id": "r",
            "select": {"column": "note"},
            "strategy": info.name,
            "provider_config": {"ner": ner},
        }
        ruleset = parse_rule_set("client", [("t.yaml", _doc(rule))])
        entry = column_entry(
            info.name, "note", options={"ner_model": "m", "ner_entities": ner["entities"]}
        )
        assert ruleset.rules[0].provider_config == entry["provider_config"]
        assert entry["provider_config"]["ner"] == ner


def test_a_hash_and_a_faker_rule_with_no_namespace_load() -> None:
    rules = [
        _rule("h", {"column": "*_id"}, strategy="hash"),
        _rule("f", {"column": "mail"}, strategy="faker", provider="person_email"),
    ]
    ruleset = parse_rule_set("client", [("keys.yaml", _doc(*rules))])
    assert [r.namespace for r in ruleset.rules] == [None, None]


def test_an_entry_that_does_not_read_back_as_the_rule_is_refused(monkeypatch) -> None:
    from decoy_engine.validation import starter_rules

    real = starter_rules.column_entry

    def drifting(strategy, column, *, options=None, namespace=None):
        entry = real(strategy, column, options=options, namespace=namespace)
        return {**entry, "deterministic": True}

    monkeypatch.setattr(starter_rules, "column_entry", drifting)
    (line,) = _problems("client", ("keys.yaml", _doc(_rule("bad", strategy="hash"))))
    assert line["type"] == "entry_invalid"
    assert "does not read back" in line["msg"]
