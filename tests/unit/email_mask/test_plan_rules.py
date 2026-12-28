"""T4, T4s and T4r: what the plan accepts and refuses for an `email_mask` column."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import ColumnConfig, PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES, build_source_facts
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan.checks._keep_part._email_mask import check_email_mask
from decoy_engine.profile import Profile
from tests.unit.email_mask._support import (
    ACCEPTED_JOBS,
    AT,
    REFUSED_JOBS,
    SETTING,
    column,
    job,
)

_EMPTY = Profile(
    schema_version=1,
    tables=(),
    relationships=(),
    profiled_at=datetime(2026, 1, 1),
    decoy_engine_version="0.1.0",
)
_FACTS = build_source_facts(caller={"users": pa.schema([("email", pa.string())])})

_ENTRIES: list[tuple[str, Callable[[dict[str, Any]], object]]] = [
    ("config only", run_config_only_checks),
    (
        "compile",
        lambda c: compile_plan(c, _EMPTY, decoy_engine_version="0.1.0", sources=NO_SOURCES),
    ),
    (
        "compile with sources",
        lambda c: compile_plan(c, _EMPTY, decoy_engine_version="0.1.0", sources=_FACTS),
    ),
]


def _refusal(call: Callable[[], object]) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as caught:
        call()
    return caught.value


@pytest.mark.parametrize("entry", [e for _, e in _ENTRIES], ids=[n for n, _ in _ENTRIES])
@pytest.mark.parametrize(
    ("config", "code", "path"),
    [case[1:] for case in REFUSED_JOBS],
    ids=[case[0] for case in REFUSED_JOBS],
)
def test_a_refused_config_has_its_code_and_position(
    entry: Callable[[dict[str, Any]], object], config: dict[str, Any], code: str, path: str
) -> None:
    error = _refusal(lambda: entry(config))
    assert (str(error.code), error.path) == (code.removeprefix("plan."), path)


@pytest.mark.parametrize(
    "config", [case[1] for case in ACCEPTED_JOBS], ids=[case[0] for case in ACCEPTED_JOBS]
)
def test_an_accepted_config_passes(config: dict[str, Any]) -> None:
    check_email_mask(config)
    run_config_only_checks(config)


@pytest.mark.parametrize(
    "value", ["SECRET-keep@example.com", ["SECRET-keep"], {"SECRET-keep": 1}], ids=repr
)
def test_a_refusal_holds_no_configured_value(value: Any) -> None:
    for config in (
        job(column(provider_config={"keep": value})),
        job(column(provider_config={"keep": "domain", "SECRET-keep": value})),
    ):
        error = _refusal(lambda c=config: run_config_only_checks(c))
        shown = f"{error} {error!r} {error.args} {error.message} {error.path}"
        assert "SECRET" not in shown


# Every field of the column model, with a value that is not its default, and whether the
# strategy accepts the key. A field added to the model needs a row here and a meaning in the check.
_FIELDS: dict[str, tuple[Any, bool]] = {
    "name": ("email", True),
    "strategy": ("email_mask", True),
    "namespace": ("other", True),
    "provider_config": ({"keep": "domain_class"}, True),
    "cardinality_mode": ("reuse", True),
    "deterministic": (True, True),
    "provider": ("person_email", False),
    "scale": (2.0, False),
    "coherent_with": (["city"], False),
    "backend_type": ("faker", False),
    "backend_version": ("1", False),
    "pool_size": (10, False),
    "vault": (True, False),
    "allow_collisions": (True, False),
    "dtype": ("string", False),
    "when": ("email == 'x'", False),
    "logical_type": ("string", False),
    "parse_format": ("%Y", False),
    "sentinel_to_null": (["x"], False),
    "error_policy": ("quarantine", False),
    "output_format": ("%Y", False),
}


def test_every_field_of_the_column_model_has_a_row() -> None:
    assert set(_FIELDS) == set(ColumnConfig.model_fields)


@pytest.mark.parametrize("key", sorted(_FIELDS))
def test_a_column_key_is_accepted_or_refused_by_the_allow_list(key: str) -> None:
    value, accepted = _FIELDS[key]
    config = job(column(**{key: value}))
    if accepted:
        check_email_mask(config)
        return
    error = _refusal(lambda: check_email_mask(config))
    assert (str(error.code), error.path) == (SETTING.removeprefix("plan."), f"{AT}.{key}")


def test_a_composite_member_is_refused_by_one_of_two_rules() -> None:
    other = {"name": "city", "strategy": "redact"}
    config = job(column(coherent_with=["city"]), other)
    error = _refusal(lambda: run_config_only_checks(config))
    assert str(error.code) in {"email_mask_setting_unsupported", "composite_wiring_inconsistent"}


def test_a_model_dumped_config_with_no_option_beyond_keep_is_accepted() -> None:
    dumped = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {
                "users": {"type": "file", "format": "csv", "path": "users.csv", "has_header": True}
            },
            "tables": [{"name": "users", "columns": [column()]}],
            "targets": {"users": {"type": "file", "format": "csv", "path": "out.csv"}},
        }
    ).model_dump()
    check_email_mask(dumped)
