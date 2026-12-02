"""Fixture third-party base for the type-closure walker tests (24zj W0c1).

It lives outside the fixture prefix, so the walker must not read its members.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.sentry.release._closure_fixture import Unreachable


class ThirdPartyBase:
    def leak(self) -> Unreachable:
        raise NotImplementedError
