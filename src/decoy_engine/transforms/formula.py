import ast
import hashlib
import hmac
import random
from collections.abc import Iterator, Sequence
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError, name_repr
from decoy_engine.contracts.value_keyed import FORMULA_DEFAULT_NAMESPACE
from decoy_engine.determinism import DeriveContext
from decoy_engine.expressions import formula_draws, make_mask_globals, parse_formula, safe_eval
from decoy_engine.generation.pool import faker_key_bytes
from decoy_engine.internal.exact_values import CellColumn, column_array, labels_keep_integers
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.keyprovider import KEY_REQUIRED_GUIDANCE, KeyedStrategyRequiresSecret
from decoy_engine.transforms.derived import failure_reason, failure_text

# A drawing formula needs the mask root (`MIN_SECRET_BYTES` or more), never the 8-byte job seed.
_DRAW_KEY_BYTES = 32
_ROOT_LABEL = b"decoy-engine/formula-root/v1"


def formula_namespace(namespace: str | None) -> str:
    """The scope a formula draws under: the written or bound namespace, else `mask.formula`.

    The one resolver; the handler resolves it once and hands the result to `apply`."""
    return FORMULA_DEFAULT_NAMESPACE if namespace is None else namespace


def value_seeds(
    draw_key: bytes, namespace: str, canonical_sources: Sequence[bytes]
) -> Iterator[int]:
    """One Random seed per canonical source: the HMAC digest of its bytes as an int.

    Keyed generation by value: a draw depends on the key, the namespace and the source bytes
    only, never on a row number. Callers pass `faker_key_bytes(value)` and one entry per distinct
    value. The engine and the native protocol provider both call this, so there is one seed rule.
    """
    try:
        if len(draw_key) < _DRAW_KEY_BYTES:
            raise KeyedStrategyRequiresSecret(KEY_REQUIRED_GUIDANCE)
        # A 32-byte root is used as it is; a longer one (a custom provider may return any length
        # from 32) is reduced with HMAC-SHA256 keyed by it.
        context = DeriveContext.for_column(
            draw_key
            if len(draw_key) == _DRAW_KEY_BYTES
            else hmac.new(draw_key, _ROOT_LABEL, hashlib.sha256).digest(),
            namespace,
        )
        return _digest_ints(context, namespace, canonical_sources)
    except BaseException:
        del draw_key
        raise


def _digest_ints(
    context: DeriveContext, namespace: str, canonical_sources: Sequence[bytes]
) -> Iterator[int]:
    for digest in context.derive_sources(namespace, canonical_sources):
        yield int.from_bytes(digest, "big")


class FormulaStrategy:
    """Transform existing column values via a Python expression.

    Single-mode evaluator (F0 of the formula consolidation): every formula
    is a Python expression. Users who want template-style ``"Hello {x}""
    substitution write ``f"Hello {x}"`` themselves -- that's already Python.

    Per-row scope (built via
    :func:`decoy_engine.expressions.make_mask_globals` per formula):
      - ``value`` -- the current cell's original content.
      - ``re``, ``str``, ``int``, ``float``, ``bool``, ``len``, ``round``,
        ``abs``, ``min``, ``max`` -- common utilities.
      - ``randint``, ``choice``, ``random``, ``gauss`` -- bound to one ``random.Random`` that is
        reseeded before every non-null row from the mask key, the draw namespace and the bytes of
        the row's source value (`faker_key_bytes`). A value's draws depend on no row, so nulls, a
        ``when:`` gate, the order of the rows and a split of them do not move them, and two cells
        with the same source value get the same draws and so the same output. A formula that names
        one of these needs a 32-byte mask key (``draw_key``) and the namespace (``namespace``).

    Cross-column ``references: [...]`` is NOT supported on the mask side
    yet; that lands in the F1 tier of plans/2026-05-08-formula-expansion.md.
    Generate's formula already supports references via the post-pass
    evaluator.

    All eval() calls route through
    :func:`decoy_engine.expressions.safe_eval`.

    A missing, blank or unusable formula raises before any row is read; the column is never
    passed through. A failing row raises ``mask_formula_evaluation_failed`` naming the table,
    column and global row number and a fixed reason word, never the cell or the formula text.
    """

    @staticmethod
    def prepare(rule: dict[str, Any]) -> tuple[str, ast.Expression]:
        """The formula text and its parsed tree, or a refusal before any row is read.

        The caller reads `formula_draws(tree)` to learn whether the formula needs a key.

        ``apply`` and the handler's ``preflight`` both call this, so a missing or unusable
        formula is refused whatever a ``when:`` gate selects.
        """
        col_name = rule.get("column", "unnamed")
        expr = rule.get("formula")
        if not isinstance(expr, str) or not expr.strip():
            raise ExecutionError(
                code=reasons.runtime.MASK_FORMULA_MISSING,
                message=f"mask column {name_repr(col_name)} has no formula; nothing was masked.",
            )
        tree = parse_formula(expr)
        if tree is None:
            raise ExecutionError(
                code=reasons.runtime.MASK_FORMULA_INVALID,
                message=(
                    f"the formula of mask column {name_repr(col_name)} does not parse or uses syntax "
                    "the evaluator cannot run; nothing was masked."
                ),
            )
        return expr, tree

    def apply(
        self,
        column: pd.Series,
        rule: dict[str, Any],
        *,
        table: str | None = None,
        row_numbers: Sequence[int] | None = None,
        draw_key: bytes | None = None,
        namespace: str | None = None,
        prepared: tuple[str, ast.Expression] | None = None,
    ) -> pd.Series:
        """Run the rule's formula on each non-null cell.

        ``row_numbers`` holds the full-table row number of each cell, in order. It only names a
        failing row; without it the position in *column* is used. ``draw_key`` (the mask root, at
        least 32 bytes) and ``namespace`` are required only when the formula names a draw
        function; they seed each distinct source value once. ``prepared`` is the result of ``prepare(rule)`` when the caller has
        it, so the formula is parsed once.
        """
        try:
            col_name = rule.get("column", "unnamed")
            expr, tree = prepared if prepared is not None else self.prepare(rule)
            draws = formula_draws(tree)
            if draws and (draw_key is None or namespace is None):
                raise KeyedStrategyRequiresSecret(KEY_REQUIRED_GUIDANCE)
            rng = random.Random()
            scope = make_mask_globals(rng)
            # One evaluation per physical row, in order, on original Python scalars: `Series.apply`
            # runs once per category on a categorical, and NumPy scalars would wrap an int64 sum.
            cells = column.tolist()
            cell_seeds: list[int | None] | None = None
            if draws and draw_key is not None and namespace is not None:
                # A lone surrogate in text still keys (surrogatepass), as the cell delivered
                # before it keyed on its bytes.
                keys = [
                    None if is_null_cell(cell) else faker_key_bytes(cell, surrogatepass=True)
                    for cell in cells
                ]
                distinct = list(dict.fromkeys(k for k in keys if k is not None))
                seed_of = dict(
                    zip(distinct, value_seeds(draw_key, namespace, distinct), strict=True)
                )
                cell_seeds = [None if k is None else seed_of[k] for k in keys]

            def run_cell(position: int | None, v: Any) -> Any:
                if is_null_cell(v):
                    return v
                # Seeds exist only on the row-by-row path, where every call has a position; the
                # categorical path (position None for an unused category) runs without seeds.
                if cell_seeds is not None and position is not None:
                    rng.seed(cell_seeds[position])
                reason: str | None = None
                try:
                    return safe_eval(expr, scope, {"value": v}, previously_parsed=tree.body)
                except Exception as exc:
                    # The exception can carry the cell (`int("abc")`): keep only its fixed reason word.
                    reason = failure_reason(exc)
                # Raised after the `except` block closes, so nothing is chained.
                row = (
                    None
                    if position is None
                    else (position if row_numbers is None else int(row_numbers[position]))
                )
                raise ExecutionError(
                    code=reasons.runtime.MASK_FORMULA_EVALUATION_FAILED,
                    message=failure_text(
                        "mask formula", table=table, column=col_name, row_index=row, reason=reason
                    ),
                )

            if not cells:
                # What the parent returned: an empty nullable integer column went to object
                # before `apply`, every other empty column kept its dtype, a drawing one is object.
                widened = cell_seeds is not None or (
                    pd.api.types.is_extension_array_dtype(column.dtype)
                    and pd.api.types.is_integer_dtype(column.dtype)
                )
                return column.astype(object) if widened else column.copy()
            produced = CellColumn()
            values: list[Any] = []
            if cell_seeds is None and isinstance(column.dtype, pd.CategoricalDtype):
                # The parent's own mapping, unchanged: it keeps the category dtype, the boxing of
                # an unused category and the order, and evaluates each category once. A failing
                # category names its first physical row, an unused one no row.
                codes = column.cat.codes.tolist()
                first_row: dict[int, int] = {}
                for row_at, code in enumerate(codes):
                    first_row.setdefault(code, row_at)
                results: list[Any] = []

                def mapped_cell(v: Any) -> Any:
                    out = run_cell(first_row.get(len(results)), v)
                    results.append(out)
                    return out

                mapped = column.apply(mapped_cell)
                if isinstance(mapped.dtype, pd.CategoricalDtype) and labels_keep_integers(
                    results, mapped.cat.categories.tolist()
                ):
                    return mapped
                # Not categorical, or a label would round an integer: the rows get the recorded
                # results (never a second evaluation), and the exact build decides the type.
                values = [
                    cell if code < 0 else results[code]
                    for code, cell in zip(codes, cells, strict=True)
                ]
                for value in values:
                    produced.append(value)
            else:
                for position, cell in enumerate(cells):
                    value = run_cell(position, cell)
                    values.append(value)
                    produced.append(value)
            built = produced.series()
            if (
                cell_seeds is not None
                and built.dtype.kind == "f"
                and any(type(v) is int for v in values)
            ):
                # A drawing formula keeps an int beside a float as object: float64 would write `7`
                # as `7.0`, so a row gives the same value and text in any batch (MVK S5).
                return pd.Series(values, index=column.index, name=column.name, dtype=object)
            return pd.Series(column_array(built), index=column.index, name=column.name)
        except BaseException:
            del draw_key
            raise
