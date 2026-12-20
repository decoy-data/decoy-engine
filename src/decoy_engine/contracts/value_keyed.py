"""Which masking rules draw by source value: the one resolver of a column's `deterministic` flag.

A value-keyed rule gives equal source values equal fakes from the mask key. This follows the
pattern of Delphix Secure Lookup, which hashes the input with a key to pick from a list and makes
a random pick an explicit setting. The engine has no second rule for it: config validation (which
stamps the answer into the dump) and the pre-validation secret walk both call
`resolve_deterministic`, so a raw config and its validated form cannot disagree about keyed-ness.
This module imports pydantic, pyarrow, the canonical-JSON encoder and the lower Arrow-width and
error leaves only.

The default of the flag: a top-level `faker` rule outside a composite group is value-keyed in
every cardinality mode (`reuse`, `unique`, `match_source_cardinality`,
`scale_source_cardinality`), and so is a `categorical` rule, whatever flag it writes. Config
validation refuses `deterministic: false` on such a `faker` rule, so no position draw is left for
either. A composite member and every other strategy keep their own default. A value-keyed rule that names no namespace gets the kind scope of its provider in the
dump, `kind/<provider>/<locale>/<pool_size>/<config digest>`, so every column of one provider with the
same pool settings maps a source value to one fake. That text is a default and decides nothing:
`build_namespace_registry` is the one resolver of the column's namespace, and it lets any explicit
binding outrank the default.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

import pyarrow as pa
from pydantic import TypeAdapter, ValidationError

from decoy_engine import reasons
from decoy_engine._arrow_types import array_chunks, is_text, split_narrow_text
from decoy_engine._canonical import canonical_json_bytes
from decoy_engine._execution_error import ExecutionError

__all__ = [
    "CATEGORICAL_DEFAULT_NAMESPACE",
    "DEFAULT_POOL_SIZE",
    "POOL_BUILD_KNOBS",
    "PoolScope",
    "category_output_type",
    "composite_member_names",
    "declared_namespace_bindings",
    "default_namespace",
    "effective_pool_size",
    "gated_source_admitted",
    "is_always_value_keyed",
    "is_own_scope_default",
    "is_value_keyed_faker",
    "pool_scope_fields",
    "relationship_namespace_bindings",
    "resolve_allow_collisions",
    "resolve_deterministic",
    "resolve_runtime_pool_size",
    "split_pool_config",
    "stamp_value_keyed_faker",
    "written_false_faker_locations",
]

# `provider_config` keys that shape the pool build, not the provider call or a computed draw.
POOL_BUILD_KNOBS = frozenset({"pool_size", "locale"})

# One default for every runtime pool build; the compile-time and runtime fallbacks stay on this
# number so a config that omits pool_size sizes the same pool on every route.
DEFAULT_POOL_SIZE = 10_000

# The scope of a categorical rule that writes no namespace and has no binding.
CATEGORICAL_DEFAULT_NAMESPACE = "mask.categorical"

_DEFAULT_LOCALE = "default"
_NO_BUILD_CONFIG = "default"

# The config model's own bool rule, so a raw spelling reads as it will after validation.
_CONFIG_BOOL: TypeAdapter[bool] = TypeAdapter(bool)


def _flag(value: Any) -> bool:
    if value is None:
        return False
    try:
        return _CONFIG_BOOL.validate_python(value)
    except ValidationError:
        return bool(value)


def composite_member_names(columns: Iterable[Any]) -> frozenset[str]:
    """Every column of one table that belongs to a `coherent_with` group.

    A column belongs when it names peers or when a peer names it, so a member that lists
    nothing itself is still a member. The registry's composite binding and the default below
    both read membership from here.
    """
    members: set[str] = set()
    for col in columns:
        if not isinstance(col, Mapping):
            continue
        peers = [c for c in (col.get("coherent_with") or []) if isinstance(c, str)]
        if not peers:
            continue
        name = col.get("name")
        if isinstance(name, str):
            members.add(name)
        members |= {*peers}
    return frozenset(members)


def is_always_value_keyed(column: Mapping[str, Any], composite: Collection[str] = ()) -> bool:
    """Whether the rule draws by source value whatever flag it writes: a `faker` rule outside every
    composite group (`composite` names the group members of the column's table), or `categorical`.

    A written `deterministic: false` on such a faker rule is refused at validation, and on a
    categorical rule it reads as true, so a raw config is never classified as less keyed than its
    validated form.
    """
    strategy = column.get("strategy")
    return strategy == "categorical" or (
        strategy == "faker" and column.get("name") not in composite
    )


def resolve_deterministic(column: Mapping[str, Any], composite: Collection[str] = ()) -> bool:
    """The `deterministic` flag of one top-level mask column, from its raw or validated mapping.

    A rule `is_always_value_keyed` reads true. Any other written flag reads with the config
    model's bool rule; a value the schema would refuse reads as its truthiness, so a malformed
    config is never classified as less keyed than it looks. An omitted or null flag on any other
    rule (a composite member, another strategy) is position-keyed. `allow_collisions` is a
    separate override and is not folded in here.
    """
    if is_always_value_keyed(column, composite):
        return True
    return _flag(column.get("deterministic"))


def _escape_part(part: str) -> str:
    return part.replace("\\", "\\\\").replace(".", "\\.")


class PoolScope(NamedTuple):
    """What decides which pool a faker column draws from: the fields of its kind scope."""

    provider: str
    locale: str | None
    build_config: dict[str, Any]
    pool_size: int


def resolve_runtime_pool_size(
    mapping: Mapping[str, Any], *, default: int = DEFAULT_POOL_SIZE
) -> int:
    """The effective pool size of a free-form config mapping (DE-11).

    An absent key and a key present with value ``None`` both coalesce to ``default``: a validated
    config dumps an unset `pool_size` as an explicit null, and `dict.get(key, default)` alone
    would let that null reach `int(None)`. Any other value is coerced to ``int``; one that does
    not convert is refused with a fixed text that never carries the submitted value.
    """
    raw = mapping.get("pool_size")
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError, OverflowError):
        pass  # the conversion error quotes the value; raise a closed one outside the handler
    raise ValueError("provider_config.pool_size must be an integer")


def effective_pool_size(plan_pool_size: int | None, cfg: Mapping[str, Any]) -> int:
    """The pool size a faker column builds: the compiled seed value, else the config value, else
    `DEFAULT_POOL_SIZE`.

    Compile keeps an omitted `pool_size` as `None` on the seed, so a consumer that needs the
    size resolves it here instead of reading the seed directly. `split_pool_config` calls it, so
    the size a check validates is the size the pool builds.
    """
    return plan_pool_size if plan_pool_size is not None else resolve_runtime_pool_size(cfg)


def split_pool_config(
    config: Mapping[str, Any], pool_size: int | None
) -> tuple[int, str | None, dict[str, Any]]:
    """`(pool_size, locale, build_config)` of one faker column: the one split the pool build uses.

    `pool_size` is the compiled size when given, else the `provider_config` value, else the
    default (an explicit null reads as absent, as a validated config dumps an unset size). The
    locale is the `provider_config` locale. The build config is every other key.
    """
    size = effective_pool_size(pool_size, config)
    build_config = {k: v for k, v in config.items() if k not in POOL_BUILD_KNOBS}
    return size, config.get("locale"), build_config


def pool_scope_fields(column: Mapping[str, Any]) -> PoolScope | None:
    """The pool fields of a raw or validated `faker` column, or None when it names no provider.

    A top-level `pool_size` wins over `provider_config.pool_size`, as at compile.
    """
    provider = column.get("provider")
    if not isinstance(provider, str) or not provider:
        return None
    config = column.get("provider_config")
    size, locale, build_config = split_pool_config(
        config if isinstance(config, Mapping) else {}, column.get("pool_size")
    )
    return PoolScope(provider, locale, build_config, size)


def own_scope_namespace(table: str, column: str) -> str:
    """`<table>.<column>`, with a dot or backslash inside a name escaped by a backslash.

    Table `sales.eu` with column `name` and table `sales` with column `eu.name` never share a
    text. This is the scope of a rule that names no provider; a provider-bearing rule gets
    `default_namespace`'s kind scope instead.
    """
    return f"{_escape_part(table)}.{_escape_part(column)}"


def _config_digest(build_config: Mapping[str, Any]) -> str:
    if not build_config:
        return _NO_BUILD_CONFIG
    return hashlib.sha256(canonical_json_bytes(dict(build_config))).hexdigest()[:16]


def default_namespace(table: str, column: str | Mapping[str, Any]) -> str:
    """The namespace of a value-keyed `faker` rule that names none: plain text a user can write too.

    `kind/<provider>/<locale>/<pool_size>/<config digest>`: every column of one provider with
    the same locale, build config and effective pool size shares it, so one source value gets one
    fake across them. Locale and size are written with their effective values. The digest is the
    first 16 hex characters of SHA-256 over the canonical JSON of the build config, or `default`
    when that is empty. A column that names no provider keeps its own scope (`<table>.<column>`),
    which is also the whole answer for a bare column name: `default_namespace(table, "id")`
    keeps the form KEY-ONE E3 exported.
    """
    if isinstance(column, str):
        return own_scope_namespace(table, column)
    scope = pool_scope_fields(column)
    if scope is None:
        return own_scope_namespace(table, str(column.get("name")))
    return "/".join(
        [
            "kind",
            _escape_part(scope.provider),
            _escape_part(str(scope.locale or _DEFAULT_LOCALE)),
            str(scope.pool_size),
            _config_digest(scope.build_config),
        ]
    )


def is_value_keyed_faker(column: Mapping[str, Any]) -> bool:
    """Whether a validated `faker` column draws by source value: `deterministic` or `allow_collisions`.

    The one predicate the stamp, the registry's own-scope precedence and its explicit-conflict
    check, and `seed_namespace` share, so none of them can disagree about which columns are keyed.
    """
    return column.get("strategy") == "faker" and (
        _flag(column.get("deterministic")) or resolve_allow_collisions(column)
    )


def is_own_scope_default(table: str, column: Mapping[str, Any]) -> bool:
    """Whether a value-keyed column of `table` writes a default namespace: a `faker` rule's kind
    scope or the `<table>.<column>` text KEY-ONE E3 stamped, or a `categorical` rule's
    `mask.categorical`.

    Validation writes the kind scope into a value-keyed faker that named no namespace, before any
    saved profile is known. A dump validated before S1b holds the E3 text, so a saved config still
    reads it as a default too. A dump cannot tell a stamp from the same text written by hand, and
    the text is plain, so both read as a default. The registry is the only reader: an explicit
    binding outranks a default, and any other written namespace keeps its conflict check.
    """
    if column.get("strategy") == "categorical":
        return column.get("namespace") == CATEGORICAL_DEFAULT_NAMESPACE
    name = column.get("name")
    return (
        is_value_keyed_faker(column)
        and isinstance(name, str)
        and column.get("namespace")
        in (default_namespace(table, column), own_scope_namespace(table, name))
    )


def declared_namespace_bindings(
    namespaces: Any,
) -> Iterator[tuple[tuple[str, tuple[str, ...]], str]]:
    """`((table, columns), namespace)` for each `table.col` entry of a `namespaces:` block.

    Names are visited in sorted order. A composite entry joins its columns with `__`. The
    registry and the stamp both read the block through here.
    """
    if not isinstance(namespaces, Mapping):
        return
    for name in sorted(namespaces):
        body = namespaces[name]
        if not isinstance(body, Mapping):
            continue
        for entry in body.get("declared_by", []) or []:
            if not isinstance(entry, str) or "." not in entry:
                continue
            table, part = entry.split(".", 1)
            columns = tuple(part.split("__")) if "__" in part else (part,)
            yield (table, columns), name


def relationship_namespace_bindings(
    relationships: Any,
) -> Iterator[tuple[tuple[str, tuple[str, ...]], str]]:
    """`((table, columns), namespace)` for the parent and each child of a namespaced relationship."""
    for rel in relationships or []:
        if not isinstance(rel, Mapping) or rel.get("namespace") is None:
            continue
        ends = [rel.get("parent"), *(rel.get("children") or [])]
        for end in ends:
            if isinstance(end, Mapping) and isinstance(end.get("table"), str):
                yield (end["table"], tuple(end.get("columns") or ())), rel["namespace"]


def resolve_allow_collisions(column: Mapping[str, Any]) -> bool:
    """The `allow_collisions` override of one column, read with the same bool rule."""
    return _flag(column.get("allow_collisions"))


def written_false_faker_locations(tables: Iterable[Any]) -> list[tuple[str | int, ...]]:
    """Where a masking `faker` outside a composite group writes `deterministic: false`.

    Every such rule draws by source value, so the flag has no position draw left to select.
    Read before the stamp, which cannot tell a written false from a default.
    """
    found: list[tuple[str | int, ...]] = []
    for t_index, table in enumerate(tables):
        composite = composite_member_names(
            [{"name": c.name, "coherent_with": c.coherent_with} for c in table.columns]
        )
        for c_index, col in enumerate(table.columns):
            if (
                col.strategy == "faker"
                and col.name not in composite
                and "deterministic" in col.model_fields_set
                and col.deterministic is False
            ):
                found.append(("tables", t_index, "columns", c_index, "deterministic"))
    return found


def stamp_value_keyed_faker(tables: Iterable[Any]) -> None:
    """Write the default flag and namespace into the validated column models of `tables`.

    A rule that `is_always_value_keyed` is stamped `deterministic: true` (a categorical rule
    overrides a written false; validation has already refused one on a faker rule), and a
    categorical rule that names no namespace takes `mask.categorical`. Any other
    rule keeps its flag as written. A `faker` column outside a composite group that is value-keyed (by that default, by a written
    `deterministic: true` or by `allow_collisions`) and names no namespace takes its kind scope. The stamp never copies a `namespaces:` or
    relationship binding: the registry resolves those. Columns written with a flag or a namespace keep them, so stamping a
    dump again changes nothing.
    """
    for table in tables:
        composite = composite_member_names(
            [{"name": c.name, "coherent_with": c.coherent_with} for c in table.columns]
        )
        for col in table.columns:
            if is_always_value_keyed({"name": col.name, "strategy": col.strategy}, composite):
                col.deterministic = True
            if col.strategy == "categorical" and col.namespace is None:
                col.namespace = CATEGORICAL_DEFAULT_NAMESPACE
            if (
                is_value_keyed_faker(
                    {
                        "strategy": col.strategy,
                        "deterministic": col.deterministic,
                        "allow_collisions": col.allow_collisions,
                    }
                )
                and col.namespace is None
                and col.name not in composite
            ):
                col.namespace = default_namespace(
                    table.name,
                    {
                        "name": col.name,
                        "provider": col.provider,
                        "provider_config": col.provider_config,
                        "pool_size": col.pool_size,
                    },
                )


_INT64_MIN, _INT64_MAX = -(2**63), 2**63 - 1


def category_label_kind(labels: Iterable[Any]) -> str | None:
    """`"str"`, `"int"` or `"float"` when every label is of that one kind, else None.

    The one allowlist for a categorical rule's labels, read by the compile check and by the
    runtime validation on every route. A bool is not an int, an int must fit int64, and a mixed
    list has no kind, so no later step builds a column from labels of two types."""
    items = list(labels)
    if items and all(type(v) is str for v in items):
        return "str"
    if items and all(type(v) is int and _INT64_MIN <= v <= _INT64_MAX for v in items):
        return "int"
    if items and all(type(v) is float for v in items):
        return "float"
    return None


def category_output_type(categories: Iterable[Any]) -> pa.DataType:
    """The Arrow type of a categorical column: the one mapping from label kind to type that
    every route uses. The labels have already passed `category_label_kind`."""
    return {"str": pa.string(), "int": pa.int64(), "float": pa.float64()}[
        str(category_label_kind(categories))
    ]


_GATED_TEXT_TOO_LARGE = (
    "a categorical text value is larger than one string value can hold, so the column cannot be "
    "written as string"
)


def gated_text_column(column: pa.Array | pa.ChunkedArray) -> pa.ChunkedArray | pa.Array:
    """A gated text categorical's finished column as the `string` type `category_output_type`
    names, whatever width it arrived in, or a coded refusal.

    The one materializer both routes call, so the pandas and the chunked route cannot disagree on
    the field. A `large_string` chunk is cut at row boundaries into `string` pieces that each fit
    32-bit offsets (`split_narrow_text` owns the arithmetic and the limit), so the output may
    be several legal arrays and is never combined. A `string` chunk, a typed empty and a null are
    kept as they are, and a `null`-typed column becomes an all-null `string` column. Only a value
    that is larger than the limit by itself cannot be written, and it is refused with
    `CHUNKED_SCHEMA_MISMATCH` and a message that holds no value. Any other type comes back as it
    arrived, for the caller's own cast. Selecting a short label over a large source value is
    no reason to refuse: only the surviving values reach this call."""
    if pa.types.is_null(column.type):
        return pa.chunked_array(
            [pa.nulls(len(chunk), pa.string()) for chunk in array_chunks(column)], pa.string()
        )
    if not is_text(column.type):
        return column
    pieces: list[pa.Array] = []
    for chunk in array_chunks(column):
        if pa.types.is_large_string(chunk.type):
            parts = split_narrow_text(chunk)
            if parts is None:
                # Raised here, outside any handler, so no chained exception quotes a value.
                raise ExecutionError(
                    code=reasons.runtime.CHUNKED_SCHEMA_MISMATCH,
                    message=_GATED_TEXT_TOO_LARGE,
                )
            pieces.extend(parts)
        else:
            pieces.append(chunk)
    return pa.chunked_array(pieces, type=pa.string())


# The source Arrow types a `when`-gated categorical may keep beside its labels, by label kind.
# Rows the gate leaves keep their source values, so the source type must be the label type, and an all-null `null` source holds no value at all.
# Text is both widths: Parquet from Polars and pandas Arrow strings arrive as `large_string`, and the
# chunked route reads the same text as `string`. The masked column is `category_output_type`
# (`string`) for either source and whatever the gate matches, the pandas storage, the route or the
# chunk boundaries: `gated_text_column` writes it, as one array or several legal ones, and refuses
# only a single value that no row split can narrow. `string_view` is not text for this engine
# (`is_text`), so it stays off.
_GATED_SOURCE_TYPES: dict[str, tuple[pa.DataType, ...]] = {
    "str": (pa.string(), pa.large_string()),
    "int": (pa.int64(),),
    "float": (pa.float64(),),
}


def gated_source_admitted(source_type: pa.DataType, categories: Iterable[Any]) -> bool:
    """Whether a `when`-gated categorical with these labels may read a source of this type.

    False for every type off the table, so the verdict depends on the schema only, never on
    the pandas form of the column, the gate, or whether any row matched."""
    if pa.types.is_null(source_type):
        return True
    kind = category_label_kind(categories)
    return kind is not None and source_type in _GATED_SOURCE_TYPES[kind]
