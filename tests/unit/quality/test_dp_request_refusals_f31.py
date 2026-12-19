"""F31: the public DP fit request checker never quotes a rejected value.

A direct SDK canary: a credential URL and an email are planted as each rejected value, and
neither may appear in `str(exc)`, `args`, `message` or any other attribute.
"""

from __future__ import annotations

import pytest

from decoy_engine.quality import check_dp_fit_request
from decoy_engine.quality.carriers import CarrierError
from decoy_engine.quality.dp import DpError

_URL = "https://u:F31PASSWORD@example.invalid/x"
_EMAIL = "f31.customer@example.invalid"
_MARKERS = ("F31PASSWORD", _URL, _EMAIL, "f31.customer")
_OK = {"age": {"kind": "numeric", "carrier": "number", "bounds": (0.0, 100.0)}}


def _schema(**spec):
    return {"age": {**_OK["age"], **spec}}


def _assert_clean(exc: BaseException) -> None:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    for text in texts:
        for marker in _MARKERS:
            assert marker not in text


@pytest.mark.parametrize("bad", [_URL, _EMAIL])
@pytest.mark.parametrize(
    ("schema", "params", "error", "code"),
    [
        (_schema(carrier="{bad}"), {}, CarrierError, "dp_carrier_unknown"),
        (_schema(kind="{bad}"), {}, CarrierError, "dp_kind_unknown"),
        (_OK, {"epsilon": "{bad}"}, DpError, "dp_epsilon_invalid"),
        (_OK, {"epsilon": float("nan")}, DpError, "dp_epsilon_invalid"),
        (_OK, {"delta": "{bad}"}, DpError, "dp_delta_invalid"),
        (_OK, {"delta": 7.5}, DpError, "dp_delta_invalid"),
        (_OK, {"numeric_bins": "{bad}"}, DpError, "dp_numeric_bins_invalid"),
    ],
)
def test_refusal_omits_the_rejected_value(bad, schema, params, error, code):
    def plant(value):
        return bad if value == "{bad}" else value

    schema = {n: {k: plant(v) for k, v in s.items()} for n, s in schema.items()}
    request = {"epsilon": 1.0, "delta": 1e-6, "numeric_bins": 8}
    request.update({k: plant(v) for k, v in params.items()})
    with pytest.raises(error) as exc:
        check_dp_fit_request(schema, **request)
    assert exc.value.code == code
    _assert_clean(exc.value)
