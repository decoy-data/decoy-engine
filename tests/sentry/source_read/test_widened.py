"""Sentry W1: no operation that fails on a widened date or time in a read-only consumer.

A widened `date32` past year 9999 is a `datetime64[ms]` column. `.date()`, `strftime`, a cast to
nanoseconds and the like raise on it, and the error text quotes the date. The scanner is
`_widened_scan.py`; allowed hits are the `[[widened]]` rows of `allowlist.toml`, exact and
only ever lower.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.sentry.source_read import _scan as scan
from tests.sentry.source_read import _widened_scan as w1

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

HERE = Path(__file__).resolve().parent


def allowed() -> dict[scan.Key, int]:
    rows = tomllib.loads((HERE / "allowlist.toml").read_text(encoding="utf-8"))["widened"]
    assert all(len(r["reason"]) >= 20 for r in rows)
    return {(r["file"], r["scope"], r["kind"]): r["count"] for r in rows}


def problems(sources: dict[str, str]) -> list[str]:
    live, ok = w1.counts(sources), allowed()
    out = [f"unlisted {scan.key_text(k)} x{n}" for k, n in sorted(live.items()) if k not in ok]
    out += [f"{scan.key_text(k)}: {live[k]} != {n}" for k, n in sorted(ok.items()) if live[k] != n]
    return out


@pytest.fixture(scope="module")
def tree() -> dict[str, str]:
    return scan.read_sources()


def test_the_tree_is_clean(tree: dict[str, str]) -> None:
    assert problems(tree) == []


SPELLINGS = {
    "date call": "def f(s):\n    return s.iloc[0].date()\n",
    "to_pydatetime": "def f(s):\n    return s.iloc[0].to_pydatetime()\n",
    "dt.date": "def f(s):\n    return s.dt.date\n",
    "dt.to_pydatetime": "def f(s):\n    return s.dt.to_pydatetime()\n",
    "strftime": "def f(s):\n    return s.iloc[0].strftime('%Y')\n",
    "dt.strftime": "def f(s):\n    return s.dt.strftime('%Y')\n",
    "tz_localize": "def f(s):\n    return s.tz_localize('UTC')\n",
    "tz_convert": "def f(s):\n    return s.tz_convert('UTC')\n",
    "pd.cut": "import pandas as pd\n\n\ndef f(s):\n    return pd.cut(s, 3)\n",
    "pd.date_range": "import pandas as pd\n\n\ndef f():\n    return pd.date_range('2020', periods=2)\n",
    "ns cast": "def f(s):\n    return s.astype('datetime64[ns]')\n",
    "M8 cast": "def f(s):\n    return s.astype('M8[ns]')\n",
    "timedelta ns cast": "def f(s):\n    return s.astype('timedelta64[ns]')\n",
    "as_unit": "def f(s):\n    return s.dt.as_unit('ns')\n",
    "to_datetime unit": "import pandas as pd\n\n\ndef f(s):\n    return pd.to_datetime(s, unit='s')\n",
}


@pytest.mark.parametrize("name", sorted(SPELLINGS))
def test_each_spelling_in_each_scope_is_red(tree: dict[str, str], name: str) -> None:
    for where in (
        "profile/_seed.py",
        "profiling/_seed.py",
        "quality/_seed.py",
        "verification/_seed.py",
        "execution/pipeline/post_scan/_seed.py",
        "detection/_seed.py",
        "walks/_seed.py",
        "generation/_fidelity_gate.py",
    ):
        found = problems({**tree, where: SPELLINGS[name]})
        assert any(p.startswith(f"unlisted {where}::") for p in found), (name, where)


def test_to_datetime_unit_with_coerce_is_not_a_hit(tree: dict[str, str]) -> None:
    ok = "import pandas as pd\n\n\ndef f(s):\n    return pd.to_datetime(s, unit='s', errors='coerce')\n"
    assert problems({**tree, "profile/_seed.py": ok}) == []


def test_a_docstring_naming_a_cast_is_not_a_hit(tree: dict[str, str]) -> None:
    assert problems({**tree, "profile/_seed.py": '"""A datetime64[ns] note."""\n'}) == []


def test_a_new_function_in_the_choke_point_module_is_red(tree: dict[str, str]) -> None:
    text = tree[scan.CHOKE_POINT] + "\n\ndef sneaky(s):\n    return s.dt.strftime('%Y')\n"
    assert problems({**tree, scan.CHOKE_POINT: text}) == [
        f"unlisted {scan.CHOKE_POINT}::sneaky::dt.strftime x1"
    ]


def test_a_conversion_name_in_the_other_choke_module_is_not_exempt(tree: dict[str, str]) -> None:
    seed = "\n\ndef arrow_to_series(s):\n    return s.dt.strftime('%Y')\n"
    module = w1.WIDENING_MODULE
    found = problems({**tree, module: tree[module] + seed})
    assert found == [f"unlisted {module}::arrow_to_series::dt.strftime x1"]


def test_a_second_hit_at_an_allowed_site_is_red(tree: dict[str, str]) -> None:
    path = "profiling/_distributions.py"
    text = tree[path].replace("binned = pd.cut(", "binned = pd.cut(series, 2) or pd.cut(", 1)
    assert text != tree[path]
    assert problems({**tree, path: text}) != []
