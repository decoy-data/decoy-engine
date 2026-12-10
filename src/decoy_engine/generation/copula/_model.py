"""The fitted Gaussian copula model: its fields, its one validator, and its JSON form.

A model is the snapshot's own per-column marginal fields (the `distribution-snapshot/v1` entry of
each column, copied unchanged) plus the released latent correlation matrix and the list of latent
variables whose correlations were suppressed by the disclosure floors (`_floors.py`). It carries
no other statistic of the data. It is still a sensitive artifact: bin edges end at real minima and
maxima, and categorical marginals hold real labels, exactly as the snapshot does.

Every model, whether built by `fit_gaussian_copula` or read by `from_dict`, passes the same
validator in `__post_init__`; nothing is repaired on read. Messages name a field path and a rule,
never a value.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Any, NamedTuple, NoReturn

import numpy as np
import numpy.typing as npt

from decoy_engine._canonical import (
    CountSpec,
    ExactSpec,
    ListSpec,
    ObjectSpec,
    OneOfSpec,
    ShapedSpec,
    Spec,
    SpecRefusedError,
    attempt,
)
from decoy_engine.generation.copula import _floors
from decoy_engine.generation.copula._nearest_corr import min_eigenvalue
from decoy_engine.generation.copula._normalize import (
    exact_int,
    exact_number,
    exact_pair,
    exact_seq,
    exact_str,
)

COPULA_MODEL_SCHEMA_VERSION = "decoy-gaussian-copula/v1"

# The wire reader bounds every count here, so the constructor refuses what it would refuse.
_COUNT_LIMIT = 2**63 - 1

KIND_NUMERIC = "numeric"
KIND_CATEGORICAL = "categorical"
KIND_EMPTY = "empty"
KINDS = (KIND_NUMERIC, KIND_CATEGORICAL, KIND_EMPTY)

ROLE_VALUE = "value"
ROLE_NULL = "null"
ROLE_STATE = "state"


@dataclass(frozen=True)
class ColumnMarginal:
    """One column's snapshot marginal. Only the fields of its `kind` are populated."""

    name: str
    kind: str
    dtype: str
    null_count: int
    non_null_count: int
    bin_edges: tuple[float, ...] = ()
    bin_counts: tuple[int, ...] = ()
    top_values: tuple[tuple[str, int], ...] = ()
    other_count: int = 0

    def __post_init__(self) -> None:
        # Own immutable built-in copies, so editing the caller's lists later cannot change a
        # validated model and anything accepted here reloads through the wire reader.
        for field in ("name", "kind", "dtype"):
            object.__setattr__(self, field, exact_str(getattr(self, field)))
        for field in ("null_count", "non_null_count", "other_count"):
            object.__setattr__(self, field, exact_int(getattr(self, field)))
        object.__setattr__(self, "bin_edges", exact_seq(self.bin_edges, exact_number))
        object.__setattr__(self, "bin_counts", exact_seq(self.bin_counts, exact_int))
        object.__setattr__(self, "top_values", exact_seq(self.top_values, exact_pair))

    def __repr__(self) -> str:
        return f"ColumnMarginal(name={self.name!r}, kind={self.kind!r})"


@dataclass(frozen=True)
class LatentVariable:
    """A dimension of the copula: a column's value, its null indicator, or its categorical state."""

    column: int
    role: str


@dataclass(frozen=True)
class Suppression:
    variable: int
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "variable", exact_int(self.variable))
        object.__setattr__(self, "reason", exact_str(self.reason))


def latent_layout(columns: tuple[ColumnMarginal, ...]) -> tuple[LatentVariable, ...]:
    """The latent variable order, derived from the columns (never stored)."""
    out: list[LatentVariable] = []
    for index, column in enumerate(columns):
        if column.kind == KIND_NUMERIC:
            out.append(LatentVariable(index, ROLE_VALUE))
            if column.null_count > 0:
                out.append(LatentVariable(index, ROLE_NULL))
        elif column.kind == KIND_CATEGORICAL:
            out.append(LatentVariable(index, ROLE_STATE))
    return tuple(out)


def structural_zeros(layout: tuple[LatentVariable, ...]) -> npt.NDArray[np.bool_]:
    """Pairs with no estimate by construction: a value and its own null indicator (the indicator
    is constant wherever the value is observed). Held at exactly 0 in every released matrix."""
    columns = np.array([v.column for v in layout])
    out: npt.NDArray[np.bool_] = columns[:, None] == columns[None, :]
    np.fill_diagonal(out, False)
    return out


def lower_triangle(matrix: npt.NDArray[np.float64]) -> tuple[float, ...]:
    rows, cols = np.tril_indices(matrix.shape[0], k=-1)
    return tuple(float(v) for v in matrix[rows, cols])


def _matrix_from_triangle(values: tuple[float, ...], dimension: int) -> npt.NDArray[np.float64]:
    matrix = np.eye(dimension)
    rows, cols = np.tril_indices(dimension, k=-1)
    matrix[rows, cols] = values
    matrix[cols, rows] = values
    return matrix


def _type_error(path: str, expected: str) -> TypeError:
    return TypeError(f"copula model: {path} must be {expected}.")


def _value_error(path: str, rule: str) -> ValueError:
    return ValueError(f"copula model: {path} {rule}.")


def _is_int(value: object) -> bool:
    return type(value) is int


def _is_number(value: object) -> bool:
    return type(value) in (int, float)


def _check_count(value: object, path: str) -> None:
    if not _is_int(value):
        raise _type_error(path, "an integer")
    if value < 0:  # type: ignore[operator]
        raise _value_error(path, "must not be negative")
    if value > _COUNT_LIMIT:  # type: ignore[operator]
        raise _value_error(path, "is above the largest supported count")


def _check_finite(value: object, path: str) -> None:
    if not _is_number(value):
        raise _type_error(path, "a number")
    if not math.isfinite(value):  # type: ignore[arg-type]
        raise _value_error(path, "must be finite")
    if type(value) is int and math.isnan(_exact_float(value)):
        raise _value_error(path, "must convert to a double exactly")


def _validate_numeric(column: ColumnMarginal, path: str) -> None:
    edges, counts = column.bin_edges, column.bin_counts
    if column.non_null_count == 0:
        raise _value_error(f"{path}.non_null_count", "must be positive for a numeric column")
    if len(edges) < 2 or len(counts) != len(edges) - 1:
        raise _value_error(f"{path}.bin_edges", "must have one more entry than bin_counts")
    for i, edge in enumerate(edges):
        _check_finite(edge, f"{path}.bin_edges[{i}]")
    if any(b < a for a, b in itertools.pairwise(edges)):
        raise _value_error(f"{path}.bin_edges", "must be non-decreasing")
    for i, count in enumerate(counts):
        _check_count(count, f"{path}.bin_counts[{i}]")
    if sum(counts) != column.non_null_count:
        raise _value_error(f"{path}.bin_counts", "must sum to non_null_count")
    if column.top_values or column.other_count != 0:
        raise _value_error(path, "carries categorical fields on a numeric column")


def _validate_categorical(column: ColumnMarginal, path: str) -> None:
    if column.non_null_count == 0 or not column.top_values:
        raise _value_error(f"{path}.top_values", "must not be empty for a categorical column")
    labels: set[str] = set()
    for i, entry in enumerate(column.top_values):
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise _type_error(f"{path}.top_values[{i}]", "a (value, count) pair")
        label, count = entry
        if type(label) is not str:
            raise _type_error(f"{path}.top_values[{i}].value", "a string")
        _check_count(count, f"{path}.top_values[{i}].count")
        if count == 0:
            raise _value_error(f"{path}.top_values[{i}].count", "must be positive")
        if label in labels:
            raise _value_error(f"{path}.top_values[{i}].value", "duplicates an earlier label")
        labels.add(label)
    canonical = sorted(column.top_values, key=lambda kv: (-kv[1], kv[0]))
    if list(column.top_values) != canonical:
        raise _value_error(f"{path}.top_values", "must be ordered by count, then label")
    if sum(c for _, c in column.top_values) + column.other_count != column.non_null_count:
        raise _value_error(
            f"{path}.top_values", "counts plus other_count must equal non_null_count"
        )
    if column.bin_edges or column.bin_counts:
        raise _value_error(path, "carries numeric fields on a categorical column")


def _validate_column(column: object, index: int, row_count: int) -> None:
    path = f"columns[{index}]"
    if not isinstance(column, ColumnMarginal):
        raise _type_error(path, "a ColumnMarginal")
    for field in ("name", "kind", "dtype"):
        if type(getattr(column, field)) is not str:
            raise _type_error(f"{path}.{field}", "a string")
    if column.kind not in KINDS:
        raise _value_error(f"{path}.kind", "is not a known kind")
    for field in ("bin_edges", "bin_counts", "top_values"):
        if not isinstance(getattr(column, field), tuple):
            raise _type_error(f"{path}.{field}", "a sequence")
    _check_count(column.null_count, f"{path}.null_count")
    _check_count(column.non_null_count, f"{path}.non_null_count")
    _check_count(column.other_count, f"{path}.other_count")
    if column.non_null_count != row_count - column.null_count:
        raise _value_error(path, "null_count plus non_null_count must equal row_count")
    if column.kind == KIND_NUMERIC:
        _validate_numeric(column, path)
    elif column.kind == KIND_CATEGORICAL:
        _validate_categorical(column, path)
    elif (
        column.non_null_count != 0
        or column.bin_edges
        or column.bin_counts
        or column.top_values
        or column.other_count != 0
    ):
        raise _value_error(path, "an empty column must have no values and no stats")


def _state_counts(column: ColumnMarginal, role: str) -> tuple[int, ...]:
    if role == ROLE_NULL:
        return (column.null_count, column.non_null_count)
    return (column.top_values[0][1], column.other_count, column.null_count)


def _observed_rows(column: ColumnMarginal, role: str, row_count: int) -> int:
    """Rows where the variable has a value; a null indicator and a state variable see every row."""
    return column.non_null_count if role == ROLE_VALUE else row_count


def _forced_suppressions(model: GaussianCopulaModel) -> set[int]:
    """Latent variables the stored marginals alone prove a floor suppresses. `pair_rows` needs the
    shared rows of each pair, which only fit can count; `_check_pair_support` bounds it."""
    forced: set[int] = set()
    for index, variable in enumerate(model.latent):
        column = model.columns[variable.column]
        if variable.role == ROLE_VALUE:
            too_fine = len(column.bin_counts) > column.non_null_count // _floors.ROWS_PER_BIN
            if too_fine or column.bin_edges[0] == column.bin_edges[-1]:
                forced.add(index)
        else:
            counts = _state_counts(column, variable.role)
            if (
                _floors.distinguishing_rows(model.row_count, counts)
                < _floors.MIN_DISTINGUISHED_ROWS
            ):
                forced.add(index)
    return forced


def _check_pair_support(model: GaussianCopulaModel, listed: set[int]) -> None:
    """Every pair of unsuppressed variables must be able to share the floor's rows."""
    layout = model.latent
    live = [i for i in range(len(layout)) if i not in listed]
    for n, i in enumerate(live):
        for j in live[n + 1 :]:
            if layout[i].column == layout[j].column:
                continue
            bound = _floors.pair_rows_bound(
                _observed_rows(model.columns[layout[i].column], layout[i].role, model.row_count),
                _observed_rows(model.columns[layout[j].column], layout[j].role, model.row_count),
            )
            if bound < _floors.MIN_PAIR_ROWS:
                raise _value_error("suppressed", "omits a pair with too few shared rows")


def _validate_correlation(model: GaussianCopulaModel, dimension: int) -> None:
    if dimension > _floors.MAX_LATENT:
        raise _value_error("columns", "describe more latent variables than the maximum")
    pairs = dimension * (dimension - 1) // 2
    if pairs > _floors.max_latent_pairs(model.row_count):
        raise _value_error("columns", "describe more latent pairs than the row budget allows")
    if not isinstance(model.correlation, tuple):
        raise _type_error("correlation", "a sequence of numbers")
    if len(model.correlation) != pairs:
        raise _value_error("correlation", "has the wrong length for the latent dimension")
    for i, value in enumerate(model.correlation):
        _check_finite(value, f"correlation[{i}]")
        if abs(value) > 1.0:
            raise _value_error(f"correlation[{i}]", "must lie in [-1, 1]")
        if round(value, _floors.RELEASE_DECIMALS) != value:
            raise _value_error(f"correlation[{i}]", "has more than the released decimals")
    matrix = _matrix_from_triangle(model.correlation, dimension)
    seen: set[int] = set()
    previous = -1
    for i, entry in enumerate(model.suppressed):
        path = f"suppressed[{i}]"
        if not isinstance(entry, Suppression):
            raise _type_error(path, "a Suppression")
        if not _is_int(entry.variable):
            raise _type_error(f"{path}.variable", "an integer")
        if not 0 <= entry.variable < dimension:
            raise _value_error(f"{path}.variable", "is not a latent variable index")
        if entry.variable in seen or entry.variable < previous:
            raise _value_error(f"{path}.variable", "must be unique and in ascending order")
        if type(entry.reason) is not str:
            raise _type_error(f"{path}.reason", "a string")
        if entry.reason not in _floors.SUPPRESSION_TOKENS:
            raise _value_error(f"{path}.reason", "is not a known suppression reason")
        row = matrix[entry.variable].copy()
        row[entry.variable] = 0.0
        if np.any(row != 0.0):
            raise _value_error(path, "names a variable with a nonzero correlation")
        seen.add(entry.variable)
        previous = entry.variable
    if not _forced_suppressions(model) <= seen:
        raise _value_error("suppressed", "omits a variable the marginals require suppressed")
    _check_pair_support(model, seen)
    if np.any(matrix[structural_zeros(model.latent)] != 0.0):
        raise _value_error("correlation", "is nonzero between a value and its own null indicator")
    if min_eigenvalue(matrix) < _floors.MIN_EIGENVALUE:
        raise _value_error("correlation", "is not positive definite with the required margin")


@dataclass(frozen=True, repr=False)
class GaussianCopulaModel:
    """A validated, immutable copula model. `repr` names columns and kinds only."""

    row_count: int
    columns: tuple[ColumnMarginal, ...]
    correlation: tuple[float, ...]
    suppressed: tuple[Suppression, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "row_count", exact_int(self.row_count))
        object.__setattr__(self, "correlation", exact_seq(self.correlation, exact_number))
        object.__setattr__(self, "suppressed", exact_seq(self.suppressed, lambda entry: entry))
        _check_count(self.row_count, "row_count")
        if self.row_count < _floors.MIN_FIT_ROWS:
            raise _value_error("row_count", "is below the minimum rows for a copula model")
        if not isinstance(self.columns, tuple) or not self.columns:
            raise _type_error("columns", "a non-empty tuple of ColumnMarginal")
        names: set[str] = set()
        for index, column in enumerate(self.columns):
            _validate_column(column, index, self.row_count)
            if column.name in names:
                raise _value_error(f"columns[{index}].name", "duplicates an earlier column")
            names.add(column.name)
        if not isinstance(self.suppressed, tuple):
            raise _type_error("suppressed", "a tuple of Suppression")
        _validate_correlation(self, len(self.latent))

    @property
    def latent(self) -> tuple[LatentVariable, ...]:
        return latent_layout(self.columns)

    def correlation_matrix(self) -> npt.NDArray[np.float64]:
        return _matrix_from_triangle(self.correlation, len(self.latent))

    def __repr__(self) -> str:
        cols = ", ".join(f"{c.name}:{c.kind}" for c in self.columns)
        return (
            f"GaussianCopulaModel(rows={self.row_count}, latent={len(self.latent)}, "
            f"suppressed={len(self.suppressed)}, columns=[{cols}])"
        )

    def to_dict(self) -> dict[str, Any]:
        return _WIRE.dump(
            _Wire(
                COPULA_MODEL_SCHEMA_VERSION,
                self.row_count,
                self.columns,
                self.correlation,
                self.suppressed,
            )
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GaussianCopulaModel:
        """Strict reader: exact schema version, exact keys, strict JSON types; never repairs.

        The wire shape is declared once below on the shared persisted-reader specs, so the writer
        cannot emit what the reader refuses."""
        wire, token = attempt(_WIRE.load, data)
        if token is not None:
            _refuse_wire(token)
        return cls(wire.row_count, wire.columns, wire.correlation, wire.suppressed)


class _Wire(NamedTuple):
    schema_version: str
    row_count: int
    columns: tuple[ColumnMarginal, ...]
    correlation: tuple[float, ...]
    suppressed: tuple[Suppression, ...]


@dataclass(frozen=True)
class _TopValue:
    value: str
    count: int


_COUNT = CountSpec(_COUNT_LIMIT)
_TEXT = ShapedSpec(".*", lambda value: True)


class _NumberSpec:
    """A finite JSON number as a float. An integer must convert to binary64 exactly: a lossy
    conversion could reorder or merge bin edges, so it is refused rather than rounded."""

    def load(self, raw: Any) -> float:
        kind = type(raw)
        if kind is float:
            number = raw
        elif kind is int:
            number = _exact_float(raw)
        else:
            raise SpecRefusedError("wrong_type")
        if not math.isfinite(number):
            raise SpecRefusedError("out_of_range")
        return number

    def dump(self, value: Any) -> Any:
        return value

    def describe(self) -> str:
        return "finite_number"


def _exact_float(raw: int) -> float:
    try:
        number = float(raw)
    except OverflowError:
        return math.inf
    return number if int(number) == raw else math.nan


class _TopValueSpec:
    _OBJECT = ObjectSpec(_TopValue, (("value", _TEXT), ("count", _COUNT)))

    def load(self, raw: Any) -> tuple[str, int]:
        found = self._OBJECT.load(raw)
        return (found.value, found.count)

    def dump(self, value: Any) -> Any:
        return self._OBJECT.dump(_TopValue(*value))

    def describe(self) -> str:
        return "top_value"


_NUMBER = _NumberSpec()
_COMMON_FIELDS: tuple[tuple[str, Spec], ...] = (
    ("name", _TEXT),
    ("dtype", _TEXT),
    ("null_count", _COUNT),
    ("non_null_count", _COUNT),
)


def _column_object(kind: str, extra: tuple[tuple[str, Spec], ...]) -> ObjectSpec:
    return ObjectSpec(ColumnMarginal, (("kind", ExactSpec(kind)), *_COMMON_FIELDS, *extra))


_COLUMN_BY_KIND = {
    KIND_NUMERIC: _column_object(
        KIND_NUMERIC,
        (("bin_edges", ListSpec(_NUMBER)), ("bin_counts", ListSpec(_COUNT))),
    ),
    KIND_CATEGORICAL: _column_object(
        KIND_CATEGORICAL,
        (("top_values", ListSpec(_TopValueSpec())), ("other_count", _COUNT)),
    ),
    KIND_EMPTY: _column_object(KIND_EMPTY, ()),
}


class _ColumnSpec:
    """Picks the column shape by its `kind`; an unknown kind is a closed-token refusal."""

    def load(self, raw: Any) -> ColumnMarginal:
        if type(raw) is not dict:
            raise SpecRefusedError("wrong_type")
        kind = raw.get("kind")
        if type(kind) is not str or kind not in _COLUMN_BY_KIND:
            raise SpecRefusedError("bad_token")
        loaded: ColumnMarginal = _COLUMN_BY_KIND[kind].load(raw)
        return loaded

    def dump(self, value: Any) -> Any:
        if type(value) is not ColumnMarginal or value.kind not in _COLUMN_BY_KIND:
            raise SpecRefusedError("wrong_type")
        return _COLUMN_BY_KIND[value.kind].dump(value)

    def describe(self) -> str:
        return "column"


_SUPPRESSION = ObjectSpec(
    Suppression,
    (
        ("variable", CountSpec(_floors.MAX_LATENT)),
        ("reason", OneOfSpec(tuple(sorted(_floors.SUPPRESSION_TOKENS)))),
    ),
)
_WIRE = ObjectSpec(
    _Wire,
    (
        ("schema_version", ExactSpec(COPULA_MODEL_SCHEMA_VERSION)),
        ("row_count", _COUNT),
        ("columns", ListSpec(_ColumnSpec())),
        ("correlation", ListSpec(_NUMBER)),
        ("suppressed", ListSpec(_SUPPRESSION)),
    ),
)


def _refuse_wire(check: str) -> NoReturn:
    # Raised outside the spec handler so no exception context holds a byte of the record.
    if check == "wrong_type":
        raise _type_error("model", "built from exact JSON types")
    raise _value_error("model", f"was refused by the strict reader ({check})")
