"""One dispatch helper owns the structured-sink probe and the catch (AT-EMIT)."""

import logging

import pytest

from decoy_engine import context as ctx_mod
from decoy_engine.context import ExecutionContext, emit_lineage, emit_step, emit_throughput_sample


class _Raises:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    def step(self, *a, **kw):
        self.calls += 1
        raise self.exc

    def lineage(self, *a, **kw):
        self.calls += 1
        raise self.exc

    def throughput_sample(self, *a, **kw):
        self.calls += 1
        raise self.exc


def test_a_raising_sink_is_swallowed_and_logged_once_by_class_name(caplog) -> None:
    sink = _Raises(RuntimeError("secret-cell-value"))
    with caplog.at_level(logging.DEBUG, logger=ctx_mod.__name__):
        emit_step(sink, "read")
    records = [r for r in caplog.records if r.name == ctx_mod.__name__]
    assert len(records) == 1
    assert records[0].levelno == logging.DEBUG
    assert "RuntimeError" in records[0].getMessage()
    assert "secret-cell-value" not in caplog.text


def test_a_sink_step_that_raises_type_error_is_called_once_not_retried() -> None:
    sink = _Raises(TypeError("unexpected keyword"))
    emit_step(sink, "read", status="error", error_class="X")
    assert sink.calls == 1


@pytest.mark.parametrize(
    "emit",
    [
        lambda s: emit_step(s, "n"),
        lambda s: emit_lineage(s, "source", "x", "csv"),
        lambda s: emit_throughput_sample(s, 1.0),
    ],
)
def test_every_helper_goes_through_the_one_dispatcher(emit, monkeypatch) -> None:
    seen: list[str] = []
    real = ctx_mod._dispatch_sink

    def spy(logger, method, *a, **kw):
        seen.append(method)
        return real(logger, method, *a, **kw)

    monkeypatch.setattr(ctx_mod, "_dispatch_sink", spy)
    emit(_Raises(RuntimeError("x")))
    assert len(seen) == 1


def test_removed_members_are_gone() -> None:
    import decoy_engine

    for name in ("emit_fidelity", "emit_quarantine"):
        assert not hasattr(decoy_engine, name)
        assert not hasattr(ctx_mod, name)
    c = ExecutionContext()
    for attr in (
        "resolve_connector",
        "captured_outputs",
        "pool_resolver",
        "column_relationships",
        "_exports",
        "_current_node_id",
        "export",
    ):
        assert not hasattr(c, attr), attr
    with pytest.raises(TypeError):
        ExecutionContext(pool_resolver=lambda a, b: [])  # type: ignore[call-arg]


class _BrokenHandler(logging.Handler):
    def handle(self, record):  # type: ignore[override]
        raise OSError("log destination is gone")


def test_a_failing_sink_and_a_failing_log_handler_still_return_normally() -> None:
    log = logging.getLogger(ctx_mod.__name__)
    handler = _BrokenHandler(logging.DEBUG)
    old_level = log.level
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    try:
        emit_lineage(_Raises(RuntimeError("x")), "source", "a", "csv")
        emit_step(_Raises(RuntimeError("x")), "read")
        emit_throughput_sample(_Raises(RuntimeError("x")), 1.0)
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)


def test_a_raising_attribute_lookup_does_not_escape() -> None:
    class Hostile:
        def __getattr__(self, name):
            raise RuntimeError("lookup failed")

    emit_lineage(Hostile(), "source", "a", "csv")  # type: ignore[arg-type]
