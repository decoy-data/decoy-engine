"""EXPECT-OFF-ROUTE S3: the write proxy keeps a sink's capabilities and the commit finishes the run.

`observe_sink` wraps a sink so its writes reach the run's validation session. The proxy never gives a
sink a method it did not have, forwards commit and abort untouched, and leaves the commit policy to
`observed_commit`, which judges the run before the inner commit. A table that reaches the sink around
the proxy is refused at the commit.

Mutations these tests kill (plan section 10): M5 (`write_batches` forwards without observing), M13
(`write_batches` appears on the write/commit/abort proxy), M14 (`post_scan_sink_kind` returns the
proxy class token), M3 (the inner commit runs before the session finishes).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import post_scan_sink_kind
from decoy_engine.errors import ValidatorFailedError, ValidatorStateError
from decoy_engine.execution._publication_observer import observed_commit
from decoy_engine.execution._transactional_sink import TransactionalSink
from decoy_engine.validators import bind_validation_session, observe_sink, resident_route_reason

_FAILING = {
    "validators": [{"name": "regex_match", "columns": {"t": ["v"]}, "params": {"pattern": "^$"}}]
}
_PASSING = {
    "validators": [{"name": "regex_match", "columns": {"t": ["v"]}, "params": {"pattern": ".*"}}]
}


class _ThreeMethodSink:
    """write, commit and abort only: a legacy whole-table sink."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.marker = "kept"

    def write(self, table: str, data: pa.Table) -> None:
        self.calls.append(f"write:{table}")

    def commit(self) -> object:
        self.calls.append("commit")
        return None

    def abort(self) -> None:
        self.calls.append("abort")


class _FourMethodSink(_ThreeMethodSink):
    def __init__(self, staged: Iterable[str] = ()) -> None:
        super().__init__()
        self._staged = tuple(staged)

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self.calls.append(f"write_batches:{table}")
        for _ in batches:
            pass

    def staged_tables(self) -> dict[str, Any]:
        return dict.fromkeys(self._staged, lambda: 0)


def _table(*values: str) -> pa.Table:
    return pa.table({"v": list(values)})


def test_a_write_commit_abort_sink_keeps_its_exact_capabilities() -> None:
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(_ThreeMethodSink(), session)
        assert not hasattr(proxy, "write_batches")
        assert not isinstance(proxy, TransactionalSink)
        assert proxy.marker == "kept"


def test_a_four_method_sink_stays_a_transactional_sink() -> None:
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(_FourMethodSink(), session)
        assert isinstance(proxy, TransactionalSink)


def test_a_plain_callable_none_and_a_missing_session_are_returned_as_they_are() -> None:
    def deliver(_table: str, _data: pa.Table) -> None:
        return None

    sink = _FourMethodSink()
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        assert observe_sink(deliver, session) is deliver
        assert observe_sink(None, session) is None
        assert observe_sink(sink, None) is sink


def test_wrapping_twice_for_one_session_adds_no_second_layer() -> None:
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        once = observe_sink(_FourMethodSink(), session)
        assert observe_sink(once, session) is once


def test_the_proxy_forwards_commit_and_abort_and_nothing_else() -> None:
    inner = _FourMethodSink()
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(inner, session)
        proxy.abort()
        assert inner.calls == ["abort"]


def test_sink_kind_questions_are_answered_on_the_inner_sink() -> None:
    inner = _FourMethodSink()
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(inner, session)
        assert post_scan_sink_kind(proxy) == post_scan_sink_kind(inner)
        assert post_scan_sink_kind(proxy).endswith("._FourMethodSink")


def test_an_object_that_answers_every_attribute_is_not_taken_for_a_proxy() -> None:
    class _Anything:
        def __getattr__(self, name: str) -> Any:
            return self

    sink = _Anything()
    assert post_scan_sink_kind(sink) == post_scan_sink_kind(_Anything())
    assert post_scan_sink_kind(sink).endswith("._Anything")


def test_a_streamed_table_is_observed_batch_by_batch_and_completed() -> None:
    inner = _FourMethodSink()
    batches = [pa.record_batch({"v": ["a", "b"]}), pa.record_batch({"v": ["c"]})]
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(inner, session)
        proxy.write_batches("t", iter(batches), schema=batches[0].schema)
        assert session._rows == {"t": 3}
        assert "t" in session._complete
        observed_commit(proxy)
    assert inner.calls == ["write_batches:t", "commit"]


def test_a_streamed_table_with_no_batch_is_an_observed_empty_table() -> None:
    inner = _FourMethodSink(staged=["t"])
    schema = pa.schema([("v", pa.string())])
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(inner, session)
        proxy.write_batches("t", iter(()), schema=schema)
        assert session._rows == {"t": 0}
        observed_commit(proxy)
    assert inner.calls[-1] == "commit"


def test_a_whole_table_write_is_observed() -> None:
    inner = _ThreeMethodSink()
    with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
        proxy = observe_sink(inner, session)
        proxy.write("t", _table("a", "b"))
        assert session._rows == {"t": 2}
        observed_commit(proxy)
    assert inner.calls == ["write:t", "commit"]


def test_a_failing_check_refuses_the_commit_before_the_inner_commit_runs() -> None:
    inner = _FourMethodSink()
    with pytest.raises(ValidatorFailedError) as raised:
        with bind_validation_session(_FAILING, key_state_budget=lambda: None) as session:
            proxy = observe_sink(inner, session)
            proxy.write_batches("t", iter([pa.record_batch({"v": ["a"]})]), schema=_schema())
            observed_commit(proxy)
    assert "commit" not in inner.calls
    assert raised.value.__cause__ is None and raised.value.__context__ is None


def test_a_table_that_reached_the_sink_around_the_proxy_is_refused_at_the_commit() -> None:
    inner = _FourMethodSink(staged=["t"])
    with pytest.raises(ValidatorStateError) as raised:
        with bind_validation_session(_PASSING, key_state_budget=lambda: None) as session:
            proxy = observe_sink(inner, session)
            # The seam writes to the inner sink directly, so the session never sees "t".
            inner.write_batches("t", iter([pa.record_batch({"v": ["a"]})]), schema=_schema())
            observed_commit(proxy)
    assert raised.value.code == "validator_table_not_observed"
    assert "commit" not in inner.calls
    assert raised.value.__cause__ is None and raised.value.__context__ is None


def _schema() -> pa.Schema:
    return pa.schema([("v", pa.string())])


def test_a_run_without_validators_binds_no_session_and_wraps_nothing() -> None:
    sink = _FourMethodSink()
    with bind_validation_session({}, key_state_budget=lambda: None) as session:
        assert session is None
        assert observe_sink(sink, session) is sink


@pytest.mark.parametrize(
    ("config", "sink", "expected"),
    [
        ({}, lambda t, d: None, None),
        (_PASSING, None, None),
        (_PASSING, _FourMethodSink(), None),
        (_PASSING, _ThreeMethodSink(), None),
        (_PASSING, lambda t, d: None, "validators_need_transactional_sink"),
        (
            {**_PASSING, "quarantine": {"enabled": True, "triggers": ["validation_fail"]}},
            _FourMethodSink(),
            "quarantine_enabled",
        ),
        (
            {**_PASSING, "quarantine": {"enabled": True, "triggers": ["row_error"]}},
            _FourMethodSink(),
            None,
        ),
    ],
)
def test_only_two_validator_jobs_must_stay_resident(
    config: dict[str, Any], sink: Any, expected: str | None
) -> None:
    got = resident_route_reason(config, sink)
    assert (None if got is None else str(got)) == expected
