"""Plan-compile checks for the `dp` generate contract (DPS Scope B).

`global_settings.dp` is the operator's declaration that this pipeline's
`generate` output must be an honest `(epsilon, delta)`-DP marginal
release. Two generate-column knobs are deliberately ANTI-DP:
`allow_real_categories: true` and `high_cardinality: true` (HC-5) both
opt a categorical statistical column into releasing REAL observed
vocabulary rather than the OpenDP-certified label set `fit_dp_snapshot`
produces; setting either alongside `dp` would silently void the
guarantee, so both are hard-rejected at compile time. `condition_on`
(joint/conditional sampling) is out of scope for this build (guide
section 1/9.8) and is rejected the same way.

Scope B (2026-07-22 rebuild) supersedes the Option A categorical
blanket-reject this module previously carried: `fit_dp_snapshot`'s
categorical release is OpenDP-certified end to end, so a `kind:
categorical` column IS accepted here, gated on the SAME provenance
verification as numeric -- the snapshot's own `dp.categorical_columns`
declaration, checked against a reproduced `dps-marginal/v3` schema, not
a truthy `dp` key alone.

`verify_dp_snapshots` is the compile-time half of the guide's release-ID
budget model (section 4.3.5/6 row F5): distinct release IDs always
compose; the same release ID referenced by many columns is charged once;
a release ID reused with different bytes is rejected as a conflicting
artifact. It reads only already-pinned bytes (`plan._generation.
ReadSnapshot`, guide section 4.7) -- it never calls `open()` itself.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, NoReturn

from decoy_engine import reasons
from decoy_engine._config_text import (
    Problem,
    Refusal,
    at_generate_column,
    config_position,
    config_refusal,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.config import generate_columns_of
from decoy_engine.plan._checks_dp_carrier import (
    carrier_aware_query_count,
    check_flag_tokens_canonical,
    check_numeric_release_shape,
    check_release_compatibility,
    column_block_matches_schema,
    schema_matches_legacy,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan._types import DpVerification
from decoy_engine.quality.dp_ledger import ReleaseLedger
from decoy_engine.quality.dp_provenance import ProvenanceError, validate_recorded_provenance
from decoy_engine.quality.snapshot import DP_SNAPSHOT_SCHEMA_VERSION

if TYPE_CHECKING:
    from decoy_engine.plan._generation import ReadSnapshot


def _dp_declared(config: dict[str, Any]) -> bool:
    """Is `global_settings.dp` PRESENT (key membership, not truthiness)?

    A missing or non-mapping `global_settings`, or a `global_settings`
    with no `dp` key at all, means DP was never declared -- not an error.
    A present `dp` key means DP WAS declared and fails closed on any
    malformed shape, including a bare `None` (guide section 6 row F6):
    `parse_dp_ceiling` rejects `dp: null` with `dp_budget_declaration_
    malformed`, the same as `{}`, a list, or an incomplete mapping.

    C-B3 (Codex round-3 blocker, fixed at the root): this used to carve
    out a bare `None` value as "unset", because the documented production
    choke point (`PipelineConfig.model_validate(cfg).model_dump()`)
    materialized `global_settings["dp"] = None` for BOTH an unset field
    and an explicit `dp: null` -- collapsing them made the check
    indistinguishable from a real fail-open: an operator writing `dp:
    null` got the identical (non-DP) treatment as a pipeline that never
    touched `dp`, silently bypassing every DP gate. The fix lives at the
    source of the ambiguity, not here: `config.PipelineConfig.model_dump`
    now omits the `dp` key entirely when `GlobalSettings.model_fields_set`
    shows it was never assigned, and leaves it present (including a bare
    `None`) when it was explicitly written. With that distinction restored
    upstream, this function is a pure membership test again -- exactly
    the guide's original text -- and needs no `None` special case."""
    global_settings = config.get("global_settings")
    return isinstance(global_settings, dict) and "dp" in global_settings


def _dp_raw(config: dict[str, Any]) -> Any:
    return config["global_settings"]["dp"]


def parse_dp_ceiling(config: dict[str, Any]) -> tuple[float, float] | None:
    """The declared `(epsilon, delta)` budget ceiling, or `None` when DP
    was never declared.

    Raises:
        PlanCompileError: ``code='dp_budget_declaration_malformed'`` when
            `dp` is declared but is not a well-formed, nonempty mapping
            with `epsilon > 0` (finite) and `delta` finite in `[0, 1)`.
    """
    if not _dp_declared(config):
        return None
    dp_settings = _dp_raw(config)
    if not isinstance(dp_settings, dict) or not dp_settings:
        raise PlanCompileError(
            code=reasons.plan.DP_BUDGET_DECLARATION_MALFORMED,
            path="global_settings.dp",
            message=(
                f"global_settings.dp is declared but is not a nonempty mapping (got "
                f"{dp_settings!r}). A declared-but-unenforceable budget is rejected, not "
                "silently disabled."
            ),
        )
    epsilon = dp_settings.get("epsilon")
    delta = dp_settings.get("delta", 1e-6)
    eps_ok = (
        isinstance(epsilon, (int, float))
        and not isinstance(epsilon, bool)
        and math.isfinite(epsilon)
        and epsilon > 0
    )
    delta_ok = (
        isinstance(delta, (int, float))
        and not isinstance(delta, bool)
        and math.isfinite(delta)
        and 0.0 <= delta < 1.0
    )
    if not (eps_ok and delta_ok):
        raise PlanCompileError(
            code=reasons.plan.DP_BUDGET_DECLARATION_MALFORMED,
            path="global_settings.dp",
            message=(
                "global_settings.dp is declared but its budget ceiling is malformed "
                f"(epsilon={epsilon!r}, delta={delta!r}). epsilon must be a finite number "
                "> 0 and delta a finite number in [0, 1)."
            ),
        )
    # `eps_ok`/`delta_ok` above already proved this at runtime; restate it
    # here so mypy narrows `epsilon`/`delta` away from `Any | None` for the
    # `float()` calls (the boolean variables don't carry that narrowing
    # through the `if not (...)` branch on their own).
    assert isinstance(epsilon, (int, float))  # noqa: S101 - type-narrowing invariant
    assert isinstance(delta, (int, float))  # noqa: S101 - type-narrowing invariant
    return float(epsilon), float(delta)


def check_dp_generate_contract(config: dict[str, Any]) -> None:
    """Reject anti-DP generate-column knobs when `global_settings.dp` is
    declared (any shape -- this check does not need a well-formed
    ceiling, just presence).

    Raises:
        PlanCompileError: a `type: statistical` generate column under a
            `dp`-declared pipeline sets `allow_real_categories: true`,
            `high_cardinality: true`, or `condition_on` (joint sampling,
            out of scope -- guide section 9.8), or a `type: reference` column
            sets `distribution: fitted`.
    """
    if not _dp_declared(config):
        return

    tables = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in generate_columns_of(table_entry):
            if not isinstance(col_entry, dict):
                continue
            col_name = col_entry.get("name", "?")
            if (col_entry.get("type"), col_entry.get("distribution")) == ("reference", "fitted"):
                with at_generate_column(table_name, col_name):
                    refusal = config_refusal(
                        config_position("distribution"),
                        Problem.NOT_ALLOWED,
                        hint="Use distribution: random for a DP pipeline",
                    )
                raise_bare(
                    refusal_error(reasons.plan.DP_GENERATE_FITTED_FANOUT_UNSUPPORTED, refusal)
                )
            if col_entry.get("type") != "statistical":
                continue
            if col_entry.get("condition_on") is not None:
                with at_generate_column(table_name, col_name):
                    refusal = config_refusal(
                        config_position("condition_on"),
                        Problem.NOT_ALLOWED,
                        hint="Remove condition_on or drop global_settings.dp",
                    )
                raise_bare(refusal_error(reasons.plan.DP_JOINT_UNSUPPORTED, refusal))
            # high_cardinality checked first (larger disclosure).
            if col_entry.get("high_cardinality") is True:
                with at_generate_column(table_name, col_name):
                    refusal = config_refusal(
                        config_position("high_cardinality"),
                        Problem.NOT_ALLOWED,
                        hint="Remove high_cardinality or drop global_settings.dp",
                    )
                raise_bare(
                    refusal_error(reasons.plan.DP_GENERATE_HIGH_CARDINALITY_UNSUPPORTED, refusal)
                )
            if col_entry.get("allow_real_categories") is True:
                with at_generate_column(table_name, col_name):
                    refusal = config_refusal(
                        config_position("allow_real_categories"),
                        Problem.NOT_ALLOWED,
                        hint="Remove allow_real_categories or drop global_settings.dp",
                    )
                raise_bare(
                    refusal_error(
                        reasons.plan.DP_GENERATE_ALLOW_REAL_CATEGORIES_UNSUPPORTED, refusal
                    )
                )


def _raise(code: str, refusal: Refusal) -> NoReturn:
    raise_bare(refusal_error(code, refusal))


def verify_dp_snapshots(
    config: dict[str, Any],
    pinned: dict[str, ReadSnapshot],
) -> tuple[frozenset[tuple[str, str]], DpVerification | None]:
    """Verify every `type: statistical` column's DP provenance against the
    declared `global_settings.dp` ceiling, using already-pinned bytes.

    Returns:
        `(dp_verified_columns, receipt)`: the set of `(table_name,
        column_name)` pairs whose snapshot passed full verification (fed
        to `load_spec`'s `dp_verified` argument, which is what exempts a
        categorical column from the `allow_real_categories` consent gate
        -- guide section 5), and the composed `DpVerification` receipt
        (`None` when DP is not declared or no column verified).

    Raises:
        PlanCompileError: ``dp_budget_declaration_malformed`` (malformed
            ceiling); ``dp_snapshot_not_dp_fit`` (no `dps-marginal/v3` `dp`
            block); ``dp_snapshot_provenance_uncertified`` (the recorded
            proof-stack identity is not a certified row); ``dp_snapshot_
            query_count_mismatch`` (declared columns/carriers don't
            reproduce the artifact's own `query_count`); ``dp_snapshot_
            column_schema_mismatch`` (column_schema names/carriers agree in
            aggregate count but not per column with the legacy
            categorical_columns/numeric_domains declaration); ``dp_snapshot_
            carrier_invalid`` (a column's recorded kind x carrier pair is
            not allowed); ``dp_snapshot_kind_not_dp_eligible`` (kind not in
            the artifact's own numeric/categorical declaration);
            ``dp_snapshot_missing_release_id``; ``dp_snapshot_budget_
            malformed`` (bad epsilon_total/delta_total);
            ``dp_release_id_conflict`` (same release_id, different
            bytes); ``dp_budget_exceeded`` (composed spend over the
            declared ceiling).
    """
    ceiling = parse_dp_ceiling(config)
    if ceiling is None:
        return frozenset(), None
    declared_epsilon, declared_delta = ceiling

    verified: set[tuple[str, str]] = set()
    release_id_to_digest: dict[str, str] = {}
    ledger = ReleaseLedger()

    tables = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in generate_columns_of(table_entry):
            if not isinstance(col_entry, dict) or col_entry.get("type") != "statistical":
                continue
            col_name = col_entry.get("name", "?")
            snapshot_file = col_entry.get("snapshot_file")
            if not snapshot_file:
                continue  # check_statistical_columns owns this verdict
            read = pinned.get(str(snapshot_file))
            if read is None:
                continue  # unreadable/malformed; check_statistical_columns owns this verdict
            snap = read.parsed
            source_column = str(col_entry.get("source_column") or col_name)
            col_snap = (snap.get("columns") or {}).get(source_column)
            if not isinstance(col_snap, dict):
                continue  # check_statistical_columns owns this verdict

            with at_generate_column(table_name, col_name):
                position = config_position("snapshot_file")
            dp_block = snap.get("dp")
            if (
                not isinstance(dp_block, dict)
                or dp_block.get("schema") != DP_SNAPSHOT_SCHEMA_VERSION
            ):
                _raise(
                    reasons.plan.DP_SNAPSHOT_NOT_DP_FIT,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="Fit the snapshot with fit_dp_snapshot, or drop global_settings.dp",
                    ),
                )

            # Provenance gate (guide section 3.8, replacing the old
            # compare-to-local-env at this line). Generation validates the
            # artifact's RECORDED proof-stack identity (platform triple, full
            # CPython version, lock fingerprint) against the static certified
            # set -- it does NOT recompute a fingerprint from its own installed
            # libraries, because the generating host may legitimately differ
            # from the fitting host. The human-readable `opendp_version` /
            # `dp_accounting_version` stay in the artifact as INFORMATIONAL
            # annotation, but the GATE is the recorded identity's membership in
            # the certified set, not a local-version equality (which both
            # over-matched generation-irrelevant libs AND, if merely deleted,
            # would stop validating the proof stack entirely).
            try:
                validate_recorded_provenance(dp_block.get("provenance"))
            except ProvenanceError:
                _raise(
                    reasons.plan.DP_SNAPSHOT_PROVENANCE_UNCERTIFIED,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The recorded proof stack is not certified",
                    ),
                )

            # Release-shape identity (guide 3.9/4.4): require the exact codec,
            # scope, adjacency and boundary this build's stability-1 argument is
            # made for, before trusting any reconstruction below. A future codec
            # version or a different adjacency must fail closed, not verify.
            check_release_compatibility(dp_block, position=position)

            categorical_cols = dp_block.get("categorical_columns")
            numeric_domains = dp_block.get("numeric_domains")
            if not isinstance(categorical_cols, list) or not isinstance(numeric_domains, dict):
                _raise(
                    reasons.plan.DP_SNAPSHOT_NOT_DP_FIT,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The DP block must declare categorical_columns and numeric_domains",
                    ),
                )
            # Carrier-aware reconstruction (guide sections 3.4/3.9): a flag
            # column's bool-domain grouped+total pair reconstructs the SAME
            # categorical pair count as the text path. The v3 artifact records a
            # per-column `column_schema`; reconstruct from it when present (which
            # also validates every recorded carrier against the closed set), and
            # require it to agree with the categorical_columns/numeric_domains
            # reconstruction so the two declarations cannot disagree.
            expected_query_count = 1 + len(numeric_domains) + 2 * len(categorical_cols)
            carrier_aware = carrier_aware_query_count(dp_block)
            if carrier_aware is None or carrier_aware != expected_query_count:
                _raise(
                    reasons.plan.DP_SNAPSHOT_QUERY_COUNT_MISMATCH,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The column_schema carriers do not match the declared query schedule",
                    ),
                )
            if dp_block.get("query_count") != expected_query_count:
                _raise(
                    reasons.plan.DP_SNAPSHOT_QUERY_COUNT_MISMATCH,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The query_count does not match the declared columns",
                    ),
                )

            # L-1: the reconstructed COUNT agreeing is necessary but not
            # sufficient -- a name-disjoint or carrier/kind-transposed
            # column_schema can reconstruct to the same count while describing
            # different columns (e.g. one numeric + one categorical whose
            # carriers are swapped between the two names). Pin per-column
            # identity too: the column_schema's names must be exactly the union
            # of the legacy categorical_columns/numeric_domains declaration, and
            # each entry's carrier must match the kind THAT declaration assigns
            # the column (number <-> numeric_domains, text/flag <->
            # categorical_columns). `carrier_aware_query_count` already proved
            # column_schema is a dict of dicts with known carriers (else
            # carrier_aware is None and we raised above).
            column_schema = dp_block["column_schema"]
            schema_consistent = schema_matches_legacy(
                column_schema, categorical_cols, numeric_domains
            )
            if not schema_consistent:
                _raise(
                    reasons.plan.DP_SNAPSHOT_COLUMN_SCHEMA_MISMATCH,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The column_schema does not match categorical_columns and numeric_domains",
                    ),
                )

            # Validate the verified column's own recorded carrier (guide section
            # 3.9): a numeric column must carry `number`, a categorical column
            # `text` or `flag`; any other value fails closed.
            col_carrier = col_snap.get("carrier")
            col_kind = col_snap.get("kind")
            carrier_ok = (col_kind == "numeric" and col_carrier == "number") or (
                col_kind == "categorical" and col_carrier in ("text", "flag")
            )
            if not carrier_ok:
                _raise(
                    reasons.plan.DP_SNAPSHOT_CARRIER_INVALID,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The column kind and carrier must be numeric/number or categorical/text or flag",
                    ),
                )

            # HIGH-2: the `columns` block's carrier/kind (which `load_spec`
            # reads onto `StatisticalSpec.carrier`, and the sampler dispatches
            # on) must equal the `dp.column_schema` entry for the same column.
            # A `flag` release whose `columns` block is relabelled `text`
            # would otherwise pass here while `dp.column_schema` still
            # declares `flag`, reaching the sampler with the wrong carrier.
            if not column_block_matches_schema(col_snap, column_schema, source_column):
                _raise(
                    reasons.plan.DP_SNAPSHOT_COLUMN_BLOCK_SCHEMA_MISMATCH,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The column kind and carrier must match the DP column_schema entry",
                    ),
                )

            kind = col_snap.get("kind")
            eligible = (kind == "numeric" and source_column in numeric_domains) or (
                kind == "categorical" and source_column in categorical_cols
            )
            if not eligible:
                _raise(
                    reasons.plan.DP_SNAPSHOT_KIND_NOT_DP_ELIGIBLE,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The snapshot must declare the source column as DP-eligible",
                    ),
                )

            if kind == "numeric":
                # Domain sanity + copy-paste shape + canonical bin_edges, all in
                # the pandas-free carrier-checks helper (keeps this orchestrator
                # under the ~600-LOC cap). The edge check closes the Codex
                # whole-feature HIGH: the sampler draws from bin_edges, so edges
                # outside the declared domain would emit out-of-domain values.
                check_numeric_release_shape(
                    col_snap,
                    dp_block,
                    source_column=source_column,
                    numeric_domains=numeric_domains,
                    position=position,
                )

            # Guide 3.4 shape guard: a flag column's top_values must be only
            # the two canonical tokens the fit emits, so a bogus token fails
            # closed here instead of deep in the sampler's decode.
            check_flag_tokens_canonical(
                col_snap,
                kind=kind,
                col_carrier=col_carrier,
                position=position,
            )

            release_id = dp_block.get("release_id")
            if not isinstance(release_id, str) or not release_id:
                _raise(
                    reasons.plan.DP_SNAPSHOT_MISSING_RELEASE_ID,
                    config_refusal(
                        position, Problem.NOT_ALLOWED, hint="The DP block must declare a release_id"
                    ),
                )

            epsilon_total = dp_block.get("epsilon_total")
            delta_total = dp_block.get("delta_total")
            # Zero-epsilon accepted (guide section 4, zero-epsilon finding): the
            # ledger already sums composed totals with `epsilon_total >= 0`
            # (`dp_accounting` legitimately composes to exactly 0 at a large
            # enough delta, e.g. eps=1/delta=0.9), and this reads a COMPOSED
            # total, not a requested ceiling. A negative total is still
            # impossible and fails closed; requested ceilings stay strictly
            # positive at parse_dp_ceiling.
            eps_ok = (
                isinstance(epsilon_total, (int, float))
                and not isinstance(epsilon_total, bool)
                and math.isfinite(epsilon_total)
                and epsilon_total >= 0
            )
            delta_ok = (
                isinstance(delta_total, (int, float))
                and not isinstance(delta_total, bool)
                and math.isfinite(delta_total)
                and delta_total >= 0
            )
            if not (eps_ok and delta_ok):
                _raise(
                    reasons.plan.DP_SNAPSHOT_BUDGET_MALFORMED,
                    config_refusal(
                        position,
                        Problem.NOT_ALLOWED,
                        hint="The composed epsilon_total and delta_total must be finite and nonnegative",
                    ),
                )

            if release_id in release_id_to_digest:
                if release_id_to_digest[release_id] != read.sha256:
                    _raise(
                        reasons.plan.DP_RELEASE_ID_CONFLICT,
                        config_refusal(
                            position,
                            Problem.NOT_ALLOWED,
                            hint="Each distinct artifact must have a distinct release_id",
                        ),
                    )
                # Same ID, same digest: already charged (guide section 6 row F5).
            else:
                # `eps_ok`/`delta_ok` above already proved this at runtime;
                # restate it so mypy narrows away from `Any | None`.
                assert isinstance(epsilon_total, (int, float))  # noqa: S101 - type-narrowing invariant
                assert isinstance(delta_total, (int, float))  # noqa: S101 - type-narrowing invariant
                release_id_to_digest[release_id] = read.sha256
                ledger.charge(
                    f"release:{release_id[:12]}",
                    epsilon=float(epsilon_total),
                    delta=float(delta_total),
                )

            verified.add((table_name, col_name))

    if release_id_to_digest:
        eps_used = ledger.total_epsilon()
        delta_used = ledger.total_delta()
        if eps_used > declared_epsilon or delta_used > declared_delta:
            raise PlanCompileError(
                code=reasons.plan.DP_BUDGET_EXCEEDED,
                path="global_settings.dp",
                message=(
                    f"global_settings.dp declares a budget ceiling of "
                    f"epsilon={declared_epsilon!r}, delta={declared_delta!r}, but the "
                    f"{len(release_id_to_digest)} distinct DP release(s) this pipeline "
                    f"consumes compose to epsilon_total={eps_used!r}, "
                    f"delta_total={delta_used!r}, which exceeds the declared ceiling."
                ),
            )
        receipt = DpVerification(
            scope="single-column-marginals",
            release_ids=tuple(sorted(release_id_to_digest)),
            epsilon_total=eps_used,
            delta_total=delta_used,
        )
        return frozenset(verified), receipt

    return frozenset(verified), None
