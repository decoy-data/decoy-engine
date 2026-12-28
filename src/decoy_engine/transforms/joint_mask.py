"""joint_mask strategy (SP-08 / P5.S.joint_mask.1+2): compound reference-tuple masking.

Replaces a set of logically coupled columns (e.g. zip + city + state) with a
consistent tuple drawn from a reference table. Consistency is guaranteed because
the output IS a real reference-table row -- there is no per-column replacement
that could produce a (city, state) pair that does not exist in the source data.

Two modes:

  Mask mode (``mode="mask"``)
    Derives a deterministic reference-table row from the ``key_by`` column value
    via HMAC-SHA256(job_seed, key_value). Same key + same seed -> same row.
    Uses ``ReferenceTable.keyed_row`` per the SP-06 contract.

  Gen mode (``mode="gen"``)
    Draws rows via numpy.default_rng seeded from ``derive(job_seed, namespace, source)``,
    where the source names the table, the reference and the target columns, so each group
    walks its own stream. Independent of any source column value. Deterministic across runs
    for the same seed, group and DataFrame length. The null-key fallback of mask mode seeds
    the same way under its own label.

Shipped reference tables (SP-08b additions):
  ``ndc_labeler_drug_strength`` -- NDC drug labeler/name/strength/dosage-form tuples.
      Source: FDA NDC Database (public domain); abbreviated seed set. Operators may
      swap in a full FDA export via the ``customer:`` path prefix.
  ``mcc_category_description``  -- MCC merchant category code/category/description tuples.
      Source: ISO 18245 (public standard); abbreviated seed set.

Customer-provided tables (SP-08b):
  Set ``reference: customer:/path/to/table.parquet`` to load a custom Parquet file.
  The file must have an ``id`` column (int64) plus the domain columns that ``columns``
  references. The swap-in hook follows the same schema convention as shipped tables.
  Determinism caveat: adding/removing rows changes ``row_count`` and shifts the
  modular HMAC index -- the same ``key_by`` value will select a different row.
  Document table version in your pipeline manifest if longitudinal consistency matters.

Pattern: HMAC-SHA256-keyed row derivation via ReferenceTable.keyed_row
  (RFC 2104, https://datatracker.ietf.org/doc/html/rfc2104).
  Reuses decoy_engine.reference_tables (SP-06 / P5.INFRA.3).

SP-06 keyed-access cross-version caveat (inherited from ReferenceTable.keyed_row):
  keyed_row selects rows from the id-sorted table at position ``HMAC(...) % row_count``.
  This mapping is deterministic WITHIN a table version but NOT stable ACROSS versions
  that differ in row_count: adding or removing rows shifts the modular index. Users
  must not assume that the same key_by value selects the same reference row after a
  table update. See decoy_engine.reference_tables._types.ReferenceTable.keyed_row.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, NoReturn

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Name,
    Problem,
    config_position,
    config_refusal,
)
from decoy_engine._error_base import raise_bare
from decoy_engine._opaque import OpaqueBox
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    Checked,
    OptionSpec,
    OptionType,
    Sibling,
    joined_names,
)
from decoy_engine.determinism import derive, seed_bytes_to_int
from decoy_engine.fileaccess import FileAccess, entry_point
from decoy_engine.internal.exact_values import CellColumn, produced_array
from decoy_engine.plan import refusal_error
from decoy_engine.reference_tables import ReferenceTable, load_table
from decoy_engine.reference_tables._registry import JOINT_MASK_TABLE_NAMES, JOINT_MASK_TABLES

# DE-02: source label for the secret-derived HMAC key of the mask-mode keyed
# row selection. `derive(mask_key, namespace, _KEYED_ROW_SOURCE)` yields a
# per-(secret, column) 32-byte key so the reference-row mapping depends on the
# run secret instead of a public constant.
_KEYED_ROW_SOURCE = b"joint_mask/keyed_row/v1"
_DEFAULT_NAMESPACE = "joint_mask"
# Labels of the two seeded streams. Each stream derives under its own source so a null-key
# fallback and a gen-mode draw of the same group never share a seed, and neither shares one with
# another group or table (the source below carries the table, reference and target columns).
_NULL_FALLBACK_LABEL = b"joint_mask/null_fallback/v1"
_GEN_ROW_LABEL = b"joint_mask/gen_row/v1"

_LOG = logging.getLogger(__name__)

# Shipped table names that joint_mask can use out of the box (the shipped-table registry owns them).
_KNOWN_TABLES = JOINT_MASK_TABLES
_KNOWN_TABLE_NAMES: tuple[str, ...] = tuple(sorted(JOINT_MASK_TABLES))


def joint_mask_columns_missing(cfg: Mapping[str, Any]) -> bool:
    """Whether a config gives no `columns`: the key is absent, or its value is null or empty in any
    form (`[]`, `{}`, `""`, `false`)."""
    return not cfg.get("columns")


def joint_mask_columns_problem(cfg: Any, *, own: str | None) -> str | None:
    """A fixed problem word when a present `columns` list breaks the list rule, else None.

    The list holds column names (non-empty strings), no name twice, and `own`: the column that
    declares the strategy is one of the columns it writes. `own=None` skips the last clause, for
    a caller that judges the list alone. A missing or empty list is not judged here.
    """
    if joint_mask_columns_missing(cfg):
        return None
    columns = cfg["columns"]
    if not isinstance(columns, list):
        return "not_a_list"
    if any(not isinstance(name, str) or not name for name in columns):
        return "not_names"
    if len(set(columns)) != len(columns):
        return "duplicate"
    if own is not None and own not in columns:
        return "own_unlisted"
    return None


# Prefix that identifies a customer-provided reference table path (SP-08b).
_CUSTOMER_PREFIX = "customer:"


def joint_mask_reference_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `reference` that names no shipped `joint_mask` table and no customer
    file, or None. A customer file is not opened here."""
    reference = cfg.get("reference")
    if not isinstance(reference, str) or not reference:
        return reasons.plan.JOINT_MASK_REFERENCE_MISSING
    if reference.startswith(_CUSTOMER_PREFIX) and reference != _CUSTOMER_PREFIX:
        return None
    return None if reference in _KNOWN_TABLES else reasons.plan.JOINT_MASK_REFERENCE_NOT_FOUND


# The options that plan compile and `validate_joint_mask_config` both judge. Plan compile also looks
# `key_by` up in the table, in mode `mask` only: the run needs the option in both modes and reads the
# column in that one.
JOINT_MASK_REFERENCE_OPTION = OptionSpec(
    SafeText.const("reference"),
    (OptionType.TEXT,),
    required=True,
    valid=SafeText.literal_template(
        "one of {tables}, or customer: and the path of your own table",
        texts={"tables": joined_names(JOINT_MASK_TABLE_NAMES)},
    ),
    rule=joint_mask_reference_problem,
    checked=Checked.ROW,
    missing=reasons.plan.JOINT_MASK_REFERENCE_MISSING,
)
JOINT_MASK_KEY_BY_OPTION = OptionSpec(
    SafeText.const("key_by"),
    (OptionType.TEXT,),
    required=True,
    valid=SafeText.const("text. In mode mask it names a column of the table"),
    names_column=True,
    any_text_when=Sibling("mode", "gen"),
    checked=Checked.ROW,
    missing=reasons.plan.JOINT_MASK_KEY_BY_MISSING,
)


@dataclass(frozen=True)
class JointMaskConfig:
    """Configuration for a joint_mask operation.

    Attributes:
        columns: Target output columns (must all exist in the reference table).
        reference: Name of the reference table (shipped or customer-provided).
        key_by: Source column whose value drives HMAC-keyed row selection in
            mask mode. Not used in gen mode.

    SP-06 keyed_row cross-version caveat:
        ``keyed_row`` selects a row by ``HMAC(...) % row_count`` on the id-sorted
        table. Deterministic WITHIN a table version. NOT stable if ``row_count``
        changes (rows added/removed). Do not assume the same ``key_by`` value
        maps to the same row after a reference-table update.
    """

    columns: tuple[str, ...]
    reference: str
    key_by: str
    _table: ReferenceTable = field(compare=False, repr=False, hash=False)

    @classmethod
    def from_dict(cls, cfg: dict[str, Any], *, own: str | None = None) -> JointMaskConfig:
        """Parse and validate a config dict; raise PlanCompileError on failure.

        Supports shipped table names (e.g. ``"us_zip5_city_state"``) and
        customer-provided paths (e.g. ``"customer:/data/my_table.parquet"``).

        Args:
            cfg: Raw config dict with keys ``columns``, ``reference``, ``key_by``.

        Raises:
            PlanCompileError: Missing or invalid fields detected at execution
                time, before any data is mutated (fail-closed).
        """
        validate_joint_mask_config(cfg, own=own)
        name = cfg["reference"]
        # load_table handles the customer: prefix internally (SP-08b).
        tbl = load_table(name)
        return cls(
            columns=tuple(cfg["columns"]),
            reference=name,
            key_by=cfg["key_by"],
            _table=tbl,
        )

    @property
    def table(self) -> ReferenceTable:
        """The loaded reference table."""
        return self._table


def _refuse_unknown_reference(at: ConfigPosition) -> NoReturn:
    raise_bare(
        refusal_error(
            reasons.plan.JOINT_MASK_REFERENCE_NOT_FOUND,
            config_refusal(
                at,
                Problem.NOT_FOUND,
                choices=_KNOWN_TABLE_NAMES,
                hint=(
                    "To use a customer-provided table, set reference: "
                    "customer:/path/to/file.parquet"
                ),
            ),
        )
    )


@entry_point
def validate_joint_mask_config(
    cfg: dict[str, Any], *, file_access: FileAccess | None = None, own: str | None = None
) -> None:
    """Validate a joint_mask config dict; raise PlanCompileError on any failure.

    Checks:
      - ``columns`` is present and non-empty.
      - ``reference`` is present and names a loadable table.
      - ``key_by`` is present.
      - Every column in ``columns`` exists in the reference table.

    This is an execution-time, pre-mutation check: it runs before any data
    is touched so invalid configs fail closed (fast and loud).

    Args:
        cfg: Raw config dict.

    Raises:
        PlanCompileError: Any validation failure.
    """
    if joint_mask_columns_missing(cfg):
        raise_bare(
            refusal_error(
                reasons.plan.JOINT_MASK_COLUMNS_MISSING,
                config_refusal(
                    config_position("joint_masks", "columns"),
                    Problem.MISSING,
                    expected=Expected.NON_EMPTY_LIST,
                    hint="Example: columns: [zip, city, state]",
                ),
            )
        )

    if joint_mask_columns_problem(cfg, own=own) is not None:
        raise_bare(
            refusal_error(
                reasons.plan.JOINT_MASK_COLUMNS_INVALID,
                config_refusal(
                    config_position("joint_masks", "columns"),
                    Problem.NOT_ALLOWED,
                    expected=Expected.NON_EMPTY_LIST,
                ),
            )
        )

    key_problem = JOINT_MASK_KEY_BY_OPTION.problem(cfg)
    if key_problem is not None and key_problem.reason != reasons.plan.JOINT_MASK_KEY_BY_MISSING:
        raise_bare(
            refusal_error(
                reasons.plan.STRATEGY_OPTION_VALUE_INVALID,
                config_refusal(
                    config_position("joint_masks", "key_by"),
                    Problem.WRONG_TYPE,
                    expected=Expected.NON_EMPTY_STRING,
                ),
            )
        )
    if key_problem is not None:
        raise_bare(
            refusal_error(
                reasons.plan.JOINT_MASK_KEY_BY_MISSING,
                config_refusal(
                    config_position("joint_masks", "key_by"),
                    Problem.MISSING,
                    expected=Expected.NON_EMPTY_STRING,
                    hint=(
                        "key_by is the source column used for HMAC-keyed row selection in "
                        "mask mode. Example: key_by: patient_id"
                    ),
                ),
            )
        )

    at_reference = config_position("joint_masks", "reference")
    ref_name = cfg.get("reference")
    ref_problem = JOINT_MASK_REFERENCE_OPTION.problem(cfg)
    if ref_problem is not None and ref_problem.reason == reasons.plan.JOINT_MASK_REFERENCE_MISSING:
        raise_bare(
            refusal_error(
                reasons.plan.JOINT_MASK_REFERENCE_MISSING,
                config_refusal(at_reference, Problem.MISSING, expected=Expected.REFERENCE_TABLE),
            )
        )

    if (
        ref_problem is not None
        and ref_problem.reason != reasons.plan.JOINT_MASK_REFERENCE_NOT_FOUND
    ):
        raise_bare(
            refusal_error(
                reasons.plan.STRATEGY_OPTION_VALUE_INVALID,
                config_refusal(at_reference, Problem.WRONG_TYPE, expected=Expected.REFERENCE_TABLE),
            )
        )

    # Inside a host's `at_position` the position carries the table and column, so two joint
    # masks refuse distinguishably without the reference itself being rendered.
    if ref_problem is not None:
        _refuse_unknown_reference(at_reference)
    not_found = False
    invalid = False
    try:
        tbl = load_table(str(ref_name))
    except FileNotFoundError:
        # The refusal is raised after this handler closes, with no chain: the rejected
        # `FileNotFoundError` names the config position under a strict policy, and its traceback
        # would otherwise surface the raw reference as `__context__` (X2).
        not_found = True
    except ValueError:
        invalid = True
    if not_found:
        _refuse_unknown_reference(at_reference)
    if invalid:
        # The loader's text describes the file, so a fixed rule stands in.
        raise_bare(
            refusal_error(
                reasons.plan.JOINT_MASK_REFERENCE_INVALID,
                config_refusal(
                    at_reference,
                    Problem.UNREADABLE,
                    expected=Expected.PARQUET_TABLE,
                    code=reasons.plan.JOINT_MASK_REFERENCE_INVALID,
                    hint="The reference must have an int64 'id' column",
                ),
            )
        )

    ref_cols = set(tbl.column_names) - {"id"}
    for col in cfg["columns"]:
        if col not in ref_cols:
            raise_bare(
                refusal_error(
                    reasons.plan.JOINT_MASK_COLUMN_NOT_IN_REFERENCE,
                    config_refusal(
                        config_position("joint_masks", "columns", Name(col)),
                        Problem.NOT_FOUND,
                        hint="The column is not in the joint-mask reference table",
                    ),
                )
            )


# ── Core apply functions ──────────────────────────────────────────────────────


def _length_prefixed(text: str) -> bytes:
    """4-byte big-endian length, then UTF-8, so adjacent fields cannot run together."""
    raw = text.encode("utf-8")
    return len(raw).to_bytes(4, "big") + raw


def _stream_source(label: bytes, table: str, config: JointMaskConfig) -> bytes:
    """The `derive` source of one group's seeded stream: label, table, reference, columns.

    ("ab", "c") and ("a", "bc") stay apart because every field is length-prefixed. The native
    mirror is `JointMask*Provider.source` in `execution/native/protocol/providers_mask.py`.
    """
    return (
        label
        + _length_prefixed(table)
        + _length_prefixed(config.reference)
        + _length_prefixed("\x1f".join(config.columns))
    )


def apply_joint_mask(
    df: pd.DataFrame,
    config: JointMaskConfig,
    *,
    mode: str = "mask",
    job_seed: bytes,
    namespace: str | None = None,
    key_series: pd.Series | None = None,
    table: str,
) -> pd.DataFrame:
    """Apply joint_mask to ``df``, writing all target columns in one pass.

    Does NOT mutate the input DataFrame. Returns a new DataFrame with the
    target columns replaced by consistent reference-table rows.

    Args:
        df: Source DataFrame. Must contain ``config.key_by`` (mask mode only).
        config: Parsed + validated :class:`JointMaskConfig`.
        mode: ``"mask"`` (keyed HMAC) or ``"gen"`` (seeded random).
        job_seed: 32-byte entropy input. Same seed -> same output for a given
            input (mask mode) or DataFrame length (gen mode).
        table: Name of the table being masked. It separates the seeded streams (null-key
            fallback and gen mode) of one group from every other group and table of the run.
            Required, and never empty: an empty name would put every group on one stream.
        key_series: cross-column V1 SOURCE-key override (mask mode). When given,
            the HMAC key per row comes from this pre-mask snapshot of
            ``config.key_by`` instead of the live (possibly masked) frame, so the
            same SOURCE entity always selects the same reference row regardless
            of masking order. The execution handler passes it from
            ``ctx.group_anchor_snapshots`` (the date_shift group-anchor
            precedent). None keeps the legacy direct-frame read for callers that
            drive this transform without an adapter.

    Returns:
        A copy of ``df`` with ``config.columns`` replaced by reference-table rows.
    """
    try:
        if not table:
            raise ValueError("joint_mask: the table name is required to seed its row streams")
        result = df.copy()

        if mode == "mask":
            rows = _pick_rows_mask(
                df, config, job_seed, namespace=namespace, key_series=key_series, table=table
            )
        elif mode == "gen":
            rows = _pick_rows_gen(len(df), config, job_seed, namespace=namespace, table=table)
        else:
            raise ValueError("joint_mask: unsupported mode. Use 'mask' or 'gen'.")

        for col in config.columns:
            cells = CellColumn()
            for r in rows:
                cells.append(r.get(col))
            result[col] = produced_array(cells)

        return result
    except BaseException:
        del job_seed
        raise


def _pick_rows_mask(
    df: pd.DataFrame,
    config: JointMaskConfig,
    job_seed: bytes,
    *,
    namespace: str | None = None,
    key_series: pd.Series | None = None,
    table: str,
) -> list[dict[str, Any]]:
    """Pick one reference row per DataFrame row using HMAC-keyed selection.

    Null key_by values are handled by falling back to a seeded random row
    (the same fallback a null value would need since there is no key to
    HMAC). This preserves the non-null row count and avoids crashes. The fallback stream
    seeds from `derive(job_seed, namespace, null-fallback source)`, so each group (table,
    reference, columns) walks its own stream.

    DE-02: `job_seed` here is the keyed-mask IKM (`ctx.mask_key`). The reference
    row is selected under an HMAC key derived from it
    (`derive(mask_key, namespace, "joint_mask/keyed_row/v1")`), so the
    real-value -> reference-row mapping depends on the run secret and is not
    reversible off the public reference-table salt. The
    null-key fallback RNG also seeds off this IKM, under its own derive source.

    Pattern: HMAC-SHA256 via ReferenceTable.keyed_row (RFC 2104).
    SP-06 cross-version caveat: modular index shifts if row_count changes.
    """
    try:
        tbl = config.table
        # Cross-column V1: a provided pre-mask snapshot of key_by is the SOURCE key
        # (same source entity -> same reference row); otherwise fall back to the live
        # frame for direct (non-adapter) callers.
        if key_series is not None:
            key_col = key_series
        else:
            key_col = (
                df[config.key_by] if config.key_by in df.columns else pd.Series([None] * len(df))
            )
        hmac_key_box = OpaqueBox(
            derive(job_seed, namespace or _DEFAULT_NAMESPACE, _KEYED_ROW_SOURCE)
        )

        rows: list[dict[str, Any]] = []
        # Seeded RNG for null-key fallback rows only.
        rng = np.random.default_rng(
            seed_bytes_to_int(
                derive(
                    job_seed,
                    namespace or _DEFAULT_NAMESPACE,
                    _stream_source(_NULL_FALLBACK_LABEL, table, config),
                )[:8]
            )
        )
        for val in key_col:
            if val is None or (isinstance(val, float) and np.isnan(val)):
                # Null key: fall back to a seeded random row (no usable key).
                idx = int(rng.integers(0, tbl.row_count))
                rows.append(tbl.row(idx))
            else:
                # Non-null: keyed_row selects under the secret-derived HMAC key.
                rows.append(tbl.keyed_row(str(val), hmac_key=hmac_key_box.open()[0]))

        return rows
    except BaseException:
        del job_seed
        raise


def _pick_rows_gen(
    n: int,
    config: JointMaskConfig,
    job_seed: bytes,
    *,
    namespace: str | None = None,
    table: str,
) -> list[dict[str, Any]]:
    """Pick ``n`` reference rows via numpy.default_rng seeded under the group's own source.

    Deterministic: same job_seed, namespace, table, reference, columns and n give the same
    sequence of rows. Independent of source column values (gen mode has no source to key from).
    """
    try:
        tbl = config.table
        rng = np.random.default_rng(
            seed_bytes_to_int(
                derive(
                    job_seed,
                    namespace or _DEFAULT_NAMESPACE,
                    _stream_source(_GEN_ROW_LABEL, table, config),
                )[:8]
            )
        )
        indices = rng.integers(0, tbl.row_count, size=n)
        return [tbl.row(int(idx)) for idx in indices]
    except BaseException:
        del job_seed
        raise
