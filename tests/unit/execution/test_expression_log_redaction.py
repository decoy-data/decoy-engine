"""Logs never carry user expression text or data values: both can hold PII."""

from __future__ import annotations

import logging
import warnings

import pandas as pd
import pytest

from decoy_engine.execution import _when_gate
from decoy_engine.execution._transforms import FilterOp, apply_transforms
from decoy_engine.execution._when_gate import _eval_predicate
from tests.unit._dps_helpers import compile_and_generate

_SECRET = "bob@example.com"


def _nullable_frame() -> pd.DataFrame:
    # Extension dtypes make pandas fall back from numexpr, which triggers the log line. `Float64`,
    # not `Int64`: the `when:` frame turns a nullable integer into a plain float64 (FREEZE-O1), so
    # an integer column no longer reaches numexpr as an extension array.
    return pd.DataFrame(
        {
            "email": pd.array([_SECRET, "x@y.z", None], dtype="string"),
            "age": pd.array([10, 20, 30], dtype="Float64"),
        }
    )


def _fallback_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if "fell back" in r.getMessage()]


def test_when_fallback_log_names_the_column_not_the_expression(caplog, monkeypatch) -> None:
    # No column type of a `when:` makes pandas fall back any more, so the warning is made here.
    evaluate = _when_gate._pandas_eval

    def falling_back(*args):
        warnings.warn("Engine has switched to python", RuntimeWarning, stacklevel=1)
        return evaluate(*args)

    monkeypatch.setattr(_when_gate, "_pandas_eval", falling_back)
    expr = f"email == '{_SECRET}' and age >= 18"
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        with caplog.at_level(logging.WARNING, logger="decoy_engine.execution._when_gate"):
            mask = _eval_predicate(_nullable_frame(), expr, "hash", column="email")
    assert mask.fillna(False).astype(bool).tolist() == [False, False, False]
    records = _fallback_records(caplog)
    assert records, "numexpr fallback was not surfaced through the logger"
    for record in records:
        message = record.getMessage()
        assert _SECRET not in message
        assert "'email'" in message and "hash" in message


def test_transform_fallback_log_names_the_op_not_the_expression(caplog) -> None:
    expr = f"email != '{_SECRET}' and age >= 18"
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        with caplog.at_level(logging.WARNING, logger="decoy_engine.execution._transforms"):
            out = apply_transforms(_nullable_frame(), [FilterOp(op="filter", expression=expr)])
    assert out["email"].tolist()[0] == "x@y.z" and len(out) == 2
    records = _fallback_records(caplog)
    assert records, "numexpr fallback was not surfaced through the logger"
    for record in records:
        assert _SECRET not in record.getMessage()
        assert "filter" in record.getMessage()


def test_formula_errors_fail_the_run_without_cell_values(caplog) -> None:
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {},
        "tables": [
            {
                "name": "t",
                "row_count": 5,
                "generate_columns": [
                    {"name": "first_name", "type": "faker", "faker_type": "first_name"},
                    {
                        "name": "bad",
                        "type": "formula",
                        "references": ["first_name"],
                        # int() of a name raises ValueError whose text quotes the cell.
                        "formula": "int(first_name)",
                    },
                ],
            }
        ],
    }
    from decoy_engine.generation.pool import GenerationError

    # The failing run yields no table, so draw the same names from the config without "bad".
    names_cfg = {
        **cfg,
        "tables": [
            {**cfg["tables"][0], "generate_columns": cfg["tables"][0]["generate_columns"][:1]}
        ],
    }
    names = compile_and_generate(names_cfg)["t"].column("first_name").to_pylist()
    assert names and all(names)
    with caplog.at_level(logging.DEBUG), pytest.raises(GenerationError) as info:
        compile_and_generate(cfg)
    assert info.value.code == "generate_formula_evaluation_failed"
    assert info.value.__cause__ is None and info.value.__context__ is None
    for name in names:
        assert name not in caplog.text
        assert name not in str(info.value)
    # Fixed text only: a faker name in the message would break this equality.
    assert info.value.message == (
        "formula column evaluation failed at table 't', column 'bad', row 0: "
        "an operand value is invalid"
    )
    assert "failed to evaluate" not in caplog.text


def _formula_cfg(formula: str) -> dict:
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {},
        "tables": [
            {
                "name": "t",
                "row_count": 3,
                "generate_columns": [{"name": "f", "type": "formula", "formula": formula}],
            }
        ],
    }


@pytest.mark.usefixtures("lenient_generate_checks")
@pytest.mark.parametrize("formula", ["nope + 1", "nofn(1)"])
def test_formula_undefined_name_fails_the_run_with_the_default_reason(formula, caplog) -> None:
    from decoy_engine.generation.pool import GenerationError

    with caplog.at_level(logging.WARNING), pytest.raises(GenerationError) as info:
        compile_and_generate(_formula_cfg(formula))
    assert info.value.code == "generate_formula_evaluation_failed"
    assert info.value.message.endswith("row 0: the expression could not be evaluated")
    assert not [r for r in caplog.records if "failed to evaluate" in r.getMessage()]


def test_run_with_when_gate_passes_the_target_column(monkeypatch) -> None:
    from types import SimpleNamespace

    import decoy_engine.execution._when_gate as gate

    seen: dict[str, object] = {}

    def spy(pdf, expression, strategy, *, column=None, table=""):  # type: ignore[no-untyped-def]
        seen["column"] = column
        return pd.Series([False] * len(pdf), index=pdf.index)

    monkeypatch.setattr(gate, "_eval_predicate", spy)
    handler = SimpleNamespace(run=lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    plan = SimpleNamespace(when="email == 'x'", strategy="hash")
    df = pd.DataFrame({"email": ["a", "b"]})
    gate.run_with_when_gate(
        handler,
        df,
        "email",
        plan,
        SimpleNamespace(row_errors=[], source_snapshot_columns={}, mask_root=b""),
    )
    assert seen["column"] == "email"


@pytest.mark.usefixtures("lenient_generate_checks")
def test_referenced_formula_undefined_name_fails_the_run(caplog) -> None:
    from decoy_engine.generation.pool import GenerationError

    cfg = _formula_cfg("first_name + nope")
    cfg["tables"][0]["generate_columns"] = [
        {"name": "first_name", "type": "faker", "faker_type": "first_name"},
        {
            "name": "f",
            "type": "formula",
            "references": ["first_name"],
            "formula": "first_name + nope",
        },
    ]
    with caplog.at_level(logging.WARNING), pytest.raises(GenerationError) as info:
        compile_and_generate(cfg)
    assert info.value.code == "generate_formula_evaluation_failed"
    assert not [r for r in caplog.records if "failed to evaluate" in r.getMessage()]


def test_disguise_loader_logs_locations_not_input_values(tmp_path, caplog) -> None:
    from decoy_engine.disguises.loader import load_disguises

    # `version` fails its date pattern, so pydantic echoes the value in its error text.
    (tmp_path / "bad.yaml").write_text(f"id: x\nname: x\nsummary: x\nversion: '{_SECRET}'\n")
    with caplog.at_level(logging.ERROR, logger="decoy_engine.disguises.loader"):
        load_disguises(tmp_path)
    assert "schema validation failed" in caplog.text
    assert _SECRET not in caplog.text


def test_distribution_datetime_bad_bounds_are_not_logged(caplog) -> None:
    from decoy_engine.generators.columns import ColumnGenerator

    generator = ColumnGenerator(seed=7)
    snapshot = {
        "min": f"not-a-date {_SECRET}",
        "max": "2024-01-01",
        "year_bins": [{"year": 2024, "count": 1}],
    }
    with caplog.at_level(logging.DEBUG):
        out = generator._generate_distribution_datetime(3, snapshot, 7)
    assert out.isna().all()
    assert "unparseable min/max" in caplog.text
    assert _SECRET not in caplog.text and "2024-01-01" not in caplog.text


def test_disguise_loader_yaml_error_logs_position_not_text(tmp_path, caplog) -> None:
    from decoy_engine.disguises.loader import load_disguises

    # An unquoted value starting with "!" is a YAML tag; PyYAML's error quotes it.
    (tmp_path / "bad.yaml").write_text(f"id: x\nsummary: !{_SECRET}\n")
    with caplog.at_level(logging.ERROR, logger="decoy_engine.disguises.loader"):
        load_disguises(tmp_path)
    assert "YAML parse failed" in caplog.text
    assert _SECRET not in caplog.text
