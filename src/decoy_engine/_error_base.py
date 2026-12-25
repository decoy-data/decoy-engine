"""The root of the engine exception hierarchy, as a leaf.

`decoy_engine.errors` re-exports `DecoyError` and stays the public home of every typed
exception. The root lives here so a leaf package that `errors` itself imports (the reason
registry) can still derive its own exception from the engine base without an import cycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, NoReturn, get_args

from decoy_engine._safe_text import SafeText

if TYPE_CHECKING:
    from decoy_engine.errors import ConnectorError

# Closed set of connector failure classes. Only `transient` is retried; the rest are permanent.
ConnectorErrorKind = Literal[
    "access_denied",
    "not_found",
    "precondition_failed",
    "conflict",
    "wrong_region",
    "pointer_invalid",
    "transient",
    "credentials",
    "rejected",
    "source_changed",
    "digest_mismatch",
    "host_key_rejected",
    "unexpected",
]


class DecoyError(Exception):
    """Base class for all decoy_engine exceptions.

    A first argument that is an exact ``SafeText`` is kept as ``_safe_text`` and ``str(text)``
    goes on in ``args``, so ``str(exc)``, ``args`` and the default pickle are what they were for
    a plain ``str``. The default pickle carries ``__dict__``, so the stored text survives it.
    """

    def __init__(self, *args: object) -> None:
        if args and type(args[0]) is SafeText:
            self._safe_text = args[0]
            args = (str(args[0]), *args[1:])
        super().__init__(*args)


# Pickles, tracebacks and `__module__` consumers keep seeing the public home, not this leaf.
DecoyError.__module__ = "decoy_engine.errors"


def safe_text_of(exc: BaseException) -> SafeText | None:
    """The ``SafeText`` a ``DecoyError`` was raised with, else ``None``.

    Reads the instance ``__dict__`` and runs no code of the exception. Any other exception, and
    a stored value that is not an exact ``SafeText``, gives ``None``.
    """
    if not isinstance(exc, DecoyError):
        return None
    text = object.__getattribute__(exc, "__dict__").get("_safe_text")
    return text if type(text) is SafeText else None


# The connector classes a caller catches, most specific first. Named, not imported: they are defined
# above this leaf, and a caught error already carries its own classes.
_CONNECTOR_CLASSES = (
    ("decoy_engine.sdk", "TransientError"),
    ("decoy_engine.sdk", "PermanentError"),
    ("decoy_engine.errors", "ConnectorError"),
)


def fresh_connector_error(exc: ConnectorError, text: str) -> ConnectorError:
    """A new error for the caught `exc` with `text` in place of its message, which is free text.

    The engine class it was caught as is kept, so a retryable error never turns final or the
    reverse; a connector author's subclass becomes the engine class it derives from. A kind
    outside `ConnectorErrorKind` (`kind` is not checked at run time) reads as `unexpected`. Nothing
    is chained: raise it after the `except` block closes, `from None`."""
    kind: ConnectorErrorKind = (
        exc.kind if exc.kind in get_args(ConnectorErrorKind) else "unexpected"
    )
    by_name = {(c.__module__, c.__qualname__): c for c in type(exc).__mro__}
    cls = next(by_name[name] for name in _CONNECTOR_CLASSES if name in by_name)
    return cls(text, kind=kind)


def raise_bare(error: BaseException) -> NoReturn:
    """Raise `error` with no inherited chain. A caller may reach an exported entry while handling
    its own exception (a secret-bearing decode error, say), which Python would attach as
    `__context__`; so the error is raised, caught, cleared and re-raised bare (A-4 AT-X1)."""
    try:
        raise error.with_traceback(None)
    except BaseException as fresh:
        fresh.__cause__ = None
        fresh.__context__ = None
        fresh.__suppress_context__ = True
        raise
