"""One frozen descriptor per native masking operator: the single home of shared per-operator facts.

Before this module the same facts (operator id, backend, compiled kernel, resident types,
assembly shape, provider allowlist) were hand-written in about a dozen parallel tables, so
adding an operator edited 8-14 files and a missed table drifted silently. Each of those
tables is now a one-line derivation over `OPERATORS`, keeping its old name and type.

Adding an operator means one `OperatorSpec` here plus its kernel-call branch and its
route-specific gates. Route-specific contracts (chunked source-type domains, degenerate
output handling, the two evidence records, missing-companion handling, date_shift's error
channel, group_key's sibling check) deliberately stay in their route modules.

Leaf module: stdlib and pyarrow only. Cheap unified-slice admission imports this at process
start and must never reach `execution.physical`, and the backend vocabulary lives here
because `native/_chunked_evidence.py` (which imports the planner) cannot be imported back
without a cycle. `native/_chunked_evidence.py` re-exports the vocabulary names.
"""

from __future__ import annotations

from collections.abc import Mapping, Sized
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol

import pyarrow as pa

__all__ = [
    "ARROW_PYTHON",
    "COMPILED_BACKENDS",
    "DETERMINISTIC_FAKER_SOURCE_TYPES",
    "NOT_OBSERVED",
    "OPERATORS",
    "PANDAS_ORACLE",
    "POSITIONAL_FAKER_SOURCE_TYPES",
    "PYTHON_PANDAS",
    "PYTHON_SCALAR",
    "RUST_COMPANION",
    "RUST_POOL_SELECT",
    "Observed",
    "OperatorSpec",
    "operator_spec",
    "record_observed",
    "strongest",
]

# The backend vocabulary the chunked route's evidence and the unified slice share.
RUST_COMPANION: Final = "rust_companion"
RUST_POOL_SELECT: Final = "rust_pool_select"
ARROW_PYTHON: Final = "arrow_python"
PANDAS_ORACLE: Final = "pandas_oracle"
# A masked column no lane observed running (sequential and streamed out-of-core publish no
# dispatch evidence): the summary says so rather than imply a backend.
NOT_OBSERVED: Final = "not_observed"
# The out-of-core route's per-value Python kernels (`kernel/_scalar`): neither the pandas oracle nor
# an Arrow-Python kernel, so its hash loop must not borrow either label in caller-visible evidence.
PYTHON_SCALAR: Final = "python_scalar"
# The out-of-core route's declined bucket_perturb path: `apply_bucket_perturb` over a pandas Series.
# Not the whole-frame pandas oracle route, and not a per-value scalar loop either.
PYTHON_PANDAS: Final = "python_pandas"

Shape = Literal["kernel", "pool"]
RequiredKernel = Literal["crypto", "index", "raw_hex", "fpe"]
AssemblyShape = Literal["tokenizing", "null_on_empty", "type_preserving", "label_typed"]


@dataclass(frozen=True)
class OperatorSpec:
    """The facts about one native slice operator that more than one module needs.

    `unified_resident_types` is the target-column type domain the unified slice admits;
    for passthrough it applies only to a column in the unified frame (one a rule reads),
    because a passthrough column outside the frame is written from the source in any type;
    `None` means "no target type gate", which is group_key (its admission checks the
    sibling column instead, so it has no entry in the derived table).
    `required_kernel` names the compiled kernel the operator loads, `None` for the
    pure-Arrow operators. `positive_kernel_evidence` marks operators whose "compiled kernel
    ran" claim must be observed rather than inferred. `routed_diagnostics` lists the
    diagnostic obligations the unified coordinator routes for the operator (a policy)."""

    strategy: str
    operator_id: str
    shape: Shape
    planned_backend: str
    required_kernel: RequiredKernel | None
    positive_kernel_evidence: bool
    unified_resident_types: frozenset[pa.DataType] | None
    full_frame_assembly: AssemblyShape
    provider_allowlist: frozenset[str] | None = None
    # The wider source-type domain of the position-keyed variant, which reads only its source's
    # null mask. `None` means the variant has no domain of its own.
    positional_resident_types: frozenset[pa.DataType] | None = None
    # The source-type domain of the DETERMINISTIC variant, which keys from the source VALUE
    # (C5c-ii: string plus bool/int/uint). `None` means the operator has no deterministic domain
    # of its own, so the plain `unified_resident_types` applies.
    deterministic_resident_types: frozenset[pa.DataType] | None = None
    # Diagnostic obligations the unified-slice coordinator actually ROUTES for this
    # operator. A coordinator policy, not a capability fact: an operator whose
    # capabilities declare any diagnostic outside this set declines the unified slice.
    routed_diagnostics: frozenset[str] = frozenset()
    # fpe only: the checksum schemes the compiled kernel runs. A scheme missing here declines to
    # the oracle. Read only by `native._operator_config_rejections.fpe_checksum_rejection`.
    checksum_schemes: frozenset[str] = frozenset()


_STRING_ONLY = frozenset({pa.string()})

# Source families whose pandas missingness the positional Faker step takes from the oracle's own
# conversion. Explicit instances, not a predicate: the registry compares exact datatypes.
POSITIONAL_FAKER_SOURCE_TYPES: Final = frozenset(
    {
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.uint64(),
        pa.bool_(),
        pa.float32(),
        pa.float64(),
    }
)

# The source families the numeric bucket admission accepts for `bucketize` and `top_code`: signed
# ints to int64, unsigned ints to uint32 (uint64 can exceed the exact-integer bound) and float64. Wider or narrower numeric
# families, decimals and bool stay on the oracle, named by `route/source_type_not_numeric`.
NUMERIC_BUCKET_SOURCE_TYPES: Final = frozenset(
    {
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.float64(),
    }
)

# C5c-ii: the DETERMINISTIC-Faker source families. bool/signed int/unsigned int only: the draw
# keys from the source VALUE through `_canonicalize_source`, which hard-errors on float and has no
# proven temporal sentinel path yet, so float and temporal are NOT admitted (unlike the
# position-keyed variant, which reads only the null mask and so admits float).
DETERMINISTIC_FAKER_SOURCE_TYPES: Final = frozenset(
    {
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.uint64(),
        pa.bool_(),
    }
)

_SPECS = (
    OperatorSpec(
        strategy="passthrough",
        operator_id="native_passthrough",
        shape="kernel",
        planned_backend=ARROW_PYTHON,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=frozenset({pa.string(), pa.int64(), pa.bool_()}),
        full_frame_assembly="type_preserving",
    ),
    OperatorSpec(
        strategy="redact",
        operator_id="native_redact",
        shape="kernel",
        planned_backend=ARROW_PYTHON,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        full_frame_assembly="tokenizing",
    ),
    OperatorSpec(
        strategy="truncate",
        operator_id="native_truncate",
        shape="kernel",
        planned_backend=ARROW_PYTHON,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        full_frame_assembly="tokenizing",
    ),
    OperatorSpec(
        strategy="text_redact",
        operator_id="native_text_redact",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        # The oracle assigns an object column, so an empty or all-null result is Arrow null.
        full_frame_assembly="null_on_empty",
    ),
    OperatorSpec(
        strategy="text_mask",
        operator_id="native_text_mask",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        # The handler assigns a fresh object column, so an empty or all-null result is Arrow
        # null on the full-frame route (same as text_redact); the chunked route pins string.
        full_frame_assembly="null_on_empty",
        # text_mask's handler builds one aggregate sub-floor warning per column, outside
        # `mask_cell` (Python-computed, transported on `ExecutionResult.warnings`, never on the
        # output). Declared here together with the capability warning so unified admission
        # routes it instead of declining (C6b-i).
        routed_diagnostics=frozenset({"reduce_warning:text_mask_sub_floor_span_handled"}),
    ),
    OperatorSpec(
        strategy="hash",
        operator_id="native_keyed_hash",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="crypto",
        positive_kernel_evidence=True,
        unified_resident_types=frozenset({pa.string(), pa.int64()}),
        full_frame_assembly="tokenizing",
    ),
    OperatorSpec(
        strategy="faker",
        operator_id="native_faker_select",
        shape="pool",
        planned_backend=RUST_POOL_SELECT,
        required_kernel="index",
        positive_kernel_evidence=True,
        unified_resident_types=_STRING_ONLY,
        full_frame_assembly="tokenizing",
        positional_resident_types=_STRING_ONLY | POSITIONAL_FAKER_SOURCE_TYPES,
        deterministic_resident_types=_STRING_ONLY | DETERMINISTIC_FAKER_SOURCE_TYPES,
        # The string-pool providers proven by tests/parity/test_faker_native_widen.py. Every
        # other pool_native provider is rejected with a coded reason rather than silently
        # admitted; tests/sentry/defects/test_faker_native_allowlist_total.py walks the live
        # registry so a new pool_native provider must be listed here or excluded there.
        provider_allowlist=frozenset(
            {
                "person_first_name",
                "person_first_name_female",
                "person_first_name_male",
                "person_last_name",
                "person_name",
                "person_full_name",
                "person_email",
                "person_phone",
                "address_street",
                "address_city",
                "address_state",
                "address_zip",
                "synthetic_account_number",
                "synthetic_member_id",
                "synthetic_plan_id",
                "lorem_text",
            }
        ),
    ),
    OperatorSpec(
        strategy="categorical",
        operator_id="native_categorical",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="index",
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        full_frame_assembly="label_typed",
    ),
    OperatorSpec(
        strategy="bucket_perturb",
        operator_id="native_bucket_perturb",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="index",
        positive_kernel_evidence=False,
        unified_resident_types=_STRING_ONLY,
        # Differs from the tokenizing operators only on an empty column: it passes its
        # source object series through, which becomes an Arrow null column.
        full_frame_assembly="null_on_empty",
        routed_diagnostics=frozenset({"reduce_row_error:format_error"}),
    ),
    OperatorSpec(
        strategy="group_key",
        operator_id="native_group_key",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="raw_hex",
        positive_kernel_evidence=False,
        unified_resident_types=None,
        full_frame_assembly="tokenizing",
    ),
    OperatorSpec(
        strategy="date_shift",
        operator_id="native_date_shift",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="index",
        positive_kernel_evidence=False,
        unified_resident_types=frozenset({pa.string(), pa.date32()}),
        full_frame_assembly="tokenizing",
        routed_diagnostics=frozenset({"reduce_row_error:format_error"}),
    ),
    OperatorSpec(
        strategy="fpe",
        operator_id="native_fpe",
        shape="kernel",
        planned_backend=RUST_COMPANION,
        required_kernel="fpe",
        # The compiled FF1 kernel runs over the source column, so its "the compiled kernel
        # ran" claim is observed (like hash), never inferred.
        positive_kernel_evidence=True,
        unified_resident_types=_STRING_ONLY,
        # The handler assigns a fresh Python list (`df[column] = out`), so an empty column
        # rounds through pandas as float64, an all-null one as null, an all-empty one as string
        # -- exactly the tokenizing reconciliation (C6a plan §3i). fpe stays OUT of the chunked
        # string-pinning set; its degenerate chunk types are reconciled in `_chunk_masking`.
        full_frame_assembly="tokenizing",
        checksum_schemes=frozenset({"luhn", "npi", "ean13", "gtin", "isbn13", "vin"}),
        # fpe emits two residual-risk warnings (Python-computed, transported on
        # `ExecutionResult.warnings`, never on the output); the fail-closed kill is a
        # `StrategyError`, not a routed RowError, so it carries no row-error obligation.
        routed_diagnostics=frozenset(
            {
                "reduce_warning:fpe_join_group_active",
                "reduce_warning:fpe_partial_plaintext_disclosure",
            }
        ),
    ),
)

# Operators the chunked routes run natively and the unified slice does not take yet (A6 moves
# them into `_SPECS`). Kept apart so `OPERATORS`, the unified slice's table, never admits them.
_CHUNKED_ONLY_SPECS = (
    OperatorSpec(
        strategy="top_code",
        operator_id="native_top_code",
        shape="kernel",
        planned_backend=ARROW_PYTHON,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=NUMERIC_BUCKET_SOURCE_TYPES,
        # The oracle assigns a fresh object column, so an empty or all-null result is Arrow null.
        full_frame_assembly="null_on_empty",
    ),
    OperatorSpec(
        strategy="bucketize",
        operator_id="native_bucketize",
        shape="kernel",
        planned_backend=ARROW_PYTHON,
        required_kernel=None,
        positive_kernel_evidence=False,
        unified_resident_types=NUMERIC_BUCKET_SOURCE_TYPES,
        # Same fresh object column as `top_code`: an empty or all-null result is Arrow null.
        full_frame_assembly="null_on_empty",
    ),
)

# Keyed by strategy. Read-only so a consumer cannot mutate the shared facts.
OPERATORS: Final[Mapping[str, OperatorSpec]] = MappingProxyType(
    {spec.strategy: spec for spec in _SPECS}
)

# Every operator a chunked route may run natively: the unified slice's plus the chunked-only ones.
NATIVE_OPERATORS: Final[Mapping[str, OperatorSpec]] = MappingProxyType(
    {spec.strategy: spec for spec in (*_SPECS, *_CHUNKED_ONLY_SPECS)}
)

# The strategies whose source type the numeric bucket admission gates: every row that takes the
# numeric domain. Derived, so registering a row puts it under the gate with no second list.
NUMERIC_BUCKET_STRATEGIES: Final = frozenset(
    spec.strategy
    for spec in NATIVE_OPERATORS.values()
    if spec.unified_resident_types == NUMERIC_BUCKET_SOURCE_TYPES
)

# The backends a compiled kernel runs under: an operator that names a required kernel plans one.
COMPILED_BACKENDS: Final = frozenset(
    spec.planned_backend for spec in OPERATORS.values() if spec.required_kernel is not None
)


def operator_spec(strategy: str) -> OperatorSpec:
    """The descriptor for `strategy`; raises `KeyError` for a strategy with no native slice operator."""
    return OPERATORS[strategy]


def is_label_typed(strategy: str) -> bool:
    """True when `strategy` builds its output column in the label type, so an empty or all-null
    column keeps that type. Shadow assembly and unified reconstruction both read this one rule."""
    spec = OPERATORS.get(strategy)
    return spec is not None and spec.full_frame_assembly == "label_typed"


class _NamesBackend(Protocol):
    @property
    def backend(self) -> str | None: ...

    @property
    def out(self) -> Sized: ...


@dataclass(frozen=True)
class Observed:
    """A backend a lane saw run: the only thing `record_observed` accepts.

    A kernel step names its own backend in its return value (`StepResult.backend`) and callers
    copy it, so a planned, declared or admitted backend (a plain string) cannot become
    evidence: `mypy` rejects it and a sentry pins the call sites. `from_step`: the step's own
    backend, None when it observed nothing. `dispatched`: a completed adapter dispatch.
    `folded`: an entry a lane already published, re-read when chunks, batches or tables are
    merged. `rows` is the row count the work site processed: `record_observed` writes nothing for
    0, so no call site can claim a backend for an empty input."""

    backend: str
    rows: int

    @classmethod
    def from_step(cls, step: _NamesBackend) -> Observed | None:
        return None if step.backend is None else cls(step.backend, len(step.out))

    @classmethod
    def dispatched(cls, backend: str, rows: int) -> Observed:
        return cls(backend, rows)

    @classmethod
    def folded(cls, backend: str | None) -> Observed | None:
        # A published entry already passed the row guard when it was written.
        return None if backend is None else cls(backend, 1)


def _rank(backend: str) -> int:
    return 2 if backend in COMPILED_BACKENDS else 1 if backend == ARROW_PYTHON else 0


def strongest(have: Observed | None, new: Observed | None) -> Observed | None:
    """The stronger of two observations, so a fold does not depend on arrival order."""
    if new is None or have is None:
        return new if have is None else have
    return new if (_rank(new.backend), new.backend) > (_rank(have.backend), have.backend) else have


def record_observed(entry: dict[str, Any], observed: Observed | None) -> None:
    """The one writer of a column entry's `executed_backend` (a sentry pins it).

    `observed` is what a lane saw run (see `Observed`). None, or an observation over 0 rows,
    means no work ran and writes nothing, so an unselected `when:`, an empty input or a carried
    column never reports a backend. The strongest observation wins (`strongest`: a compiled
    backend, then Arrow work in Python, then the oracle), so the result does not depend on the
    order of chunks, batches or tables; the oracle fills only an empty slot."""
    if observed is None or observed.rows <= 0:
        return
    best = strongest(Observed.folded(entry.get("executed_backend")), observed)
    if best is not None:
        entry["executed_backend"] = best.backend
