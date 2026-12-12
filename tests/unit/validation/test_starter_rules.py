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
    assert line["msg"].startswith("area client, file 0")
    assert line["loc"][:2] == ("client", 0)
    assert "keys.yaml" not in str(line)
    if code == "entry_invalid" or "select" in str(line["loc"]):
        assert "rule 0" in line["msg"]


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
    assert "file 1, rule 0" in line["msg"]
    assert line["loc"] == ("client", 1, "rules", 0, "id")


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
    assert {line["loc"][1] for line in lines} == {0, 1, 2}


# Each case plants a marker where a file author chooses text; none may reach a message or a
# location, in `str(exc)` or in any structured `loc`.
_ID = "9988776655"
_NAME = "acct-5521-keys.yaml"
_SEL = "acct_sel_77"
_LEAKS = [
    ("all-digit rule id", _doc(_rule(_ID, strategy="nope")), _ID),
    (
        "all-digit rule id twice",
        _doc(_rule(_ID, strategy="hash"), _rule(_ID, strategy="hash")),
        _ID,
    ),
    (
        "int provider_config key",
        _doc(_rule("r", strategy="faker", provider="person_email", provider_config={4471: 1})),
        "4471",
    ),
    (
        "int ner key",
        _doc(_rule("r", strategy="text_mask", provider_config={"ner": {4472: 1}})),
        "4472",
    ),
    (
        "string provider_config key",
        _doc(_rule("r", strategy="faker", provider="person_email", provider_config={MARKER: 1})),
        MARKER,
    ),
    ("top-level unknown key", {**_doc(), MARKER: 1}, MARKER),
    ("rule unknown key", _doc({**_rule("r", strategy="hash"), MARKER: 1}), MARKER),
    ("selector unknown key", _doc(_rule("r", select={_SEL: "x"}, strategy="hash")), _SEL),
    ("selector value", _doc(_rule("r", select={"classification": _SEL}, strategy="hash")), _SEL),
    ("selector tag value", _doc(_rule("r", select={"tag": _SEL}, strategy="hash")), _SEL),
    ("over-long column", _doc(_rule("r", select={"column": MARKER * 40}, strategy="hash")), MARKER),
    ("strategy name", _doc(_rule("r", strategy=MARKER)), MARKER),
    ("why text", _doc({**_rule("r", strategy="hash"), "why": MARKER, MARKER: 1}), MARKER),
    (
        "namespace value",
        _doc(_rule("r", strategy="hash", namespace="decoy-set-namespace-" + MARKER)),
        MARKER,
    ),
    ("kind value", {"kind": MARKER, "rules": []}, MARKER),
]


@pytest.mark.parametrize(("label", "document", "marker"), _LEAKS, ids=[x[0] for x in _LEAKS])
def test_nothing_the_author_chose_reaches_a_message_or_a_location(label, document, marker) -> None:
    with pytest.raises(ValidationError) as caught:
        parse_rule_set("client", [(_NAME, document)])
    assert marker not in str(caught.value), label
    assert _NAME not in str(caught.value)
    for line in caught.value.errors():
        assert marker not in repr(line["loc"]) and marker not in line["msg"], label
        assert _NAME not in repr(line["loc"])


def test_a_location_keeps_only_fixed_names_and_list_positions() -> None:
    document = _doc(
        _rule("r", strategy="faker", provider="person_email", provider_config={4471: 1})
    )
    (line,) = _problems("client", (_NAME, document))
    assert line["loc"] == ("client", 0, "rules", 0, "provider_config", "<key>", "<key>")


def test_a_name_that_is_a_field_elsewhere_is_still_a_key_here() -> None:
    root = _problems("client", (_NAME, {**_doc(), "provider": 1}))
    assert [line["loc"] for line in root] == [("client", 0, "<key>")]
    rule_key = _doc({**_rule("r", strategy="hash"), "column": 1, "table": 2})
    config_key = _doc(
        _rule(
            "r",
            strategy="faker",
            provider="person_email",
            provider_config={"column": 1, "provider": 2, "ner": {"table": 3}},
        )
    )
    locs = [line["loc"] for line in _problems("client", (_NAME, rule_key))]
    assert locs == [("client", 0, "rules", 0, "<key>")] * 2
    for document in (rule_key, config_key):
        for line in _problems("client", (_NAME, document)):
            for name in ("column", "table", "provider'"):
                assert name not in repr(line["loc"]), name
    assert "provider" not in str(_problems("client", (_NAME, {**_doc(), "provider": 1})))


def test_an_unknown_root_key_gives_one_public_error_whatever_its_spelling() -> None:
    seen = []
    for key in ("select", "provider", "rules_x", "kind_", "column"):
        (line,) = _problems("client", (_NAME, {**_doc(), key: 1}))
        seen.append((line["type"], line["msg"], line["loc"]))
    assert len(set(seen)) == 1
    assert seen[0][0] == "policy_block_invalid"
    assert seen[0][2] == ("client", 0, "<key>")


def test_the_rule_file_model_is_strict() -> None:
    for bad in ({"rules": []}, {"kind": "decoy-rules/v2", "rules": []}, {"kind": KIND}):
        assert _problems("client", ("a.yaml", bad))[0]["type"] == "policy_block_invalid"
    for extra in ({"prohibit": []}, {"default": {"strategy": "hash"}}):
        assert _problems("client", ("a.yaml", {**_doc(), **extra}))
    ok = [_rule(f"r{i}", {"column": f"c{i}"}, strategy="hash") for i in range(200)]
    assert len(parse_rule_set("client", [("a.yaml", _doc(*ok))]).rules) == 200


def test_the_three_scan_selector_keys_are_accepted() -> None:
    selects = [{"table": "orders"}, {"column": "*_id"}, {"classification": "email"}]
    rules = [_rule(f"r{i}", s, strategy="hash") for i, s in enumerate(selects)]
    assert len(parse_rule_set("client", [("a.yaml", _doc(*rules))]).rules) == 3


def test_a_bad_area_or_file_name_is_a_code_error() -> None:
    with pytest.raises(ValueError, match="printable"):
        parse_rule_set("client", [("bad\nname.yaml", _doc())])
    for area in ("", "team", "Client"):
        with pytest.raises(ValueError, match="area must be"):
            parse_rule_set(area, [])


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
