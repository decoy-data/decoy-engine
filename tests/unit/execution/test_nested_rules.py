"""F07 E3b: several rules per nested column, run by the nested handler.

Rules are matched on the parsed cell before any write; two rules that touch the same position or
an ancestor and its descendant fail the column closed. Each rule draws on its own identity while
the evidence still names the real column.
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.determinism import strategy_root
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._strategies._shuffle import ShuffleStrategyHandler
from decoy_engine.execution._strategies.nested import NestedStrategyHandler
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution._nested_strategy_support import _seed

JOB = (0x0123456789).to_bytes(8, "big")


def _ctx(table: str = "t") -> StrategyContext:
    return StrategyContext(
        registry=None,  # type: ignore[arg-type]
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=JOB,
        mask_key=THROWAWAY_KEY_PROVIDER.mask_key(),
        current_table=table,
    )


def _run(
    cells: list[Any], rules: list[dict], *, namespace: str | None = "events", ctx: Any = None
) -> tuple[pd.DataFrame, list, Any]:
    ctx = ctx or _ctx()
    seed = _seed({"rules": rules}, namespace)
    out, warnings = NestedStrategyHandler().run(
        pd.DataFrame({"payload": cells}), "payload", seed, ctx
    )
    return out, warnings, ctx


def _flat_hash(values: list[Any], namespace: str) -> list[Any]:
    seed = dataclasses.replace(_seed({}, namespace), strategy="hash", provider_config=())
    out, _ = HashStrategyHandler().run(pd.DataFrame({"c": values}), "c", seed, _ctx())
    return out["c"].tolist()


class TestTwoRulesOnePass:
    def test_each_rule_masks_its_own_leaf_under_its_own_namespace(self) -> None:
        cells = [json.dumps({"user": {"email": "a@x.com"}, "customer_id": "c-1"})]
        out, warnings, _ = _run(
            cells,
            [
                {"target": "$.user.email", "strategy": "redact"},
                {"target": "$.customer_id", "strategy": "hash", "namespace": "customer"},
            ],
        )
        parsed = json.loads(out["payload"].iloc[0])
        assert warnings == []
        assert parsed["user"]["email"] == "REDACTED"
        assert parsed["customer_id"] == _flat_hash(["c-1"], "customer")[0]
        assert parsed["customer_id"] != _flat_hash(["c-1"], "events")[0]

    def test_a_rule_without_namespace_uses_the_column_namespace(self) -> None:
        out, _, _ = _run([json.dumps({"id": "c-1"})], [{"target": "$.id", "strategy": "hash"}])
        assert json.loads(out["payload"].iloc[0])["id"] == _flat_hash(["c-1"], "events")[0]


class TestFakerRuleCarriesItsOwnProvider:
    def test_an_email_rule_and_a_hash_rule_in_one_pass(self) -> None:
        from decoy_engine.providers_v2 import get_default_registry

        cells = [json.dumps({"user": {"email": "a@x.com"}, "customer_id": "c-1"})]
        ctx = dataclasses.replace(_ctx(), registry=get_default_registry())
        seed = dataclasses.replace(
            _seed(
                {
                    "rules": [
                        {
                            "target": "$.user.email",
                            "strategy": "faker",
                            "strategy_config": {"provider": "person_email"},
                        },
                        {"target": "$.customer_id", "strategy": "hash", "namespace": "customer"},
                    ]
                },
                "events",
            ),
            deterministic=True,
            backend_type="faker",
            backend_version="v",
        )
        out, _ = NestedStrategyHandler().run(pd.DataFrame({"payload": cells}), "payload", seed, ctx)
        parsed = json.loads(out["payload"].iloc[0])
        email = parsed["user"]["email"]
        assert "@" in email and email != "a@x.com"
        assert parsed["customer_id"] == _flat_hash(["c-1"], "customer")[0]


class TestHandlerUsesTheSharedProviderRule:
    @pytest.mark.parametrize("value", [5, ""])
    def test_a_bad_rule_provider_never_falls_back_to_the_column_provider(self, value: Any) -> None:
        seed = dataclasses.replace(
            _seed(
                {
                    "rules": [
                        {
                            "target": "$.e",
                            "strategy": "faker",
                            "strategy_config": {"provider": value},
                        }
                    ]
                },
                "events",
            ),
            provider="person_email",
            backend_type="faker",
            backend_version="v",
        )
        with pytest.raises(ValueError, match="has no provider"):
            NestedStrategyHandler().run(
                pd.DataFrame({"payload": [json.dumps({"e": "a@x.com"})]}), "payload", seed, _ctx()
            )


class TestAFaultInOneRuleDoesNotHideAnother:
    HUGE = "1" + "0" * 4999

    @pytest.mark.parametrize("order", [("$.a", "$.b"), ("$.b", "$.a")])
    def test_an_out_of_range_number_fails_the_row_not_the_job(self, order: tuple[str, str]) -> None:
        cell = '{"a": ' + self.HUGE + ', "b": "x"}'
        out, _, ctx = _run([cell], [{"target": t, "strategy": "redact"} for t in order])
        assert [e.row_index for e in ctx.row_errors] == [0]
        assert out["payload"].iloc[0] == cell

    def test_a_rule_with_no_match_in_any_clean_cell_still_fails_closed(self) -> None:
        cell = '{"a": ' + self.HUGE + ', "b": "x"}'
        with pytest.raises(StrategyError) as exc:
            _run(
                [cell, json.dumps({"a": 1, "b": "y"})],
                [
                    {"target": "$.a", "strategy": "redact"},
                    {"target": "$.zzz", "strategy": "redact"},
                ],
            )
        assert exc.value.code == "nested_target_matched_nothing"


class TestOverlapFailsClosed:
    @pytest.mark.parametrize(
        ("targets", "cell"),
        [
            (("$.a", "$['a']"), {"a": "x"}),
            (("$.a", "$.a.b"), {"a": {"b": "x"}}),
            (("$.a.b", "$.a"), {"a": {"b": "x"}}),
        ],
    )
    def test_equal_or_ancestor_positions_are_refused_and_nothing_is_written(
        self, targets: tuple[str, str], cell: dict
    ) -> None:
        text = json.dumps(cell)
        df = pd.DataFrame({"payload": [text]})
        rules = [{"target": t, "strategy": "redact"} for t in targets]
        with pytest.raises(StrategyError) as exc:
            NestedStrategyHandler().run(df, "payload", _seed({"rules": rules}, "events"), _ctx())
        assert exc.value.code == "nested_rules_overlap"
        # The column and the rule indexes are not public text: the message is the catalog summary.
        assert exc.value.strategy == "nested"
        assert str(exc.value) == reasons.get("runtime", "nested_rules_overlap").summary
        assert df["payload"].iloc[0] == text
        assert exc.value.__cause__ is None

    def test_a_sibling_whose_name_starts_with_the_other_is_not_an_overlap(self) -> None:
        out, _, _ = _run(
            [json.dumps({"a": "x", "ab": "y"})],
            [
                {"target": "$.a", "strategy": "redact"},
                {"target": "$.ab", "strategy": "redact"},
            ],
        )
        assert json.loads(out["payload"].iloc[0]) == {"a": "REDACTED", "ab": "REDACTED"}

    def test_array_indexes_compare_as_positions_not_text(self) -> None:
        out, _, _ = _run(
            [json.dumps({"l": ["x", "y"]})],
            [
                {"target": "$.l[0]", "strategy": "redact"},
                {"target": "$.l[1]", "strategy": "redact"},
            ],
        )
        assert json.loads(out["payload"].iloc[0]) == {"l": ["REDACTED", "REDACTED"]}

    def test_a_key_with_a_dot_does_not_collide_with_a_nested_path(self) -> None:
        out, _, _ = _run(
            [json.dumps({"a.b": "x", "a": {"b": "y"}})],
            [
                {"target": "$['a.b']", "strategy": "redact"},
                {"target": "$.a.b", "strategy": "redact"},
            ],
        )
        assert json.loads(out["payload"].iloc[0]) == {"a.b": "REDACTED", "a": {"b": "REDACTED"}}


class TestZeroMatchPerRule:
    def test_a_rule_that_matches_nothing_fails_closed_even_if_another_matches(self) -> None:
        with pytest.raises(StrategyError) as exc:
            _run(
                [json.dumps({"a": "x"})],
                [
                    {"target": "$.a", "strategy": "redact"},
                    {"target": "$.zzz", "strategy": "redact"},
                ],
            )
        assert exc.value.code == "nested_target_matched_nothing"


class TestDrawIdentityPerRule:
    CELLS = [json.dumps({"a": i, "b": i}) for i in range(12)]

    def _shuffle_rules(self) -> list[dict]:
        return [
            {"target": "$.a", "strategy": "shuffle"},
            {"target": "$.b", "strategy": "shuffle"},
        ]

    @staticmethod
    def _flat_shuffle(values: list[int], column: str, rule: int | None = None) -> list[Any]:
        """A flat shuffle of `column`; with `rule`, as the handler runs rule `rule` of `column`."""
        seed = dataclasses.replace(_seed({}, "events"), strategy="shuffle", provider_config=())
        ctx = _ctx()
        # The handler is called directly, so it is given the key the dispatcher would hand it.
        object.__setattr__(ctx, "mask_key", strategy_root(ctx.mask_key, "shuffle"))
        if rule is not None:
            object.__setattr__(ctx, "nested_outer_column", column)
            object.__setattr__(ctx, "nested_rule_index", rule)
            run_column = "_nested_leaves"
        else:
            run_column = column
        out, _ = ShuffleStrategyHandler().run(
            pd.DataFrame({run_column: values}), run_column, seed, ctx
        )
        return out[run_column].tolist()

    def test_two_unkeyed_shuffle_rules_draw_independent_permutations(self) -> None:
        out, _, _ = _run(self.CELLS, self._shuffle_rules())
        a = [json.loads(c)["a"] for c in out["payload"]]
        b = [json.loads(c)["b"] for c in out["payload"]]
        assert sorted(a) == sorted(b) == list(range(12))
        assert a != b
        assert a == self._flat_shuffle(list(range(12)), "payload", 0)
        assert b == self._flat_shuffle(list(range(12)), "payload", 1)

    def test_a_column_named_like_a_rule_does_not_share_the_rules_draw(self) -> None:
        """Column names are unrestricted, so `payload.rules[0]` is a legal top-level column."""
        out, _, _ = _run(self.CELLS, self._shuffle_rules())
        rule0 = [json.loads(c)["a"] for c in out["payload"]]
        lookalike = self._flat_shuffle(list(range(12)), "payload.rules[0]")
        assert rule0 != lookalike
        assert rule0 == self._flat_shuffle(list(range(12)), "payload", 0)

    def test_the_rule_is_its_own_framed_component_of_the_identity(self) -> None:
        from decoy_engine.execution._positional_keys import column_draw_identity

        assert column_draw_identity("t", "payload", 0) == "1:t/7:payload/rule:0"
        assert column_draw_identity("t", "payload", 0) != column_draw_identity(
            "t", "payload.rules[0]"
        )
        assert column_draw_identity("t", "c") == "1:t/1:c"  # no rule: the pinned form
        assert column_draw_identity("t", "c", 0) != column_draw_identity("t", "c/rule:0")

    def test_the_single_form_still_draws_on_the_real_column(self) -> None:
        seed = _seed({"target": "$.a", "strategy": "shuffle"}, "events")
        out, _ = NestedStrategyHandler().run(
            pd.DataFrame({"payload": self.CELLS}), "payload", seed, _ctx()
        )
        got = [json.loads(c)["a"] for c in out["payload"]]
        assert got == self._flat_shuffle(list(range(12)), "payload")

    def test_the_draw_identity_is_restored_after_the_call(self) -> None:
        ctx = _ctx()
        _run(self.CELLS, self._shuffle_rules(), ctx=ctx)
        assert ctx.nested_rule_index is None and ctx.nested_outer_column == ""


def _write_corpus(path: pathlib.Path, codes: list[str]) -> None:
    tbl = pa.table(
        {"code": pa.array(codes, type=pa.string())},
        metadata={
            b"decoy_corpus": path.stem.encode(),
            b"source": b"Test registry",
            b"source_version": b"1",
            b"effective_date": b"2026-01-01",
            b"license": b"Proprietary",
        },
    )
    pq.write_table(tbl, str(path))


def _code_rule(path: pathlib.Path, target: str = "$.code") -> dict:
    return {
        "target": target,
        "strategy": "code_set",
        "strategy_config": {
            "code_set": path.stem,
            "corpus_source": f"customer:{path}",
            "mode": "mask",
        },
    }


class TestCodeSetInRules:
    def test_evidence_names_the_real_column(self, tmp_path: pathlib.Path) -> None:
        corpus = tmp_path / "icd.parquet"
        _write_corpus(corpus, ["A1", "B2", "C3", "D4"])
        out, _, ctx = _run(
            [json.dumps({"name": "n", "code": "A1"})],
            [{"target": "$.name", "strategy": "redact"}, _code_rule(corpus)],
        )
        assert json.loads(out["payload"].iloc[0])["name"] == "REDACTED"
        assert set(ctx.code_set_corpora) == {("t", "payload")}
        assert ctx.code_set_corpora[("t", "payload")]["column"] == "payload"

    def test_preflight_reaches_the_second_rules_child(self, tmp_path: pathlib.Path) -> None:
        corpus = tmp_path / "icd.parquet"
        _write_corpus(corpus, ["A1", "B2"])
        seed = _seed({"rules": [{"target": "$.n", "strategy": "redact"}, _code_rule(corpus)]})
        NestedStrategyHandler().preflight(seed, _ctx())
        missing = tmp_path / "gone.parquet"
        bad = _seed({"rules": [{"target": "$.n", "strategy": "redact"}, _code_rule(missing)]})
        with pytest.raises(Exception) as exc:
            NestedStrategyHandler().preflight(bad, _ctx())
        assert getattr(exc.value, "code", "") == "code_set_corpus_path_not_found"


class TestCodeSetGenKeysTheExactLeaf:
    """A float leaf elsewhere in the batch must not round an integer leaf before gen keys on it."""

    def test_a_float_neighbor_leaves_the_draw_unchanged(self, tmp_path: pathlib.Path) -> None:
        corpus = tmp_path / "icd.parquet"
        _write_corpus(corpus, [f"C{i:03d}" for i in range(64)])
        rule = _code_rule(corpus, "$.c")
        rule["strategy_config"]["mode"] = "gen"
        big = 9007199254740993
        alone, _, _ = _run([json.dumps({"c": big})], [rule])
        mixed, _, _ = _run([json.dumps({"c": big}), json.dumps({"c": 0.5})], [rule])
        rounded, _, _ = _run([json.dumps({"c": big - 1})], [rule])
        first = json.loads(mixed["payload"].iloc[0])["c"]
        assert first == json.loads(alone["payload"].iloc[0])["c"]
        # The guard can go red: the rounded integer draws a different code from the exact one.
        assert first != json.loads(rounded["payload"].iloc[0])["c"]


class TestSingleFormKeepsMainsLeafOrder:
    """The single form orders leaves by the dotted path text, as main does: a key that holds a
    dot sorts as a deeper path, so it is leaf 0. Only the rules form uses path components."""

    CELLS = [json.dumps({"plain": 100 + i, "a.b": i}) for i in range(12)]

    @staticmethod
    def _shuffled(values: list[Any], rule: int | None) -> list[Any]:
        return TestDrawIdentityPerRule._flat_shuffle(values, "payload", rule)

    def test_the_single_form_draws_on_main_leaf_order(self) -> None:
        seed = _seed({"target": "$.*", "strategy": "shuffle"}, "events")
        out, _ = NestedStrategyHandler().run(
            pd.DataFrame({"payload": self.CELLS}), "payload", seed, _ctx()
        )
        leaves = [v for i in range(12) for v in (i, 100 + i)]  # `a.b` first, then `plain`
        drawn = self._shuffled(leaves, None)
        want = [{"plain": drawn[2 * i + 1], "a.b": drawn[2 * i]} for i in range(12)]
        assert [json.loads(c) for c in out["payload"]] == want

    def test_the_rules_form_orders_by_path_components(self) -> None:
        out, _, _ = _run(self.CELLS, [{"target": "$.*", "strategy": "shuffle"}])
        leaves = [v for i in range(12) for v in (100 + i, i)]  # `plain` first, then `a.b`
        drawn = self._shuffled(leaves, 0)
        want = [{"plain": drawn[2 * i], "a.b": drawn[2 * i + 1]} for i in range(12)]
        assert [json.loads(c) for c in out["payload"]] == want


class TestEveryPositionKeyedDrawIsBoundToItsRule:
    CELLS = [json.dumps({"a": i, "b": i}) for i in range(12)]

    def test_two_deterministic_shuffle_rules_draw_independent_permutations(self) -> None:
        seed = dataclasses.replace(
            _seed(
                {
                    "rules": [
                        {"target": "$.a", "strategy": "shuffle"},
                        {"target": "$.b", "strategy": "shuffle"},
                    ]
                },
                "events",
            ),
            deterministic=True,
        )
        out, _ = NestedStrategyHandler().run(
            pd.DataFrame({"payload": self.CELLS}), "payload", seed, _ctx()
        )
        a = [json.loads(c)["a"] for c in out["payload"]]
        b = [json.loads(c)["b"] for c in out["payload"]]
        assert sorted(a) == sorted(b) == list(range(12))
        assert a != b

    def test_two_categorical_rules_pick_by_the_source_value_alone(self) -> None:
        """A categorical rule is value-keyed: equal source values get equal picks in any rule."""
        cats = [f"c{i}" for i in range(10)]
        rule = {"strategy": "categorical", "strategy_config": {"categories": cats}}
        cells = [json.dumps({"a": i, "b": 11 - i}) for i in range(12)]
        out, _, _ = _run(cells, [{"target": "$.a", **rule}, {"target": "$.b", **rule}])
        a = [json.loads(c)["a"] for c in out["payload"]]
        b = [json.loads(c)["b"] for c in out["payload"]]
        assert b == a[::-1]

    def test_one_function_binds_the_rule_into_a_position_keyed_namespace(self) -> None:
        from decoy_engine.execution._positional_keys import rule_bound_namespace
        from decoy_engine.execution._strategies._faker_positional import (
            resolve_selection_namespace,
        )

        def ctx(rule: int | None) -> StrategyContext:
            out = _ctx()
            object.__setattr__(out, "nested_rule_index", rule)
            return out

        assert rule_bound_namespace(ctx(None), "ns") == "ns"
        names = {resolve_selection_namespace(ctx(r), "c", "ns") for r in (None, 0, 1)}
        assert len(names) == 3 and "ns" in names
        assert rule_bound_namespace(ctx(0), "ns") != rule_bound_namespace(ctx(0), "ns/rule:0")


class TestOverlapIsDecidedBeforeAnyLeafIsRead:
    HUGE = "1" + "0" * 4999

    def test_a_row_fault_cannot_hide_an_overlap(self) -> None:
        cell = '{"a": [1], "b": ' + self.HUGE + "}"
        with pytest.raises(StrategyError) as exc:
            _run(
                [cell],
                [
                    {"target": "$.a[*]", "strategy": "redact"},
                    {"target": "$.a[0]", "strategy": "redact"},
                    {"target": "$.b", "strategy": "redact"},
                ],
            )
        assert exc.value.code == "nested_rules_overlap"


class TestNestedFakerDefaultScope:
    """A nested faker child with no written namespace takes the scope of a scalar faker rule of
    the same provider and pool size, so one source value gets one fake in both places."""

    def _pair(self, pool_size: int | None) -> tuple[Any, Any, Any]:
        from decoy_engine.contracts.value_keyed import default_namespace
        from decoy_engine.execution._strategies._faker import FakerStrategyHandler
        from decoy_engine.providers_v2 import get_default_registry

        ctx = dataclasses.replace(_ctx("t"), registry=get_default_registry())
        provider = "person_first_name"
        nested = dataclasses.replace(
            _seed({"target": "$.n", "strategy": "faker", "strategy_config": {}}, None),
            provider=provider,
            deterministic=True,
            backend_type="faker",
            backend_version="v",
            pool_size=pool_size,
        )
        scalar = dataclasses.replace(
            nested,
            strategy="faker",
            provider_config=(),
            namespace=default_namespace("t", {"provider": provider, "pool_size": pool_size}),
        )
        scalar_out, _ = FakerStrategyHandler().run(
            pd.DataFrame({"n": ["alpha", "beta", "gamma", "delta"]}),
            "n",
            scalar,
            # A route hands the scalar rule the faker root, as `nested` does for its child.
            dataclasses.replace(ctx, mask_key=strategy_root(ctx.mask_key, "faker")),
        )
        return ctx, nested, scalar_out["n"].tolist()

    @pytest.mark.parametrize("pool_size", [64, None])
    def test_the_child_scope_and_output_equal_the_scalar_rules(self, pool_size: int | None) -> None:
        from decoy_engine.contracts.value_keyed import default_namespace

        ctx, nested, scalar_values = self._pair(pool_size)
        _handler, child_seed = NestedStrategyHandler()._resolve_child(nested)
        assert child_seed.namespace == default_namespace(
            "t", {"provider": "person_first_name", "pool_size": pool_size}
        )
        cells = [json.dumps({"n": v}) for v in ("alpha", "beta", "gamma", "delta")]
        out, _ = NestedStrategyHandler().run(
            pd.DataFrame({"payload": cells}), "payload", nested, ctx
        )
        assert [json.loads(c)["n"] for c in out["payload"]] == scalar_values

    def test_a_nondefault_pool_size_changes_the_scope(self) -> None:
        _, nested_64, _ = self._pair(64)
        _, nested_default, _ = self._pair(None)
        ns_64 = NestedStrategyHandler()._resolve_child(nested_64)[1].namespace
        ns_default = NestedStrategyHandler()._resolve_child(nested_default)[1].namespace
        assert ns_64 != ns_default
        assert "/64/" in str(ns_64)


class TestChildNamespaceBeatsTheColumn:
    """MVK S6: a child's own namespace wins in either form, over the column's resolved scope."""

    VALUES = [f"c-{i}" for i in range(6)]

    @staticmethod
    def _config(form: str, child_ns: str | None) -> dict[str, Any]:
        child: dict[str, Any] = {"target": "$.id", "strategy": "hash"}
        if child_ns is not None:
            child["namespace"] = child_ns
        return {"rules": [child]} if form == "indexed" else child

    @pytest.mark.parametrize("form", ["indexed", "single"])
    def test_the_child_seed_takes_the_child_namespace(self, form: str) -> None:
        seed = _seed(self._config(form, "child_ns"), "shared")
        assert NestedStrategyHandler()._resolve_child(seed)[1].namespace == "child_ns"

    @pytest.mark.parametrize("form", ["indexed", "single"])
    def test_without_a_child_namespace_the_column_scope_is_inherited(self, form: str) -> None:
        seed = _seed(self._config(form, None), "shared")
        assert NestedStrategyHandler()._resolve_child(seed)[1].namespace == "shared"

    @pytest.mark.parametrize("form", ["indexed", "single"])
    def test_the_output_matches_the_flat_oracle_of_the_child_scope(self, form: str) -> None:
        cells = [json.dumps({"id": v}) for v in self.VALUES]
        seed = _seed(self._config(form, "child_ns"), "shared")
        out, _ = NestedStrategyHandler().run(
            pd.DataFrame({"payload": cells}), "payload", seed, _ctx()
        )
        got = [json.loads(c)["id"] for c in out["payload"].tolist()]
        assert got == _flat_hash(self.VALUES, "child_ns")
        assert got != _flat_hash(self.VALUES, "shared")
