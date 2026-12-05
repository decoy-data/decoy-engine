"""TEXT-REDACT-RUST-SPLICE S1b: the five registered splice codes, their one translator, the label
format and the resolver order. No companion is needed."""

from __future__ import annotations

import pytest

from decoy_engine import reasons
from decoy_engine.detection.detectors import _SPAN_DETECTORS, Span
from decoy_engine.determinism import DeterminismError
from decoy_engine.execution import _strategies
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies._text_redact import _splice
from decoy_engine.execution.native import _crypto_ext, _fpe_ext
from decoy_engine.execution.native._text_redact_kernel import SUPPORTED_IDS, requested_rust_ids

CODES = (
    "text_splice_unsupported_type",
    "text_splice_catalog_mismatch",
    "text_splice_contract_mismatch",
    "text_splice_unknown_detector",
    "text_splice_output_invalid",
)


@pytest.mark.parametrize("code", CODES)
def test_each_code_is_registered_unreleased_with_a_fixed_summary(code: str) -> None:
    spec = reasons.find("runtime", code)
    assert spec is not None
    assert spec.since == reasons.UNRELEASED
    assert spec.summary


@pytest.mark.parametrize("code", CODES)
def test_the_translator_maps_a_raw_code_to_its_registered_text(code: str) -> None:
    sentinel = "SENTINEL-DETAIL-55"
    out = _crypto_ext.translate_text_splice_error(ValueError(f"{code}: {sentinel}"))
    assert isinstance(out, ExecutionError)
    assert out.code == code
    assert out.message == reasons.get("runtime", code).summary
    assert sentinel not in str(out)


@pytest.mark.parametrize(
    "exc", [ValueError("nope: x"), ValueError(""), RuntimeError("text_splice_catalog_mismatch: x")]
)
def test_any_other_failure_is_output_invalid(exc: Exception) -> None:
    out = _crypto_ext.translate_text_splice_error(exc)
    assert out.code == "text_splice_output_invalid"


def test_the_fpe_family_keeps_its_two_determinism_codes_and_returns_the_rest_raw() -> None:
    for code in ("seed_wrong_length", "namespace_empty"):
        out = _fpe_ext._translate_compiled_fpe_error(ValueError(f"{code}: detail"))
        assert isinstance(out, DeterminismError)
        assert out.code == code
    other = ValueError("mixed_object_not_native: x")
    assert _fpe_ext._translate_compiled_fpe_error(other) is other
    unknown = ValueError("something: x")
    assert _fpe_ext._translate_compiled_fpe_error(unknown) is unknown


def test_the_crypto_family_keeps_its_type_mapping() -> None:
    out = _crypto_ext._translate_compiled_kernel_error(ValueError("namespace_empty: d"))
    assert isinstance(out, DeterminismError)
    raw = ValueError("mixed_object_not_native: x")
    assert not isinstance(_crypto_ext._translate_compiled_kernel_error(raw), ExecutionError)
    unknown = ValueError("zzz: x")
    assert _crypto_ext._translate_compiled_kernel_error(unknown) is unknown


def test_m9_none_expands_in_the_oracle_insertion_order() -> None:
    assert requested_rust_ids(None) == [d for d in _SPAN_DETECTORS if d in SUPPORTED_IDS]
    assert requested_rust_ids(None) != list(SUPPORTED_IDS)


def test_m2_the_label_format_is_one_string_and_the_oracle_splice_uses_it() -> None:
    assert _strategies.redact_label("email") == "[REDACTED:email]"
    spans = _span("email", 0, 7)
    assert _splice("a@b.com", spans, "T", True) == "[REDACTED:email]"


def _span(det: str, start: int, end: int) -> list[Span]:
    return [Span(det, start, end, "x")]
