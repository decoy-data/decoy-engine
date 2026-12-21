"""Text that came from a string written in source (F31 AE1).

``SafeName.identifier`` and ``SafePath.local_display`` mint a table or column name and a local path,
but only when the calling function is listed in ``_mint`` (plan rev 2.1 "Mints"); the path rules are
in ``_path`` and the name rule in ``_name``. ``SafeText.const`` and ``SafeText.literal_template``
take a ``LiteralString``. Python cannot prove at run time that an argument was written as a
literal, so the proof is static: the AST sentry
``tests/sentry/safe_output/test_safe_text_literals.py`` fails the build for any call under ``src/``
whose first argument is not a string constant. It reads the same on every interpreter. At run time
the leaf refuses what it can see: a value that is not an exact ``str``, a malformed template and a
direct ``SafeText(...)`` call. A refusal never keeps the argument: under the strict switch (tests
only) it raises ``TypeError`` naming the call site; otherwise it returns ``WITHHELD`` and logs one
value-free warning per call site. This leaf imports nothing from ``decoy_engine`` outside this
package, so any layer can use it.

``strict_checks()`` is the public way to turn the switch on; the strict fixture in
``tests/conftest.py`` is function-scoped, so session- and module-scoped
fixtures and subprocesses run non-strict (they withhold and log instead of raising).
"""

from __future__ import annotations

import inspect
import logging
import os
import string
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Final

from decoy_engine._safe_text import _closed, _mint
from decoy_engine._safe_text._name import approve_name
from decoy_engine._safe_text._path import local_display_text
from decoy_engine._safe_text._resource import (
    GLIBC_TLS_OOM_MARKER,
    MEMORY_ERROR_MARKERS,
    MEMORY_ERROR_PATTERNS,
    MEMORY_TEXT,
    ClassifiedFailure,
    classified_failure,
    fresh_resource_failure,
    is_conversion_memory_failure,
    is_memory_failure,
    passes_by_type,
    resource_oserror_copy,
    resurface_scrubbed,
    typed_memory_member,
)

if TYPE_CHECKING:
    from types import FrameType
    from typing import LiteralString

__all__ = [
    "GLIBC_TLS_OOM_MARKER",
    "MEMORY_ERROR_MARKERS",
    "MEMORY_ERROR_PATTERNS",
    "MEMORY_TEXT",
    "WITHHELD",
    "ClassifiedFailure",
    "SafeCount",
    "SafeName",
    "SafePath",
    "SafeText",
    "classified_failure",
    "fresh_resource_failure",
    "install_memory_fit_extractor",
    "is_conversion_memory_failure",
    "is_memory_failure",
    "passes_by_type",
    "register_mint_callers",
    "resource_oserror_copy",
    "resurface_scrubbed",
    "strict_checks",
    "strict_checks_enabled",
    "typed_memory_member",
]

_LOG = logging.getLogger(__name__)
_SLOT_WITHHELD: Final = "<withheld>"
_MUTMUT_PREFIX: Final = "mutmut."
_MAX_COUNT: Final = 10**15
_MAX_CLOSED_TEXT: Final = 512  # the longest catalog summary is 282
_ELLIPSIS: Final = "..."
_KEY: Final = object()
_Site = tuple[str, str, int]
_warned: set[_Site] = set()
_strict = False
_strict_pid = 0


class _Withheld:
    """The one value standing for text that failed the check; it prints as nothing."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "WITHHELD"

    def __str__(self) -> str:
        return ""

    def __bool__(self) -> bool:
        return False

    def __reduce__(self) -> str:
        return "WITHHELD"  # pickle looks the name up in this module, so identity survives


WITHHELD: Final = _Withheld()


def _set_strict(on: bool) -> bool:
    """Test-only switch; returns the previous value. Production never calls it.

    The switch counts only in the process that set it, so a forked child that inherits ``True``
    runs non-strict like production.
    """
    global _strict, _strict_pid
    previous = _strict_active()  # the effective value: a forked child inherits a raw True
    _strict, _strict_pid = on, os.getpid()
    return previous


def _strict_active() -> bool:
    return _strict and _strict_pid == os.getpid()


def strict_checks_enabled() -> bool:
    """True when a refused build raises ``TypeError`` in this process (tests only).

    False in a forked or spawned child, as in production.
    """
    return _strict_active()


@contextmanager
def strict_checks() -> Iterator[None]:
    """Turn the strict checks on for the block and restore the earlier value on exit.

    For tests. Nothing under ``src/`` calls it, so production keeps withholding and logging.
    """
    entered_in = os.getpid()
    previous = _set_strict(True)
    try:
        yield
    finally:
        # A forked child that unwinds an inherited block must stay non-strict: restoring the
        # parent's True would stamp the child's pid and turn strict on there.
        if os.getpid() == entered_in:
            _set_strict(previous)


def _caller_frame() -> FrameType | None:
    """The first frame outside this module and mutmut; the caller must ``del`` it.

    Frames are skipped by module name only, never by function name.
    """
    frame = inspect.currentframe()
    try:
        while frame is not None:
            module = str(frame.f_globals.get("__name__", ""))
            if module != __name__ and not module.startswith(_MUTMUT_PREFIX):
                return frame
            frame = frame.f_back
        return None
    finally:
        del frame


def _caller_site() -> _Site:
    """Module, function and line of the caller. Any error gives an unknown site: the location is
    a log aid, not a proof."""
    frame = None
    try:
        frame = _caller_frame()
        if frame is not None:
            return str(frame.f_globals.get("__name__", "")), frame.f_code.co_name, frame.f_lineno
    except Exception:  # a log aid must not raise
        pass
    finally:
        del frame
    return "unknown", "unknown", 0


def _caller_is_listed() -> bool:
    frame = _caller_frame()
    try:
        return frame is not None and _mint.is_listed(frame)
    finally:
        del frame


def _caller_is_closed_source() -> bool:
    frame = _caller_frame()
    try:
        return frame is not None and _closed.is_closed_source(frame)
    finally:
        del frame


def _is_text(text: object) -> bool:
    # Exact ``str`` only: a subclass's __len__ or a dead weakref proxy must not run or raise here.
    return type(text) is str


def _refuse(site: _Site, need: str = "SafeText needs a string literal") -> _Withheld:
    where = f"{site[0]}:{site[1]}:{site[2]}"
    if _strict_active():
        raise TypeError(f"{need} at {where}")
    if site not in _warned:
        _warned.add(site)
        _LOG.warning("SafeText withheld a refused value at %s", where)
    return WITHHELD


class _Minted:
    """Immutable text with a provenance. Only the module's own builders pass the key."""

    __slots__ = ("_text",)
    _text: str

    # Any, not a union: a direct ``SafeText(...)`` call is refused anyway, and a union would
    # force every caller to narrow it. The public builders return the union.
    def __new__(cls, text: str = "", *, _key: object = None) -> Any:
        if _key is not _KEY:  # a direct construction has no provenance
            return _refuse(_caller_site())
        self = object.__new__(cls)
        object.__setattr__(self, "_text", text)
        return self

    def __str__(self) -> str:
        return self._text

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<text>)"  # a repr must not print the text into a log

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _Minted) or type(other) is not type(self):
            return NotImplemented
        return other._text == self._text

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __hash__(self) -> int:
        return hash(self._text)

    def __reduce__(self) -> tuple[Any, tuple[type, str]]:
        # A pool worker round trip; provenance is not re-checked (a crafted pickle is out of scope).
        return _rebuild, (type(self), self._text)


def _rebuild(cls: type[_Minted], text: str) -> _Minted:
    return cls(text, _key=_KEY)


class SafeName(_Minted):
    """A table or column name that passed the name rule, minted by a listed function."""

    __slots__ = ()

    @classmethod
    def identifier(cls, name: str) -> SafeName | _Withheld:
        site = _caller_site()
        # The exact-str test comes first: ``approve_name`` must not run a subclass's methods.
        if _is_text(name) and approve_name(name) is not None and _caller_is_listed():
            return cls(name, _key=_KEY)
        return _refuse(site, "SafeName needs an approved name from a listed function")


class SafePath(_Minted):
    """A local path for display, minted by a listed function. Never mint a path read from data."""

    __slots__ = ()

    @classmethod
    def local_display(cls, path: str | os.PathLike[str]) -> SafePath | _Withheld:
        site = _caller_site()
        text = local_display_text(path)
        if text is not None and _caller_is_listed():
            return cls(text, _key=_KEY)
        return _refuse(site, "SafePath needs a local path from a listed function")


class SafeCount(_Minted):
    """A small count, minted by a listed function.

    The gate checks the caller, not the value: a listed function could pass a number read from
    data, so the list stays short and reviewed. The range cap keeps a count from carrying a long
    digit string such as an id.
    """

    __slots__ = ()

    @classmethod
    def item_count(cls, n: int) -> SafeCount | _Withheld:
        site = _caller_site()
        # ``type(n) is int`` rejects bool and subclasses, whose methods must not run here.
        if type(n) is int and 0 <= n <= _MAX_COUNT and _caller_is_listed():
            return cls(str(n), _key=_KEY)
        return _refuse(site, "SafeCount needs a small int from a listed function")

    @classmethod
    def memory_fit_counts(
        cls, record: object
    ) -> tuple[SafeCount, SafeCount, SafeCount] | _Withheld | None:
        """The lower bound, budget and host limit of a memory verdict, as three byte slots.

        A listed function only. The record is read by the extractor ``safe_output`` installs, which
        accepts the registered sequential refusal and fit notice and nothing else and owns the count
        validation; ``None`` for a record it rejects, ``RuntimeError`` when none is
        installed. This entry takes no raw number and no caller-chosen key.
        """
        site = _caller_site()
        if not _caller_is_listed():
            return _refuse(site, "SafeCount needs a listed function for memory counts")
        extractor = _memory_fit_extractor
        if extractor is None:
            raise RuntimeError(_MEMORY_FIT_NOT_INSTALLED)
        values = extractor(record)
        if values is None:
            return None
        lower_bound, budget, host_limit = values
        return (
            cls(str(lower_bound), _key=_KEY),
            cls(str(budget), _key=_KEY),
            cls(str(host_limit), _key=_KEY),
        )


# Reads the three byte figures out of a reason record. The leaf cannot import the registry, so the
# adapter layer (`safe_output._memory_fit`) installs the one extractor that knows the reason
# identities, the count keys and the record type. Only that module may install it.
_MEMORY_FIT_INSTALLER: Final = "decoy_engine.safe_output._memory_fit"
_MEMORY_FIT_NOT_INSTALLED: Final = "the memory-fit extractor is not installed"
_memory_fit_extractor: Callable[[object], tuple[int, int, int] | None] | None = None


def install_memory_fit_extractor(
    extractor: Callable[[object], tuple[int, int, int] | None],
) -> None:
    """Called once by ``safe_output._memory_fit`` at import; any other caller is refused."""
    global _memory_fit_extractor
    frame = _caller_frame()
    try:
        module = None if frame is None else frame.f_globals.get("__name__")
    finally:
        del frame
    if module != _MEMORY_FIT_INSTALLER:
        raise ValueError("the memory-fit extractor can be installed only by safe_output")
    _memory_fit_extractor = extractor


class SafeText(_Minted):
    """Text proven to be a source literal. Build it with ``const`` or ``literal_template``."""

    __slots__ = ()

    def clipped(self, limit: int) -> SafeText | _Withheld:
        """The same text if it fits, else its first ``limit`` characters plus ``...``.

        Cutting safe text leaves safe text, so there is no caller gate.
        """
        site = _caller_site()
        if type(limit) is not int or limit < 1:
            return _refuse(site, "clipped needs an int limit of 1 or more")
        text = self._text
        if len(text) <= limit:
            return self
        return type(self)(text[:limit] + _ELLIPSIS, _key=_KEY)

    @classmethod
    def const(cls, text: LiteralString) -> SafeText | _Withheld:
        site = _caller_site()
        if not _is_text(text):
            return _refuse(site)
        return cls(text, _key=_KEY)

    @classmethod
    def from_closed_source(cls, text: str) -> SafeText | _Withheld:
        """Text looked up by one of the two functions in ``_closed.CLOSED_SOURCES``.

        Any other caller is refused, and so is text that is not an exact printable ``str`` of 1 to
        512 characters. The caller check compares code objects, like the mint gate.
        """
        site = _caller_site()
        # The exact-str test comes first: a subclass's __len__ must not run here.
        if (
            _is_text(text)
            and 1 <= len(text) <= _MAX_CLOSED_TEXT
            and text.isprintable()
            and _caller_is_closed_source()
        ):
            return cls(text, _key=_KEY)
        return _refuse(site, "SafeText needs text from a closed source")

    @classmethod
    def literal_template(
        cls,
        fmt: LiteralString,
        *,
        names: Mapping[str, Any] | None = None,
        paths: Mapping[str, Any] | None = None,
        texts: Mapping[str, Any] | None = None,
        counts: Mapping[str, Any] | None = None,
    ) -> SafeText | _Withheld:
        """A literal format string. A slot takes a ``SafeName`` from ``names``, a ``SafePath``
        from ``paths``, an exact ``SafeText`` from ``texts`` or a ``SafeCount`` from ``counts``;
        any other value, or an unknown slot, is withheld."""
        site = _caller_site()
        if not _is_text(fmt):
            return _refuse(site)
        try:
            parts: list[tuple[str, str | None, str | None, str | None]] | None = list(
                string.Formatter().parse(fmt)
            )
        except ValueError:
            parts = None
        # A conversion, a format spec or an unnamed, dotted or indexed field is not a plain slot.
        if parts is None or any(
            field is not None and not (field.isidentifier() and not spec and conv is None)
            for _lit, field, spec, conv in parts
        ):
            return _refuse(site)  # refuse outside the handler so the parser error is not chained
        out: list[str] = []
        for literal, field, _spec, _conv in parts:
            out.append(literal or "")
            if field is not None:
                out.append(_slot_text(field, names, paths, texts, counts, site))
        return cls("".join(out), _key=_KEY)


def _slot_text(
    field: str,
    names: Mapping[str, Any] | None,
    paths: Mapping[str, Any] | None,
    texts: Mapping[str, Any] | None,
    counts: Mapping[str, Any] | None,
    site: _Site,
) -> str:
    """The text of one slot, or the marker (strict: a refusal) when it holds no minted value."""
    hits = [
        (mapping, wanted)
        for mapping, wanted in (
            (names, SafeName),
            (paths, SafePath),
            (texts, SafeText),
            (counts, SafeCount),
        )
        if mapping is not None and field in mapping
    ]
    if len(hits) == 1:  # a slot named in both mappings is ambiguous and withheld
        mapping, wanted = hits[0]
        # One read: a mapping may return a different value on a second lookup.
        value = mapping[field]
        if type(value) is wanted:
            return str(value)
    _refuse(site, "SafeText slot needs a minted value")
    return _SLOT_WITHHELD


def register_mint_callers(keys: Iterable[str]) -> None:
    """Called once by the CLI registrar module at import. See ``_mint.register``."""
    frame = _caller_frame()
    try:
        module = None if frame is None else frame.f_globals.get("__name__")
    finally:
        del frame
    _mint.register(keys, module)
