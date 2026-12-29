"""An unset `sub_floor_span` means `redact`: a value FF1 cannot encrypt is replaced by the token,
on every route, and the run's warning counts it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.detection.detectors import Span
from decoy_engine.execution import run_pipeline
from decoy_engine.transforms.text_mask import _mask_span
from tests.native._chunked_entry_support import key_provider
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.test_text_option_routes import LINKED, SINGLE, _on_route

# A 5-digit ZIP is below the FF1 floor; a ZIP+4 and an SSN are not.
_CELLS = ["zip 60614 ok", "zip 60614-1234, ssn 123-45-6789", "clean", None] * 5


@pytest.mark.parametrize("route", SINGLE + LINKED)
def test_the_plain_form_redacts_a_five_digit_zip_on_every_route(route: str, tmp_path: Path) -> None:
    plain = _on_route({"strategy": "text_mask"}, _CELLS, route, tmp_path / "plain")
    named = {"strategy": "text_mask", "provider_config": {"sub_floor_span": "redact"}}
    assert plain == _on_route(named, _CELLS, route, tmp_path / "named")
    assert not any("60614" in cell for cell in plain if cell)
    assert plain[0] == "[REDACTED]" * 3 and plain[3] is None


# A full-width 5 (U+FF15) and an Arabic-Indic 8 (U+0668) in a phone number, an SSN and a ZIP+4,
# and a ZIP written in full-width digits only.
_FOREIGN = [
    "call 312-55\uff15-018\u0668",
    "ssn 123-45-67\u0668\uff15",
    "zip 90210-12\uff15\u0668",
    "zip \uff19\uff10\uff12\uff11\uff10",
]


@pytest.mark.parametrize("policy", [None, "redact", "synthetic"])
@pytest.mark.parametrize("route", SINGLE + LINKED)
def test_a_span_with_a_digit_that_is_not_ascii_gets_the_token(
    route: str, policy: str | None, tmp_path: Path
) -> None:
    column: dict[str, Any] = {"strategy": "text_mask"}
    if policy is not None:
        column["provider_config"] = {"sub_floor_span": policy}
    out = _on_route(column, _FOREIGN * 5, route, tmp_path / "plain")
    assert out[:4] == ["[REDACTED]" * 2] * 4


@pytest.mark.parametrize(
    ("detector", "strategy"),
    [("us_phone", "fpe"), ("ssn", "fpe"), ("person_name", "faker"), ("iso_date", "date_shift")],
)
def test_no_strategy_that_rewrites_a_span_keeps_its_foreign_digit(
    detector: str, strategy: str
) -> None:
    notices: dict[str, int] = {}
    span = Span(detector, 0, 10, "1990-01-1\uff15")
    masked = _mask_span(span, b"k" * 32, strategy, {}, sub_floor_notices=notices)
    assert masked == "[REDACTED]"
    assert notices == {detector: 1}


@pytest.fixture(autouse=True)
def _folders(tmp_path: Path) -> None:
    for name in ("plain", "named"):
        (tmp_path / name).mkdir()


def test_the_warning_counts_the_redacted_zips(tmp_path: Path) -> None:
    columns: list[dict[str, Any]] = [{"name": "c", "strategy": "text_mask"}]
    table = pa.table({"c": pa.array(_CELLS, pa.string())})
    config = support.make_cfg(columns, path=support.write_source(table, tmp_path / "t.parquet"))
    done = run_pipeline(
        config, {support.TABLE: table}, engine_version="x", key_provider=key_provider()
    )
    (warning,) = [w for w in done.warnings if w.code == "text_mask_sub_floor_span_handled"]
    assert warning.detail["policy"] == "redact"
    assert warning.detail["total"] == 5
