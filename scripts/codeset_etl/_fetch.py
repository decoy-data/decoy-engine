"""HTTPS download primitive for the codeset ETL pipeline (HC-1 slice 2).

One function, ``fetch_url``, used by every parser. Kept tiny and isolated so
``update.update_corpus`` can inject a fake in tests (``fetch_fn=...``) and
the unit suite never makes a real network call -- the slice-2 spec requires
the update flow's tests to mock the network, and this is the one seam that
needs mocking.

Standard-library only (``urllib.request``): no new runtime dependency for a
single-purpose GET. Scheme is restricted to ``https`` before opening --
avoids ruff S310 (arbitrary-scheme url open) by construction, not by
suppressing the check, and rules out an accidental ``file://`` / ``ftp://``
read from a caller-supplied URL.
"""

from __future__ import annotations

import http.client
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from ._errors import CodesetFetchError

#: Generous but bounded: catches an accidental infinite-hang against a stalled
#: host without needing per-source tuning (the NDC zip, at ~11MB over a normal
#: connection, finishes in low single-digit seconds).
_DEFAULT_TIMEOUT_S = 120.0

_USER_AGENT = "decoy-engine-codeset-etl/1 (+https://github.com/decoy-data/decoy-engine)"


#: Waits before the second, third and fourth try. A busy host answers 503 for some seconds.
_RETRY_WAITS_S = (2.0, 8.0, 30.0)


def _may_pass_later(exc: Exception) -> bool:
    """Whether the same request can succeed later. A 4xx answer (429 apart) stays wrong."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    return True


def fetch_url(url: str, *, timeout: float = _DEFAULT_TIMEOUT_S) -> bytes:
    """Download *url* and return its raw bytes. A busy host or a broken connection is tried again.

    Args:
        url: Source URL. Must be ``https://`` -- fail-closed on any other
            scheme (including plain ``http://``) rather than silently
            downgrading transport security for a public-data pull.
        timeout: Socket timeout in seconds, passed to ``urlopen``.

    Raises:
        CodesetFetchError: Non-``https`` scheme, network/timeout failure, or
            a non-2xx HTTP status. Never returns a partial/truncated
            response silently -- ``urlopen`` reading the full body via
            ``.read()`` either succeeds completely or raises.
    """
    scheme = urlparse(url).scheme
    if scheme != "https":
        raise CodesetFetchError(f"refusing to fetch non-https URL (scheme {scheme!r}): {url}")

    waits = iter(_RETRY_WAITS_S)
    while True:
        # A new request for each try: a proxy handler changes the one it gets, and a used one can
        # go out without TLS.
        request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return response.read()
        except (OSError, http.client.HTTPException) as exc:
            # HTTPException: a connection that closes early raises IncompleteRead, which is not an
            # OSError. OSError covers urllib.error.URLError/HTTPError (both OSError subclasses)
            # and raw socket timeouts -- one typed, fail-closed error for every
            # network-layer failure mode instead of leaking urllib internals.
            wait = next(waits, None) if _may_pass_later(exc) else None
            if wait is None:
                raise CodesetFetchError(f"failed to fetch {url}: {exc}") from exc
            time.sleep(wait)
