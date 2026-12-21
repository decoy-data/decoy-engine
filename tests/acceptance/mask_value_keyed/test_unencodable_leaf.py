"""A text key that strict UTF-8 cannot encode (a lone surrogate) is refused with a fixed, coded
line that never carries the value, on every route that keys a faker or categorical draw.

The nested reader accepts the JSON escape `"\\ud800"`, so such a leaf reaches `faker_key_bytes`.
Its strict encoder used to raise a `UnicodeEncodeError` whose message holds the character, and the
categorical handler re-raised it to the caller. The fix is at that one encoder.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine.execution._strategies._categorical import keyed_categorical_picks
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._sampler import derive_pool_indices
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.reason_adapter import reason_from_exception
from tests.acceptance.mask_value_keyed._cases import CASES, nested_doc
from tests.acceptance.mask_value_keyed._delivery import run_case
from tests.acceptance.mask_value_keyed.test_same_value import _docs

LONE = chr(0xD800)
CODE = "cell_unreadable"
KEY = bytes(range(32))


def _chain(exc: BaseException | None) -> list[BaseException]:
    out: list[BaseException] = []
    while exc is not None and exc not in out:
        out.append(exc)
        exc = exc.__cause__ or exc.__context__
    return out


def _carries_value(text: str) -> bool:
    return LONE in text or "ud800" in text.lower()


def _assert_value_free(exc: BaseException, caplog: pytest.LogCaptureFixture) -> None:
    for link in _chain(exc):
        assert not _carries_value(str(link)), type(link).__name__
        assert not _carries_value(repr(link)), type(link).__name__
    for record in caplog.records:
        assert not _carries_value(record.getMessage())
        assert not _carries_value(str(record.args))
        assert not _carries_value(str(record.exc_info))


def _refusal(case_id: str, doc: str, tmp: Path) -> BaseException:
    try:
        run_case(CASES[case_id], "whole", tmp, table=_docs(doc))
    except Exception as exc:  # the caller asserts what was raised
        return exc
    pytest.fail("the job delivered a leaf that strict UTF-8 cannot key")


@pytest.mark.parametrize("case_id", ["NC-categorical", "NC-faker-default", "NC-faker"])
def test_a_selected_nested_leaf_with_a_lone_surrogate_is_a_coded_value_free_refusal(
    case_id: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.DEBUG):
        exc = _refusal(case_id, nested_doc(LONE), tmp_path)
    assert reason_from_exception(exc).code == CODE
    # Raised outside the except block: nothing is chained, so no encode error rides along.
    assert exc.__cause__ is None
    assert exc.__context__ is None
    _assert_value_free(exc, caplog)


@pytest.mark.parametrize("case_id", ["NC-categorical", "NC-faker-default"])
def test_an_unselected_sibling_with_a_lone_surrogate_keeps_its_behavior(
    case_id: str, tmp_path: Path
):
    """Only a leaf a rule selects is keyed. A surrogate in another field is never read by the draw."""
    doc = '{"items": [{"n": "Alpha"}], "keep": "KEEP", "other": "\\ud800"}'
    delivered = run_case(CASES[case_id], "whole", tmp_path, table=_docs(doc))
    assert delivered.rows["r000"][CASES[case_id].targets[0].label] != ["Alpha"]


def test_the_central_encoder_refuses_a_lone_surrogate_and_keeps_surrogatepass():
    with pytest.raises(UnreadableCellError) as caught:
        faker_key_bytes(LONE)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    assert not _carries_value(str(caught.value))
    assert faker_key_bytes(LONE, surrogatepass=True) == b"\xed\xa0\x80"


def _flat_categorical() -> Any:
    return keyed_categorical_picks(
        [LONE], [False], key=KEY, namespace="ns", categories=["a", "b"], cdf=None
    )


def _flat_faker() -> Any:
    source = pd.Series([LONE], dtype=object)
    return derive_pool_indices(source, seed=KEY, namespace="ns", pool_size=7)


@pytest.mark.parametrize("flat", [_flat_categorical, _flat_faker], ids=["categorical", "faker"])
def test_a_flat_column_with_a_lone_surrogate_is_the_same_value_free_refusal(
    flat: Any, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.DEBUG):
        try:
            flat()
        except Exception as exc:  # the assertions below name what was raised
            raised = exc
        else:
            pytest.fail("a flat column keyed a lone surrogate")
    assert reason_from_exception(raised).code == CODE
    assert raised.__cause__ is None
    assert raised.__context__ is None
    _assert_value_free(raised, caplog)
