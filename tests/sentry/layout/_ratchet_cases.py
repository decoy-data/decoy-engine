"""Cases shared by both repos' ratchet meta-tests.

``MAX_VALUE_CASES``: ``(name, base max, head max, red)``; ``None`` means the entry carries no
``max``. ``REGISTRY_PATH_CASES``: ``(name, registry baseline path, safe)``; a safe path is a plain
relative path with at least one component below ``tests/sentry/baselines``. ``MOVE_CASES``:
one lost key and one grown key of the same sentry, each ``(file, qualname)`` below the sentry's
root; the checker must call it a move (``moved``) or growth. Both repos parametrize their ratchet
meta-tests from these tables; the file is vendored byte for byte and pinned by
``test_vendored_files.py``.
"""

from __future__ import annotations

MAX_VALUE_CASES: tuple[tuple[str, int | None, int | None, bool], ...] = (
    ("no max on either side", None, None, False),
    ("max added", None, 5, False),
    ("max dropped", 5, None, True),
    ("equal", 5, 5, False),
    ("lower", 5, 4, False),
    ("higher", 5, 6, True),
)

REGISTRY_PATH_CASES: tuple[tuple[str, str, bool], ...] = (
    ("plain file", "tests/sentry/baselines/a.json", True),
    ("nested file", "tests/sentry/baselines/sub/a.json", True),
    ("dotdot out of the directory", "tests/sentry/baselines/../../src/x.json", False),
    ("dotdot that stays inside", "tests/sentry/baselines/sub/../a.json", False),
    ("backslash separator", "tests/sentry/baselines/a\\b.json", False),
    ("absolute path", "/tests/sentry/baselines/a.json", False),
    ("sibling directory with the same prefix", "tests/sentry/baselines-old/a.json", False),
    ("file outside the directory", "docs/example.json", False),
    ("directory itself", "tests/sentry/baselines", False),
    ("trailing slash only", "tests/sentry/baselines/", False),
    ("dot segment", "tests/sentry/baselines/./a.json", False),
    ("doubled slash", "tests/sentry/baselines//a.json", False),
    ("empty", "", False),
)

_F = "def f(x):\n    return x + 1\n"
_DOC = 'def f(x):\n    """Add one.\n\n{pad}Second line.\n    """\n    return x + 1\n'
_OLD, _NEW, _M = ("p/old.py", "f"), ("p/new.py", "f"), ("p/m.py", "f")
_GONE: dict[str, str | None] = {"p/old.py": None}

# (name, base files, head files (None = deleted), old site, new site, base extras, head extras, moved)
MoveCase = tuple[
    str,
    dict[str, str],
    dict[str, str | None],
    tuple[str, str],
    tuple[str, str],
    dict[str, object],
    dict[str, object],
    bool,
]
MOVE_CASES: tuple[MoveCase, ...] = (
    ("def moved to a new file", {_OLD[0]: _F}, _GONE | {_NEW[0]: _F}, _OLD, _NEW, {}, {}, True),
    (
        "qualname renamed in place",
        {_M[0]: _F},
        {_M[0]: _F.replace("def f", "def g")},
        _M,
        (_M[0], "g"),
        {},
        {},
        True,
    ),
    ("max raised", {_OLD[0]: _F}, _GONE | {_NEW[0]: _F}, _OLD, _NEW, {"max": 3}, {"max": 4}, False),
    ("max lowered", {_OLD[0]: _F}, _GONE | {_NEW[0]: _F}, _OLD, _NEW, {"max": 3}, {"max": 2}, True),
    ("max dropped", {_OLD[0]: _F}, _GONE | {_NEW[0]: _F}, _OLD, _NEW, {"max": 3}, {}, False),
    (
        "min lowered",
        {_OLD[0]: _F},
        _GONE | {_NEW[0]: _F},
        _OLD,
        _NEW,
        {"min": 2},
        {"min": 1},
        False,
    ),
    ("min raised", {_OLD[0]: _F}, _GONE | {_NEW[0]: _F}, _OLD, _NEW, {"min": 2}, {"min": 3}, True),
    (
        "category changed",
        {_OLD[0]: _F},
        _GONE | {_NEW[0]: _F},
        _OLD,
        _NEW,
        {"category": "a"},
        {"category": "b"},
        False,
    ),
    (
        "old site still present",
        {_OLD[0]: _F},
        {_OLD[0]: _F, _NEW[0]: _F},
        _OLD,
        _NEW,
        {},
        {},
        False,
    ),
    (
        "unrelated site of the same name",
        {_OLD[0]: _F},
        _GONE | {_NEW[0]: "def f(x):\n    return x * 2\n"},
        _OLD,
        _NEW,
        {},
        {},
        False,
    ),
    (
        "file and qualname both change",
        {_OLD[0]: _F},
        _GONE | {_NEW[0]: _F.replace("def f", "def g")},
        _OLD,
        (_NEW[0], "g"),
        {},
        {},
        False,
    ),
    (
        "docstring differs only in indentation",
        {_OLD[0]: _DOC.format(pad="    ")},
        _GONE | {_NEW[0]: _DOC.format(pad="        ")},
        _OLD,
        _NEW,
        {},
        {},
        True,
    ),
    (
        "docstring text changed",
        {_OLD[0]: _DOC.format(pad="    ")},
        _GONE | {_NEW[0]: _DOC.format(pad="    ").replace("Second", "Other")},
        _OLD,
        _NEW,
        {},
        {},
        False,
    ),
    (
        "ordinary string literal changed",
        {_OLD[0]: 'def f(x):\n    return "a"\n'},
        _GONE | {_NEW[0]: 'def f(x):\n    return "b"\n'},
        _OLD,
        _NEW,
        {},
        {},
        False,
    ),
)
