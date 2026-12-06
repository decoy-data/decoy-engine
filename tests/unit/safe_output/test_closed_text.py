"""F31 AE1b2: ``safe_reason_summary`` and ``safe_error_label``, the two closed text sources.

A summary comes from the catalog snapshot taken at import; a label comes from the exact type of
the exception. Neither function prints text its caller hands it.
"""

from __future__ import annotations

import pickle

import pytest

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.reasons import _catalog, _registry
from decoy_engine.safe_output import safe_error_label, safe_reason_summary


def _canary() -> str:
    return "".join(["CANARY", "-", "8814"])


_CODE = reasons.runtime.UNIQUENESS_IMPOSSIBLE
_SPEC = reasons.get("runtime", str(_CODE))


# S1: a summary is the snapshot entry of an exact (namespace, code).
def test_a_declared_pair_gives_its_exact_summary_as_safe_text() -> None:
    made = safe_reason_summary("runtime", str(_CODE))
    assert type(made) is SafeText
    assert str(made) == _SPEC.summary


def test_the_engine_reason_code_gives_the_same_summary() -> None:
    assert type(_CODE) is reasons.ReasonCode
    assert safe_reason_summary(_CODE.namespace, _CODE) == safe_reason_summary("runtime", str(_CODE))
    assert safe_reason_summary(_CODE.namespace, _CODE) is not None


def test_every_declared_pair_in_the_snapshot_seals() -> None:
    for (namespace, code), spec in _registry.catalog_snapshot().items():
        made = safe_reason_summary(namespace, code)
        assert made is not None and str(made) == spec, (namespace, code)


class _StrSub(str):
    __slots__ = ()

    def __hash__(self) -> int:
        raise AssertionError("subclass code ran")


@pytest.mark.parametrize(
    "namespace, code",
    [
        ("runtime", "no_such_code_for_test"),
        ("no_such_namespace", str(_CODE)),
        ("config", str(_CODE)),  # a known code under the wrong namespace
        ("runtime", 5),
        ("runtime", None),
        (5, str(_CODE)),
        ("runtime", _StrSub(str(_CODE))),
        (_StrSub("runtime"), str(_CODE)),
        ("runtime", _canary()),
        (_canary(), _canary()),
    ],
    ids=[
        "unknown",
        "unknown-ns",
        "wrong-ns",
        "int",
        "none",
        "int-ns",
        "subclass",
        "subclass-ns",
        "canary",
        "canary-both",
    ],
)
def test_an_unknown_pair_or_a_foreign_type_gives_none(namespace: object, code: object) -> None:
    assert safe_reason_summary(namespace, code) is None  # type: ignore[arg-type]


def test_a_code_found_under_another_namespace_does_not_resolve_by_code_alone() -> None:
    """Mutation: ``lookup(code)`` ignores the namespace and would find this."""
    assert reasons.lookup(str(_CODE))
    assert safe_reason_summary("config", str(_CODE)) is None


def test_a_patched_snapshot_summary_shows_the_new_text(monkeypatch: pytest.MonkeyPatch) -> None:
    patched = dict(_registry.catalog_snapshot())
    patched[_SPEC.identity] = "A patched summary."
    monkeypatch.setattr(_registry, "_SNAPSHOT", patched)
    assert str(safe_reason_summary("runtime", str(_CODE))) == "A patched summary."


def test_a_reason_declared_after_import_is_registered_but_not_sealable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_registry, "_SPECS", dict(_registry._SPECS))
    monkeypatch.setattr(_registry, "_BY_CODE", {k: list(v) for k, v in _registry._BY_CODE.items()})
    canary = _canary()
    _catalog.runtime("test")("late_code_for_test", canary)
    assert reasons.find("runtime", "late_code_for_test") is not None
    assert safe_reason_summary("runtime", "late_code_for_test") is None


def test_the_snapshot_is_read_only_and_taken_once() -> None:
    snapshot = _registry.catalog_snapshot()
    with pytest.raises(TypeError):
        snapshot[("x", "y")] = "text"  # type: ignore[index]
    _registry.freeze_catalog()  # a second call changes nothing
    assert _registry.catalog_snapshot() is snapshot
    assert set(snapshot) <= set(_registry._SPECS)


def test_a_refused_summary_text_gives_none_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine import _safe_text

    patched = dict(_registry.catalog_snapshot())
    patched[_SPEC.identity] = "two\nlines"
    monkeypatch.setattr(_registry, "_SNAPSHOT", patched)
    previous = _safe_text._set_strict(False)
    try:
        assert safe_reason_summary("runtime", str(_CODE)) is None
    finally:
        _safe_text._set_strict(previous)


# S2: a label is the exact type name from the closed set.
def test_a_builtin_exception_gives_its_type_name() -> None:
    made = safe_error_label(ValueError("bad 123-45-6789"))
    assert type(made) is SafeText
    assert str(made) == "ValueError"


def test_an_unlisted_subclass_gives_exception_whatever_its_name_or_message() -> None:
    canary = _canary()
    cls = type(canary, (Exception,), {})
    made = safe_error_label(cls(canary))
    assert str(made) == "Exception"
    assert canary not in str(made)


def test_an_exception_whose_str_raises_still_gives_its_label() -> None:
    class BadError(ValueError):
        def __str__(self) -> str:
            raise AssertionError("str ran")

        def __repr__(self) -> str:
            raise AssertionError("repr ran")

    assert str(safe_error_label(ValueError("x"))) == "ValueError"
    assert (
        str(safe_error_label(BadError("x"))) == "Exception"
    )  # a subclass is not in the closed set


def test_the_two_results_pickle_as_safe_text() -> None:
    for made in (safe_error_label(KeyError("k")), safe_reason_summary("runtime", str(_CODE))):
        assert pickle.loads(pickle.dumps(made)) == made  # noqa: S301


def test_changing_the_public_spec_does_not_change_the_sealed_summary() -> None:
    """The snapshot holds its own copy of each summary, not the spec ``reasons.get`` returns."""
    original = _SPEC.summary
    try:
        vars(_SPEC)["summary"] = "a changed summary"
        assert reasons.get("runtime", str(_CODE)).summary == "a changed summary"
        assert str(safe_reason_summary("runtime", str(_CODE))) == original
        object.__setattr__(_SPEC, "summary", "set again")
        assert str(safe_reason_summary("runtime", str(_CODE))) == original
    finally:
        object.__setattr__(_SPEC, "summary", original)
