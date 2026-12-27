"""The IBAN span detector: a number is matched at its country's length, whatever follows it."""

from __future__ import annotations

import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.detection.detectors import iter_spans
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

# Registry example numbers: DE and GB (22), FR with a letter (27), NO shortest (15), MT long (31).
_IBANS = {
    "DE": "DE89370400440532013000",
    "GB": "GB82WEST12345698765432",
    "FR": "FR1420041010050500013M02606",
    "NO": "NO9386011117947",
    "MT": "MT84MALT011000012345MTLCAST001S",
}
_TAILS = ["", " Rent", " PLEASE CALL", " BIC: COBADEFFXXX", " 1234 5678", " A", " z", ", ok", ".",
          "\nTOTAL 5"]  # fmt: skip
_TOKEN = "[REDACTED]"


def _grouped(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def _shapes(iban: str) -> list[str]:
    return [iban, _grouped(iban), iban.lower(), _grouped(iban).lower()]


def _run(tmp_path: Path, strategy: str, cells: list[str]) -> list[str]:
    table = pa.table({"note": cells})
    pq.write_table(table, tmp_path / "t.parquet")
    config = {"unmatched_span_policy": "passthrough"} if strategy == "text_mask" else {}
    column = {"name": "note", "strategy": strategy, "provider_config": config}
    raw = {
        "version": 2,
        "global_settings": {"seed": 5, "post_validation": False},
        "sources": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [{"name": "t", "columns": [column]}],
    }
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        {"t": table},
        engine_version="x",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    return result.outputs["t"]["note"].to_pylist()


@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
@pytest.mark.parametrize("country", sorted(_IBANS))
def test_an_iban_is_replaced_whatever_follows_it(
    tmp_path: Path, strategy: str, country: str
) -> None:
    cases = [(shape, tail) for shape in _shapes(_IBANS[country]) for tail in _TAILS]
    got = _run(tmp_path, strategy, [f"IBAN: {shape}{tail}" for shape, tail in cases])
    assert got == [f"IBAN: {_TOKEN}{tail}" for _, tail in cases]


@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
def test_two_ibans_in_a_row_are_each_replaced(tmp_path: Path, strategy: str) -> None:
    de, gb = _grouped(_IBANS["DE"]), _IBANS["GB"]
    assert _run(tmp_path, strategy, [f"{de} {gb}", f"{gb} {de} X"]) == [
        f"{_TOKEN} {_TOKEN}",
        f"{_TOKEN} {_TOKEN} X",
    ]


@pytest.mark.parametrize(
    "cell",
    [
        "DE88370400440532013000 Rent",  # wrong check digits
        "ZZ89370400440532013000 Rent",  # unknown country
        "DE8937040044053201300 Rent",  # one short
        "DE89370400440532013000X",  # a letter follows directly
        "REFDE89370400440532013000",  # the head is inside a longer run
    ],
)
def test_no_iban_span_without_a_valid_number_at_the_country_length(cell: str) -> None:
    assert iter_spans(cell, ["iban"]) == []


def test_an_invalid_check_digit_is_left_to_the_other_detectors(tmp_path: Path) -> None:
    # "E88" reads as an ICD-10 code.
    assert _run(tmp_path, "text_redact", ["IBAN DE88 3704 0044 0532 0130 00 Rent"]) == [
        f"IBAN D{_TOKEN} 3704 0044 0532 0130 00 Rent"
    ]


def test_one_span_wins_over_the_shorter_matches_inside_it() -> None:
    for shape in _shapes(_IBANS["MT"]) + _shapes(_IBANS["DE"]):
        spans = iter_spans(f"x {shape} y", keep_partial_tails=True)
        assert [(s.detector_id, s.matched_text) for s in spans] == [("iban", shape)]


@pytest.mark.parametrize("unit", ["DE89 ", "DE89", "A1 ", "de89 a"])
def test_a_long_hostile_cell_takes_bounded_time(unit: str) -> None:
    cell = unit * (200_000 // len(unit))
    start = time.perf_counter()
    iter_spans(cell, ["iban"])
    assert time.perf_counter() - start < 10
