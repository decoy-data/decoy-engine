"""Fixture types for the type-closure walker tests (24zj W0c1).

This module does not import `np`, `pa`, `FixtureError` or `ClosedFixtureError`. `Ghost` does not
exist anywhere.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, Protocol

from pydantic import BaseModel

from tests.sentry.release._closure_fixture_base import Base
from tests.sentry.release._closure_thirdparty import ThirdPartyBase

if TYPE_CHECKING:
    from tests.sentry.release._closure_fixture_late import Late


class EventA: ...


class EventB: ...


class Payload: ...


class Inner: ...


class Outer: ...


class Unreachable: ...


class Engine: ...


Event = EventA | EventB


class Sink(Protocol):
    def on_event(self, event: Event) -> None: ...


@dataclass
class Child(Base):
    columns: tuple[str, ...] = ()


def build(
    x: "Annotated[Payload, 'meta']",  # noqa: UP037 (a quoted annotation is the case under test)
    mode: Literal["Ghost"],
) -> Callable[[Inner], Outer]:
    """Build a callable.

    Raises:
        FixtureError: the payload is empty.
    """
    raise NotImplementedError


class Writer:
    def close(self) -> None:
        """Wipe the buffer. Later writes raise `ClosedFixtureError`.

        Callers that cannot wait may raise the limit instead.
        """


def uses_late(x: Late) -> None: ...


def misspelled(x: Payloadd) -> None: ...  # noqa: F821


class Cfg(BaseModel):
    engine: Engine

    model_config = {"arbitrary_types_allowed": True}


class Wrapped(ThirdPartyBase):
    engine: Engine
