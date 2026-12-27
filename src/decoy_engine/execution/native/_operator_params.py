"""Resolved per-operator parameters, shared by both native routes.

Each native operator needs the same few facts before it can call its kernel: config defaults,
coercions and a namespace. One frozen dataclass per operator holds them resolved, and
`resolve_operator_params` is the only place a default is written, so the unified full-frame
route (which resolves when it binds a node) and the chunked route (which resolves once per
table) cannot drift apart.

The resolver resolves; it never validates or declines. Declining is admission's job and the
chunked entry's tolerant categorical preparation, so moving a default here cannot change which
route a table takes. It reads no key material: a keyed operator's secret stays in the run
context and only its namespace lands here.

A leaf module: it imports `_categorical_prepared`, the date_shift defaults and the operator
registry, never the kernels or anything under `execution.physical`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import pyarrow as pa

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution._operator_registry import (
    ARROW_PYTHON,
    NATIVE_OPERATORS,
    RUST_COMPANION,
    RUST_POOL_SELECT,
)
from decoy_engine.execution._strategies import (
    resolve_bucketize_settings,
    resolve_top_code_settings,
)
from decoy_engine.execution._strategies._faker_positional import faker_selection_namespace
from decoy_engine.execution._strategies._text_redact import _DEFAULT_TOKEN
from decoy_engine.execution.native._categorical_prepared import PreparedCategorical
from decoy_engine.generation.pool import ComputedDrawSpec
from decoy_engine.transforms._fpe_checksum import raw_keep_bin
from decoy_engine.transforms.date_preserve import DateDomain, date_domain_from_config
from decoy_engine.transforms.date_shift import shift_window

if TYPE_CHECKING:
    from decoy_engine.execution.native._crypto_ext import FpeRowError, KeyedDerivationKernel

__all__ = [
    "BucketPerturbParams",
    "BucketizeParams",
    "CategoricalParams",
    "ComputedDrawSource",
    "DateShiftParams",
    "FakerParams",
    "FpeParams",
    "GroupKeyParams",
    "HashParams",
    "OperatorParams",
    "PassthroughParams",
    "RedactParams",
    "StepResult",
    "TextMaskParams",
    "TextRedactParams",
    "TopCodeParams",
    "TruncateParams",
    "arrow_backend",
    "companion_if_rows",
    "derive_result",
    "is_positional_faker_seed",
    "positional_faker_params",
    "resolve_operator_params",
    "resolve_params_by_column",
    "text_backend",
]


@dataclass(frozen=True)
class PassthroughParams:
    strategy: ClassVar[str] = "passthrough"


@dataclass(frozen=True)
class RedactParams:
    strategy: ClassVar[str] = "redact"
    redact_with: Any


@dataclass(frozen=True)
class TruncateParams:
    strategy: ClassVar[str] = "truncate"
    length: int
    keep: str
    mask_char: Any


@dataclass(frozen=True)
class TextRedactParams:
    strategy: ClassVar[str] = "text_redact"
    # None runs every detector. The empty-list-means-all rule is applied once, by the resolver.
    detectors: tuple[str, ...] | None
    token: str
    label_token: bool


@dataclass(frozen=True)
class TextMaskParams:
    strategy: ClassVar[str] = "text_mask"
    # The resolved config the shipped `TextMaskHandler` reads, carried so `native_text_mask`
    # reproduces the handler per cell (ner declines to the oracle at admission, so it is absent
    # here). `None` detectors runs every span detector; the empty-list-means-all rule is applied
    # once, by the resolver. `per_detector_strategy` is the sorted items of the override map
    # (rebuilt into a dict before the per-cell call). `date_shift_bounds` carries exactly the
    # `min_days`/`max_days` keys the config PRESENTS (value included even when null), mirroring the
    # handler's `if key in cfg` so an absent bound defaults and a present-null bound passes through.
    detectors: tuple[str, ...] | None
    per_detector_strategy: tuple[tuple[str, str], ...]
    unmatched_span_policy: str
    token: str
    date_shift_bounds: tuple[tuple[str, int | None], ...]
    sub_floor_span_policy: str | None
    # The target column name, used for the fail-closed `StrategyError` context and the
    # per-column sub-floor warning, exactly as the handler frames them.
    column: str


@dataclass(frozen=True)
class HashParams:
    strategy: ClassVar[str] = "hash"
    namespace: str | None
    truncate: Any


@dataclass(frozen=True)
class FakerParams:
    strategy: ClassVar[str] = "faker"
    # The CONFIGURED namespace: the pool identity and the deterministic draw read it.
    namespace: str | None
    # A non-deterministic REUSE column draws by row position, keyed on `job_seed`, from the
    # selection namespace (the configured one, else the per-table default).
    positional: bool = False
    selection_namespace: str | None = None


@dataclass(frozen=True)
class ComputedDrawSource:
    """What a computed faker column draws from, in the place of a `ValuePool`: the draw spec,
    and the compiled hash kernel when the draw is a uuid (None for a choice)."""

    spec: ComputedDrawSpec
    hash_kernel: KeyedDerivationKernel | None


@dataclass(frozen=True)
class CategoricalParams:
    strategy: ClassVar[str] = "categorical"
    prepared: PreparedCategorical
    namespace: str | None


@dataclass(frozen=True)
class BucketPerturbParams:
    strategy: ClassVar[str] = "bucket_perturb"
    bucket: str
    date_format: str
    namespace: str | None
    # The column's range and its D1c sentinel dates (emitted unchanged), resolved once.
    domain: DateDomain

    @property
    def preserve(self) -> DateDomain | None:
        """The domain when the column declares sentinels, else None."""
        return self.domain if self.domain.sentinels else None


@dataclass(frozen=True)
class GroupKeyParams:
    strategy: ClassVar[str] = "group_key"
    group_by: str
    length: int
    prefix: str
    # The draw namespace: the oracle ignores the plan namespace and keys on the TARGET column's
    # own name. It is the engine's own, so the reserved-name check does not read it.
    namespace: str
    # The namespace the plan carries, which that check reads.
    configured_namespace: str | None = None


@dataclass(frozen=True)
class DateShiftParams:
    strategy: ClassVar[str] = "date_shift"
    min_days: int
    max_days: int
    namespace: str | None
    domain: DateDomain

    @property
    def preserve(self) -> DateDomain | None:
        """The domain when the column declares sentinels, else None."""
        return self.domain if self.domain.sentinels else None


@dataclass(frozen=True)
class FpeParams:
    strategy: ClassVar[str] = "fpe"
    # The key derives one FF1 key per (mask_key, namespace); a None namespace fails closed at
    # the kernel the way the oracle handler does (`fpe_requires_namespace`).
    namespace: str | None
    # The deployable-profile config, resolved exactly as `FpeConfig.from_mapping` / the handler:
    # a named preset or a literal charset, the separator / luhn flags, and the checksum / join
    # group. `checksum` is forwarded to the kernel unchanged; the one checksum decision
    # (`fpe_checksum_rejection`) already decided at admission whether the column runs native.
    charset: str
    preserve_separators: bool
    validate_luhn: bool
    checksum: str | None
    join_group: str | None
    # The target column name, framed into the per-column FF1 tweak (the join group replaces it
    # when set, so grouped columns share ciphertext).
    tweak_column: str
    # Unvalidated, as on `FpeConfig`; it rides with `checksum`, so it never reaches here.
    keep_bin: Any = None


@dataclass(frozen=True)
class BucketizeParams:
    strategy: ClassVar[str] = "bucketize"
    # Copied field for field from `BucketizeSettings`, the one object the handler reads.
    width: int | float
    fmt: str
    declared_integer_output: bool


@dataclass(frozen=True)
class TopCodeParams:
    strategy: ClassVar[str] = "top_code"
    # Copied field for field from `TopCodeSettings`, the one object the handler reads.
    cap: int | float
    over_label: str
    floor: int | float | None
    under_label: str | None


OperatorParams = (
    PassthroughParams
    | RedactParams
    | TruncateParams
    | TextRedactParams
    | TextMaskParams
    | HashParams
    | FakerParams
    | FpeParams
    | CategoricalParams
    | BucketPerturbParams
    | GroupKeyParams
    | DateShiftParams
    | BucketizeParams
    | TopCodeParams
)


def _resolve_truncate_keep(cfg: Mapping[str, Any]) -> str:
    """Resolve the legacy `from_end` key to `keep` the way `TruncateHandler.run`
    does: an explicit `keep` wins; otherwise `from_end` maps tail/head.

    This is only the from_end->keep RESOLUTION, not the config VALIDATION: an
    invalid `keep` is rejected upstream at admission (Task 2.6's
    `truncate_config_rejection`, which reroutes the table before it reaches here)
    and again by `native_truncate` itself, so a bad value never reaches this
    admitted-only path.
    """
    keep = cfg.get("keep")
    if keep is not None:
        return keep
    return "tail" if bool(cfg.get("from_end", False)) else "head"


def resolve_operator_params(
    strategy: str,
    *,
    target: str,
    provider_config: Mapping[str, Any],
    namespace: str | None,
    prepared_categorical: PreparedCategorical | None = None,
    date_shape: ColumnShape | None = None,
) -> OperatorParams:
    """The resolved parameters of one admitted column.

    `target` is the column the operator writes (group_key's namespace is derived from it).
    `prepared_categorical` is the artifact the caller already holds for a categorical column:
    unified binding takes it from `prepare_categorical`, the chunked route from
    `prepared_categoricals`. Its absence is a wiring bug, never an input condition.
    `date_shape` is the plan's native date shape of a date_shift column (`None` for text).
    """
    cfg = provider_config
    if strategy == PassthroughParams.strategy:
        return PassthroughParams()
    if strategy == RedactParams.strategy:
        return RedactParams(cfg.get("redact_with", "REDACTED"))
    if strategy == TruncateParams.strategy:
        # Admission proved `length` a positive int; `native_truncate` re-validates it anyway.
        length = cfg.get("length")
        return TruncateParams(
            length if isinstance(length, int) else 0,
            _resolve_truncate_keep(cfg),
            cfg.get("mask_char"),
        )
    if strategy == TextRedactParams.strategy:
        # The oracle's normalization (`TextRedactHandler.run`): an empty list means every
        # detector, never none, and a value that is not a list or tuple means every detector
        # too (admission excludes it, so only the all-detectors reading is reachable).
        raw = cfg.get("detectors")
        detectors = tuple(str(d) for d in raw) or None if isinstance(raw, (list, tuple)) else None
        return TextRedactParams(
            detectors, cfg.get("token", _DEFAULT_TOKEN), bool(cfg.get("label_token", False))
        )
    if strategy == TextMaskParams.strategy:
        # Mirrors `TextMaskHandler.run`'s cfg reading: detectors normalize as text_redact's do
        # (empty list / non-list means every detector), the token and unmatched policy coerce to
        # str with the shipped defaults, the per-detector overrides pass through unchanged, and
        # `date_shift_bounds` captures exactly the min_days/max_days keys the config PRESENTS
        # (handler's `if key in cfg`). `ner` never reaches here (declines to the oracle, 3c).
        raw = cfg.get("detectors")
        detectors = tuple(str(d) for d in raw) or None if isinstance(raw, (list, tuple)) else None
        per = dict(cfg.get("per_detector_strategy") or {})
        sub_floor = cfg.get("sub_floor_span")
        return TextMaskParams(
            detectors=detectors,
            per_detector_strategy=tuple(per.items()),
            unmatched_span_policy=str(cfg.get("unmatched_span_policy", "redact")),
            token=str(cfg.get("token", _DEFAULT_TOKEN)),
            date_shift_bounds=tuple((k, cfg[k]) for k in ("min_days", "max_days") if k in cfg),
            sub_floor_span_policy=str(sub_floor) if sub_floor is not None else None,
            column=target,
        )
    if strategy == HashParams.strategy:
        return HashParams(namespace, cfg.get("truncate"))
    if strategy == FpeParams.strategy:
        # The same defaults `FpeConfig.from_mapping` / the shipped handler read.
        return FpeParams(
            namespace=namespace,
            charset=cfg.get("charset", "digits"),
            preserve_separators=bool(cfg.get("preserve_separators", True)),
            validate_luhn=bool(cfg.get("validate_luhn", False)),
            checksum=cfg.get("checksum") or None,
            join_group=cfg.get("fpe_join_group") or None,
            tweak_column=target,
            keep_bin=raw_keep_bin(cfg),
        )
    if strategy == FakerParams.strategy:
        return FakerParams(namespace)
    if strategy == CategoricalParams.strategy:
        if prepared_categorical is None:  # pragma: no cover - callers hold it by admission
            raise AssertionError(
                f"categorical column {target!r} reached the parameter resolver with no "
                "prepared categories; the caller must pass the prepare_categorical artifact."
            )
        return CategoricalParams(prepared_categorical, namespace)
    if strategy == BucketPerturbParams.strategy:
        # Admission declined an invalid `preserve_values`, so this only ever sees a valid one.
        return BucketPerturbParams(
            str(cfg.get("bucket", "month")),
            cfg["date_format"],
            namespace,
            date_domain_from_config(cfg, strategy="bucket_perturb"),
        )
    if strategy == GroupKeyParams.strategy:
        return GroupKeyParams(
            cfg["group_by"],
            cfg.get("length", 16),
            # The oracle and the full-frame binding both str() the prefix: None -> "None".
            str(cfg.get("prefix", "")),
            f"group_key/{target}",
            configured_namespace=namespace,
        )
    if strategy == DateShiftParams.strategy:
        min_days, max_days = shift_window(cfg)
        return DateShiftParams(
            min_days,
            max_days,
            namespace,
            date_domain_from_config(cfg, strategy="date_shift", shape=date_shape),
        )
    if strategy == BucketizeParams.strategy:
        # Admission declined an oversized width and a declared integer output, so the settings
        # resolve here exactly as the handler resolves them.
        bucketize = resolve_bucketize_settings(cfg, target)
        return BucketizeParams(bucketize.width, bucketize.fmt, bucketize.declared_integer_output)
    if strategy == TopCodeParams.strategy:
        top_code = resolve_top_code_settings(cfg, target)
        return TopCodeParams(
            top_code.cap, top_code.over_label, top_code.floor, top_code.under_label
        )
    raise AssertionError(f"no native operator parameters for strategy {strategy!r}")


def is_positional_faker_seed(seed: Any) -> bool:
    """The oracle's gate for the position-keyed draw: a non-deterministic REUSE faker."""
    return bool(
        seed.strategy == "faker" and not seed.deterministic and seed.cardinality_mode == "reuse"
    )


def positional_faker_params(seed: Any, *, table: str | None, column: str) -> FakerParams:
    """The parameters of a position-keyed faker column: the oracle's own default-namespace
    function, so every route that builds them cannot spell the selection namespace
    differently."""
    if table is None:  # pragma: no cover - every caller knows its table
        raise AssertionError(
            f"positional faker column {column!r} reached the parameter resolver with no table; "
            "its default selection namespace is keyed on the table."
        )
    return FakerParams(
        seed.namespace,
        positional=True,
        selection_namespace=faker_selection_namespace(table, column, seed.namespace),
    )


def resolve_params_by_column(
    col_seed_by_name: Mapping[str, Any],
    prepared_categoricals: Mapping[str, PreparedCategorical],
    *,
    excluded: frozenset[str],
    table: str | None = None,
    date_shapes: Mapping[str, ColumnShape] | None = None,
) -> dict[str, OperatorParams]:
    """Parameters for every configured column of one table, resolved once for the whole run
    (defaults, coercions and namespaces never change between chunks).

    A column is left out when it is `excluded` (unconfigured passthrough, stored index), when
    its strategy is not a native operator, or when it is a categorical the chunked entry did
    not prepare. The route then fails closed on the missing entry, as it did when it looked
    these up per chunk. `table` keys the default selection namespace of a position-keyed faker.
    """
    params: dict[str, OperatorParams] = {}
    for name, seed in col_seed_by_name.items():
        if name in excluded or seed.strategy not in NATIVE_OPERATORS:
            continue
        if seed.strategy == "categorical" and name not in prepared_categoricals:
            continue
        if is_positional_faker_seed(seed):
            params[name] = positional_faker_params(seed, table=table, column=name)
            continue
        params[name] = resolve_operator_params(
            seed.strategy,
            target=name,
            provider_config=provider_config_to_dict(seed.provider_config),
            namespace=seed.namespace,
            prepared_categorical=prepared_categoricals.get(name),
            date_shape=(date_shapes or {}).get(name),
        )
    return params


# What one kernel step returns. `StepResult.backend` is the witness: the step that ran a kernel
# names its own backend and every caller copies it, so nothing derives a backend from a plan, an
# admission or a parameter type. `_operator_step` builds every `StepResult` (a sentry pins it).
@dataclass(frozen=True)
class StepResult:
    # A text strategy may hand back several pieces (a ChunkedArray) when its output would not fit
    # one 32-bit-offset array; every consumer takes either.
    out: pa.Array | pa.ChunkedArray
    # The backend this step itself ran, named here and copied by every caller; nothing derives
    # one from a plan, an admission or a parameter type. None: nothing was observed (zero rows,
    # no row selected, or an unkeyed transform that makes no claim).
    backend: str | None
    # Batch-local positions of non-null date_shift or bucket_perturb values that did not parse.
    format_error_positions: tuple[int, ...] = ()
    # text_mask's per-detector sub-floor counts for THIS batch/chunk, built by the handler
    # OUTSIDE `mask_cell`. The unified route sums them across a column's batches into one warning;
    # the chunked route builds one warning per chunk. `None` for every other operator.
    text_mask_notices: dict[str, int] | None = None
    # The compiled FF1 kernel's per-row failures, DISTINCT from `format_error_positions`:
    # date_shift survives-and-reports a format error, fpe fail-closed KILLS on the first one
    # (C6a plan §3d). Each route maps a non-empty set to a `StrategyError` via `_fpe_route`.
    fpe_errors: tuple[FpeRowError, ...] = ()
    # D1c: rows this batch emitted unchanged because they matched `preserve_values` (a count,
    # never a value). Zero for every column that does not opt in.
    preserved_rows: int = 0
    top_code_counts: tuple[int, int] | None = None  # (over, under) of this batch or chunk
    selected: bool = True  # False: a `when:` selected no row, so the kernel was never asked
    # A keyed step that made no compiled call (zero rows, nothing selected, nothing parseable).
    idle: bool = False
    # A pool selection ran, which the route's `pool_select_calls` counts apart from the backend.
    pool_selected: bool = False
    # A faker step that made no call because the kernel boundary proved it owed none (no row to
    # draw for). Set only beside `idle`; an owed draw that made no call raises instead.
    nothing_owed: bool = False

    @property
    def ran(self) -> bool:
        """Whether a compiled kernel did the work."""
        return self.backend in (RUST_COMPANION, RUST_POOL_SELECT)


def arrow_backend(source: pa.Array | pa.ChunkedArray) -> str | None:
    """Arrow work in Python ran over the rows it was given; no rows, nothing ran."""
    return ARROW_PYTHON if len(source) > 0 else None


def text_backend(source: pa.Array | pa.ChunkedArray, spliced: bool) -> str | None:
    """The span kernel when it spliced a cell; otherwise the oracle's cell path in Python."""
    return RUST_COMPANION if spliced else arrow_backend(source)


def companion_if_rows(out: pa.Array, source: pa.Array | pa.ChunkedArray) -> StepResult:
    if len(source) > 0:
        return StepResult(out, RUST_COMPANION)
    return StepResult(out, None, idle=True)


def derive_result(
    out: pa.Array,
    derive_calls: list[int],
    positions: tuple[int, ...] = (),
    *,
    preserved_rows: int = 0,
) -> StepResult:
    """A kernel that reports its own compiled calls: none means it ran idle in Python."""
    if sum(derive_calls) > 0:
        return StepResult(out, RUST_COMPANION, positions, preserved_rows=preserved_rows)
    return StepResult(out, arrow_backend(out), positions, preserved_rows=preserved_rows, idle=True)
