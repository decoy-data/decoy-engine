"""`fetch_url` turns every network failure into `CodesetFetchError`. No test here uses the network."""

from __future__ import annotations

import http.client
import urllib.error

import pytest
from scripts.codeset_etl import _fetch
from scripts.codeset_etl._errors import CodesetFetchError


URL = "https://example.org/file.zip"


class _Answer:
    """One `urlopen` answer: a body, or the error that reading it raises."""

    def __init__(self, result: bytes | Exception) -> None:
        self._result = result

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read(self) -> bytes:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def _http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, "text", http.client.HTTPMessage(), None)


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(_fetch.time, "sleep", slept.append)
    return slept


def _serve(monkeypatch: pytest.MonkeyPatch, *results: bytes | Exception) -> list[object]:
    """Answer the calls in order; the last result repeats. Returns the request of each call."""
    calls: list[object] = []

    def urlopen(request: object, **_k: object) -> _Answer:
        calls.append(request)
        return _Answer(results[min(len(calls), len(results)) - 1])

    monkeypatch.setattr(_fetch.urllib.request, "urlopen", urlopen)
    return calls


@pytest.mark.parametrize(
    "failure",
    [http.client.IncompleteRead(b"part", 10), urllib.error.URLError("offline"), _http(503)],
)
def test_a_lasting_network_failure_is_a_codeset_fetch_error(
    failure: Exception, waits: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _serve(monkeypatch, failure)
    with pytest.raises(CodesetFetchError):
        _fetch.fetch_url(URL)
    assert waits == list(_fetch._RETRY_WAITS_S)
    # Kept in the list, so no two objects can share an id: each try has a request of its own.
    assert len({id(request) for request in calls}) == len(waits) + 1


@pytest.mark.parametrize("failure", [_http(503), _http(429), TimeoutError("slow")])
def test_a_busy_host_is_asked_again(
    failure: Exception, waits: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch, failure, b"body")
    assert _fetch.fetch_url(URL) == b"body"
    assert waits == [_fetch._RETRY_WAITS_S[0]]


@pytest.mark.parametrize("code", [403, 404])
def test_a_wrong_address_is_not_asked_again(
    code: int, waits: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _serve(monkeypatch, _http(code))
    with pytest.raises(CodesetFetchError):
        _fetch.fetch_url(URL)
    assert (len(calls), waits) == (1, [])
