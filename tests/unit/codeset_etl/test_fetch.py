"""`fetch_url` turns every network failure into `CodesetFetchError`. No test here uses the network."""

from __future__ import annotations

import http.client
import urllib.error

import pytest
from scripts.codeset_etl import _fetch
from scripts.codeset_etl._errors import CodesetFetchError


@pytest.mark.parametrize(
    "failure", [http.client.IncompleteRead(b"part", 10), urllib.error.URLError("offline")]
)
def test_a_network_failure_is_a_codeset_fetch_error(
    failure: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def read(self) -> bytes:
            raise failure

    monkeypatch.setattr(_fetch.urllib.request, "urlopen", lambda *_a, **_k: Response())
    with pytest.raises(CodesetFetchError):
        _fetch.fetch_url("https://example.org/file.zip")
