"""K5: the one FPE load probe, its six checksum vectors and the ABI and code pins (FPE S2b).

The loader and the companion status record both call `fpe_load_probe`. Each failure mode below
must refuse the loader and mark FPE unavailable while the other kernels stay available, with the
status reason `load-error` (carrying the original exception) or `kat-corrupt` (a synthesized
cause). The fakes need no compiled companion.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native._companion_status import (
    NativeCompanionCheckError,
    native_companion_status,
    native_kernel_availability,
)
from decoy_engine.execution.native._crypto_ext import (
    _EXPECTED_ABI_VERSION,
    FPE_CHECKSUM_KAT,
    FPE_KAT,
    CryptoExtensionUnavailableError,
)
from decoy_engine.execution.native._crypto_reference import _ROW_ERROR_MESSAGES
from decoy_engine.execution.native._fpe_ext import (
    FpeProbeFailure,
    fpe_load_probe,
    load_compiled_fpe_kernel,
)
from decoy_engine.transforms.fpe import FF1_TWEAK_SCOPE_COLUMN, build_ff1_tweak
from tests.unit.execution.test_native_companion_status import (
    _NO_ENTRY_POINT,
    _good_fpe_transform_batch,
    _install_fake_kernel,
)

SCHEMES = ("luhn", "npi", "ean13", "gtin", "isbn13", "vin")
_NATIVE = Path(__file__).resolve().parents[3] / "decoy-engine-native"
_CORPUS = json.loads((_NATIVE / "vectors" / "fpe_checksum_kat.json").read_text(encoding="utf-8"))


def _plain_group(scheme: str) -> dict[str, Any]:
    """The corpus group the pinned vector comes from: canonical charset, no separators."""
    canonical = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    want = canonical if scheme == "vin" else "0123456789"
    (group,) = [
        g
        for g in _CORPUS["groups"]
        if g["scheme"] == scheme
        and g["charset"] == want
        and not g["preserve_separators"]
        and g["note"] != "vin_lowercase_check_slot"
    ]
    return group


def _corrupting(scheme: str) -> Any:
    """A healthy fake that corrupts only the vector of one checksum scheme."""
    good = _good_fpe_transform_batch()

    def fn(array: pa.Array, **kwargs: Any) -> Any:
        out, errors = good(array, **kwargs)
        if kwargs.get("checksum") == scheme:
            return pa.array(["0" * len(out[0].as_py())], type=pa.string()), errors
        return out, errors

    return fn


def test_the_kat_has_one_vector_per_scheme() -> None:
    assert tuple(v.config.checksum for v in FPE_CHECKSUM_KAT) == SCHEMES


@pytest.mark.parametrize("vec", FPE_CHECKSUM_KAT, ids=SCHEMES)
def test_each_pinned_vector_is_a_row_of_the_generated_corpus(vec: Any) -> None:
    scheme = vec.config.checksum
    group = _plain_group(scheme)
    charset, preserve, _luhn, _checksum = vec.config._resolve()
    assert charset == group["charset"]
    assert preserve is group["preserve_separators"]
    assert vec.mask_key.hex() == group["mask_key_hex"]
    assert vec.namespace == group["namespace"]
    assert build_ff1_tweak(FF1_TWEAK_SCOPE_COLUMN, vec.tweak_column).hex() == group["tweak_hex"]
    assert {"source": vec.plaintext, "ciphertext": vec.ciphertext} in [
        {"source": r["source"], "ciphertext": r["ciphertext"]} for r in group["rows"]
    ]


def test_the_healthy_fake_passes_the_probe_the_loader_and_the_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_kernel(monkeypatch)
    assert callable(fpe_load_probe(sys.modules["decoy_engine_native._kernel"]))
    assert load_compiled_fpe_kernel() is not None
    assert native_companion_status().ok is True
    assert native_kernel_availability().fpe is True


def test_the_plain_vector_carries_no_scheme_and_each_scheme_forwards_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []
    good = _good_fpe_transform_batch()

    def spy(array: pa.Array, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return good(array, **kwargs)

    _install_fake_kernel(monkeypatch, fpe_transform_batch=spy)
    load_compiled_fpe_kernel()
    assert [kw["checksum"] for kw in seen] == [None, *SCHEMES]


def test_an_abi_3_companion_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_kernel(monkeypatch, abi="decoy-native-abi-3")
    with pytest.raises(CryptoExtensionUnavailableError):
        load_compiled_fpe_kernel()
    assert native_companion_status().reason == "abi-mismatch"
    assert _EXPECTED_ABI_VERSION == "decoy-native-abi-4"


def test_a_missing_fpe_symbol_is_a_load_error_with_the_lookup_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_kernel(monkeypatch, fpe_transform_batch=_NO_ENTRY_POINT)
    with pytest.raises(CryptoExtensionUnavailableError) as info:
        load_compiled_fpe_kernel()
    assert isinstance(info.value.__cause__, AttributeError)
    status = native_companion_status()
    assert (status.reason, type(status.cause)) == ("load-error", AttributeError)
    avail = native_kernel_availability()
    assert (avail.fpe, avail.crypto, avail.index, avail.raw_hex) == (False, True, True, True)


def test_errors_none_is_a_load_error_with_the_inspection_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = _good_fpe_transform_batch()

    def no_errors(*args: Any, **kwargs: Any) -> Any:
        out, _ = good(*args, **kwargs)
        return out, None

    _install_fake_kernel(monkeypatch, fpe_transform_batch=no_errors)
    with pytest.raises(CryptoExtensionUnavailableError) as info:
        load_compiled_fpe_kernel()
    assert isinstance(info.value.__cause__, TypeError)
    status = native_companion_status()
    assert (status.reason, type(status.cause)) == ("load-error", TypeError)
    avail = native_kernel_availability()
    assert (avail.fpe, avail.crypto, avail.index, avail.raw_hex) == (False, True, True, True)


@pytest.mark.parametrize("scheme", SCHEMES)
def test_a_corrupt_checksum_vector_refuses_the_loader_and_marks_only_fpe_unavailable(
    scheme: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_kernel(monkeypatch, fpe_transform_batch=_corrupting(scheme))
    failure = fpe_load_probe(sys.modules["decoy_engine_native._kernel"])
    assert isinstance(failure, FpeProbeFailure)
    assert (failure.reason, failure.vector) == ("kat-corrupt", scheme)
    with pytest.raises(CryptoExtensionUnavailableError):
        load_compiled_fpe_kernel()
    status = native_companion_status()
    assert status.reason == "kat-corrupt"
    assert isinstance(status.cause, NativeCompanionCheckError)
    assert scheme in str(status.cause)
    avail = native_kernel_availability()
    assert (avail.fpe, avail.crypto, avail.index, avail.raw_hex) == (False, True, True, True)


def test_the_plain_vector_still_runs_first() -> None:
    assert FPE_KAT[0].config.checksum is None


# --- the Rust row codes and the whole-call code ------------------------------------------


def _rust_codes(path: str) -> set[str]:
    text = (_NATIVE / "src" / path).read_text(encoding="utf-8")
    return set(re.findall(r'pub const CODE_[A-Z_]+: &str = "([a-z_]+)";', text))


def test_the_rust_row_codes_are_exactly_the_wrappers_message_table() -> None:
    codes = _rust_codes("fpe.rs") | _rust_codes("fpe_checksum.rs")
    assert codes == set(_ROW_ERROR_MESSAGES)


def test_the_unknown_scheme_code_is_pinned_in_the_rust_source() -> None:
    text = (_NATIVE / "src" / "fpe.rs").read_text(encoding="utf-8")
    assert '"fpe_checksum_unknown_scheme"' in text
