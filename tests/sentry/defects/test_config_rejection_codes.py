"""Config rejections carry a route decline code, never a free string (E14).

A config gate returns `ConfigRejection(reason, code)` or None. The reason is the legacy text a
route keeps in `reroute_reason`; the code is a `RouteDeclineCode` member, the only thing a decline
record may hold. Three walks keep it that way:

- every producer returns None, a `ConfigRejection`, or the result of another checked producer
  (a raw string or f-string return is red),
- no module under `src/` splits a rejection's text on a colon to recover its code, and
- every code a gate can produce is a registered `reasons.route` identity.

The two checksum producers return plain strings on purpose: every refusal they return starts
with `fpe_checksum_not_native`, and both consumers already name that member. They are listed in
`CHECKSUM_STRING_PRODUCERS`, which is registered in `scripts/dev/sentry_registry.toml` and may
only shrink.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution.native import _operator_config_rejections as rejections
from decoy_engine.execution.native._capabilities import classified_strategies
from decoy_engine.execution.native._categorical_prepared import (
    categorical_reason,
    prepare_categorical,
    prepare_positional_categorical,
)
from decoy_engine.execution.native._requirements import (
    hash_config_rejection,
    redact_config_rejection,
    requirements_for,
    truncate_config_rejection,
)
from decoy_engine.execution.native._route_decline_codes import (
    DATE_SHIFT_PROBLEM_CODES,
    TRUNCATE_PLAN_CODES,
    ConfigRejection,
    RouteDeclineCode,
)
from decoy_engine.transforms import date_shift as date_shift_module

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
C = RouteDeclineCode

# The ten config gates, the categorical preparation they share and the date_shift bound helper.
PRODUCERS: dict[str, tuple[str, ...]] = {
    "execution/native/_operator_config_rejections.py": (
        "categorical_config_rejection",
        "bucket_perturb_config_rejection",
        "date_shift_config_rejection",
        "_date_shift_bound_rejection",
        "date_shift_resident_decline",
        "group_key_config_rejection",
        "text_redact_config_rejection",
        "text_mask_config_rejection",
        "bucketize_config_rejection",
    ),
    "execution/native/_requirements.py": (
        "hash_config_rejection",
        "truncate_config_rejection",
        "redact_config_rejection",
    ),
    "execution/native/_categorical_prepared.py": (
        "prepare_categorical",
        "prepare_positional_categorical",
    ),
}
TYPED_GATES = (
    "categorical_config_rejection",
    "bucket_perturb_config_rejection",
    "date_shift_config_rejection",
    "group_key_config_rejection",
    "text_redact_config_rejection",
    "text_mask_config_rejection",
    "bucketize_config_rejection",
    "hash_config_rejection",
    "truncate_config_rejection",
    "redact_config_rejection",
)
# Producers that return a plain string by design (see the module docstring).
CHECKSUM_STRING_PRODUCERS: dict[str, str] = {
    "fpe_checksum_config_rejection": "every refusal starts with fpe_checksum_not_native",
    "fpe_checksum_rejection": "every refusal starts with fpe_checksum_not_native",
}
# A lookup that maps a fixed vocabulary to members.
_TABLES = frozenset({"TRUNCATE_PLAN_CODES", "DATE_SHIFT_PROBLEM_CODES"})
_MEMBER_PRODUCERS = frozenset({"prepare_categorical", "prepare_positional_categorical"})
_SPLITTERS = frozenset({"split", "rsplit", "partition", "rpartition"})


# --- the producer walk -------------------------------------------------------------------


def _aliases(tree: ast.Module) -> dict[str, set[str]]:
    """Local names bound to `RouteDeclineCode` and `ConfigRejection` by imports."""
    found: dict[str, set[str]] = {"enum": {"RouteDeclineCode"}, "rejection": {"ConfigRejection"}}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "RouteDeclineCode":
                    found["enum"].add(alias.asname or alias.name)
                if alias.name == "ConfigRejection":
                    found["rejection"].add(alias.asname or alias.name)
    return found


def _assignments(fn: ast.FunctionDef, name: str) -> list[ast.expr]:
    values: list[ast.expr] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                names = (
                    [e for e in target.elts if isinstance(e, ast.Name)]
                    if isinstance(target, ast.Tuple)
                    else [target]
                )
                if any(isinstance(t, ast.Name) and t.id == name for t in names):
                    values.append(node.value)
    return values


def _is_member(
    expr: ast.expr, fn: ast.FunctionDef, aliases: dict[str, set[str]], depth: int = 0
) -> bool:
    """Whether `expr` is an enum member, a checked table lookup or a name bound to one."""
    if isinstance(expr, ast.Attribute):
        return isinstance(expr.value, ast.Name) and expr.value.id in aliases["enum"]
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
        # The categorical preparation returns `(artifact, member)`; a name unpacked from it
        # holds the member or the artifact, and the artifact is never passed as a code.
        return expr.func.id in _MEMBER_PRODUCERS
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        owner = expr.func.value
        return isinstance(owner, ast.Name) and owner.id in _TABLES and expr.func.attr == "get"
    if isinstance(expr, ast.Name) and depth < 3:
        if expr.id in {a.arg for a in fn.args.args}:
            return True
        assigned = _assignments(fn, expr.id)
        return bool(assigned) and all(_is_member(v, fn, aliases, depth + 1) for v in assigned)
    return False


def _return_problem(
    expr: ast.expr | None,
    fn: ast.FunctionDef,
    aliases: dict[str, set[str]],
    checked: frozenset[str],
    depth: int = 0,
) -> str | None:
    if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
        return None
    if isinstance(expr, ast.Tuple):
        for element in expr.elts:
            problem = _return_problem(element, fn, aliases, checked, depth)
            if problem:
                return problem
        return None
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
        callee = expr.func.id
        if callee in aliases["rejection"]:
            code = (
                expr.args[1]
                if len(expr.args) > 1
                else next((k.value for k in expr.keywords if k.arg == "code"), None)
            )
            if code is None or not _is_member(code, fn, aliases):
                return "ConfigRejection without a member"
            return None
        if callee == "_reject":
            if not expr.args or not _is_member(expr.args[0], fn, aliases):
                return "_reject without a member"
            return None
        if callee in checked or callee == "PreparedCategorical":
            return None
    if _is_member(expr, fn, aliases):
        return None
    if isinstance(expr, ast.Name) and depth < 3:
        assigned = _assignments(fn, expr.id)
        if assigned and all(
            _return_problem(v, fn, aliases, checked, depth + 1) is None for v in assigned
        ):
            return None
    return f"returns {type(expr).__name__}"


def producer_problems(source: str, names: tuple[str, ...]) -> list[str]:
    tree = ast.parse(source)
    aliases = _aliases(tree)
    checked = frozenset(names)
    found = {
        n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in names
    }
    problems = [f"{name}: not found" for name in names if name not in found]
    for name, fn in found.items():
        for node in ast.walk(fn):
            if isinstance(node, ast.Return):
                problem = _return_problem(node.value, fn, aliases, checked)
                if problem:
                    problems.append(f"{name}:{node.lineno}: {problem}")
    return problems


@pytest.mark.parametrize("rel", sorted(PRODUCERS))
def test_every_producer_returns_a_member_or_none(rel: str) -> None:
    source = (SRC / rel).read_text(encoding="utf-8")
    assert producer_problems(source, PRODUCERS[rel]) == []


def test_typed_gates_are_annotated_with_the_typed_result() -> None:
    for rel, names in PRODUCERS.items():
        tree = ast.parse((SRC / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in TYPED_GATES:
                assert node.returns is not None
                assert "ConfigRejection" in ast.unparse(node.returns), node.name
        assert names


def test_checksum_string_producers_still_return_the_checksum_prefix() -> None:
    from decoy_engine.execution.native._operator_config_rejections import (
        fpe_checksum_config_rejection,
        fpe_checksum_rejection,
    )

    assert set(CHECKSUM_STRING_PRODUCERS) == {
        fpe_checksum_config_rejection.__name__,
        fpe_checksum_rejection.__name__,
    }
    assert fpe_checksum_rejection("c", "npi", "", context="key") == "fpe_checksum_not_native:c"
    assert str(fpe_checksum_config_rejection("c", {"checksum": "npi"}, context="key")).startswith(
        "fpe_checksum_not_native"
    )


# --- the split guard ---------------------------------------------------------------------


def _rejection_names(tree: ast.Module) -> set[str]:
    """Names that hold a rejection or its `.reason`, directly or through one assignment."""
    names = {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and "rejection" in n.id.lower()
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute):
            base = ast.unparse(node.value.value).lower()
            if node.value.attr == "reason" and ("rejection" in base or base in names):
                names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return names


def prefix_split_problems(source: str) -> list[str]:
    tree = ast.parse(source)
    names = _rejection_names(tree)
    found = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _SPLITTERS
        ):
            owner = node.func.value
            if isinstance(owner, ast.Attribute) and owner.attr == "reason":
                owner = owner.value
            if isinstance(owner, ast.Name) and owner.id in names:
                found.append(f"{node.lineno}: {ast.unparse(node)}")
    return found


def test_no_rejection_prefix_split_in_src() -> None:
    offences = {}
    for path in sorted(SRC.rglob("*.py")):
        problems = prefix_split_problems(path.read_text(encoding="utf-8"))
        if problems:
            offences[path.relative_to(SRC).as_posix()] = problems
    assert offences == {}


def test_the_when_verdict_split_is_a_green_control() -> None:
    path = SRC / "execution/native/_when_admission.py"
    source = path.read_text(encoding="utf-8")
    assert 'reason.split(":", 1)' in source
    assert prefix_split_problems(source) == []


# --- seeded bypasses: each must turn a walk red ------------------------------------------

_GOOD = """
from x import RouteDeclineCode as Decline, ConfigRejection
def gate(name):
    if name:
        return ConfigRejection(f"a:{name}", Decline.OTHER)
    return None
"""


def test_seeded_raw_fstring_return_is_red() -> None:
    bad = _GOOD.replace('return ConfigRejection(f"a:{name}", Decline.OTHER)', 'return f"a:{name}"')
    assert producer_problems(_GOOD, ("gate",)) == []
    assert producer_problems(bad, ("gate",))


def test_seeded_rejection_without_a_member_is_red() -> None:
    bad = _GOOD.replace("Decline.OTHER", '"other"')
    assert producer_problems(bad, ("gate",))


def test_seeded_prefix_split_in_the_bucket_adapter_is_red() -> None:
    bad = "def f(rejection):\n    return rejection.split(':', 1)[0]\n"
    projected = (
        "def f(rejection):\n    text = rejection.reason\n    return text.partition(':')[0]\n"
    )
    unrelated = "def f(line):\n    return line.split(':', 1)[0]\n"
    assert prefix_split_problems(bad)
    assert prefix_split_problems(projected)
    assert prefix_split_problems(unrelated) == []


# --- codes are registered and complete ---------------------------------------------------


def test_every_decline_code_is_a_registered_route_reason() -> None:
    for member in RouteDeclineCode:
        assert ("route", member.value) in reasons.REASONS, member.name


def test_truncate_table_matches_the_plan_codes_the_check_raises() -> None:
    raised = set()
    for config in ({}, {"length": 1, "keep": "x"}, {"length": 1, "mask_char": "ab"}):
        rejection = truncate_config_rejection("c", config)
        assert rejection is not None
        raised.add(rejection.reason.split(":", 1)[0])
        assert rejection.code is not C.OTHER
    assert raised == set(TRUNCATE_PLAN_CODES)
    for key, member in TRUNCATE_PLAN_CODES.items():
        assert ("plan", key) in reasons.REASONS
        assert member.value == key


def test_date_shift_tables_are_complete_and_exact() -> None:
    assert set(DATE_SHIFT_PROBLEM_CODES) == set(date_shift_module.WINDOW_PROBLEMS)
    for key, member in DATE_SHIFT_PROBLEM_CODES.items():
        assert member.value == f"date_shift_{key}"
    for key in date_shift_module.WINDOW_BOUND_KEYS:
        rejection = rejections.date_shift_config_rejection(
            "c", "t", None, namespace="ns", provider_config={"date_format": "%Y-%m-%d", key: 1.5}
        )
        assert rejection is not None
        assert rejection.reason == f"date_shift_{key}_not_int:c"
        assert rejection.code.value == f"date_shift_{key}_not_int"


def test_every_date_shift_problem_reaches_its_member(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, member in DATE_SHIFT_PROBLEM_CODES.items():
        monkeypatch.setattr(date_shift_module, "shift_window_problem", lambda _cfg, k=key: k)
        rejection = rejections.date_shift_config_rejection(
            "c", "t", None, namespace="ns", provider_config={"date_format": "%Y-%m-%d"}
        )
        assert rejection == ConfigRejection(f"date_shift_{key}:c", member)


def test_an_unknown_problem_word_fails_closed_to_other(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(date_shift_module, "shift_window_problem", lambda _cfg: "unheard_of")
    rejection = rejections.date_shift_config_rejection(
        "c", "t", None, namespace="ns", provider_config={"date_format": "%Y-%m-%d"}
    )
    assert rejection == ConfigRejection("date_shift_unheard_of:c", C.OTHER)


# --- behavior: legacy text unchanged, code per cause -------------------------------------

_STR_COLUMN = {"c": pa.table({"c": pa.array(["a"], pa.string())})}
_FLOAT_COLUMN = {"t": pa.table({"c": pa.array([1.5], pa.float64())})}
_NS = {"namespace": "ns"}
_DATES = {"date_format": "%Y-%m-%d"}


def _cat(name: str = "c", **overrides: Any) -> ConfigRejection | None:
    args: dict[str, Any] = {
        "deterministic": True,
        "namespace": "ns",
        "provider_config": {"categories": ["a", "b"]},
    }
    args.update(overrides)
    return rejections.categorical_config_rejection(name, **args)


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"deterministic": False}, C.CATEGORICAL_NOT_DETERMINISTIC),
        ({"namespace": None}, C.CATEGORICAL_REQUIRES_NAMESPACE),
        ({"provider_config": {"categories": []}}, C.CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST),
        ({"provider_config": {"categories": [1]}}, C.CATEGORICAL_CATEGORIES_NOT_ALL_STRING),
        (
            {"provider_config": {"categories": ["a", "b"], "weights": [1]}},
            C.CATEGORICAL_WEIGHTS_SHAPE,
        ),
        (
            {"provider_config": {"categories": ["a", "b"], "weights": ["x", "y"]}},
            C.CATEGORICAL_WEIGHTS_NOT_NUMERIC,
        ),
        (
            {"provider_config": {"categories": ["a", "b"], "weights": [-1, 2]}},
            C.CATEGORICAL_WEIGHTS_NEGATIVE,
        ),
        (
            {"provider_config": {"categories": ["a", "b"], "weights": [0, 0]}},
            C.CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF,
        ),
    ],
)
@pytest.mark.parametrize("name", ["c", "a:b"])
def test_categorical_reason_text_and_code(
    name: str, overrides: dict[str, Any], code: RouteDeclineCode
) -> None:
    rejection = _cat(name, **overrides)
    assert rejection == ConfigRejection(f"{code.value}:{name}", code)
    assert categorical_reason(code, name) == rejection.reason


def test_categorical_admitted_and_positional_codes() -> None:
    assert _cat() is None
    artifact, code = prepare_categorical(
        "c", deterministic=True, namespace="ns", provider_config={"categories": ["a"]}
    )
    assert artifact is not None and code is None
    _, positional = prepare_positional_categorical(
        "c", namespace="ns", provider_config={"categories": ["a"], "from_profile": True}
    )
    assert positional is C.CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE


@pytest.mark.parametrize(
    ("kwargs", "legacy", "code"),
    [
        (
            {"namespace": None},
            "bucket_perturb_requires_namespace:c",
            C.BUCKET_PERTURB_REQUIRES_NAMESPACE,
        ),
        (
            {**_NS, "provider_config": {"bucket": "year"}},
            "bucket_perturb_unsupported_bucket:c",
            C.BUCKET_PERTURB_UNSUPPORTED_BUCKET,
        ),
        (
            {**_NS, "provider_config": {}},
            "bucket_perturb_requires_date_format:c",
            C.BUCKET_PERTURB_REQUIRES_DATE_FORMAT,
        ),
        (
            {**_NS, "provider_config": {"date_format": "%Y %z"}},
            "bucket_perturb_timezone_directive:c",
            C.BUCKET_PERTURB_TIMEZONE_DIRECTIVE,
        ),
        (
            {**_NS, "provider_config": {"date_format": "mixed"}},
            "bucket_perturb_special_date_format:c",
            C.BUCKET_PERTURB_SPECIAL_DATE_FORMAT,
        ),
    ],
)
def test_bucket_perturb_reason_text_and_code(
    kwargs: dict[str, Any], legacy: str, code: RouteDeclineCode
) -> None:
    kwargs = {"namespace": None, "provider_config": {}, **kwargs}
    rejection = rejections.bucket_perturb_config_rejection("c", "t", None, **kwargs)
    assert rejection == ConfigRejection(legacy, code)


def test_bucket_perturb_and_date_shift_non_string_source_carry_the_type() -> None:
    rejection = rejections.bucket_perturb_config_rejection(
        "c", "t", None, namespace="ns", provider_config=_DATES, resident_sources=_FLOAT_COLUMN
    )
    assert rejection == ConfigRejection(
        "bucket_perturb_source_not_string:c:double", C.SOURCE_TYPE_NOT_STRING
    )
    rejection = rejections.date_shift_config_rejection(
        "c", "t", None, namespace="ns", provider_config=_DATES, resident_sources=_FLOAT_COLUMN
    )
    assert rejection == ConfigRejection(
        "date_shift_source_not_string:c:double", C.SOURCE_TYPE_NOT_STRING
    )


@pytest.mark.parametrize(
    ("config", "legacy", "code"),
    [
        ({}, "group_key_requires_group_by:c", C.GROUP_KEY_REQUIRES_GROUP_BY),
        (
            {"group_by": "k", "length": "8"},
            "group_key_length_not_int:c",
            C.GROUP_KEY_LENGTH_NOT_INT,
        ),
        (
            {"group_by": "k", "length": 7},
            "group_key_length_out_of_range:c",
            C.GROUP_KEY_LENGTH_OUT_OF_RANGE,
        ),
    ],
)
def test_group_key_reason_text_and_code(
    config: dict[str, Any], legacy: str, code: RouteDeclineCode
) -> None:
    rejection = rejections.group_key_config_rejection("c", "t", None, provider_config=config)
    assert rejection == ConfigRejection(legacy, code)


def test_group_key_sibling_type_carries_the_types() -> None:
    sources = {"t": pa.table({"k": pa.array([1.5], pa.float64()), "c": pa.array(["a"])})}
    rejection = rejections.group_key_config_rejection(
        "c", "t", None, provider_config={"group_by": "k"}, resident_sources=sources
    )
    assert rejection == ConfigRejection(
        "group_key_group_by_type_not_native:c:k:double", C.GROUP_KEY_SIBLING_TYPE_NOT_NATIVE
    )


@pytest.mark.parametrize(
    ("config", "legacy", "code"),
    [
        ({"ner": True}, "text_redact_ner_not_native:c", C.TEXT_REDACT_NER_NOT_NATIVE),
        ({"ner": {"model": "m"}}, "text_redact_ner_not_native:c", C.TEXT_REDACT_NER_NOT_NATIVE),
    ],
)
def test_text_redact_reason_text_and_code(
    config: dict[str, Any], legacy: str, code: RouteDeclineCode
) -> None:
    assert rejections.text_redact_config_rejection("c", config) == ConfigRejection(legacy, code)


@pytest.mark.parametrize(
    ("predicate", "config"),
    [
        (rejections.text_redact_config_rejection, {"token": 3}),
        (rejections.text_redact_config_rejection, {"detectors": "x"}),
        (rejections.text_redact_config_rejection, {"detectors": ["emial"]}),
        (rejections.text_redact_config_rejection, {"tokn": "x"}),
        (rejections.text_mask_config_rejection, {"ner": 1}),
        (rejections.text_mask_config_rejection, {"ner_model": "m"}),
    ],
)
def test_a_text_option_the_rule_refuses_raises_instead_of_choosing_a_route(
    predicate: Any, config: dict[str, Any]
) -> None:
    from decoy_engine.execution._errors import StrategyError

    with pytest.raises(StrategyError) as info:
        predicate("c", config)
    assert info.value.code == "text_option_invalid"


def test_text_mask_bucketize_hash_redact_and_truncate() -> None:
    assert rejections.text_mask_config_rejection("c", {"ner": True}) == ConfigRejection(
        "text_mask_ner_not_native:c", C.TEXT_MASK_NER_NOT_NATIVE
    )
    assert rejections.bucketize_config_rejection("c", {"declared_integer_output": True}) == (
        ConfigRejection("bucketize_declared_integer_output:c", C.BUCKETIZE_DECLARED_INTEGER_OUTPUT)
    )
    assert rejections.bucketize_config_rejection("c", {"width": 2**60}) in (
        None,
        ConfigRejection(
            "bucketize_integer_width_out_of_range:c", C.BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE
        ),
    )
    assert redact_config_rejection("c", {"redact_with": 3}) == ConfigRejection(
        "redact_with_not_string:c", C.REDACT_WITH_NOT_STRING
    )
    assert hash_config_rejection("c", "t", None, resident_sources=_FLOAT_COLUMN) == ConfigRejection(
        "hash_input_type_not_native:c:double", C.HASH_CONFIG_REJECTED
    )
    assert hash_config_rejection("c", "t", None, resident_sources={}) == ConfigRejection(
        "mixed_object_not_native:c", C.HASH_CONFIG_REJECTED
    )
    assert truncate_config_rejection("c", {}) == ConfigRejection(
        "truncate_length_invalid:c", C.TRUNCATE_LENGTH_INVALID
    )


# --- NodeRequirements.rejection ----------------------------------------------------------


def _node(strategy: str, kind: str = "scalar") -> Any:
    slice_ = SimpleNamespace(provider_config=(), namespace=None, deterministic=False)
    return SimpleNamespace(
        kind=kind, strategy=strategy, columns=("c",), table="t", plan_slice=slice_, provider=None
    )


@pytest.mark.parametrize("strategy", sorted(classified_strategies() - {"<composite>", "<group>"}))
def test_rejection_is_none_exactly_when_the_node_is_native(strategy: str) -> None:
    req = requirements_for(_node(strategy), plan=None, profile=None)
    assert (req.rejection is None) == (req.fallback_policy == "native"), strategy
    if req.rejection is not None:
        assert isinstance(req.rejection, RouteDeclineCode)


@pytest.mark.parametrize(("kind", "native"), [("composite", False), ("composite_fk_group", True)])
def test_rejection_for_the_node_kind_placeholders(kind: str, native: bool) -> None:
    req = requirements_for(_node("x", kind), plan=None, profile=None)
    assert (req.rejection is None) is native
    if not native:
        assert req.rejection is C.KERNEL_LESS_PER_ROW_FAKER


@pytest.mark.parametrize(
    ("strategy", "code"),
    [
        ("shuffle", C.KERNEL_LESS_WHOLE_COLUMN),
        ("formula", C.KERNEL_LESS_EXPRESSION),
        ("tokenize", C.KERNEL_LESS_VAULT),
        ("email_mask", C.KERNEL_LESS_PER_ROW_TEXT),
        ("ip_prefix", C.KERNEL_LESS_PER_ROW_TEXT),
        ("windowed_date", C.NO_NATIVE_OPERATOR),
        ("date_shift", C.DATE_SHIFT_REQUIRES_NAMESPACE),
        ("categorical", C.CATEGORICAL_NOT_DETERMINISTIC),
        ("redact", None),
    ],
)
def test_rejection_member_per_source(strategy: str, code: RouteDeclineCode | None) -> None:
    req = requirements_for(_node(strategy), plan=None, profile=None)
    if strategy == "redact":
        assert req.rejection is not None or req.fallback_policy == "native"
    else:
        assert req.rejection is code
