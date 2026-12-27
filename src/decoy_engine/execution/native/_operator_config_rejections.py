"""Per-operator config/type admission gates for the native planning boundary.

The categorical / bucket_perturb / group_key / date_shift
``*_config_rejection`` resolvers plus the small constants and helpers they own.
Each returns the typed rejection (`ConfigRejection`: the coded reason string plus
its route decline code) a column cannot run on its native operator, or None when it can. Both native admission boundaries (the compiler's
``_config_gate_rejection`` and the config-only ``native_route_eligibility``
query) call these SAME functions so they can never reach a different verdict for
the same column.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal

import pyarrow as pa

from decoy_engine.contracts.bucketize_width import is_oversized_integer_width
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.value_keyed import resolve_deterministic
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._strategies._ner_config import checked_text_mask_options
from decoy_engine.execution._strategies._text_redact import checked_options
from decoy_engine.execution.native._capabilities import StrategyCapabilities
from decoy_engine.execution.native._categorical_prepared import prepare_categorical
from decoy_engine.execution.native._requirements import resolve_input_arrow_type
from decoy_engine.execution.native._route_decline_codes import (
    DATE_SHIFT_PROBLEM_CODES,
    ConfigRejection,
)
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode as Decline
from decoy_engine.transforms._fpe_checksum import raw_keep_bin
from decoy_engine.transforms.fpe import resolve_fpe_charset

# Mirrors the oracle's `transforms.bucket_perturb._VALID_BUCKETS`; kept local to
# avoid importing the transforms module into the planning boundary.
_VALID_BUCKET_PERTURB_BUCKETS = frozenset({"week", "month", "quarter"})


# pandas `format=` values that are NOT strptime directives: "mixed" infers a
# format per element and "ISO8601" accepts any ISO shape. Neither is an explicit
# format in the v1 sense, so both decline.
_PANDAS_SPECIAL_DATE_FORMATS = frozenset({"mixed", "ISO8601"})


def _reject(code: Decline, name: str) -> ConfigRejection:
    """The rejection whose legacy reason is the code's wire value, a colon and the column."""
    return ConfigRejection(f"{code.value}:{name}", code)


def is_deterministic_categorical(resolved_config: Any) -> bool:
    """Whether a categorical column's resolved config selects the value-keyed path -- the SINGLE
    source of truth the native determinism gate consults at the config-only boundary.

    A categorical rule is always value-keyed (`resolve_deterministic`, the one reader of the
    default), so this agrees with `ColumnSeed.deterministic` by construction, letting the
    config-only native-route query decide without a compiled `ColumnSeed`.
    """
    get = resolved_config.get if hasattr(resolved_config, "get") else (lambda _k, _d=None: _d)
    return resolve_deterministic(
        {"strategy": "categorical", "deterministic": get("deterministic", None)}
    ) or bool(get("allow_collisions", False))


def categorical_config_rejection(
    name: str,
    *,
    deterministic: bool,
    namespace: str | None,
    provider_config: dict[str, Any],
) -> ConfigRejection | None:
    """The rejection of a `categorical` column the native operator cannot run, or None when
    it can (Phase 5 Track B). Delegates to `prepare_categorical`, the one validation both
    admission and execution use."""
    _artifact, code = prepare_categorical(
        name,
        deterministic=deterministic,
        namespace=namespace,
        provider_config=provider_config,
    )
    if code is None:
        return None
    return _reject(code, name)


def bucket_perturb_config_rejection(
    name: str,
    table: str,
    profile: Any | None,
    *,
    namespace: str | None,
    provider_config: dict[str, Any],
    resident_sources: Mapping[str, Any] | None = None,
) -> ConfigRejection | None:
    """The rejection of a `bucket_perturb` column that cannot run natively, or None.

    v1 admits ONLY the string-source, explicit-`date_format`, tz-free,
    valid-bucket, namespaced variant; everything else declines to the oracle. The
    oracle defaults a missing bucket to "month" (`_bucket_perturb.py:54`) and
    treats a missing/empty/non-string `date_format` as autodetect (an
    order-dependent parity hazard). A non-string source declines (`astype(str)`
    is an identity only for strings, which keeps canonicalization byte-parity-
    safe). Both native boundaries call this ONE resolver so they never diverge.
    """
    if not namespace:
        return _reject(Decline.BUCKET_PERTURB_REQUIRES_NAMESPACE, name)
    bucket = str(provider_config.get("bucket", "month"))
    if bucket not in _VALID_BUCKET_PERTURB_BUCKETS:
        return _reject(Decline.BUCKET_PERTURB_UNSUPPORTED_BUCKET, name)
    date_format = provider_config.get("date_format")
    if not isinstance(date_format, str) or not date_format:
        return _reject(Decline.BUCKET_PERTURB_REQUIRES_DATE_FORMAT, name)
    # A tz directive (%z/%Z) declines: the oracle reduces each value to a naive
    # `datetime.date` before strftime (dropping time AND tz) while the native
    # kernel keeps tz-aware Timestamps. Imported lazily so the pandas-bearing
    # kernel module stays off the planning boundary's module-load path.
    from decoy_engine.execution.native._bucket_perturb_ext import has_timezone_directive
    from decoy_engine.transforms.date_preserve import preserve_config_problem
    from decoy_engine.transforms.dates._format_rule import date_format_problem

    if has_timezone_directive(date_format):
        return _reject(Decline.BUCKET_PERTURB_TIMEZONE_DIRECTIVE, name)
    # Pandas parses these per element and accepts mixed UTC offsets that the native
    # DatetimeIndex build rejects, so the oracle must run them.
    if date_format in _PANDAS_SPECIAL_DATE_FORMATS:
        return _reject(Decline.BUCKET_PERTURB_SPECIAL_DATE_FORMAT, name)
    # The shared rule compile and the handlers apply, so compile rejection
    # implies native rejection; the declines above stay native-only.
    if date_format_problem(date_format, bucket=bucket) is not None:
        return _reject(Decline.BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED, name)
    # An invalid `preserve_values` declines so the oracle raises its coded config error; a valid
    # one is admitted (the wrapper carves the sentinel rows out around the kernel).
    if preserve_config_problem(provider_config) is not None:
        return _reject(Decline.BUCKET_PERTURB_PRESERVE_VALUES_INVALID, name)
    # With neither a profile nor a resident source, the input type is
    # unknowable; defer to the unified-slice resident-type gate (matches
    # hash). A RESOLVED non-string type is rejected here, early.
    # `resident_sources`, when given, makes the resolution resident-Arrow-
    # authoritative (Track A Option 2); in the unified-slice lane it is
    # always given, so this deferral never actually fires there.
    if profile is not None or resident_sources is not None:
        resolved = resolve_input_arrow_type(table, name, profile, resident_sources=resident_sources)
        if resolved is not None and resolved != pa.string():
            return ConfigRejection(
                f"bucket_perturb_source_not_string:{name}:{resolved!s}",
                Decline.SOURCE_TYPE_NOT_STRING,
            )
    return None


# Distinguishes an ABSENT bound (the oracle applies its default) from one set
# explicitly to null (the oracle's `int(None)` raises), which `.get()` conflates.
_ABSENT = object()


def _date_shift_bound_rejection(
    name: str, key: str, code: Decline, value: Any
) -> ConfigRejection | None:
    # The native lane takes plain integer bounds. A float or numeric string keeps its window on
    # the oracle, which coerces it the way `shift_window` does.
    if value is _ABSENT:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return ConfigRejection(f"date_shift_{key}_not_int:{name}", code)
    return None


def date_shift_resident_decline(
    name: str, resident_type: pa.DataType | None
) -> ConfigRejection | None:
    """The decline of a typed `date_shift` column whose resident type is not `date32`, or None.

    The one place that knows which resident type a typed date_shift column may run on. An
    unknown type (no resident table) declines too."""
    if resident_type == pa.date32():
        return None
    return ConfigRejection(
        f"date_shift_typed_type_not_native:{name}:{resident_type!s}",
        Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE,
    )


def masked_output_type(strategy: str, date_shape: ColumnShape | None) -> pa.DataType:
    """The Arrow type a masked column leaves as: `date32` for a typed date_shift column, else text.

    Every later site (binding, assembly, overlay) reads the compiled field built from this."""
    if strategy == "date_shift" and date_shape is ColumnShape.DATE:
        return pa.date32()
    return pa.string()


# Strategies whose output preserves the input column type. Every other static-output strategy
# emits text, except a typed date_shift column (`masked_output_type`).
_TYPE_PRESERVING = frozenset({"passthrough", "shuffle"})


def output_arrow_schema(
    node: Any,
    caps: StrategyCapabilities,
    profile: Any,
    *,
    resident_sources: Mapping[str, Any] | None = None,
    date_shape: ColumnShape | None = None,
) -> pa.Schema | None:
    """The compiled output schema of one node, or None when its output type is not static.

    Every later site (binding, assembly, overlay) reads these fields and never decides a type
    again. A type-preserving strategy takes its resident input type (text when unknown)."""
    if not caps.output_type_is_static:
        return None
    fields: list[pa.Field] = []
    for col in node.columns:
        if node.strategy in _TYPE_PRESERVING:
            arrow_type = (
                resolve_input_arrow_type(
                    node.table, col, profile, resident_sources=resident_sources
                )
                or pa.string()
            )
        else:
            arrow_type = masked_output_type(node.strategy, date_shape)
        fields.append(pa.field(col, arrow_type))
    return pa.schema(fields)


def date_shift_config_rejection(
    name: str,
    table: str,
    profile: Any | None,
    *,
    namespace: str | None,
    provider_config: dict[str, Any],
    resident_sources: Mapping[str, Any] | None = None,
    shape: ColumnShape | None = None,
) -> ConfigRejection | None:
    """The rejection of a `date_shift` column that cannot run natively, or None.

    `shape` is the plan's native date shape of the column. A `DATE` shape reads the cells as dates
    with no parse, so it needs no `date_format`; the rest of the config checks apply, and the
    resident type must resolve to `date32`. A caller that passes no shape keeps the text rules,
    so a typed column still declines there.

    v1 admits ONLY the namespaced, string-source, explicit-`date_format`,
    tz-free, no-`group_by` variant with integer day bounds. A missing format only
    reaches here for a top-level column whose declared parse format supplies it (plan compile
    refuses every other one), and that stays on the oracle; so does a truthy `group_by`, a
    pre-mask sibling anchor. `min_days`/`max_days` pass through the
    oracle's `int()`, which also accepts floats and numeric strings; v1 narrows
    to real ints so the native bound resolution cannot diverge from it.
    """
    if not namespace:
        return _reject(Decline.DATE_SHIFT_REQUIRES_NAMESPACE, name)
    if provider_config.get("group_by"):
        return _reject(Decline.DATE_SHIFT_GROUP_BY_NOT_NATIVE, name)
    typed = shape is ColumnShape.DATE
    date_format = provider_config.get("date_format")
    if not typed:
        if not isinstance(date_format, str) or not date_format:
            return _reject(Decline.DATE_SHIFT_REQUIRES_DATE_FORMAT, name)
        if date_format in _PANDAS_SPECIAL_DATE_FORMATS:
            return _reject(Decline.DATE_SHIFT_SPECIAL_DATE_FORMAT, name)
        from decoy_engine.execution.native._bucket_perturb_ext import has_timezone_directive

        if has_timezone_directive(date_format):
            return _reject(Decline.DATE_SHIFT_TIMEZONE_DIRECTIVE, name)
        # The rule plan compile and the handler apply: the column goes to the handler, which
        # refuses it. Imported lazily, as below.
        from decoy_engine.transforms.dates._format_rule import date_format_problem

        if date_format_problem(date_format, bucket=None) is not None:
            return _reject(Decline.DATE_SHIFT_REQUIRES_DATE_FORMAT, name)
    from decoy_engine.transforms.date_preserve import preserve_config_problem

    if preserve_config_problem(provider_config, shape) is not None:
        return _reject(Decline.DATE_SHIFT_PRESERVE_VALUES_INVALID, name)
    # Imported lazily: the transform module pulls in pandas, which the planning boundary keeps
    # off its module-load path.
    from decoy_engine.transforms.date_shift import WINDOW_BOUND_KEYS, shift_window_problem

    # One member per bound key, in key order (lower then upper), so no key is spelled here.
    bound_codes = (Decline.DATE_SHIFT_MIN_DAYS_NOT_INT, Decline.DATE_SHIFT_MAX_DAYS_NOT_INT)
    for key, bound_code in zip(WINDOW_BOUND_KEYS, bound_codes, strict=True):
        rejection = _date_shift_bound_rejection(
            name, key, bound_code, provider_config.get(key, _ABSENT)
        )
        if rejection is not None:
            return rejection
    problem = shift_window_problem(provider_config)
    if problem is not None:
        # An unknown problem word fails closed to OTHER; the sentry keeps the table complete.
        code = DATE_SHIFT_PROBLEM_CODES.get(problem, Decline.OTHER)
        return ConfigRejection(f"date_shift_{problem}:{name}", code)
    # With neither a profile nor a resident source, the input type is
    # unknowable and this defers to the unified-slice resident-type gate
    # (matches hash/bucket_perturb); a RESOLVED non-string type rejects here.
    # `resident_sources` makes the resolution resident-Arrow-authoritative
    # (Track A Option 2); the unified-slice lane always gives it, so this
    # deferral never actually fires there.
    if typed:
        # The resident table alone decides: the profile is never read for a typed column.
        resident = (resident_sources or {}).get(table)
        resident_type = (
            resident.schema.field(name).type
            if isinstance(resident, pa.Table) and name in resident.schema.names
            else None
        )
        return date_shift_resident_decline(name, resident_type)
    if profile is not None or resident_sources is not None:
        resolved = resolve_input_arrow_type(table, name, profile, resident_sources=resident_sources)
        if resolved is not None and resolved != pa.string():
            return ConfigRejection(
                f"date_shift_source_not_string:{name}:{resolved!s}",
                Decline.SOURCE_TYPE_NOT_STRING,
            )
    return None


# The native group_key route admits ONLY these sibling resident types in v1.
# The full stringify-safe set is larger (`_chunked_group_key.group_by_type_is_safe`:
# integer, bool, string, large_string, date, timestamp), and the operator itself
# masks all of them byte-identically -- but the sibling MUST be an unmasked
# passthrough node, and passthrough's own production resident set is exactly
# {string, int64, bool} (`_unified_slice_resident_types._ADMITTED_RESIDENT_TYPES`).
# So a large_string/int32/uint64/date/timestamp sibling could never activate
# end-to-end anyway; admitting it here would over-advertise. Narrow to the
# intersection so admission is honest; float/decimal/dictionary stay excluded
# (str()/collision + exact-type-map reasons). Extending passthrough's resident
# set + end-to-end coverage for the wider set is a later slice.
def group_key_sibling_types(
    passthrough_types: frozenset[pa.DataType] | None,
) -> frozenset[pa.DataType]:
    """The intersection described above: passthrough's resident set narrowed to the types
    group_key can stringify safely, so widening passthrough never admits a float sibling.
    An unset passthrough domain admits no sibling (fail closed)."""
    from decoy_engine.execution._chunked_group_key import group_by_type_is_safe

    return frozenset(t for t in (passthrough_types or frozenset()) if group_by_type_is_safe(t))


_NATIVE_GROUP_KEY_SIBLING_TYPES = group_key_sibling_types(
    OPERATORS["passthrough"].unified_resident_types
)


def group_key_sibling_type_admitted(arrow_type: pa.DataType) -> bool:
    """Whether a group_by sibling's Arrow type is admitted to the native
    group_key route in v1: exactly `{string, int64, bool}` (see
    `_NATIVE_GROUP_KEY_SIBLING_TYPES`). Everything else -- including the wider
    stringify-safe types the operator supports but production passthrough cannot
    yet carry -- declines to the oracle."""
    return arrow_type in _NATIVE_GROUP_KEY_SIBLING_TYPES


def group_key_config_rejection(
    name: str,
    table: str,
    profile: Any | None,
    *,
    provider_config: dict[str, Any],
    resident_sources: Mapping[str, Any] | None = None,
) -> ConfigRejection | None:
    """The rejection of a `group_key` column that cannot run natively, or None.

    v1 admits ONLY a column whose `group_by` sibling is present and resolves to
    a safe Arrow type (integer/bool/string/large_string/date/timestamp;
    float/decimal/dictionary excluded), with a valid even `length` in `[8, 64]`.
    `group_by` and `length` are already validated at plan-compile
    (`GroupKeyConfig.from_dict`), so those checks are defensive; the load-bearing
    gate here is the SIBLING type. With neither a profile nor a resident source,
    the sibling type is unknowable, so this defers to the unified-slice
    resident-type gate (matching hash) rather than guessing; `resident_sources`
    makes the resolution resident-Arrow-authoritative (Track A Option 2) and is
    always given in that lane. The order-dependence decline (the sibling must
    not itself be masked by another node) needs cross-node visibility the config
    boundary lacks and is enforced at `resident_contract_admission`, the
    full-visibility shadow-vs-oracle arbiter."""
    group_by = provider_config.get("group_by")
    if not isinstance(group_by, str) or not group_by:
        return _reject(Decline.GROUP_KEY_REQUIRES_GROUP_BY, name)
    length = provider_config.get("length", 16)
    if isinstance(length, bool) or not isinstance(length, int):
        return _reject(Decline.GROUP_KEY_LENGTH_NOT_INT, name)
    if length % 2 != 0 or length < 8 or length > 64:
        return _reject(Decline.GROUP_KEY_LENGTH_OUT_OF_RANGE, name)
    if profile is not None or resident_sources is not None:
        resolved = resolve_input_arrow_type(
            table, group_by, profile, resident_sources=resident_sources
        )
        if resolved is not None and not group_key_sibling_type_admitted(resolved):
            return ConfigRejection(
                f"group_key_group_by_type_not_native:{name}:{group_by}:{resolved!s}",
                Decline.GROUP_KEY_SIBLING_TYPE_NOT_NATIVE,
            )
    return None


def text_redact_config_rejection(
    name: str, provider_config: Mapping[str, Any]
) -> ConfigRejection | None:
    """The rejection of a `text_redact` column that cannot run natively, or None.

    The native operator is the plain configuration: no `ner` (a model load per run). A config
    the option rule refuses raises here, as it does in every handler, so no route is chosen for
    it. Both config dispatchers call this ONE predicate.
    """
    checked_options(provider_config)
    if provider_config.get("ner"):
        return _reject(Decline.TEXT_REDACT_NER_NOT_NATIVE, name)
    return None


_ASCII_DIGITS = "0123456789"
_ASCII_ALPHANUM = _ASCII_DIGITS + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
# The oracle normalizes a checksum value before it validates it (stdnum `compact`, Unicode
# digits, Python `upper`). The native path skips that normalization, so it admits only a charset
# where every such step is the identity or ASCII uppercase: ASCII digits, and for vin ASCII
# letters too.
_NATIVE_CHECKSUM_ALPHABET: dict[str, str] = {"vin": _ASCII_ALPHANUM}

FpeChecksumContext = Literal["payload", "key"]


def fpe_checksum_rejection(
    column: str,
    scheme: str | None,
    resolved_charset: str,
    *,
    context: FpeChecksumContext,
    keep_bin: Any = None,
) -> str | None:
    """The coded reason an fpe column with a `checksum` scheme stays on the oracle, or None.

    The one checksum decision: every route, the wrapper backstop and (later) text_mask detector
    eligibility call it, so a scheme can only become native in one place. An absent scheme
    passes. A key context declines first (FK parents and REMAP orphans stay on Python), then a
    scheme the registry does not list, then any charset symbol outside the native alphabet."""
    reason = f"fpe_checksum_not_native:{column}"
    # `keep_bin` is a Luhn mode the compiled kernel has no path for: it would encrypt the BIN too.
    if keep_bin is not None:
        return reason
    if not scheme:
        return None
    if context == "key":
        return reason
    # A non-string scheme is malformed config: decline it coded instead of hashing it.
    if not isinstance(scheme, str) or scheme not in OPERATORS["fpe"].checksum_schemes:
        return reason
    allowed = _NATIVE_CHECKSUM_ALPHABET.get(scheme, _ASCII_DIGITS)
    if not resolved_charset or any(ch not in allowed for ch in resolved_charset):
        return reason
    return None


def fpe_checksum_config_rejection(
    column: str, provider_config: Mapping[str, Any], *, context: FpeChecksumContext
) -> str | None:
    """`fpe_checksum_rejection` for a provider-config mapping: reads the scheme, resolves the
    charset without raising (config validation stays at its own gate) and forwards both. An
    absent scheme is forwarded too: the shared decision alone says an absent scheme passes.
    A `keep_bin` is forwarded as well, so one decision covers the routes and the direct kernel."""
    scheme = provider_config.get("checksum") or None
    spec = provider_config.get("charset", "digits")
    charset = resolve_fpe_charset(spec) if isinstance(spec, str) else ""
    return fpe_checksum_rejection(
        column, scheme, charset, context=context, keep_bin=raw_keep_bin(provider_config)
    )


def text_mask_config_rejection(
    name: str, provider_config: Mapping[str, Any]
) -> ConfigRejection | None:
    """The rejection of a `text_mask` column that cannot run natively, or None.

    The native ARROW_PYTHON wrapper runs the FULL shipped handler per cell, including the faker,
    date_shift, fpe and sub-floor span branches, so the only config that declines is a TRUTHY
    `ner`: only the `ner` branch loads a spaCy model and supplies `extra_spans`, which the native
    wrapper does not reproduce (C6b-ii territory). The values of `token` and `detectors` are not
    tested here: the handler reads a non-list `detectors` as "all detectors" and `str()`-coerces
    the token, on the native wrapper as on the oracle. A key the strategy does not read, or an
    `ner` option the rule refuses, raises. Both config dispatchers call this ONE predicate."""
    checked_text_mask_options(provider_config)
    if provider_config.get("ner"):
        return _reject(Decline.TEXT_MASK_NER_NOT_NATIVE, name)
    return None


def bucketize_config_rejection(
    name: str, provider_config: Mapping[str, Any]
) -> ConfigRejection | None:
    """The rejection of a `bucketize` column that cannot run natively, or None.

    An integer width at or above 2**53 has no exact bucket bounds, and the oracle refuses it too.
    A declared integer output keeps the lower bound an integer for the later formatter, which the
    string labels of the native operator cannot do. Both config dispatchers call this ONE
    predicate.
    """
    if is_oversized_integer_width(provider_config):
        return _reject(Decline.BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE, name)
    if provider_config.get("declared_integer_output"):
        return _reject(Decline.BUCKETIZE_DECLARED_INTEGER_OUTPUT, name)
    return None


# Strategies whose config decline needs the provider config alone, by strategy.
_CONFIG_ONLY_REJECTIONS: dict[str, Callable[[str, Mapping[str, Any]], ConfigRejection | None]] = {
    "bucketize": bucketize_config_rejection,
}


def config_only_rejection(
    strategy: str, name: str, provider_config: Mapping[str, Any]
) -> ConfigRejection | None:
    """The rejection of a column whose strategy has a config-only gate, or None. The one call
    both config dispatchers end with, so a new gate of this kind cannot reach only one of them."""
    gate = _CONFIG_ONLY_REJECTIONS.get(strategy)
    return None if gate is None else gate(name, provider_config)


__all__ = [
    "FpeChecksumContext",
    "bucket_perturb_config_rejection",
    "bucketize_config_rejection",
    "categorical_config_rejection",
    "config_only_rejection",
    "date_shift_config_rejection",
    "date_shift_resident_decline",
    "fpe_checksum_config_rejection",
    "fpe_checksum_rejection",
    "group_key_config_rejection",
    "group_key_sibling_type_admitted",
    "is_deterministic_categorical",
    "masked_output_type",
    "output_arrow_schema",
    "text_mask_config_rejection",
    "text_redact_config_rejection",
]
