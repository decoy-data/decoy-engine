"""NO-OWN-VALUE S0b: the shared, value-free own-value run refusal builder (AT-X3)."""

from __future__ import annotations

import pytest

from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError, raise_own_value_refusal

CODES = [
    reasons.runtime.OWN_VALUE_NO_ALTERNATIVE,
    reasons.runtime.OWN_VALUE_FORCED_SWAP,
    reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN,
]


def refuse(code, **kw):
    with pytest.raises(GenerationError) as exc:
        raise_own_value_refusal(code, **kw)
    return exc.value


def test_codes_are_the_pending_runtime_identities():
    assert CODES == [
        "own_value_no_alternative",
        "own_value_forced_swap",
        "own_value_comparison_unproven",
    ]
    # Pending status is left to the release-policy checks: a release stamp rewrites `since`.
    for code in CODES:
        assert ("runtime", code) in reasons.REASONS


@pytest.mark.parametrize("code", CODES)
def test_message_names_place_and_carries_the_code(code):
    err = refuse(code, table="users", column="sex")
    assert err.code == code
    assert err.message.startswith("users.sex: ")
    assert str(err).startswith(f"[{code}] ")


@pytest.mark.parametrize("code", CODES)
def test_no_cause_and_no_context(code):
    err = refuse(code, table="t", column="c")
    assert err.__cause__ is None
    assert err.__context__ is None


def test_context_is_not_chained_from_an_active_handler():
    try:
        try:
            raise KeyError("MARKER-SECRET-VALUE")
        except KeyError:
            raise_own_value_refusal(CODES[0], table="t", column="c")
    except GenerationError as err:
        assert err.__cause__ is None
        assert err.__suppress_context__ is True
        assert "MARKER" not in str(err)


@pytest.mark.parametrize("code", CODES)
def test_message_renders_the_registry_summary(code):
    err = refuse(code, table="t", column="c")
    assert reasons.REASONS[("runtime", code)].summary in err.message


def test_forced_swap_gives_the_group_fix():
    err = refuse(reasons.runtime.OWN_VALUE_FORCED_SWAP, table="t", column="c")
    assert "composite_person" in err.message
    assert "sex_values" in err.message


def test_comparison_message_asks_for_labels_in_the_columns_own_type():
    err = refuse(reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN)
    assert "Write the labels in the column's own type" in err.message
    assert err.message.startswith("masking draw: ")


@pytest.mark.parametrize("code", CODES)
def test_text_is_the_same_for_any_place_beyond_the_names(code):
    a = refuse(code, table="t", column="c").message
    b = refuse(code, table="u", column="d").message
    assert a.replace("t.c", "X") == b.replace("u.d", "X")


def test_unknown_code_is_refused_without_echoing_it():
    with pytest.raises(ValueError) as exc:
        raise_own_value_refusal("MARKER-SECRET-VALUE")
    assert "MARKER" not in str(exc.value)
