"""profile_source: orchestrate profile generation from a pipeline config.

Reads `config["sources"]`, builds each table's `ProfileSource` reader
(`profile._readers.build_profile_source`), and -- under the default
`residency="bounded"` -- profiles it from cheap `row_count()` metadata
plus a `<= sample_rows` `sample_frame()` instead of a full-frame
materialization, then walks the bounded frame via `walk_dataframe` and
composes a Profile. This is the F1/F2 fix (consultant-2026-07-09):
profiling no longer full-reads a large source before the route decision
runs, so the admission/reject sequence in `run_pipeline` becomes
genuinely pre-expensive-read.

The caller (CLI or platform runner) hands in a config dict that has
already been validated through `PipelineConfig.model_validate(...).model_dump()`.
profile_source does NOT re-validate; the choke-point pattern means
validation happens once, upstream.

PK / FK metadata is derived from `config["relationships"]`:
- A column listed in any relationship's `parent.columns` is `declared_pk`.
- A column listed in any relationship's `children[].columns` has
  `is_fk=True` and `fk_target = (parent_table, parent_column)` matched
  positionally for composite FKs.

S3 (Determinism Layer) replaces the RNG seeding pattern; for now,
`seed=None` reads the config seed and then `DEFAULT_SEED`; the sampler is always
`random.Random(seed)`.
"""

from __future__ import annotations

import random
import warnings
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from decoy_engine import fileaccess, reason_adapter
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._field_names import DuplicateFieldNamesError
from decoy_engine._lexeme import profile_descriptors
from decoy_engine.contracts.column_shape import source_format_for
from decoy_engine.contracts.job_seed import DEFAULT_SEED
from decoy_engine.fileaccess import FileAccess, entry_point
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.profile._declared_columns import (
    DeclarationRequest,
    PreparedDeclaredSources,
    descriptors_within,
    prepare_declared_sources,
)
from decoy_engine.profile._readers import (
    BOUNDED_FALLBACK_ROWS,
    LazySource,
    ParquetFileSource,
    ProfileSource,
    build_declared_source,
    has_row_beyond,
)
from decoy_engine.profile._readers_resident import ResidentTableSource
from decoy_engine.profile._types import Profile, Relationship, TableProfile
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.profile.arrow import ArrowSampleSource
from decoy_engine.profile.parts import PartsLazySource
from decoy_engine.safe_output import safe_error_type

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa


@entry_point
def profile_source(
    config: dict[str, Any],
    *,
    sample_rows: int | None = 10_000,
    seed: int | None = None,
    residency: str = "bounded",
    file_access: FileAccess | None = None,
    declared: PreparedDeclaredSources | None = None,
    supplied_sources: Mapping[str, pa.Table | LazySource] | None = None,
    only_tables: frozenset[str] | None = None,
) -> Profile:
    """Profile every source declared in `config["sources"]`.

    Args:
        config: a validated pipeline-config dict (must be the output of
            `PipelineConfig.model_validate(...).model_dump()`; profile_source
            does not re-validate).
        sample_rows: cap on cardinality work. None means full scan; default
            10k caps cardinality work on large tables. Under
            residency="bounded", None degrades to a bounded scan with a loud
            warning (a genuine whole-column scan requires residency="full").
        seed: passed through to the RNG that drives reservoir sampling.
            None reads `global_settings.seed`, then `DEFAULT_SEED` (0), so
            sampling is the same on every run.
        residency: SC7a source-read mode.
            - "bounded" (default): read cheap `row_count()` metadata (exact for
              Parquet/fixed_width, an estimate for CSV) plus a `<= sample_rows`
              `sample_frame()`, never materializing the whole source. This is
              what makes admission genuinely pre-expensive-read: profiling no
              longer full-reads a large table before the route decision.
            - "full": the historical whole-source read (`to_frame()` per
              source), for callers that pass `sample_rows=None` and genuinely
              need whole-column distincts on a source small enough to hold.
        declared: the capability a caller prepared for this same `config`, so the headers and
            footers are not read twice. A capability for another config raises `ValueError`.
        supplied_sources: tables the caller hands the run. One with no descriptor is profiled
            from the supplied table, so `Profile.tables` covers every table the run will mask;
            a same-name descriptor keeps profiling its own file.
        only_tables: profile just these tables; a source outside the set is never opened. `None`
            profiles every one.

    Returns:
        A frozen `Profile` covering every table declared in
        `config["sources"]`. The `tables` tuple order mirrors
        `config["sources"]` iteration order (Python 3.7+ dict order).
    """
    if residency not in ("bounded", "full"):
        raise ValueError(
            f"profile_source: residency must be 'bounded' or 'full', got {residency!r}."
        )

    # Before any reader exists: every source column must be declared (CONFIG-EXPLICIT E2).
    if declared is None:
        prepare_declared_sources(
            DeclarationRequest.for_descriptors(config, only_tables), file_access=file_access
        )
    elif not declared.covers(config, only_tables):
        raise ValueError(
            "profile_source: `declared` was prepared for a different config or for fewer tables."
        )

    from decoy_engine.release import __version__ as engine_version

    # A config with no seed runs as DEFAULT_SEED, the same value the plan's seed validator
    # reads, so a profile and the plan compiled from it agree. No entropy branch, no warning.
    if seed is None:
        config_seed = (config.get("global_settings") or {}).get("seed")
        # F5 (2026-06-26): exclude bool. isinstance(True, int) is True, so
        # without this guard `seed: true` would seed random.Random(True),
        # coercing `seed: true` to be identical to `seed: 1`.
        if isinstance(config_seed, int) and not isinstance(config_seed, bool):
            seed = config_seed
        else:
            seed = DEFAULT_SEED

    rng = random.Random(seed)

    relationships_config = config.get("relationships", []) or []
    pk_cols_per_table = _derive_pk_cols(relationships_config)
    fk_specs_per_table = _derive_fk_specs(relationships_config)
    relationships = profile_relationships_from_config(relationships_config)

    # F06: declared columns are read as exact lexemes (no NA conversion, no inference).
    selected = {name for name, _ in descriptors_within(config, only_tables)}
    sources = {n: d for n, d in profile_descriptors(config).items() if n in selected}
    supplied = {
        n: t for n, t in (supplied_sources or {}).items() if only_tables is None or n in only_tables
    }
    tables: list[TableProfile] = []
    for table_name in (*sources, *(n for n in supplied if n not in sources)):
        walk: dict[str, Any] = {
            "table_name": table_name,
            "declared_pk_cols": pk_cols_per_table.get(table_name, frozenset()),
            "fk_specs": fk_specs_per_table.get(table_name, {}),
            "sample_rows": sample_rows,
            "rng": rng,
        }
        reader = _supplied_reader(table_name, sources, supplied) or build_declared_source(
            table_name, sources[table_name]
        )
        held = _hold_while_profiled(table_name, supplied.get(table_name), reader)
        fmt = source_format_for(sources, table_name, resident=supplied)
        tables.append(_profile_one_source(reader, residency=residency, source_format=fmt, **walk))
        held()

    return Profile(
        schema_version=1,
        tables=tuple(tables),
        relationships=relationships,
        # QA-7 F10 (2026-06-01): UTC-aware timestamp. Pre-fix the
        # naive local-time datetime made cross-machine timestamp
        # comparisons meaningless (e.g. UTC worker vs Eastern dev box).
        profiled_at=datetime.now(timezone.utc),
        decoy_engine_version=engine_version,
        profile_seed=seed,
    )


# ---------------------------------------------------------------------
# Per-source bounded profiling
# ---------------------------------------------------------------------


def _holds_arrow_table(reader: ProfileSource) -> bool:
    """True for a source that can hold list, struct or map columns: a resident table or a
    Parquet reader (local, S3 or GCS). One rule for both the Arrow schema and the closed-label
    failure boundary, so a new Parquet reader gets both or neither."""
    return isinstance(reader, (ResidentTableSource, ArrowSampleSource))


def source_schema(reader: ProfileSource) -> pa.Schema | None:
    """The Arrow schema of ``reader`` when it is cheap to read, else None.

    Only Parquet and resident tables supply one (they can hold list, struct or map columns);
    reading a CSV or fixed-width schema infers types from the file, which the bounded profile
    avoids. The profile walk and the scan both read this one rule."""
    return reader.schema() if _holds_arrow_table(reader) else None


def _nested_capable_schema(reader: ProfileSource) -> pa.Schema | None:
    """The Arrow schema of a source `_holds_arrow_table` accepts (see `source_schema`)."""
    return source_schema(reader)


def _passes_through(exc: Exception) -> bool:
    """True when `exc` must reach the caller as it is: a file-access policy decision, an engine
    failure that carries a registered code, or the duplicate-name refusal. An uncoded engine
    error (a `ConfigError`, a connector `PermanentError`) can quote a cell, so it is stripped to a
    closed label like every other failure of a bounded profile."""
    return (
        fileaccess.keeps_class(exc)
        or reason_adapter.carries_registered_code(exc)
        or isinstance(exc, DuplicateFieldNamesError)
    )


def _supplied_reader(
    table: str,
    described: Mapping[str, Any],
    supplied: Mapping[str, pa.Table | LazySource],
) -> ProfileSource | None:
    """The reader over the supplied source of a table, or None when its descriptor is read.

    A descriptor stays the source for its table: a resident table may be a pre-filtered view of
    that file, and routing cross-checks the two. A table with no descriptor has nothing else to be
    profiled from. A supplied parts source over the described folder is read, so the profile and
    the run hold one set of parts."""
    given = supplied.get(table)
    if table in described and not (
        isinstance(given, PartsLazySource) and given.reads(described[table])
    ):
        return None
    if isinstance(given, LazySource):
        return ParquetFileSource.from_lazy(given)
    return ResidentTableSource(given)


def _hold_while_profiled(table: str, supplied: object, reader: ProfileSource) -> Callable[[], None]:
    """The reader of a described file opens it by path: a supplied lazy source over that file
    holds it to its pin before the profile, and the returned check does so after."""
    if (
        isinstance(supplied, LazySource)
        and not isinstance(supplied, PartsLazySource)
        and getattr(reader, "path", None) == supplied.path
    ):
        return supplied.unchanged_check(table, "the file changed while it was profiled")
    return lambda: None


def _profile_one_source(
    reader: ProfileSource,
    *,
    table_name: str,
    declared_pk_cols: frozenset[str],
    fk_specs: dict[str, tuple[str, str]],
    sample_rows: int | None,
    residency: str,
    rng: random.Random,
    source_format: str | None = None,
) -> TableProfile:
    """Profile one source into a TableProfile via its `ProfileSource` reader.

    residency="full" reads the whole source (`to_frame()`) and profiles it as
    the historical code did -- exact whole-column distincts, `row_count_exact`
    True. residency="bounded" reads only cheap `row_count()` metadata plus a
    `<= sample_rows` `sample_frame()`: `TableProfile.row_count` is the true
    total (exact for Parquet/fixed_width, estimated for CSV), while
    null/distinct come from the bounded sample and the columns are flagged
    `sampled`.

    A bounded profile of a Parquet or resident source fails with
    `bounded source profile failed (<label>)`: the producer's exception text can quote a cell,
    so only its closed label (`safe_error_type`) is reported. A file-access decision, a memory
    failure and a coded engine failure keep their own type.
    """
    if residency == "full":
        df = reader.to_frame()
        # A full read yields an exact count regardless of source type.
        return walk_dataframe(
            df,
            table_name=table_name,
            declared_pk_cols=declared_pk_cols,
            fk_specs=fk_specs,
            sample_rows=sample_rows,
            rng=rng,
            arrow_schema=source_schema(reader),
            source_format=source_format,
        )

    if sample_rows is None:
        # GATE-F #5: a whole-column scan on a source too big to hold is exactly
        # what bounded profiling removes; degrade to a bounded scan loudly
        # rather than OOM. residency="full" remains the honest whole-scan path.
        warnings.warn(
            "profile_source(sample_rows=None, residency='bounded'): a full "
            "column scan would materialize the whole source, which bounded "
            f"profiling avoids. Degrading to a bounded {BOUNDED_FALLBACK_ROWS}-row "
            "scan. Pass residency='full' for a genuine whole-column scan on a "
            "source small enough to hold.",
            stacklevel=2,
        )
        effective_sample_rows = BOUNDED_FALLBACK_ROWS
    else:
        effective_sample_rows = sample_rows

    # The producer's exception text can quote a cell, so a Parquet or resident source fails with
    # its closed label only; other readers keep their own errors.
    boundary = _holds_arrow_table(reader)
    result: TableProfile | str = ""
    fresh: BaseException | None = None
    try:
        result = _profile_bounded(
            reader,
            table_name=table_name,
            declared_pk_cols=declared_pk_cols,
            fk_specs=fk_specs,
            sample_rows=effective_sample_rows,
            rng=rng,
            source_format=source_format,
        )
    except Exception as exc:
        if not boundary:
            raise
        # A memory failure's text can quote a cell, so it is rebuilt from fixed text by the
        # shared classifier instead of being forwarded. This runs before the pass-through
        # test: a strict policy keeps a memory-shaped error as it is, cell text included.
        classified = fileaccess.classified_failure(exc)
        if classified is not None and classified.fresh is not None:
            fresh = classified.fresh
        elif _passes_through(exc):
            raise
        else:
            result = safe_error_type(exc).value
    # Raised after the handler ends, so the producer's exception is neither cause nor context.
    if fresh is not None:
        raise fresh from None
    if isinstance(result, str):
        raise ValueError(f"bounded source profile failed ({result})")
    return result


def _profile_bounded(
    reader: ProfileSource,
    *,
    table_name: str,
    declared_pk_cols: frozenset[str],
    fk_specs: dict[str, tuple[str, str]],
    sample_rows: int,
    rng: random.Random,
    source_format: str | None,
) -> TableProfile:
    """The bounded profile: the true row count, one `<= sample_rows` sample, the pandas walk.

    A Parquet reader hands over the sample as a table and it is converted here with widening on,
    so a far date or nanosecond time profiles like an in-range one. A column that cannot widen
    raises the coded `source_column_unrepresentable` once the conversion's handler has closed."""
    row_count = reader.row_count()
    # The profiled frame is parsed from exactly the cap, so no later row can change a
    # column's inferred type. An estimated row count (CSV) can undershoot the sample, so
    # when the cap is filled a second read asks for one row more. That frame is only
    # counted, never profiled. An exact count already says the source is larger.
    if isinstance(reader, ArrowSampleSource):
        table = reader.sample_table(sample_rows)
        proven_total = table.num_rows
        # Widened: a far date or nanosecond time profiles like its in-range twin.
        sample_df = arrow_to_frame(
            table, on_unrepresentable=source_column_unrepresentable(), widen=True
        )
    else:
        sample_df = reader.sample_frame(sample_rows)
        proven_total = len(sample_df)
    if (
        not row_count.exact
        and proven_total == sample_rows
        and has_row_beyond(reader.sample_frame, sample_rows)
    ):
        proven_total = sample_rows + 1
    # Clamp the reported total to at least the rows actually sampled so a
    # coarse CSV estimate can never fall below the sample and break the
    # ColumnProfile `distinct_count <= row_count` invariant. Exact counts
    # (Parquet/fixed_width) already dominate the sample, so this is a no-op
    # for them.
    effective_total = max(row_count.value, proven_total)
    shape_schema = _nested_capable_schema(reader)

    def walk(frame: pd.DataFrame) -> TableProfile:
        return walk_dataframe(
            frame,
            table_name=table_name,
            declared_pk_cols=declared_pk_cols,
            fk_specs=fk_specs,
            sample_rows=sample_rows,
            rng=rng,
            total_row_count=effective_total,
            arrow_schema=shape_schema,
            source_format=source_format,
        )

    profile = walk(sample_df)
    return replace(profile, row_count_exact=row_count.exact)


# ---------------------------------------------------------------------
# Relationship metadata derivation
# ---------------------------------------------------------------------


def _derive_pk_cols(
    relationships_config: list[dict[str, Any]],
) -> dict[str, frozenset[str]]:
    """Build {table_name: frozenset(pk_column_names)} from relationships.

    Every column listed in any relationship's `parent.columns` is
    treated as `declared_pk` on its table. For composite PKs, every
    member column carries the flag.
    """
    pk_cols: dict[str, set[str]] = {}
    for rel in relationships_config:
        if not isinstance(rel, dict):
            continue
        parent = rel.get("parent", {})
        if not isinstance(parent, dict):
            continue
        parent_table = parent.get("table")
        parent_columns = parent.get("columns", [])
        if not isinstance(parent_table, str) or not isinstance(parent_columns, list):
            continue
        pk_cols.setdefault(parent_table, set()).update(parent_columns)
    return {t: frozenset(cols) for t, cols in pk_cols.items()}


def _derive_fk_specs(
    relationships_config: list[dict[str, Any]],
) -> dict[str, dict[str, tuple[str, str]]]:
    """Build {child_table: {child_column: (parent_table, parent_column)}}.

    For composite FKs, member columns map positionally: child_columns[i]
    -> (parent_table, parent_columns[i]).
    """
    fk_specs: dict[str, dict[str, tuple[str, str]]] = {}
    for rel in relationships_config:
        if not isinstance(rel, dict):
            continue
        parent = rel.get("parent", {})
        children = rel.get("children", [])
        if not isinstance(parent, dict) or not isinstance(children, list):
            continue
        parent_table = parent.get("table")
        parent_columns = parent.get("columns", [])
        if not isinstance(parent_table, str) or not isinstance(parent_columns, list):
            continue
        for child in children:
            if not isinstance(child, dict):
                continue
            child_table = child.get("table")
            child_columns = child.get("columns", [])
            if not isinstance(child_table, str) or not isinstance(child_columns, list):
                continue
            # Positional mapping; lengths should match (S2's composite_columns_length_match).
            if len(child_columns) != len(parent_columns):
                # Profile-layer Relationship.__post_init__ will catch this when we
                # build the Relationship tuple; here we silently skip to avoid a
                # cascade of confusing errors.
                continue
            table_fk_specs = fk_specs.setdefault(child_table, {})
            for child_col, parent_col in zip(child_columns, parent_columns, strict=True):
                if isinstance(child_col, str) and isinstance(parent_col, str):
                    table_fk_specs[child_col] = (parent_table, parent_col)
    return fk_specs


def profile_relationships_from_config(
    relationships_config: list[dict[str, Any]],
) -> tuple[Relationship, ...]:
    """Convert config relationships into Profile-layer Relationship tuples.

    Each config relationship may have multiple children; each child
    becomes one Relationship instance in the Profile. The Relationship
    dataclass `__post_init__` enforces composite_columns_length_match.
    """
    out: list[Relationship] = []
    for rel in relationships_config:
        if not isinstance(rel, dict):
            continue
        parent = rel.get("parent", {})
        children = rel.get("children", [])
        if not isinstance(parent, dict) or not isinstance(children, list):
            continue
        parent_table = parent.get("table")
        parent_columns = parent.get("columns", [])
        namespace = rel.get("namespace")
        if not isinstance(parent_table, str) or not isinstance(parent_columns, list):
            continue
        for child in children:
            if not isinstance(child, dict):
                continue
            child_table = child.get("table")
            child_columns = child.get("columns", [])
            if not isinstance(child_table, str) or not isinstance(child_columns, list):
                continue
            out.append(
                Relationship(
                    parent_table=parent_table,
                    parent_columns=tuple(parent_columns),
                    child_table=child_table,
                    child_columns=tuple(child_columns),
                    namespace=namespace if isinstance(namespace, str) else None,
                )
            )
    return tuple(out)
