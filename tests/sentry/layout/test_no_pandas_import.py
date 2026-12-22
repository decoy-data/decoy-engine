"""Sentry: no new pandas import or pandas conversion lands in ``src/`` (1.x NO-INFER-SENTRY).

Pandas is being removed from the run path. This guard freezes today's use so it can only shrink.
The scan reads every module under ``src/decoy_engine`` and counts, per enclosing function:

- ``import pandas``, ``from pandas ...`` at any indent and under ``TYPE_CHECKING``;
- ``importlib.import_module("pandas")`` and ``__import__("pandas")``;
- ``.to_pandas`` and ``.from_pandas`` (``Table.to_pandas()``, ``Schema.from_pandas(frame)``).

``tests/sentry/baselines/pandas-imports.json`` is the only allowlist. Each entry is
``path::function::operation`` (``None`` for module level) with its occurrence ``max``. A new site,
an added occurrence in a listed function and a stale entry or count are all red. Shrink the
baseline in the same diff that removes a use.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry._allowlist import load_allowlist
from tests.sentry.layout._no_infer_scan import pandas_tree, verdict

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
PACKAGE = "decoy_engine"


def baseline() -> dict[str, int]:
    return {k: e["max"] for k, e in load_allowlist("pandas-imports").items()}


def test_pandas_use_matches_the_baseline() -> None:
    assert verdict(pandas_tree(SRC, PACKAGE), baseline()) == []


# --- meta-tests: the guard sees seeded violations --------------------------------------------

FILE = "pkg/mod.py"
SITE = f"{FILE}::run::"


def _seed(tmp_path: Path, source: str) -> dict[str, int]:
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / FILE).write_text(source, encoding="utf-8")
    return pandas_tree(tmp_path, "pkg")


BASE = {SITE + "import pandas": 1}
LISTED = "def run():\n    import pandas\n"


def test_the_listed_import_alone_is_green(tmp_path: Path) -> None:
    assert verdict(_seed(tmp_path, LISTED), BASE) == []


def test_a_new_pandas_import_in_a_new_function_is_red(tmp_path: Path) -> None:
    seeded = _seed(tmp_path, LISTED + "def other():\n    import pandas as pd\n")
    assert verdict(seeded, BASE) == [f"new site: {FILE}::other::import pandas x1"]


def test_an_added_occurrence_in_a_listed_function_is_red(tmp_path: Path) -> None:
    seeded = _seed(tmp_path, "def run():\n    import pandas\n    import pandas as pd\n")
    assert verdict(seeded, BASE) == [f"added occurrence: {SITE}import pandas 2 > 1"]


def test_a_stale_entry_is_red(tmp_path: Path) -> None:
    assert verdict(_seed(tmp_path, "def run():\n    pass\n"), BASE) == [
        f"stale entry, delete it: {SITE}import pandas"
    ]


def test_a_stale_count_is_red(tmp_path: Path) -> None:
    assert verdict(_seed(tmp_path, LISTED), {SITE + "import pandas": 2}) == [
        f"stale count, lower max to 1: {SITE}import pandas (max 2)"
    ]


def test_every_import_spelling_is_counted(tmp_path: Path) -> None:
    source = (
        "from __future__ import annotations\n"
        "import importlib\n"
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    import pandas as pd\n"
        "    from pandas.api.types import is_numeric_dtype\n"
        "def f(table):\n"
        "    if table:\n"
        "        while True:\n"
        "            import pandas\n"
        "    importlib.import_module('pandas')\n"
        "    __import__('pandas')\n"
        "    return table.to_pandas()\n"
    )
    assert _seed(tmp_path, source) == {
        f"{FILE}::None::import pandas": 1,
        f"{FILE}::None::from pandas.api.types": 1,
        f"{FILE}::f::import pandas": 1,
        f"{FILE}::f::import_module(pandas)": 2,
        f"{FILE}::f::.to_pandas": 1,
    }


def test_conversions_are_counted_in_methods_and_nested_functions(tmp_path: Path) -> None:
    source = (
        "import pyarrow as pa\n"
        "class C:\n"
        "    def m(self, frame):\n"
        "        def inner():\n"
        "            return pa.Schema.from_pandas(frame)\n"
        "        return pa.Table.from_pandas(frame)\n"
    )
    assert _seed(tmp_path, source) == {
        f"{FILE}::C.m.inner::.from_pandas": 1,
        f"{FILE}::C.m::.from_pandas": 1,
    }


def test_a_non_pandas_import_is_not_counted(tmp_path: Path) -> None:
    assert not _seed(tmp_path, "import pyarrow\nimport pandas_like\nfrom numpy import array\n")
