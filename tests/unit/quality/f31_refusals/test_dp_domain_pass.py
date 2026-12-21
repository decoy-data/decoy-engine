"""F31: the boundary keeps engine domain refusals, the direct carrier route, and the real backend.

Domain refusals (a provenance error, a file denial) pass with their own class and code and no
chain. The direct `CarrierTable` route never builds a DataFrame. Generated inputs reach only the
documented refusal classes and never echo a planted marker.
"""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from decoy_engine import reasons
from decoy_engine.fileaccess import FileAccessDenied
from decoy_engine.quality import check_dp_fit_request
from decoy_engine.quality import dp as dp_mod
from decoy_engine.quality.carriers import (
    CarrierError,
    CarrierTable,
    NumberColumn,
    TextColumn,
    sanitize_carrier_table,
)
from decoy_engine.quality.dp import DpError, fit_dp_snapshot
from decoy_engine.quality.dp_budget import DpBudgetError
from decoy_engine.quality.dp_provenance import (
    CERTIFIED_PLATFORM,
    Provenance,
    ProvenanceError,
    validate_recorded_provenance,
)

_MARK = "F31MARKER-https://u:F31PASSWORD@example.invalid/x"
_SCHEMA = {
    "age": {"kind": "numeric", "carrier": "number", "bounds": (0.0, 100.0)},
    "city": {"kind": "categorical", "carrier": "text"},
}


def _table(n: int = 40) -> CarrierTable:
    return CarrierTable(
        n,
        {
            "age": NumberColumn(np.arange(n, dtype=np.float64), np.ones(n, bool)),
            "city": TextColumn(tuple(["a", "b"] * (n // 2)), np.ones(n, bool)),
        },
    )


def _clean(exc: BaseException) -> None:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    assert all("F31MARKER" not in t and "F31PASSWORD" not in t for t in texts)
    assert exc.__cause__ is None and exc.__context__ is None


# -- the direct carrier route ------------------------------------------------------------------


def test_the_direct_route_fits_without_the_dataframe_adapter(monkeypatch):
    from decoy_engine.quality import carrier_adapter

    def forbidden(*_a, **_k):
        raise AssertionError("the adapter must not run for a CarrierTable")

    monkeypatch.setattr(carrier_adapter, "dataframe_to_carrier_table", forbidden)
    snapshot = fit_dp_snapshot(_table(), _SCHEMA, epsilon=2.0, delta=1e-6)
    assert snapshot is not None


def test_a_malformed_direct_table_is_one_coded_refusal_not_a_foreign_error():
    bad = CarrierTable(3, {"age": NumberColumn(np.zeros(3), np.array([True])), "city": None})
    with pytest.raises(CarrierError) as exc:
        fit_dp_snapshot(bad, _SCHEMA, epsilon=2.0, delta=1e-6)
    assert exc.value.code in (
        reasons.quality.DP_INPUT_MALFORMED,
        reasons.quality.DP_CARRIER_VALIDITY_LENGTH,
        reasons.quality.DP_CARRIER_TYPE_MISMATCH,
    )
    _clean(exc.value)


# -- domain refusals pass ----------------------------------------------------------------------


def test_a_provenance_refusal_keeps_its_class_and_code():
    with pytest.raises(ProvenanceError) as exc:
        validate_recorded_provenance("not a record")
    assert exc.value.code == reasons.quality.DP_PROVENANCE_RECORD_MALFORMED
    _clean(exc.value)


def test_an_unhashable_recorded_field_is_a_malformed_record():
    record = Provenance(platform=CERTIFIED_PLATFORM, cpython=[_MARK], fingerprint="x")  # type: ignore[arg-type]
    with pytest.raises(ProvenanceError) as exc:
        validate_recorded_provenance(record)
    assert exc.value.code == reasons.quality.DP_PROVENANCE_RECORD_MALFORMED
    _clean(exc.value)


def test_a_file_denial_passes_with_its_own_text(monkeypatch):
    denied = FileAccessDenied("field")

    def deny(*_a, **_k):
        raise denied

    monkeypatch.setattr(dp_mod, "released_values", deny)
    with pytest.raises(FileAccessDenied) as exc:
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=2.0, delta=1e-6)
    assert str(exc.value) == str(denied)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


# -- the real OpenDP backend -------------------------------------------------------------------


def test_the_real_backend_refuses_a_hostile_release_with_the_fit_code():
    pytest.importorskip("opendp")  # NEEDS opendp in the node venv; the DP suites already need it
    from decoy_engine.quality.dp_schedule import NumericQuerySpec, Schedule
    from decoy_engine.quality.dp_session import OpenDpReleaseSession

    schedule = Schedule(
        row_count_name="rc",
        numeric=(NumericQuerySpec(name="n", interior_edges=(1.0, 2.0)),),
        categorical=(),
    )
    session = OpenDpReleaseSession(schedule, epsilon=1.0, delta=1e-6)
    assert session.release_row_count(10) is not None
    with pytest.raises(DpError) as exc:
        session.release_numeric("n", [_MARK, object()])  # type: ignore[list-item]
    assert exc.value.code == reasons.quality.DP_FIT_FAILED
    _clean(exc.value)


# -- generated inputs --------------------------------------------------------------------------

_junk = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**30), max_value=10**30),
    st.floats(allow_nan=True, allow_infinity=True),
    st.text(max_size=20).map(lambda s: _MARK + s),
    st.lists(st.integers(), max_size=3),
    st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
)
_ALLOWED = (CarrierError, DpError, DpBudgetError, ProvenanceError)
_SETTINGS = settings(
    derandomize=True,
    deadline=None,
    max_examples=40,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)


@given(carrier=_junk, kind=_junk, bounds=_junk, eps=_junk, delta=_junk, bins=_junk)
@_SETTINGS
def test_a_generated_request_is_refused_only_with_documented_value_free_errors(
    carrier, kind, bounds, eps, delta, bins
):
    schema = {"age": {"carrier": carrier, "kind": kind, "bounds": bounds}}
    try:
        check_dp_fit_request(schema, epsilon=eps, delta=delta, numeric_bins=bins)
    except _ALLOWED as exc:
        _clean(exc)


@given(
    rows=st.integers(min_value=-5, max_value=50),
    mask=st.lists(st.booleans(), max_size=60),
    cells=st.lists(_junk, max_size=60),
    spec=_junk,
)
@_SETTINGS
def test_a_generated_carrier_table_is_sanitized_or_refused_with_one_class(rows, mask, cells, spec):
    table = CarrierTable(
        rows,
        {"age": NumberColumn(np.array(cells, dtype=object), np.array(mask, dtype=bool))},  # type: ignore[arg-type]
    )
    try:
        sanitize_carrier_table(table, {"age": spec})
    except CarrierError as exc:
        _clean(exc)
