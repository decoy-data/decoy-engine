"""Detokenization entry: invert fpe columns of a masked output.

`unmask_pipeline(config, masked_sources)` is the inverse of the fpe leg
of `run_pipeline`. The config is the SAME pipeline YAML the mask run
used; it carries everything reversal needs -- the job seed (the secret),
and per-column namespace + charset + separator/Luhn flags. Anyone
holding that config can reverse fpe columns, so the config must be
handled with the sensitivity of a key (stated in the CLI docs too).

What reverses and what does not:

| strategy             | status         | why |
|----------------------|----------------|-----|
| fpe                  | reversed_unverified | keyed NIST SP 800-38G FF1 permutation is a bijection; key = derive(seed, ns, FF1_KEY_LABEL). ALWAYS reported unverified (never plain `reversed`, even under a real secret): FF1 is unauthenticated, so a wrong key yields plausible but wrong plaintext with no signal that it is wrong (Task 5.2 P4) |
| any one-way + vault: true + vault file | vault_reversed / vault_miss | the mask run recorded the source->masked map into an encrypted vault (decoy_engine.vault); lookup keyed by (namespace, masked) |
| hash                 | irreversible   | HMAC-SHA256 is one-way; recovery needs the column's vault |
| redact / truncate    | irreversible   | information destroyed |
| faker / categorical / reference / composite | irreversible | substitution without stored mapping (unless vaulted) |
| date_shift / shuffle | irreversible   | per-row offsets / permutation not stored |
| text_redact          | irreversible   | span contents destroyed |
| (no strategy)        | untouched      | passed through unchanged |
| fpe on some cells only | not_reversed_mixed | the config does not prove how every cell was made; see below |

A column is reversed only when the config proves how every non-null cell in it was made
(`plan/column_access`). A foreign key child holds its parent key's values, so it
reverses with the parent's name, namespace and settings, whatever the child declares. Where an fpe
rule made some cells and something else may have made the rest (a `when:` gate, a kept orphan key, a
`joint_mask` group), a cell does not say which, so the column is left as it is and reported as
`not_reversed_mixed` with a fixed `cause` word. The other columns of the table are still reversed.

A composite foreign key with one null part is masked to nulls in every part, so the other parts
cannot come back. The report counts the rows whose key is null.

Vault statuses: `vault_reversed` (at least one value recovered; the
detail carries the miss count when partial) and `vault_miss` (zero
hits, usually the wrong vault for this output). A vaulted column with
no vault supplied stays `irreversible` with a pointer in the detail.

Luhn caveat: fpe columns with `validate_luhn: true` recompute the check
digit on decrypt (it is not stored), so the round trip is byte-exact iff
the source satisfied Luhn -- the domain the mode exists for (PANs). A
non-Luhn source comes back with the body exact and the last digit
normalized; the per-column report carries this caveat.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine._execution_error import name_repr
from decoy_engine._opaque import OpaqueBox
from decoy_engine.config import generate_columns_of, with_stamped_mask_tables
from decoy_engine.determinism import derive
from decoy_engine.errors import FpeUnencryptableError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies._fpe import FF1_KEY_LABEL
from decoy_engine.execution.keys import strategy_key
from decoy_engine.fileaccess import FileAccess, FileHandle
from decoy_engine.plan._seed import _normalize_job_seed
from decoy_engine.plan.column_access import (
    ORPHAN_POLICY,
    SEVERAL_PARENT_RULES,
    WHEN_GATE,
    WRITTEN_BY_ANOTHER_RULE,
    WRITTEN_BY_JOINT_MASK,
    FpeRule,
    ValueOrigin,
    ValueOrigins,
)
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import normalize_orphan_policy_lookup
from decoy_engine.transforms.fpe import (
    FF1_TWEAK_SCOPE_COLUMN,
    FF1_TWEAK_SCOPE_JOIN_GROUP,
    FPE_CHARSET_DUPLICATE_TEXT,
    build_ff1_tweak,
    check_charset_unique,
    fpe_decrypt_value,
)
from decoy_engine.transforms.fpe_options import FpeSettings

if TYPE_CHECKING:
    from decoy_engine.keyprovider import KeyProvider

_LUHN_CAVEAT = (
    "validate_luhn recomputes the check digit on decrypt; round trip is "
    "byte-exact iff the source was Luhn-valid"
)
_CHECKSUM_CAVEAT = (
    "checksum={scheme} recomputes the check digit on decrypt; round trip is "
    "byte-exact iff the source was valid for the scheme"
)
_FPE_UNVERIFIED_CAVEAT = (
    "UNVERIFIED: FF1 is unauthenticated, so a wrong key yields a plausible-looking "
    "but WRONG plaintext with no signal that it is wrong. This caveat applies "
    "regardless of whether a mask secret was supplied (Task 5.2 P4); there is "
    "no authenticated-reversal mode for FF1 today."
)

# Why a column stays as it is, and what the user can do. Fixed text: no config value, no cell.
_MIXED_DETAIL = {
    WHEN_GATE: (
        "left as it is: a `when:` gate masked some rows only, and the masked data does not say "
        "which. Unmask the rows of the gate on their own, with a config that has no `when:` on "
        "the gated column."
    ),
    ORPHAN_POLICY: (
        "left as it is: an orphan key did not get the rule the other keys got, and the masked "
        "data does not say which rows held one. If the mask run had no orphan keys, set "
        "`orphan_policy: fail` on the relationship in the config you unmask with."
    ),
    WRITTEN_BY_JOINT_MASK: (
        "left as it is: a `joint_mask` group also writes this column, so its values are not "
        "only fpe output. They cannot be recovered."
    ),
    WRITTEN_BY_ANOTHER_RULE: (
        "left as it is: another column's rule also writes this column, so its values are not "
        "only fpe output. They cannot be recovered."
    ),
    SEVERAL_PARENT_RULES: (
        "left as it is: the column references parent keys that were masked with different rules, "
        "and the masked data does not say which parent a row used. Give the parent keys one "
        "`fpe_join_group` before the next mask run to make the column reversible."
    ),
}
_VAULT_ALSO = " The column declares vault: true, so the mask run's vault file recovers it too."


@dataclass(frozen=True)
class UnmaskColumnReport:
    """Per-column reversibility verdict for one unmask run."""

    table: str
    column: str
    strategy: str | None
    # reversed | reversed_unverified (fpe under the non-secret fallback, DE-02) |
    # vault_reversed | vault_miss | irreversible | untouched | table_missing | not_reversed_mixed
    status: str
    detail: str = ""
    # For `not_reversed_mixed`: one of `column_access.MIXED_CAUSES`. Empty for every other status.
    cause: str = ""


@dataclass(frozen=True)
class UnmaskResult:
    """Unmasked tables plus the per-column reversibility report."""

    outputs: dict[str, pa.Table]
    columns: tuple[UnmaskColumnReport, ...]
    # One line per column that was left as it is or came back with null keys. Names and counts only.
    warnings: tuple[str, ...] = ()


def _require_known_checksum_scheme(scheme: object, column: str, table_name: str) -> None:
    """Raise a value-free `ExecutionError` unless `scheme` is one FPE can mask, so it can be reversed.

    The configured string is never echoed: it is customer config and may carry a credential."""
    from decoy_engine.checksums import classify_fpe_scheme

    verdict = classify_fpe_scheme(scheme)
    if verdict != "supported":
        kind = "not a recognized scheme" if verdict == "unknown" else "not supported for fpe"
        raise ExecutionError(
            code=reasons.runtime.FPE_CHECKSUM_UNSUPPORTED,
            message=(
                f"column {name_repr(column)} in table {name_repr(table_name)} uses fpe with a checksum scheme "
                f"that is {kind}, so it cannot be reversed."
            ),
        )


def _decrypt_column(
    table: pa.Table,
    column: str,
    *,
    key: bytes,
    settings: FpeSettings,
    tweak: bytes,
    table_name: str,
) -> pa.Table:
    try:
        charset, checksum = settings.charset, settings.checksum
        # A duplicate-symbol or degenerate charset can
        # never have produced a masked value in the first place (the mask-side
        # `FpeStrategyHandler.run` / OOC `fpe_array` fail closed on both, codes
        # `fpe_charset_duplicate_symbols` / `fpe_charset_degenerate`). This used to
        # be a silent `return table` no-op here -- the column came back UNCHANGED
        # (still ciphertext, or whatever the stored config now resolves to) while
        # the caller still reported `reversed_unverified`, a silent failed
        # reversal masquerading as a completed one. Fail closed instead, matching
        # the mask side's codes exactly, so a config edited after the mask run
        # (or a hand-written unmask config) cannot produce a false reversal claim.
        try:
            check_charset_unique(charset, charset)
        except FpeUnencryptableError as exc:
            raise ExecutionError(
                code=reasons.runtime.FPE_CHARSET_DUPLICATE_SYMBOLS,
                message=f"column {name_repr(column)} in table {name_repr(table_name)}: {FPE_CHARSET_DUPLICATE_TEXT}",
            ) from exc
        if len(charset) < 2:
            raise ExecutionError(
                code=reasons.runtime.FPE_CHARSET_DEGENERATE,
                message=(
                    f"column {name_repr(column)} in table {name_repr(table_name)} uses fpe but its "
                    "resolved charset has fewer than 2 "
                    "distinct characters. A degenerate charset has nothing to permute "
                    "over, so this column cannot be reversed."
                ),
            )
        # Refuse an unrecognized scheme before any row work or report text: an empty or
        # all-null column never reaches the per-value check, and the report quotes the scheme.
        if checksum is not None:
            _require_known_checksum_scheme(checksum, column, table_name)

        def _decrypt_one(v: object) -> object:
            if v is None:
                return v
            s = str(v)
            if s == "":
                # Empty string is not null; the mask side now treats it as a
                # missing-data passthrough rather than sending it to the cipher
                # (plan P2: an empty value's domain is below the FF1 floor), so
                # the masked output already carries it unchanged. Mirror that
                # here instead of calling `fpe_decrypt_value` on it.
                return s
            return fpe_decrypt_value(
                s,
                key,
                charset,
                tweak,
                settings.preserve_separators,
                settings.validate_luhn,
                checksum,
                keep_bin=settings.keep_bin,
            )

        values = table.column(column).to_pylist()
        decrypted = [_decrypt_one(v) for v in values]
        idx = table.schema.get_field_index(column)
        return table.set_column(idx, column, pa.array(decrypted, type=pa.string()))
    except BaseException:
        del key
        raise


def _vault_recover_column(
    table: pa.Table,
    column: str,
    *,
    namespace: str,
    strategy: str | None,
    table_name: str,
    vault_map: dict[tuple[str, str], str],
    vault_ambiguous: int,
) -> tuple[pa.Table, UnmaskColumnReport]:
    """Replace vault hits in `column`; misses keep the masked value."""
    values = table.column(column).to_pylist()
    recovered: list[Any] = []
    hits = 0
    total = 0
    for v in values:
        if v is None:
            recovered.append(None)
            continue
        total += 1
        source = vault_map.get((namespace, str(v)))
        if source is None:
            recovered.append(str(v))  # the restored values are text, so the column is
        else:
            recovered.append(source)
            hits += 1
    misses = total - hits
    if hits == 0 and total > 0:
        detail = "no masked value of this column is in the vault; wrong vault for this output?"
        status = "vault_miss"
    else:
        status = "vault_reversed"
        parts = []
        if misses > 0:
            parts.append(f"{misses} of {total} values not in the vault; left masked")
        if vault_ambiguous > 0:
            parts.append(
                f"vault dropped {vault_ambiguous} ambiguous key(s) at write time "
                "(conflicting sources for one masked value)"
            )
        detail = "; ".join(parts)
    if hits:
        idx = table.schema.get_field_index(column)
        table = table.set_column(idx, column, pa.array(recovered, type=pa.string()))
    return table, UnmaskColumnReport(
        table=table_name, column=column, strategy=strategy, status=status, detail=detail
    )


def _present_columns(table_cfg: dict[str, Any], table: pa.Table) -> list[dict[str, Any]]:
    """The configured columns `table` holds, in config order, then a bare entry per other column."""
    present = set(table.schema.names)
    configured = [c for c in table_cfg.get("columns") or [] if c.get("name") in present]
    others = sorted(present - {c["name"] for c in configured})
    return [*configured, *({"name": column} for column in others)]


def _with_lost_keys(
    report: UnmaskColumnReport, warning: str, rows: int, total: int
) -> tuple[UnmaskColumnReport, str]:
    """Add `rows` null composite keys to a settled column, whatever settled it. A column that lost
    values is not `untouched`, and one that lost all `total` rows was not reversed at all."""
    lost = (
        f"{rows} row(s) have a null key and are not recoverable: masking writes a null to every "
        "column of a composite key when one of them is null."
    )
    if rows == total:
        report = replace(report, status="irreversible", cause="")
    elif report.status == "untouched":
        report = replace(report, status="irreversible")
    named = f"column {name_repr(report.column)} in table {name_repr(report.table)}:"
    return (
        replace(report, detail=f"{lost} {report.detail}".strip()),
        f"{warning} {lost}" if warning else f"{named} {lost}",
    )


def _settle_column(
    table: pa.Table,
    table_name: str,
    col_cfg: dict[str, Any],
    origin: ValueOrigin,
    *,
    vault_map: dict[tuple[str, str], str] | None,
    vault_ambiguous: int,
) -> tuple[pa.Table, UnmaskColumnReport, str, FpeRule | None]:
    """Decide one column. Returns the table (vault values restored), the column's report, a warning
    or "", and the fpe rule the caller reverses the column with, which can be another column's."""
    nulls = table.column(col_cfg["name"]).null_count if origin.null_loses_key else 0
    table, report, warning, rule = _decide_column(
        table,
        table_name,
        col_cfg,
        origin,
        vault_map=vault_map,
        vault_ambiguous=vault_ambiguous,
    )
    if nulls:
        report, warning = _with_lost_keys(report, warning, nulls, table.num_rows)
    return table, report, warning, rule


def _decide_column(
    table: pa.Table,
    table_name: str,
    col_cfg: dict[str, Any],
    origin: ValueOrigin,
    *,
    vault_map: dict[tuple[str, str], str] | None,
    vault_ambiguous: int,
) -> tuple[pa.Table, UnmaskColumnReport, str, FpeRule | None]:
    """The verdict of the column's own rule, before the keys a composite key lost are added."""
    col = col_cfg["name"]
    strategy = col_cfg.get("strategy")
    namespace = col_cfg.get("namespace")

    def reported(status: str, detail: str = "", cause: str = "") -> UnmaskColumnReport:
        return UnmaskColumnReport(table_name, col, strategy, status, detail, cause)

    def warned(detail: str) -> str:
        return f"column {name_repr(col)} in table {name_repr(table_name)}: {detail}"

    vaulted = bool(col_cfg.get("vault")) and strategy not in (None, "fpe")
    if vaulted and vault_map is not None and namespace:
        # The vault holds the pairs the run recorded, so it needs no proof of the rule.
        table, report = _vault_recover_column(
            table,
            col,
            namespace=str(namespace),
            strategy=strategy,
            table_name=table_name,
            vault_map=vault_map,
            vault_ambiguous=vault_ambiguous,
        )
        return table, report, "", None
    if origin.fpe is not None:
        if not origin.fpe.namespace:
            raise ExecutionError(
                code=reasons.runtime.FPE_REQUIRES_NAMESPACE,
                message=(
                    f"column {name_repr(col)} in table {name_repr(table_name)} was masked with fpe "
                    f"under column {name_repr(origin.fpe.column)}, which has no namespace; the "
                    "decryption key cannot be derived."
                ),
            )
        detail = _fpe_detail(origin.fpe.settings)
        return table, reported("reversed_unverified", detail), "", origin.fpe
    if origin.cause is not None:
        detail = _MIXED_DETAIL[origin.cause] + (_VAULT_ALSO if vaulted else "")
        report = reported("not_reversed_mixed", detail, origin.cause)
        return table, report, warned(detail), None
    if vaulted:
        # check_vault_columns rejects a missing namespace at compile; a raw-dict caller lands here.
        detail = (
            "vault: true is declared on this column; supply the mask run's vault file to recover it"
            if namespace
            else "vault: true without a namespace cannot be looked up"
        )
        return table, reported("irreversible", detail), "", None
    if strategy is None and origin.kept:
        detail = "not listed in the config; left as it is"
        if origin.may_hold_parent_value:
            detail += ". It is a foreign key, so it may still hold its parent's masked value."
        return table, reported("untouched", detail), "", None
    if strategy in (None, "fpe"):
        status = "untouched" if origin.kept else "irreversible"
        return table, reported(status, "the column holds no fpe output; left as it is"), "", None
    detail = f"{strategy} does not retain the information needed to invert"
    return table, reported("irreversible", detail), "", None


def _rule_tweak(rule: FpeRule) -> bytes:
    kind, identity = rule.identity
    return build_ff1_tweak(
        FF1_TWEAK_SCOPE_JOIN_GROUP if kind == "group" else FF1_TWEAK_SCOPE_COLUMN, identity
    )


def _fpe_detail(settings: FpeSettings) -> str:
    """The caveats of an fpe reversal. FF1 is unauthenticated, so a wrong key gives plausible but
    wrong text with no signal, with or without a secret: the status is never a plain `reversed`.
    A check digit is recomputed, not stored, so it is exact only for a source that was valid."""
    if settings.checksum is not None:
        return f"{_CHECKSUM_CAVEAT.format(scheme=settings.checksum)} {_FPE_UNVERIFIED_CAVEAT}"
    if settings.validate_luhn:
        return f"{_LUHN_CAVEAT} {_FPE_UNVERIFIED_CAVEAT}"
    return _FPE_UNVERIFIED_CAVEAT


@fileaccess.entry_point
def unmask_pipeline(
    config: dict[str, Any],
    masked_sources: dict[str, pa.Table],
    *,
    vault_path: str | None = None,
    key_provider: KeyProvider | None = None,
    vault: FileHandle | None = None,
    file_access: FileAccess | None = None,
) -> UnmaskResult:
    """Invert the fpe and vaulted columns of `masked_sources` under `config`.

    `config` is the pipeline config the mask run used (validated dump or
    raw dict; only `global_settings`, the per-table `columns` entries and
    `relationships` are consulted). Tables in `masked_sources` that the config
    does not mention pass through unchanged; configured tables absent
    from `masked_sources` are reported `table_missing`, never invented.
    `vault_path` names the encrypted vault artifact the mask run wrote;
    one-way columns declared `vault: true` recover through it (see
    `decoy_engine.vault` for the security model). `vault` is a handle the policy issued
    for that artifact; a `vault_path` string is accepted only under the ambient CLI policy.

    Raises:
        ExecutionError: ``code='fpe_requires_namespace'`` when an fpe
            column has no namespace (the key cannot be derived);
            ``code='vault_crypto_not_installed'``,
            ``code='vault_unreadable'``,
            ``code='vault_format_unsupported'``,
            ``code='vault_protocol_version_mismatch'`` when the vault was
            written under a different ``SEED_PROTOCOL_VERSION``, or
            ``code='vault_key_mismatch'`` when the supplied vault cannot
            be opened under this config.
    """
    # The names the run used: validation fills a default namespace before anything is masked, and a
    # vault entry is stored under it. The caller's config is not changed.
    config = with_stamped_mask_tables(config)
    job_seed = _normalize_job_seed(config)
    # DE-02: reverse the keyed surface under the SAME mask key the mask run used (a
    # programmatic key_provider wins over global_settings.mask_secret_ref). F13: the secret is
    # admitted through the shared preflight before any masked source or vault file is read, and
    # a keyed config with no secret fails closed in every release phase (no job_seed fallback).
    # Reversing under the wrong key surfaces as vault_key_mismatch (vault) or wrong plaintext (fpe).
    from decoy_engine.secret_providers import AdmissionScope, admit_mask_key

    with AdmissionScope() as scope:
        admitted = scope.adopt(admit_mask_key(config, key_provider=key_provider))
        provider = admitted.key_provider
        # Boxed: this frame outlives many raises below and must not hold the key (`_opaque`).
        mask_key = OpaqueBox(provider.mask_key() if provider is not None else job_seed)
    # DE-02: unmask reverses KEYED surface (fpe + vaulted
    # columns). Route it through the same fail-closed gate: a resolved key < 32
    # bytes (the 8-byte job_seed fallback, or an empty custom provider) is NOT a
    # real secret. At GA, reversing keyed columns without one hard-errors instead
    # of silently producing wrong plaintext labelled "reversed".
    from decoy_engine.keyprovider import MIN_SECRET_BYTES, KeyedStrategyRequiresSecret

    _authenticated = len(mask_key.open()[0]) >= MIN_SECRET_BYTES
    _has_fpe = any(
        (c.get("strategy") == "fpe")
        for t in (config.get("tables") or [])
        for c in (t.get("columns") or [])
    )
    # A-4 adds the handle form of the vault; F13 removed the pre-GA bypass. Both hold.
    _keyed_reversal = vault_path is not None or vault is not None or _has_fpe
    if _keyed_reversal and not _authenticated:
        raise KeyedStrategyRequiresSecret(
            "unmask reverses keyed columns (fpe / vaulted) which require the mask secret. "
            "Supply run(...)'s key_provider or global_settings.mask_secret_ref; the 8-byte "
            "job_seed fallback is not accepted."
        )
    vault_map: dict[tuple[str, str], str] | None = None
    vault_ambiguous = 0
    if vault_path is not None or vault is not None:
        from decoy_engine.vault import VaultError, load_vault

        try:
            vault_map, vault_ambiguous = load_vault(vault_path, mask_key.open()[0], vault=vault)
        except VaultError as exc:
            raise ExecutionError(
                code=exc.code, message=reasons.lookup(exc.code)[0].summary
            ) from exc
    reports: list[UnmaskColumnReport] = []
    outputs: dict[str, pa.Table] = {}
    warnings: list[str] = []
    configured_tables: set[str] = set()
    policies = {key: p.value for key, p in normalize_orphan_policy_lookup(config).items()}
    origins = ValueOrigins(config, policies, get_default_registry())

    for table_cfg in config.get("tables") or []:
        name = table_cfg.get("name")
        if not name:
            continue
        configured_tables.add(name)
        if name not in masked_sources:
            reports.append(
                UnmaskColumnReport(
                    table=name,
                    column="*",
                    strategy=None,
                    status="table_missing",
                    detail="configured table absent from the provided inputs",
                )
            )
            continue
        table = masked_sources[name]

        if generate_columns_of(table_cfg):
            reports.append(
                UnmaskColumnReport(
                    table=name,
                    column="*",
                    strategy=None,
                    status="irreversible",
                    detail="generated synthetic table; no source to recover",
                )
            )
            outputs[name] = table
            continue

        for col_cfg in _present_columns(table_cfg, table):
            table, report, warning, rule = _settle_column(
                table,
                name,
                col_cfg,
                origins.of(name, col_cfg["name"]),
                vault_map=vault_map,
                vault_ambiguous=vault_ambiguous,
            )
            if rule is not None:
                table = _decrypt_column(
                    table,
                    report.column,
                    key=derive(
                        strategy_key(
                            mask_key.open()[0], "fpe", keyed=True, namespace=rule.namespace
                        ),
                        str(rule.namespace),
                        FF1_KEY_LABEL,
                    ),
                    settings=rule.settings,
                    tweak=_rule_tweak(rule),
                    table_name=name,
                )
            reports.append(report)
            if warning:
                warnings.append(warning)
        outputs[name] = table

    for name, table in masked_sources.items():
        if name not in configured_tables:
            outputs[name] = table
            reports.append(
                UnmaskColumnReport(
                    table=name,
                    column="*",
                    strategy=None,
                    status="untouched",
                    detail="table not in the pipeline config",
                )
            )

    return UnmaskResult(outputs=outputs, columns=tuple(reports), warnings=tuple(warnings))
