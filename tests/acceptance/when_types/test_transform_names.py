"""Which words of a `filter` or `derive` expression are columns: validation and the run agree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine import run_config_only_checks
from tests.acceptance.when_types._job import SECRETS, facts, job, run

N = [0.5, 0.25, 0.75, 1.0]
M = [2, 7, 9, 4]
TABLE = pa.table({"n": N, "m": pa.array(M), "s": ["a", "b", "c", "d"], "z": SECRETS})
FUNCTIONS = [
    *("sin", "cos", "exp", "log", "expm1", "log1p", "sqrt", "sinh", "cosh", "tanh"),
    *("arcsin", "arccos", "arctan", "arcsinh", "arctanh", "abs", "log10", "floor", "ceil"),
]
_n, _m = np.array(N), np.array(M)
# Every function and operator that the evaluator takes, with the column it gives.
EXPRESSIONS: dict[str, Any] = {
    **{f"{name}(n)": getattr(np, name)(_n) for name in FUNCTIONS},
    "arccosh(m)": np.arccosh(_m),
    "arctan2(n, m)": np.arctan2(_n, _m),
    "abs(n - m) + sqrt(m)": np.abs(_n - _m) + np.sqrt(_m),
    "n + m": _n + _m,
    "n - m": _n - _m,
    "n * m": _n * _m,
    "n / m": _n / _m,
    "m ** 2": _m**2,
    "m % 4": _m % 4,
    "-m": -_m,
    "(n + 1) * m": (_n + 1) * _m,
    "m == 7": _m == 7,
    "m != 7": _m != 7,
    "m < 7": _m < 7,
    "m <= 7": _m <= 7,
    "m > 7": _m > 7,
    "m >= 7": _m >= 7,
    "2 < m < 9": (_m > 2) & (_m < 9),
    "m in [7, 9]": np.isin(_m, [7, 9]),
    "m not in [7, 9]": ~np.isin(_m, [7, 9]),
    "s in ['a', 'n']": np.array([True, False, False, False]),
    "m > 3 and n < 1": (_m > 3) & (_n < 1),
    "m > 7 or n < 0.4": (_m > 7) | (_n < 0.4),
    "not m > 7": ~(_m > 7),
    "(m > 3) & (n < 1)": (_m > 3) & (_n < 1),
    "(m > 7) | (n < 0.4)": (_m > 7) | (_n < 0.4),
    "~(m > 7)": ~(_m > 7),
    "`m` + 1": _m + 1,
    "s + ' and abs'": np.array(["a and abs", "b and abs", "c and abs", "d and abs"]),
    "n < inf": _n < np.inf,
}
ROUTES = ["full_frame", "sequential"]


def _config(
    folder: Path, table: pa.Table, ops: list[dict[str, Any]], *, route: str = "", listed: bool
) -> dict[str, Any]:
    config = job(folder, "parquet", table, "", transforms=ops, edge=route == "sequential")
    columns = config["tables"][-1]["columns"]
    for entry in columns:
        if entry["name"] == "z":
            entry.update(strategy="passthrough")
    if listed:
        columns.append({"name": "made", "strategy": "passthrough"})
    return config


def _derive(expression: str) -> list[dict[str, Any]]:
    return [{"op": "derive", "column": "made", "expression": expression}]


def _made(config: dict[str, Any], route: str) -> list[Any]:
    run_config_only_checks(config, sources=facts(config))
    return list(run(config, route).outputs["t"]["made"].to_pylist())


@pytest.mark.parametrize("listed", [True, False], ids=["listed", "not listed"])
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("expression", EXPRESSIONS)
def test_a_derive_gives_its_column(
    expression: str, route: str, listed: bool, tmp_path: Path
) -> None:
    config = _config(tmp_path, TABLE, _derive(expression), route=route, listed=listed)
    want = EXPRESSIONS[expression].tolist()
    assert _made(config, route) == (
        want if isinstance(want[0], (bool, str)) else pytest.approx(want)
    )


# Each test, and each number compared with one that lies between its values.
TESTS: dict[str, Any] = {
    e if v.dtype == bool else f"{e} > {np.median(v)}": v if v.dtype == bool else v > np.median(v)
    for e, v in EXPRESSIONS.items()
    if v.dtype.kind in "bif"
}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("expression", TESTS)
def test_a_filter_keeps_its_rows(expression: str, route: str, tmp_path: Path) -> None:
    ops = [{"op": "filter", "expression": expression}]
    config = _config(tmp_path, TABLE, ops, route=route, listed=False)
    run_config_only_checks(config, sources=facts(config))
    kept = run(config, route).outputs["t"]["z"].to_pylist()
    assert kept == [z for z, hit in zip(SECRETS, TESTS[expression], strict=True) if hit]


# ---------------------------------------------------------------------------
# A column may carry the name of a function or of a constant.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("listed", [True, False], ids=["listed", "not listed"])
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("name", ["abs", "sqrt", "floor", "log", "inf", "arctan2"])
def test_a_column_named_like_a_function_is_a_column(
    name: str, route: str, listed: bool, tmp_path: Path
) -> None:
    table = TABLE.rename_columns(["n", name, "s", "z"])
    for expression, want in {
        f"{name} * 2": _m * 2,
        f"`{name}` + n": _m + _n,
        f"{name} in [7, 9]": np.isin(_m, [7, 9]),
        f"abs(0 - {name})": _m,
        f"sqrt({name}) + {name}": np.sqrt(_m) + _m,
    }.items():
        config = _config(tmp_path, table, _derive(expression), route=route, listed=listed)
        assert _made(config, route) == pytest.approx(want.tolist()), expression


def test_a_listed_column_from_a_column_that_is_not_there_is_refused(tmp_path: Path) -> None:
    config = _config(tmp_path, TABLE, _derive("abs(nowhere)"), listed=True)
    with pytest.raises(Exception) as caught:
        run(config, "full_frame")
    assert getattr(caught.value, "code", None) == "source_file.declared_column_missing"


def test_a_name_from_an_earlier_derive_can_be_read(tmp_path: Path) -> None:
    ops = [{"op": "derive", "column": "half", "expression": "abs(m) / 2"}, *_derive("floor(half)")]
    config = _config(tmp_path, TABLE, ops, listed=True)
    config["tables"][0]["columns"].append({"name": "half", "strategy": "passthrough"})
    assert _made(config, "full_frame") == [1.0, 3.0, 4.0, 2.0]


@pytest.mark.parametrize("name", ["\ufb01le", "a b", "_q0"])
def test_a_quoted_name_is_read_as_written(name: str, tmp_path: Path) -> None:
    table = TABLE.rename_columns([name, "m", "s", "z"])
    config = _config(tmp_path, table, _derive(f"abs(`{name}`)"), listed=True)
    assert _made(config, "full_frame") == N


def test_a_name_that_python_folds_meets_no_other_column(tmp_path: Path) -> None:
    """A fullwidth q is a q to Python."""
    table = TABLE.rename_columns(["a b", "_q0", "s", "z"])
    config = _config(tmp_path, table, _derive("abs(`a b`) + _\uff510"), listed=True)
    assert _made(config, "full_frame") == [2.5, 7.25, 9.75, 5.0]


def test_a_set_is_read_like_a_list(tmp_path: Path) -> None:
    moments = pa.array([1, 2, 3, None], pa.timestamp("s"))
    table = TABLE.append_column("t", moments)
    config = _config(tmp_path, table, _derive("t in {'1970-01-01 00:00:02'}"), listed=True)
    assert _made(config, "full_frame") == [False, True, False, False]


def test_an_error_names_the_column_and_not_the_function(tmp_path: Path) -> None:
    config = _config(tmp_path, TABLE, _derive("'x' + abs(n)"), listed=True)
    with pytest.raises(Exception) as caught:
        run_config_only_checks(config, sources=facts(config))
    assert getattr(caught.value, "reference", None) == "n"


def test_the_reference_is_pandas() -> None:
    """The functions above are those that pandas evaluates."""
    from pandas.core.computation import ops

    called = {e.split("(")[0] for e in EXPRESSIONS if e[0].isalpha() and "(" in e}
    assert set(ops.MATHOPS) == called
