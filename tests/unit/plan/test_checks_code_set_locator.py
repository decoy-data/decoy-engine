"""A credential-bearing code_set corpus locator is refused before any plan exists.

The locator would otherwise be copied verbatim into the plan YAML and every file the CLI writes
from it. A clean URL and a local path still pass.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import PlanCompileError, compile_plan, plan_to_yaml
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan.checks._code_set_locator import check_code_set_corpus_locators
from decoy_engine.profile import Profile

_PW = "ZQX-PASSWORD-7731"
_TOK = "ZQX-TOKEN-5519"
_BAD = [
    f"customer:s3://svc:{_PW}@bucket/key.parquet",
    f"customer:https://host.example/c.parquet?token={_TOK}",
    f"customer:https://host.example/c.parquet#{_TOK}",
    f"customer:https://svc:pa/{_PW}@host/c.parquet",
    f"customer:https:\\\\svc:{_PW}@host\\c.parquet",
    f"customer://svc:{_PW}@host/c.parquet",
    f"https://host.example/c.parquet?token={_TOK}",
    f"s3://svc:{_PW}@bucket/key.parquet",
]
_CLEAN = [
    "customer:https://host.example/corpora/c.parquet",
    "customer:s3://bucket/corpora/c.parquet",
    "customer:/data/corpora/c.parquet",
    "customer:/tmp/archive:/alice@local/file.parquet",
    "customer:C:\\data\\c.parquet",
    "customer:https:\\\\host.example\\corpora\\c.parquet",
    "customer://server/share/f.parquet",
    "shipped",
]


def _config(source: str, base: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(base) if base else {"tables": [{"name": "t", "columns": []}]}
    cfg["tables"][0]["columns"].append(
        {
            "name": "dx",
            "strategy": "code_set",
            "namespace": "dx_ns",
            "provider_config": {"code_set": "icd10", "corpus_source": source},
        }
    )
    return cfg


@pytest.mark.parametrize("source", _BAD)
def test_a_credential_bearing_locator_is_refused_value_free(source: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        check_code_set_corpus_locators(_config(source))
    assert info.value.code == "code_set_corpus_source_credentials"
    text = str(info.value)
    assert _PW not in text and _TOK not in text


@pytest.mark.parametrize("source", _CLEAN)
def test_a_clean_url_or_local_path_passes(source: str) -> None:
    check_code_set_corpus_locators(_config(source))


@pytest.mark.parametrize("source", _BAD[:2])
def test_validate_refuses_before_a_plan_exists(source: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        run_config_only_checks(_config(source))
    assert info.value.code == "code_set_corpus_source_credentials"


def test_a_nested_column_locator_is_refused_too() -> None:
    cfg = {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "j",
                        "strategy": "nested",
                        "provider_config": {
                            "children": [
                                {"provider_config": {"corpus_source": _BAD[0]}},
                            ]
                        },
                    }
                ],
            }
        ]
    }
    with pytest.raises(PlanCompileError):
        check_code_set_corpus_locators(cfg)


def test_compile_never_yields_a_plan_holding_the_secret(
    simple_config: dict, simple_profile: Profile
) -> None:
    with pytest.raises(PlanCompileError) as info:
        compile_plan(
            _config(_BAD[0], simple_config),
            simple_profile,
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
    assert info.value.code == "code_set_corpus_source_credentials"
    # The clean control compiles and its locator round-trips into the plan YAML.
    plan = compile_plan(
        _config("customer:/data/corpora/c.parquet", simple_config),
        simple_profile,
        decoy_engine_version="0.1.0",
        sources=NO_SOURCES,
    )
    assert _PW not in plan_to_yaml(plan)


@pytest.mark.parametrize("name", [f"https://svc:{_PW}@host/c", f"icd10?token={_TOK}"])
def test_a_credential_bearing_corpus_name_is_refused(name: str) -> None:
    cfg = {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "dx",
                        "strategy": "code_set",
                        "provider_config": {"code_set": name},
                    }
                ],
            }
        ]
    }
    with pytest.raises(PlanCompileError) as info:
        check_code_set_corpus_locators(cfg)
    assert info.value.code == "code_set_corpus_source_credentials"
    assert info.value.path == "provider_config.code_set"
    assert _PW not in str(info.value) and _TOK not in str(info.value)


@pytest.mark.parametrize("source", _BAD)
def test_no_plan_yaml_is_produced_for_a_bad_source(
    source: str, simple_config: dict, simple_profile: Profile
) -> None:
    with pytest.raises(PlanCompileError):
        compile_plan(
            _config(source, simple_config),
            simple_profile,
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )


def _name_config(name: str) -> dict[str, Any]:
    col = {"name": "dx", "strategy": "code_set", "provider_config": {"code_set": name}}
    return {"tables": [{"name": "t", "columns": [col]}]}


@pytest.mark.parametrize(
    "name",
    [
        "icd10",
        "icd10pcs",
        "hcpcs",
        "ndc",
        "mcc",
        "apr_drg",
        "my-corpus.v2",
        "customer:custom",
        "ICD:10",
        "ICD-10 CM",
    ],
)
def test_a_plain_corpus_name_passes(name: str) -> None:
    check_code_set_corpus_locators(_name_config(name))


@pytest.mark.parametrize(
    "name", [f"codes@{_TOK}", f"codes#{_TOK}", f"codes?token={_TOK}", "a/b", "caf\u00e9"]
)
def test_a_name_outside_the_allowlist_is_refused_value_free(name: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        check_code_set_corpus_locators(_name_config(name))
    assert info.value.code == "code_set_corpus_source_credentials"
    assert info.value.path == "provider_config.code_set"
    assert _TOK not in str(info.value)


def test_a_documented_path_form_still_passes_in_corpus_source() -> None:
    check_code_set_corpus_locators(_config("customer:/data/corpora/c.parquet"))
    check_code_set_corpus_locators(_config("customer:C:\\data\\c.parquet"))


def test_a_tuple_of_columns_is_checked_too() -> None:
    cfg = _config(f"customer:s3://svc:{_PW}@bucket/key.parquet")
    cfg["tables"][0]["columns"] = tuple(cfg["tables"][0]["columns"])
    cfg["tables"] = tuple(cfg["tables"])
    with pytest.raises(PlanCompileError) as info:
        check_code_set_corpus_locators(cfg)
    assert info.value.code == "code_set_corpus_source_credentials"
    assert _PW not in str(info.value)


@pytest.mark.parametrize("name", [f"codes?token={_TOK}", f"https://svc:{_PW}@host/c", f"a#{_TOK}"])
def test_from_dict_refuses_a_customer_name_with_a_url_mark(name: str) -> None:
    from decoy_engine.transforms.code_set import CodeSetConfig

    with pytest.raises(PlanCompileError) as info:
        CodeSetConfig.from_dict({"code_set": name, "corpus_source": "customer:/data/c.parquet"})
    assert info.value.code == "code_set_corpus_source_credentials"
    assert _TOK not in str(info.value) and _PW not in str(info.value)


@pytest.mark.parametrize("name", ["ICD:10", "ICD-10 CM"])
def test_from_dict_takes_the_documented_labels(name: str) -> None:
    from decoy_engine.transforms.code_set import CodeSetConfig

    CodeSetConfig.from_dict({"code_set": name, "corpus_source": "customer:/data/c.parquet"})


def test_direct_construction_refuses_a_url_mark_and_evidence_never_sees_it(
    tmp_path: Any,
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from decoy_engine.transforms.code_set import CodeSetConfig, describe_loaded_corpus

    path = tmp_path / "c.parquet"
    table = pa.table(
        {"code": ["A01", "A02"]},
        metadata={
            b"decoy_corpus": b"x",
            b"source": b"s",
            b"source_version": b"1",
            b"effective_date": b"2026-01-01",
            b"license": b"l",
        },
    )
    pq.write_table(table, str(path))
    name = f"codes?token={_TOK}"
    with pytest.raises(PlanCompileError) as info:
        cfg = CodeSetConfig(code_set=name, corpus_source=f"customer:{path}")
        evidence = describe_loaded_corpus(cfg)
        assert _TOK not in repr(evidence)
    assert info.value.code == "code_set_corpus_source_credentials"
    assert _TOK not in str(info.value)


_SECRET = "SECRET123"
_CONTAINERS = [
    [f"names?token={_SECRET}"],
    {"k": f"names?token={_SECRET}"},
]


@pytest.mark.parametrize("field", ["code_set", "corpus_source"])
@pytest.mark.parametrize("value", _CONTAINERS)
def test_a_container_under_a_corpus_field_is_refused_value_free(
    field: str, value: Any, simple_config: dict, simple_profile: Profile
) -> None:
    cfg = _config("shipped", simple_config)
    cfg["tables"][0]["columns"][-1]["provider_config"][field] = value
    with pytest.raises(PlanCompileError) as info:
        compile_plan(cfg, simple_profile, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    exc = info.value
    assert exc.code == "code_set_corpus_source_credentials"
    assert exc.path == f"provider_config.{field}"
    for seen in (str(exc), repr(exc), repr(exc.__cause__), repr(exc.__context__)):
        assert _SECRET not in seen
