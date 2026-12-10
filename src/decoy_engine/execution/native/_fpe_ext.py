"""Compiled FPE (FF1) kernel loader + the drop-in `FpeKernel` over the Rust companion.

Split from `_crypto_ext` (module-size ratchet): the keyed-derivation loader and this FPE
loader share the contract types + the ABI tag defined in `_crypto_ext`, but the compiled FPE
entry point (`decoy_engine_native._kernel.fpe_transform_batch`, C6a) has its own load-time
known-answer self-test and its own wrapper. `load_compiled_fpe_kernel` parallels
`load_compiled_crypto_kernel`: import the companion, check the ABI tag, run the FPE
known-answer vectors through the entry point at load (`fpe_load_probe`), and return a thin wrapper, else raise
`CryptoExtensionUnavailableError` before any output (the fail-before-output contract).

The compiled kernel runs plain FF1 and the six checksum schemes the registry lists. Route
admission and the wrapper share one decision (`fpe_checksum_rejection`): a checksum config it
rejects stays on the pandas oracle, and a direct wrapper call is refused before FFI. Config-level fail-closed cases (duplicate / degenerate
charset, missing namespace, tweak construction) are handled before dispatch so the oracle's
shipped handler raises them (plan §3d grading split). This wrapper therefore sees only
valid configs the checksum decision admits; it computes NO warnings (the Rust kernel computes none, and the
route adapter computes them from the original input at the oracle invocation scope, plan §3e).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.transforms.fpe import (
    FF1_TWEAK_SCOPE_COLUMN,
    FF1_TWEAK_SCOPE_JOIN_GROUP,
    build_ff1_tweak,
)

from ._crypto_ext import (
    _EXPECTED_ABI_VERSION,
    _FAMILY_FPE,
    FPE_CHECKSUM_KAT,
    FPE_KAT,
    CryptoExtensionUnavailableError,
    FpeBatchResult,
    FpeConfig,
    FpeKatVector,
    FpeKernel,
    _require_mask_key,
    _translate_compiled_kernel_error,
)
from ._crypto_reference import _row_error
from ._operator_config_rejections import fpe_checksum_rejection

__all__ = [
    "FpeProbeFailure",
    "fpe_load_probe",
    "load_compiled_fpe_kernel",
    "native_fpe",
]


def _translate_compiled_fpe_error(exc: ValueError) -> Exception:
    """Map one of the compiled FPE kernel's coded `ValueError`s onto the exception type the
    reference/strategy raises for the same input, so a caller catching the reference's types
    behaves identically against the compiled kernel. `mask_key_required` never reaches here:
    `_run` checks it up front via `_require_mask_key`, matching the reference's pre-loop guard.
    The code table is the shared translator's; an unrecognized code (a wiring error: a non-string
    array, a bad thread budget) comes back as-is."""
    return _translate_compiled_kernel_error(exc, _FAMILY_FPE)


class _CompiledFpeKernel:
    """Thin wrapper around the compiled `decoy_engine_native._kernel.fpe_transform_batch`,
    satisfying the `FpeKernel` Protocol over `pa.Array` input and behaving as a drop-in for the
    values + per-row errors of `_ReferenceFpe` (it carries no warnings; those are computed in
    Python at the route's oracle invocation scope, plan §3e)."""

    def __init__(self, fpe_fn: Any) -> None:
        self._fpe_fn = fpe_fn

    def encrypt_batch(
        self,
        values: Any,
        *,
        mask_key: bytes | None,
        namespace: str,
        tweak_column: str,
        config: FpeConfig,
    ) -> FpeBatchResult:
        try:
            return self.run(
                values,
                mask_key=mask_key,
                namespace=namespace,
                tweak_column=tweak_column,
                config=config,
                forward=True,
            )
        except BaseException:
            del mask_key
            raise

    def decrypt_batch(
        self,
        values: Any,
        *,
        mask_key: bytes | None,
        namespace: str,
        tweak_column: str,
        config: FpeConfig,
    ) -> FpeBatchResult:
        try:
            return self.run(
                values,
                mask_key=mask_key,
                namespace=namespace,
                tweak_column=tweak_column,
                config=config,
                forward=False,
            )
        except BaseException:
            del mask_key
            raise

    def run(
        self,
        values: Any,
        *,
        mask_key: bytes | None,
        namespace: str,
        tweak_column: str,
        config: FpeConfig,
        forward: bool,
        native_threads: int | None = None,
    ) -> FpeBatchResult:
        # Fail before the compiled kernel is called, matching `_ReferenceFpe._run`'s pre-loop
        # `_require_mask_key` exactly (same message, same exception type).
        try:
            mask_key = _require_mask_key(mask_key, "fpe")
            charset, preserve_sep, validate_luhn, checksum = config._resolve()
            refusal = fpe_checksum_rejection(tweak_column, checksum, charset, context="payload")
            if refusal is None and config.keep_bin is not None:
                # The compiled kernel has no keep_bin path and would encrypt the BIN too.
                refusal = "fpe_checksum_not_native"
            if refusal is not None:
                # Route admission declines first; this refuses a direct call before any FFI.
                # The code only: the message carries no column name or value.
                raise ValueError(refusal.partition(":")[0])
            tweak = build_ff1_tweak(
                FF1_TWEAK_SCOPE_JOIN_GROUP if config.join_group else FF1_TWEAK_SCOPE_COLUMN,
                config.join_group or tweak_column,
            )
            array = values.combine_chunks() if isinstance(values, pa.ChunkedArray) else values
            try:
                out, raw_errors = self._fpe_fn(
                    array,
                    mask_key=mask_key,
                    namespace=namespace,
                    tweak=tweak,
                    charset=charset,
                    preserve_separators=preserve_sep,
                    validate_luhn=validate_luhn,
                    forward=forward,
                    native_threads=native_threads,
                    checksum=checksum,
                )
            except ValueError as exc:
                raise _translate_compiled_fpe_error(exc) from exc
            errors = tuple(_row_error(int(row_index), code) for row_index, code in raw_errors)
            return FpeBatchResult(values=out, errors=errors, warnings=())
        except BaseException:
            del mask_key
            raise


@dataclass(frozen=True)
class FpeProbeFailure:
    """A failed load probe. `load-error` carries the original exception (a missing symbol, a
    raising call, a malformed result). `kat-corrupt` is a completed call whose output differs
    from the pinned vector: no exception exists, and `vector` names the scheme without any
    value."""

    reason: Literal["load-error", "kat-corrupt"]
    cause: BaseException | None = None
    vector: str = "plain"


class _ProbeStepError(CryptoExtensionUnavailableError):
    """A probe step raised. `vector` is the scheme label (a fixed name, never a value), kept as an
    attribute so the failure record needs no exception text."""

    def __init__(self, vector: str) -> None:
        super().__init__(vector)
        self.vector = vector


def _probe_one(fpe_fn: Callable[..., Any], vec: FpeKatVector) -> str | None:
    """Run one vector. None when it reproduces; the vector's label on a completed mismatch."""
    charset, preserve_sep, validate_luhn, checksum = vec.config._resolve()
    label = checksum or "plain"
    tweak = build_ff1_tweak(FF1_TWEAK_SCOPE_COLUMN, vec.tweak_column)
    try:
        out, errors = fpe_fn(
            pa.array([vec.plaintext], type=pa.string()),
            mask_key=vec.mask_key,
            namespace=vec.namespace,
            tweak=tweak,
            charset=charset,
            preserve_separators=preserve_sep,
            validate_luhn=validate_luhn,
            forward=True,
            native_threads=1,
            checksum=checksum,
        )
        # A malformed companion can return `errors=None` or a non-array `out`; judging the
        # result inside the guard keeps a bad self-check a failed probe, never an exception.
        reproduces = (
            isinstance(out, pa.Array)
            and out.type == pa.string()
            and out.to_pylist() == [vec.ciphertext]
            and len(errors) == 0
        )
    except Exception as exc:
        raise _ProbeStepError(label) from exc
    return None if reproduces else label


def _probe(kernel: object) -> Callable[..., Any] | FpeProbeFailure:
    try:
        fpe_fn: Callable[..., Any] = kernel.fpe_transform_batch  # type: ignore[attr-defined]
    except Exception as exc:
        raise _ProbeStepError("plain") from exc
    for vec in (FPE_KAT[0], *FPE_CHECKSUM_KAT):
        label = _probe_one(fpe_fn, vec)
        if label is not None:
            return FpeProbeFailure("kat-corrupt", None, label)
    return fpe_fn


def fpe_load_probe(kernel: object) -> Callable[..., Any] | FpeProbeFailure:
    """The one FPE load probe: the loader and the companion status record both call it.

    Looks up `fpe_transform_batch`, then runs the plain `FPE_KAT[0]` vector and one vector per
    checksum scheme through it. Returns the tested callable on success, else the first failure:
    `load-error` with the original exception, or `kat-corrupt` on a completed mismatch."""
    try:
        return _probe(kernel)
    except _ProbeStepError as failed:
        return FpeProbeFailure("load-error", failed.__cause__, failed.vector)


def load_compiled_fpe_kernel() -> FpeKernel:
    """Load the compiled FF1 FPE kernel, or fail before any output.

    Imports the canonical compiled module (`decoy_engine_native._kernel`), checks its
    `abi_version()` against `_EXPECTED_ABI_VERSION` (abi-4 adds the `checksum`
    keyword on `fpe_transform_batch`), runs the plain and six checksum known-answer vectors
    through it at load, and returns a thin wrapper.
    Any failure (the companion is absent, its import raises, its ABI tag does not match, its
    entry point is missing/not callable/raises, or it does not reproduce the reference FPE
    output) raises `CryptoExtensionUnavailableError` BEFORE returning, so a caller never holds
    a half-initialized or wrong-behaving kernel."""
    try:
        from decoy_engine_native import _kernel
    except Exception as exc:
        raise CryptoExtensionUnavailableError(
            SafeText.const(
                "the decoy-engine-native companion is not installed or failed to load; "
                "install it directly, or use the pure-Python reference kernel (reference_fpe) instead."
            )
        ) from exc

    try:
        reported_abi = _kernel.abi_version()
    except Exception as exc:
        raise CryptoExtensionUnavailableError(
            SafeText.const(
                "the decoy-engine-native companion's abi_version() call failed; "
                "treating it as incompatible rather than risking a stale binary."
            )
        ) from exc

    if reported_abi != _EXPECTED_ABI_VERSION:
        raise CryptoExtensionUnavailableError(
            f"the decoy-engine-native companion reports ABI {reported_abi!r}, "
            f"expected {_EXPECTED_ABI_VERSION!r}; refusing to run against a stale "
            "or incompatible binary (abi-4 adds the checksum keyword on fpe_transform_batch)."
        )

    # A matching ABI tag is necessary but not sufficient (same reasoning as
    # `load_compiled_crypto_kernel`): run the known-answer vectors through the entry point HERE,
    # at load, so a missing / non-callable / raising / mis-built FF1 or checksum kernel becomes a
    # fail-closed load error rather than a mid-encrypt failure.
    probed = fpe_load_probe(_kernel)
    if isinstance(probed, FpeProbeFailure):
        if probed.reason == "load-error":
            raise CryptoExtensionUnavailableError(
                SafeText.const(
                    "the decoy-engine-native companion's 'fpe_transform_batch' entry point is "
                    "missing, not callable, or raised during the load-time self-test; treating it "
                    "as incompatible rather than returning a half-initialized kernel that would "
                    "fail mid-encrypt."
                )
            ) from probed.cause
        raise CryptoExtensionUnavailableError(
            "the decoy-engine-native companion failed its load-time known-answer FPE self-test"
            f" ({probed.vector}); refusing to run a binary that does not reproduce the "
            "reference FF1 encryption."
        )
    return _CompiledFpeKernel(probed)


def native_fpe(
    array: pa.Array | pa.ChunkedArray,
    *,
    mask_key: bytes | None,
    namespace: str | None,
    tweak_column: str,
    config: FpeConfig,
    forward: bool = True,
    native_threads: int | None = None,
) -> FpeBatchResult:
    """Run the compiled FF1 kernel over one column: load it (fail-closed), then encrypt/decrypt.

    Mirrors `native_keyed_hash`'s shape (load the compiled kernel, forward the call); this module
    never falls back to the reference kernel. `tweak_column` is the FF1 tweak identity (the target
    column name, or the join group when set). The result carries the output array and the ordered
    per-row errors; the fail-closed `StrategyError` kill is applied by the route adapter, not here.

    A `None` namespace fails closed the way the oracle handler does (`fpe_requires_namespace`),
    checked here before the compiled kernel is loaded so the failure never depends on whether the
    companion is installed -- the same guard `native_keyed_hash` applies for `hash`."""
    try:
        if namespace is None:
            from decoy_engine.execution._errors import StrategyError

            raise StrategyError(
                code=reasons.runtime.FPE_REQUIRES_NAMESPACE,
                strategy="fpe",
                message="the fpe strategy requires a namespace; got None.",
            )
        kernel = load_compiled_fpe_kernel()
        return kernel.run(  # type: ignore[attr-defined]
            array,
            mask_key=mask_key,
            namespace=namespace,
            tweak_column=tweak_column,
            config=config,
            forward=forward,
            native_threads=native_threads,
        )
    except BaseException:
        del mask_key
        raise
