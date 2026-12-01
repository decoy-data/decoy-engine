"""FPE-CHECKSUM-NATIVE S2b: the compiled kernel against the Python oracle, per checksum scheme.

Needs the abi-4 companion. Skipped, not weakened, on a box without it; the companion-present CI
lane selects this directory.

- K3: native and reference values and the complete ordered `(row, code)` vector agree on one
  hostile corpus per scheme, both directions, with separators kept and dropped.
- K8: the inverse side of the same corpus, plus a round trip on valid identifiers.
- K5 (raw FFI): an unknown scheme is a value-free coded `ValueError`; the plain call without the
  keyword still works.
- K4 (sequential and out-of-core): two-table jobs with a checksum payload column match the
  full-frame oracle and prove the compiled kernel ran. K4b: thread count changes nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._operator_registry import RUST_COMPANION
from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError, FpeConfig
from decoy_engine.execution.native._crypto_reference import reference_fpe
from decoy_engine.execution.native._fpe_ext import (
    _CompiledFpeKernel,
    load_compiled_fpe_kernel,
    native_fpe,
)
from decoy_engine.transforms.fpe import FF1_TWEAK_SCOPE_COLUMN, build_ff1_tweak
from tests.parity import _strict_compare as sc
from tests.parity._d1a_hash_data import chain_graph, chain_plan, chain_sources, run_chain
from tests.parity._d2b_shapes import run_full, run_seq, strs
from tests.parity._d2c_fpe_data import fpe_seed as seq_seed
from tests.parity._d2c_fpe_data import payload_shape
from tests.parity._ooc_fpe_data import (
    KEY,
    FpeConsumedWitness,
    forbid_python_fpe,
    install_real_fpe_kernel,
)
from tests.parity._ooc_fpe_data import fpe_seed as ooc_seed
from tests.parity.native._fpe_checksum_ids import CHARSET, SCHEMES, luhn_of_length, valid_ids
from tests.parity.test_out_of_core_fk_parity import _run_oracle
from tests.parity.test_phase_d_d1a_hash_baseline import mode_kwargs


def _companion_loads() -> bool:
    try:
        load_compiled_fpe_kernel()
    except CryptoExtensionUnavailableError:
        return False
    return True


pytestmark = pytest.mark.skipif(
    not _companion_loads(),
    reason="needs the abi-4 companion; the companion-present job covers this",
)

_MASK_KEY = bytes(range(32))
_NS = "people.identifier"
_COLUMN = "identifier"


def _config(scheme: str, *, preserve: bool = True) -> FpeConfig:
    return FpeConfig(charset=CHARSET[scheme], preserve_separators=preserve, checksum=scheme)


def _both(scheme: str, values: list[Any], *, preserve: bool, forward: bool) -> tuple[Any, Any]:
    arr = pa.array(values, type=pa.string())
    call = "encrypt_batch" if forward else "decrypt_batch"
    kwargs: dict[str, Any] = {
        "mask_key": _MASK_KEY,
        "namespace": _NS,
        "tweak_column": _COLUMN,
        "config": _config(scheme, preserve=preserve),
    }
    native = getattr(load_compiled_fpe_kernel(), call)(arr, **kwargs)
    reference = getattr(reference_fpe(), call)(arr, **kwargs)
    return native, reference


def _flip_last(value: str) -> str:
    return value[:-1] + ("1" if value[-1] != "1" else "2")


def _hostile(scheme: str) -> list[Any]:
    """One corpus per scheme: valid rows, bad lengths, bad check digits, nulls and separators."""
    ok = valid_ids(scheme, 6)
    first = ok[0]
    rows: list[Any] = [*ok, None, "", None]
    rows += [first[:-1], first + "0", first[:1], first * 2]  # below and above the fixed length
    rows += [_flip_last(first)] if scheme != "vin" else [first[:8] + "0" + first[9:]]
    rows += [first + "\n", "\n" + first, "-" + first, first + "-", first[:4] + "-" + first[4:]]
    rows += ["-", "--", "---" + first]
    if scheme == "luhn":
        rows += ["5", "18", *(luhn_of_length(n) for n in (3, 6, 7, 8, 16, 257, 258))]
    if scheme == "npi":
        rows += ["3234567899", "12345678", "12345678901", "0000000000"]
    if scheme in ("ean13", "isbn13"):
        rows += ["1234567890128", "9771234567003", "978123456789"]
    if scheme == "gtin":
        rows += [valid_ids("gtin", 1)[0]] + [
            luhn_of_length(n) for n in (7, 8, 9, 10, 11, 12, 13, 14, 15)
        ]
    if scheme == "vin":
        v = "1M8GDM9AXKP042788"
        rows += [v, "1M8GDM9AxKP042788", "1m8GDM9AXKP042788", "1M8GDM9AXKP042788 "]
        rows += [v[:2] + "I" + v[3:], v[:3] + "O" + v[4:], v[:4] + "Q" + v[5:], v.lower()]
    return rows


@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("preserve", [True, False], ids=["keep_separators", "drop_separators"])
def test_k3_forward_values_and_ordered_errors_match_the_oracle(scheme: str, preserve: bool) -> None:
    rows = _hostile(scheme)
    native, reference = _both(scheme, rows, preserve=preserve, forward=True)
    assert native.values.to_pylist() == reference.values.to_pylist()
    assert native.errors == reference.errors
    # Not vacuous: the corpus has successful rows and the checksum failure codes.
    assert any(v is not None for v in native.values.to_pylist())
    codes = {e.code for e in native.errors}
    assert "fpe_checksum_unsupported" in codes
    assert "fpe_checksum_invalid_source" in codes or scheme == "vin"
    assert [e.row_index for e in native.errors] == sorted(e.row_index for e in native.errors)


@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("preserve", [True, False], ids=["keep_separators", "drop_separators"])
def test_k8_inverse_values_and_ordered_errors_match_the_oracle(scheme: str, preserve: bool) -> None:
    rows = _hostile(scheme)
    forward, _ = _both(scheme, rows, preserve=preserve, forward=True)
    # Inverse inputs: real ciphertexts of the valid rows plus every hostile string unchanged,
    # so the inverse (which skips validation) still meets the failing shapes.
    ciphertexts = [v for v in forward.values.to_pylist() if v is not None]
    native, reference = _both(scheme, [*ciphertexts, *rows], preserve=preserve, forward=False)
    assert native.values.to_pylist() == reference.values.to_pylist()
    assert native.errors == reference.errors
    assert any(v is not None for v in native.values.to_pylist())


@pytest.mark.parametrize("scheme", SCHEMES)
def test_k8_a_round_trip_restores_the_canonical_identifier(scheme: str) -> None:
    ids = valid_ids(scheme, 200)
    forward, _ = _both(scheme, ids, preserve=False, forward=True)
    assert forward.errors == ()
    back, _ = _both(scheme, forward.values.to_pylist(), preserve=False, forward=False)
    assert back.values.to_pylist() == ids
    assert forward.values.to_pylist() != ids


def test_k3_the_luhn_length_boundaries_have_the_documented_codes() -> None:
    rows = [luhn_of_length(n) for n in (6, 7, 257, 258)]
    native, _ = _both("luhn", rows, preserve=False, forward=True)
    got = {e.row_index: e.code for e in native.errors}
    assert got == {0: "fpe_unencryptable_domain", 3: "fpe_unencryptable_length"}
    assert native.values.to_pylist()[1] is not None and native.values.to_pylist()[2] is not None


def test_k3_npi_refuses_an_identifier_the_detector_arithmetic_accepts() -> None:
    native, reference = _both("npi", ["3234567899"], preserve=False, forward=True)
    assert [e.code for e in native.errors] == ["fpe_checksum_invalid_source"]
    assert native.errors == reference.errors


def test_k3_vin_lowercase_check_slot_succeeds_and_inverts_to_uppercase() -> None:
    native, reference = _both("vin", ["1M8GDM9AxKP042788"], preserve=False, forward=True)
    assert native.errors == () and native.values.to_pylist() == reference.values.to_pylist()
    back, _ = _both("vin", native.values.to_pylist(), preserve=False, forward=False)
    assert back.values.to_pylist() == ["1M8GDM9AXKP042788"]


def test_k3_vin_lowercase_body_letter_fails_permutation_not_validation() -> None:
    native, reference = _both("vin", ["1m8GDM9AXKP042788"], preserve=False, forward=True)
    assert [e.code for e in native.errors] == ["fpe_unencryptable_length"]
    assert native.errors == reference.errors


@pytest.mark.parametrize(
    ("scheme", "charset"), [("gtin", "0123456789-"), ("ean13", "0123456789-"), ("npi", "ALPHANUM")]
)
def test_k3_a_wide_charset_is_refused_by_a_direct_wrapper_call_before_the_ffi(
    scheme: str, charset: str
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("the FFI must not be reached")

    cfg = FpeConfig(charset=charset, checksum=scheme)
    with pytest.raises(ValueError, match="^fpe_checksum_not_native$"):
        _CompiledFpeKernel(boom).encrypt_batch(
            pa.array(["x"]), mask_key=_MASK_KEY, namespace=_NS, tweak_column="c", config=cfg
        )


# --- the overlength bound: a huge cell is refused before any row buffer -------------------

_CEILING = {"npi": 10, "ean13": 13, "isbn13": 13, "gtin": 14, "vin": 17}


@pytest.mark.parametrize("scheme", sorted(_CEILING))
@pytest.mark.parametrize("preserve", [True, False], ids=["keep_separators", "drop_separators"])
def test_an_overlength_cell_returns_the_oracles_code_in_order(scheme: str, preserve: bool) -> None:
    ok = valid_ids(scheme, 3)
    alphabet = "0123456789" if scheme != "vin" else "0123456789ABCDEFGHJKLMNPRSTUVWXYZ"
    huge = (alphabet * (400_000 // len(alphabet) + 1))[:400_000]
    spaced = "-".join(huge[i : i + 5] for i in range(0, 4_000, 5)) + "-" * 100_000
    rows = [ok[0], huge, None, ok[1], spaced if preserve else huge[:200_000] + "#", ok[2]]
    native, reference = _both(scheme, rows, preserve=preserve, forward=True)
    assert native.values.to_pylist() == reference.values.to_pylist()
    assert native.errors == reference.errors
    codes = {e.row_index: e.code for e in native.errors}
    assert codes[1] == "fpe_checksum_unsupported"
    assert codes[4] == ("fpe_checksum_unsupported" if preserve else "fpe_unencryptable_value")
    assert [e.row_index for e in native.errors] == [1, 4]


# --- K5: the raw entry point -------------------------------------------------------------


def _raw(**overrides: Any) -> Any:
    from decoy_engine_native import _kernel

    cfg = FpeConfig(charset="digits")
    charset, preserve, luhn, _ = cfg._resolve()
    kwargs: dict[str, Any] = {
        "mask_key": _MASK_KEY,
        "namespace": _NS,
        "tweak": build_ff1_tweak(FF1_TWEAK_SCOPE_COLUMN, "c"),
        "charset": charset,
        "preserve_separators": preserve,
        "validate_luhn": luhn,
        "forward": True,
    }
    kwargs.update(overrides)
    return _kernel.fpe_transform_batch(pa.array(["1857697126"], type=pa.string()), **kwargs)


def test_k5_an_unknown_scheme_is_a_value_free_coded_value_error() -> None:
    with pytest.raises(ValueError) as info:
        _raw(checksum="iban")
    text = str(info.value)
    assert text.startswith("fpe_checksum_unknown_scheme: ")
    assert "iban" not in text and "1857697126" not in text


@pytest.mark.parametrize("name", ["", "LUHN", "Luhn", " luhn"])
def test_k5_scheme_names_are_exact(name: str) -> None:
    with pytest.raises(ValueError, match="^fpe_checksum_unknown_scheme"):
        _raw(checksum=name)


def test_k5_the_plain_call_works_with_the_keyword_omitted_or_none() -> None:
    omitted, _ = _raw()
    explicit, errors = _raw(checksum=None)
    assert errors == []
    assert omitted.to_pylist() == explicit.to_pylist() != ["1857697126"]


def test_k5_the_keyword_is_keyword_only() -> None:
    from decoy_engine_native import _kernel

    with pytest.raises(TypeError):
        _kernel.fpe_transform_batch(
            pa.array(["1"]), _MASK_KEY, _NS, b"", "0123456789", True, False, True, 1, "luhn"
        )  # type: ignore[call-arg]


# --- K4b: thread count changes nothing ------------------------------------------------------


@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("forward", [True, False], ids=["encrypt", "decrypt"])
def test_k4b_one_and_four_threads_give_the_same_bytes_and_ordered_errors(
    scheme: str, forward: bool
) -> None:
    valid = valid_ids(scheme, 6000)
    values: list[Any] = []
    for i, v in enumerate(valid):  # a failing row every 97th, a null every 53rd
        values.append(_flip_last(v) if i % 97 == 0 and scheme != "vin" else v)
        if i % 53 == 0:
            values.append(None)
    arr = pa.array(values, type=pa.string())
    runs = [
        native_fpe(
            arr,
            mask_key=_MASK_KEY,
            namespace=_NS,
            tweak_column=_COLUMN,
            config=_config(scheme),
            forward=forward,
            native_threads=threads,
        )
        for threads in (1, 4)
    ]
    assert runs[0].values.equals(runs[1].values)
    assert runs[0].errors == runs[1].errors
    if scheme != "vin" and forward:
        assert runs[0].errors  # the failing rows were really reported


# --- K4: sequential (two-table payload column) --------------------------------------------


@pytest.fixture
def kernel_rows(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    rows: list[int] = []
    real = _CompiledFpeKernel.run

    def spy(self: _CompiledFpeKernel, values: Any, **kwargs: Any) -> Any:
        rows.append(len(values))
        return real(self, values, **kwargs)

    monkeypatch.setattr(_CompiledFpeKernel, "run", spy)
    return rows


@pytest.mark.parametrize("scheme", SCHEMES)
def test_k4_sequential_payload_matches_the_oracle_and_runs_on_the_kernel(
    scheme: str, kernel_rows: list[int]
) -> None:
    cells: list[str | None] = [*valid_ids(scheme, 2000), None, ""]
    shape = payload_shape({"c": (strs(cells), seq_seed(checksum=scheme, charset=CHARSET[scheme]))})
    oracle, seq = run_full(shape), run_seq(shape)
    for table in ("P", "C"):
        report = sc.compare_strict(oracle.outputs[table], seq.outputs[table])
        assert all(report.values()), (table, report)
    assert kernel_rows == [len(cells)]
    (entry,) = [e for e in seq.quality_metrics["sequential_fpe"] if e["column"] == "c"]
    assert entry["executed_backend"] == RUST_COMPANION


def test_k4_sequential_failing_job_raises_the_oracles_first_code_value_free() -> None:
    from decoy_engine.execution._errors import StrategyError

    good = valid_ids("luhn", 10)
    cells = [*good[:3], _flip_last(good[3]), good[4][:-1], *good[5:]]
    shape = payload_shape({"c": (strs(cells), seq_seed(checksum="luhn"))})
    with pytest.raises(StrategyError) as oracle:
        run_full(shape)
    with pytest.raises(StrategyError) as native:
        run_seq(shape)
    assert native.value.code == oracle.value.code == "fpe_checksum_invalid_source"
    for cell in cells:
        assert cell not in str(native.value)


# --- K4: out of core -----------------------------------------------------------------------


def _chain_payload(values: list[Any]) -> pa.Table:
    return pa.table({"a": pa.array(values, pa.string())})


@pytest.mark.parametrize("scheme", SCHEMES)
@pytest.mark.parametrize("mode", ["resident", "sink-batch"])
def test_k4_out_of_core_payload_matches_the_oracle_and_consumes_the_kernel_output(
    scheme: str, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cells: list[str | None] = [*valid_ids(scheme, 2000), None, ""]
    seeds = (("a", ooc_seed(config=(("charset", CHARSET[scheme]), ("checksum", scheme)))),)
    kernel = install_real_fpe_kernel(monkeypatch)
    forbid_python_fpe(monkeypatch)
    witness = FpeConsumedWitness()
    with witness.observe():
        run = run_chain(_chain_payload(cells), seeds, batch_rows=700, **mode_kwargs(mode, tmp_path))
    witness.assert_consumed(kernel)
    oracle = _run_oracle(chain_plan(seeds), chain_sources(_chain_payload(cells)), chain_graph())
    got = run.tables["t"].column("a")
    assert got.to_pylist() == oracle.outputs["t"].column("a").to_pylist()
    assert got.type == oracle.outputs["t"].column("a").type
    disposition = {e["column"]: e for e in run.result.quality_metrics[KEY]}
    assert disposition["a"]["executed_backend"] == RUST_COMPANION
    assert "reason" not in disposition["a"]
