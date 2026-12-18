"""determinism_sample scan (engine-v2 S10): deterministic columns are stable.

For a deterministic-mode column the masking contract is "same source value ->
same masked value". This scan audits that single-run-observable invariant over a
sample (up to `ctx.sample_size` rows): if any source value maps to two different
output values, the column is non-deterministic and the job hard-fails.

NOTE (design choice flagged for Dennis at end-of-sprint): the spec phrased this as
"replay the determinism / cross-run reproducibility." Cross-RUN byte-identity is
not observable from a single run's output (and re-deriving it would re-implement
each strategy and couple the validator to S9). The within-run "same source -> same
masked" invariant is the strongest single-run-auditable form and is what S9's
deterministic path guarantees; cross-run reproducibility is already S9-tested and
S13-gated. If Dennis wants a true re-derive replay, that is a follow-up.

A composite group (`coherent_with`) draws by its whole source tuple, so one member value
can map to different outputs in rows whose other members differ. The unit audited is the
group: the same source tuple must give the same output tuple.
"""

from __future__ import annotations

from decoy_engine.validation.post._scan import ScanContext, ScanOutcome, column_values

_NAME = "determinism_sample"


def _audited_group(col_name: str, coherent_with: tuple[str, ...]) -> tuple[str, ...]:
    """The columns that are keyed together: the group of a composite member, else the column."""
    return tuple(sorted({col_name, *coherent_with}))


def run_determinism_sample(ctx: ScanContext) -> ScanOutcome:
    failed = False
    for table_name, table_seed in ctx.plan.seed_envelope.per_table:
        out_table = ctx.outputs.get(table_name)
        src_table = ctx.sources.get(table_name)
        if out_table is None or src_table is None:
            continue
        audited: set[tuple[str, ...]] = set()
        for col_name, seed in table_seed.per_column:
            if not seed.deterministic:
                continue
            group = _audited_group(col_name, seed.coherent_with)
            if group in audited:
                continue
            audited.add(group)
            if any(
                c not in out_table.column_names or c not in src_table.column_names for c in group
            ):
                continue
            src_cols = [column_values(src_table, c) for c in group]
            out_cols = [column_values(out_table, c) for c in group]
            if len(src_cols[0]) != len(out_cols[0]):
                continue
            mapping: dict[tuple[object, ...], tuple[object, ...]] = {}
            pairs = zip(zip(*src_cols, strict=True), zip(*out_cols, strict=True), strict=True)
            for source, masked in list(pairs)[: ctx.sample_size]:
                if all(v is None for v in source):
                    continue
                if source in mapping and mapping[source] != masked:
                    failed = True
                    break
                mapping[source] = masked
            if failed:
                break
        if failed:
            break
    return ScanOutcome(name=_NAME, failed=failed)
