"""LARGE-STRING-CAST S3a (AT-11): the set of columns the unified slice narrows."""

from __future__ import annotations

from decoy_engine.execution.pipeline._text_boundary import targeted_text_columns

_NARROWED = {
    "redact",
    "truncate",
    "text_redact",
    "text_mask",
    "hash",
    "faker",
    "categorical",
    "bucket_perturb",
    "date_shift",
    "fpe",
}


def _config(*strategies: str) -> dict[str, object]:
    columns = [{"name": s, "strategy": s} for s in strategies]
    return {"tables": [{"name": "t", "columns": columns}, {"name": "u", "columns": columns[:1]}]}


def test_the_targeted_set_is_exactly_the_ten_string_domain_strategies() -> None:
    config = _config(*sorted(_NARROWED), "passthrough", "group_key")
    assert targeted_text_columns(config, "t") == _NARROWED


def test_another_table_and_a_malformed_config_give_no_columns() -> None:
    assert targeted_text_columns(_config("redact"), "missing") == frozenset()
    assert targeted_text_columns({"tables": [{"name": "t", "columns": [None, 3]}]}, "t") == set()
    assert targeted_text_columns({}, "t") == frozenset()
