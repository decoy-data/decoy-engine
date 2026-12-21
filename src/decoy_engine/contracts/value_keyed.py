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
either. A composite member is value-keyed too: the group draws by the whole source tuple. Every other
strategy keeps its own default. A value-keyed rule that names no namespace gets the kind scope of its provider in the
dump, `kind/<provider>/<locale>/<pool_size>/<config digest>`, so every column of one provider with the
same pool settings maps a source value to one fake. A composite group gets its kind scope from
`composite_default_namespace` (the composite provider, the settings its masking draw reads and the
ordered roles of a custom bundle, never a physical table or column name). That text is a default
and decides nothing: `build_namespace_registry` is the one resolver of the column's namespace, and
it lets any explicit binding outrank the default.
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
from decoy_engine.expressions import formula_config_draws

__all__ = [
    "CATEGORICAL_DEFAULT_NAMESPACE",
    "COMPOSITE_DOMAIN_POOL_DEFAULT",
    "COMPOSITE_EMAIL_FORMAT_DEFAULT",
    "DEFAULT_POOL_SIZE",
    "FORMULA_DEFAULT_NAMESPACE",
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
    "written_namespace_is_claim",
]

# `provider_config` keys that shape the pool build, not the provider call or a computed draw.
POOL_BUILD_KNOBS = frozenset({"pool_size", "locale"})

# One default for every runtime pool build; the compile-time and runtime fallbacks stay on this
# number so a config that omits pool_size sizes the same pool on every route.
DEFAULT_POOL_SIZE = 10_000

# The settings `composite_name_email` and `composite_person` fall back to when a config omits them.
# The generators and the default namespace below both read these, so a written default and an
# omitted one name the same scope.
COMPOSITE_EMAIL_FORMAT_DEFAULT = "{first}.{last}@{domain}"
COMPOSITE_DOMAIN_POOL_DEFAULT: tuple[str, ...] = (
    "example.com",
    "example.org",
    "example.net",
    "mail.example.com",
    "corp.example.com",
)

# The scope of a categorical rule that writes no namespace and has no binding.
CATEGORICAL_DEFAULT_NAMESPACE = "mask.categorical"
# The scope of a drawing `formula` rule that writes no namespace and has no binding. The table,
# column and nested rule index never enter the draw identity, so one value gets one draw in every
# column that shares the scope.
FORMULA_DEFAULT_NAMESPACE = "mask.formula"

# Strategies whose written namespace is checked against any binding of the same column.
_CLAIMING_STRATEGIES = frozenset({"faker", "nested"})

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
    """Whether the rule draws by source value whatever flag it writes: a `faker` rule (a composite
    member too, because its group keys on the whole source tuple) or `categorical`.

    A written `deterministic: false` on a faker rule is refused at validation, and on a
    categorical rule it reads as true, so a raw config is never classified as less keyed than its
    validated form. `composite` is kept so the public signature stays; no member is excluded now.
    """
    del composite
    return column.get("strategy") in ("categorical", "faker")


def resolve_deterministic(column: Mapping[str, Any], composite: Collection[str] = ()) -> bool:
    """The `deterministic` flag of one top-level mask column, from its raw or validated mapping.

    A rule `is_always_value_keyed` reads true. Any other written flag reads with the config
    model's bool rule; a value the schema would refuse reads as its truthiness, so a malformed
    config is never classified as less keyed than it looks. An omitted or null flag on any other
    rule (another strategy) is position-keyed. `allow_collisions` is a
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


def _kind_scope(scope: PoolScope) -> str:
    return "/".join(
        [
            "kind",
            _escape_part(scope.provider),
            _escape_part(str(scope.locale or _DEFAULT_LOCALE)),
            str(scope.pool_size),
            _config_digest(scope.build_config),
        ]
    )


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
    return _kind_scope(scope)


# Keys of a composite's `provider_config` that its masking draw does not read: the handler builds
# every group with the factory defaults, so a pool override changes nothing and must not change
# the scope.
_COMPOSITE_IGNORED_CONFIG = POOL_BUILD_KNOBS
_UNENCODABLE = "unencodable"
# The composite kinds whose generators default these settings, and each default.
_EMAIL_COMPOSITES = frozenset({"composite_name_email", "composite_person"})
_EMAIL_DEFAULTS: dict[str, Any] = {
    "email_format": COMPOSITE_EMAIL_FORMAT_DEFAULT,
    "domain_pool": COMPOSITE_DOMAIN_POOL_DEFAULT,
}


def _drop_written_defaults(provider: str, config: dict[str, Any]) -> dict[str, Any]:
    """`config` without a defaulted setting whose written value equals the generator default.

    A config that omits `email_format` and one that writes its default draw the same bundle, so
    both must hash the same scope. Dropping the equal setting keeps the omitted form's digest. The
    generators read `str(email_format)` and `tuple(domain_pool)`, so the comparison does too.
    """
    out = dict(config)
    if provider not in _EMAIL_COMPOSITES:
        return out
    if out.get("domain_pool", 0) is None:
        # Both generators read an explicit null domain pool as the default one.
        del out["domain_pool"]
    for key, default in _EMAIL_DEFAULTS.items():
        value = out.get(key)
        if value is None:
            continue
        effective = tuple(value) if isinstance(value, (list, tuple)) else str(value)
        if effective == default:
            del out[key]
    return out


def _custom_bundle_roles(bundle: Any) -> list[Any]:
    """The ordered roles of a `composite_custom` bundle: each slot's provider and effective config.

    The physical column of a slot is left out, so two tables with equivalent bundles share a scope
    however their columns are named. A slot that is not a mapping reads as `None`; the generator
    refuses it later with a coded, value-free error.
    """
    roles: list[Any] = []
    for item in bundle if isinstance(bundle, list) else []:
        if not isinstance(item, Mapping):
            roles.append(None)
            continue
        config = item.get("config")
        roles.append(
            {
                "provider": item.get("provider") if isinstance(item.get("provider"), str) else None,
                "config": dict(config) if isinstance(config, Mapping) else {},
            }
        )
    return roles


def composite_default_namespace(head: Mapping[str, Any]) -> str | None:
    """The kind scope of one `coherent_with` group, read from its head column, or None without a provider.

    `head` is the first configured member of the group, the column whose seed the runner uses.
    The scope is `kind/<composite provider>/default/<pool size>/<digest>` over the settings the
    masking draw reads, so it never holds a physical table or column name. A `composite_custom`
    group hashes its bundle as ordered `(provider, config)` roles; any other composite hashes its
    `provider_config` without the pool knobs, which the handler does not read. Locale and size are
    the factory defaults. The registry decides which text wins: a binding outranks this default.
    """
    provider = head.get("provider")
    if not isinstance(provider, str) or not provider:
        return None
    config = head.get("provider_config")
    config = config if isinstance(config, Mapping) else {}
    if provider == "composite_custom":
        build_config: dict[str, Any] = {"bundle": _custom_bundle_roles(config.get("bundle"))}
    else:
        kept = {k: v for k, v in config.items() if k not in _COMPOSITE_IGNORED_CONFIG}
        build_config = _drop_written_defaults(provider, kept)
    try:
        return _kind_scope(PoolScope(provider, None, build_config, DEFAULT_POOL_SIZE))
    except (TypeError, ValueError):
        # A config the canonical encoder refuses never reaches a draw; its error would quote it.
        return _kind_scope(PoolScope(provider, None, {_UNENCODABLE: True}, DEFAULT_POOL_SIZE))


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
    if column.get("strategy") == "formula":
        return column.get("namespace") == FORMULA_DEFAULT_NAMESPACE
    name = column.get("name")
    return (
        is_value_keyed_faker(column)
        and isinstance(name, str)
        and column.get("namespace")
        in (default_namespace(table, column), own_scope_namespace(table, name))
    )


def written_namespace_is_claim(column: Mapping[str, Any]) -> bool:
    """Whether this strategy treats a written namespace as a claim on the column's scope.

    A property of the strategy, not of the instance: it holds for a nested column that wrote no
    namespace, because the seed must still look for a binding. True for `faker` and `nested`.
    Registry admission requires a written text as well; `seed_namespace` does not. Any other
    strategy keeps what it wrote, whatever binds the column.
    """
    return column.get("strategy") in _CLAIMING_STRATEGIES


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
    """Where a masking `faker` rule, a composite member included, writes `deterministic: false`.

    Every such rule draws by source value, so the flag has no position draw left to select.
    Read before the stamp, which cannot tell a written false from a default.
    """
    found: list[tuple[str | int, ...]] = []
    for t_index, table in enumerate(tables):
        for c_index, col in enumerate(table.columns):
            if (
                col.strategy == "faker"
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
                col.strategy == "formula"
                and col.namespace is None
                and formula_config_draws(col.provider_config)
            ):
                col.namespace = FORMULA_DEFAULT_NAMESPACE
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
