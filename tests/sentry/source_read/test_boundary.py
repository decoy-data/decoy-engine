"""Sentry: Arrow tables reach pandas only through `internal/pandas_compat.py`.

A bare `to_pandas` or `pandas.read_*` lets pandas or Arrow raise an error that quotes the cell
(a `date32` past year 9999, a `time64[ns]` with nanoseconds). The one conversion fails coded
instead. Shapes and the scan are in `_scan.py`.

The allowlist (`allowlist.toml`) lists each site main already had, with a reason. Counts are exact:
a new hit, a higher count and a stale entry all fail. The baseline of the same list only shrinks.
The seeds below plant each spelling and the two real-caller regressions and show the guard goes red.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pytest

from tests.sentry.source_read import _scan as scan

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

HERE = Path(__file__).resolve().parent


def allowlist() -> dict[scan.Key, int]:
    rows = tomllib.loads((HERE / "allowlist.toml").read_text(encoding="utf-8"))["allow"]
    out: dict[scan.Key, int] = {}
    for row in rows:
        assert len(row["reason"]) >= 20, f"{row['file']}::{row['scope']} needs a reason"
        key = (row["file"], row["scope"], row["kind"])
        assert key not in out, f"{key} listed twice"
        out[key] = row["count"]
    return out


def problems(sources: dict[str, str], allowed: dict[scan.Key, int] | None = None) -> list[str]:
    """Hits outside the allowlist, counts above it, and entries with no remaining hit."""
    allowed = allowlist() if allowed is None else allowed
    live = scan.counts(sources)
    out = []
    for key, n in sorted(live.items()):
        if key not in allowed:
            out.append(f"unlisted {scan.key_text(key)} x{n}")
        elif n > allowed[key]:
            out.append(f"above its count {scan.key_text(key)}: {n} > {allowed[key]}")
    out += [f"stale {scan.key_text(k)}" for k in sorted(allowed) if k not in live]
    out += [
        f"below its count {scan.key_text(k)}: {live[k]} < {n}"
        for k, n in sorted(allowed.items())
        if k in live and live[k] < n
    ]
    return out


@pytest.fixture(scope="module")
def tree() -> dict[str, str]:
    return scan.read_sources()


def test_the_tree_is_clean(tree: dict[str, str]) -> None:
    assert problems(tree) == []


def test_walk_matches_the_allowlist_total(tree: dict[str, str]) -> None:
    """The walk finds exactly the listed sites, so a removed scan shape shows as a count drop."""
    assert sum(scan.counts(tree).values()) == sum(allowlist().values())


# Each seed is one new module that spells one bare read. Every one must turn the guard red.
SEEDS = {
    "aliased module import": "import pandas as pdx\n\n\ndef f(b):\n    return pdx.read_parquet(b)\n",
    "plain module import": "import pandas\n\n\ndef f(b):\n    return pandas.read_parquet(b)\n",
    "from import with alias": "from pandas import read_parquet as rp\n\n\ndef f(b):\n    return rp(b)\n",
    "from import of a submodule": (
        "from pandas import io\n\n\ndef f(b):\n    return io.parquet.read_parquet(b)\n"
    ),
    "from import of a deep module": (
        "from pandas.io.parquet import read_parquet\n\n\ndef f(b):\n    return read_parquet(b)\n"
    ),
    "reference passed as a keyword value": (
        "import pandas as pd\n\n\ndef f(run):\n    return run(reader=pd.read_parquet)\n"
    ),
    "adapter read from a new module": (
        "from decoy_engine.fileaccess.adapters import pandas as pandas_adapter\n\n\n"
        "def f(h):\n    return pandas_adapter.read_parquet(h)\n"
    ),
    "adapter read by fully qualified name": (
        "import decoy_engine.fileaccess.adapters.pandas\n\n\n"
        "def f(h):\n    return decoy_engine.fileaccess.adapters.pandas.read_parquet(h)\n"
    ),
    "adapter read through a package alias": (
        "import decoy_engine.fileaccess.adapters as ad\n\n\n"
        "def f(h):\n    return ad.pandas.read_parquet(h)\n"
    ),
    "adapter read imported by name": (
        "from decoy_engine.fileaccess.adapters.pandas import read_csv\n\n\ndef f(h):\n    return read_csv(h)\n"
    ),
    "pandas name re-imported from a module that binds it": (
        "from ._cloud_readers import pd\n\n\ndef f(b):\n    return pd.read_parquet(b)\n"
    ),
    "other pandas reader": "import pandas as pd\n\n\ndef f(b):\n    return pd.read_feather(b)\n",
    "unbound to_pandas": "import pyarrow as pa\n\n\ndef f(t):\n    return pa.Table.to_pandas(t)\n",
    "to_pandas with a types mapper": "def f(t, m):\n    return t.to_pandas(types_mapper=m)\n",
    "to_pandas on a column": "def f(t):\n    return t.column(0).to_pandas()\n",
    "to_pandas method passed along": "def f(t, run):\n    return run(t.to_pandas)\n",
    "relative import of a private helper": (
        "from ..internal.pandas_compat import _first_failing_column\n\n\ndef f(t):\n    return _first_failing_column(t, None)\n"
    ),
    "absolute import of a private helper": (
        "from decoy_engine.internal.pandas_compat import _fail\n"
    ),
    "private helper by module alias": (
        "from decoy_engine.internal import pandas_compat as pc\n\n\ndef f(t):\n    return pc._classify(t)\n"
    ),
}


@pytest.mark.parametrize("name", sorted(SEEDS))
def test_each_seed_turns_the_guard_red(tree: dict[str, str], name: str) -> None:
    where = "profile/_seed_scratch.py"
    found = problems({**tree, where: SEEDS[name]})
    assert found, name
    assert all(p.startswith(f"unlisted {where}::") for p in found), found


def test_seeds_raise_the_walk_count_by_one_each(tree: dict[str, str]) -> None:
    base = sum(scan.counts(tree).values())
    for name in (
        "aliased module import",
        "unbound to_pandas",
        "absolute import of a private helper",
    ):
        seeded = {**tree, "execution/_seed_scratch.py": SEEDS[name]}
        assert sum(scan.counts(seeded).values()) == base + 1, name


def test_a_public_helper_import_is_not_a_hit(tree: dict[str, str]) -> None:
    ok = "from decoy_engine.internal.pandas_compat import arrow_to_frame\n"
    assert problems({**tree, "execution/_seed_scratch.py": ok}) == []
    assert (
        problems(
            {**tree, "execution/_seed_scratch.py": "import pandas as pd\nx = pd.DataFrame()\n"}
        )
        == []
    )


def test_a_new_adapter_caller_is_red_and_keyed_by_reader(tree: dict[str, str]) -> None:
    """`pandas_adapter.read_csv` is the guarded wrapper, but a caller outside the list is new."""
    text = "from decoy_engine.fileaccess.adapters import pandas as pandas_adapter\n\n\ndef f(h):\n    return pandas_adapter.read_csv(h)\n"
    assert problems({**tree, "execution/_seed_scratch.py": text}) == [
        "unlisted execution/_seed_scratch.py::f::adapter_read:read_csv x1"
    ]


def test_a_two_step_pandas_reimport_is_red(tree: dict[str, str]) -> None:
    """`pd` flows from `_cloud_readers` through a middle module; the read is still bare pandas."""
    middle = "from ._cloud_readers import pd\n"
    text = "from ._seed_middle import pd\n\n\ndef f(b):\n    return pd.read_parquet(b)\n"
    seeded = {**tree, "profile/_seed_middle.py": middle, "profile/_seed_scratch.py": text}
    assert problems(seeded) == ["unlisted profile/_seed_scratch.py::f::pandas_read:read_parquet x1"]


def test_swapping_the_reader_at_an_allowed_site_is_red(tree: dict[str, str]) -> None:
    """The CSV sample site may call `read_csv`; `read_parquet` there is a different key."""
    path = "profile/_cloud_readers.py"
    text = tree[path]
    start = text.index("def _csv_sample_from_window")
    at = text.index("pd.read_csv", start)
    seeded = {**tree, path: text[:at] + "pd.read_parquet" + text[at + len("pd.read_csv") :]}
    assert problems(seeded) == [
        f"unlisted {path}::_csv_sample_from_window::pandas_read:read_parquet x1",
        f"stale {path}::_csv_sample_from_window::pandas_read:read_csv",
    ]


def test_a_new_function_in_the_choke_point_module_is_red(tree: dict[str, str]) -> None:
    text = tree[scan.CHOKE_POINT] + "\n\ndef sneaky(table):\n    return table.to_pandas()\n"
    found = problems({**tree, scan.CHOKE_POINT: text})
    assert found == [f"unlisted {scan.CHOKE_POINT}::sneaky::to_pandas x1"]


def test_a_second_hit_in_an_allowed_function_is_red(tree: dict[str, str]) -> None:
    path = "profile/_fixed_width_reader.py"
    text = tree[path].replace(
        "        .to_pandas(types_mapper=lambda t: text if t == pa.string() else None)\n",
        "        .to_pandas(types_mapper=lambda t: text if t == pa.string() else None)\n"
        "        .to_pandas()\n",
        1,
    )
    assert text != tree[path]
    assert any(p.startswith("above its count") for p in problems({**tree, path: text}))


def test_a_raised_count_in_the_allowlist_does_not_hide_a_missing_site(tree: dict[str, str]) -> None:
    allowed = allowlist()
    key = ("profile/_fixed_width_reader.py", "_empty_frame", "to_pandas")
    allowed[key] = 2
    assert any(p.startswith("below its count") for p in problems(tree, allowed))


def test_a_removed_allowlisted_site_is_stale(tree: dict[str, str]) -> None:
    path = "fileaccess/adapters/pandas.py"
    text = tree[path].replace("pd.read_csv", "None", 1)
    assert text != tree[path]
    assert problems({**tree, path: text}) == [
        "stale fileaccess/adapters/pandas.py::read_csv::pandas_read:read_csv"
    ]


def test_an_entry_for_a_file_that_is_gone_is_stale(tree: dict[str, str]) -> None:
    rest = {k: v for k, v in tree.items() if k != "profile/_fixed_width_reader.py"}
    assert any(p.startswith("stale profile/_fixed_width_reader.py") for p in problems(rest))


def regress(tree: dict[str, str], path: str, old: str, new: str) -> dict[str, str]:
    assert tree[path].count(old) == 1, f"{path} no longer holds the line this seed replaces"
    return {**tree, path: tree[path].replace(old, new)}


def test_restoring_to_pandas_in_walk_one_table_is_red(tree: dict[str, str]) -> None:
    seeded = regress(
        tree,
        "execution/_chunked_profile.py",
        "arrow_to_frame(table, on_unrepresentable=source_column_unrepresentable(table_name)),\n        table_name=table_name,",
        "table.to_pandas(),\n        table_name=table_name,",
    )
    assert problems(seeded) == [
        "unlisted execution/_chunked_profile.py::walk_one_table::to_pandas x1"
    ]


@pytest.mark.parametrize("cls", ["S3ParquetSource", "GcsParquetSource"])
def test_restoring_read_parquet_in_a_cloud_to_frame_is_red(tree: dict[str, str], cls: str) -> None:
    """The whole-object read used to be `pd.read_parquet(io.BytesIO(data))` in each `to_frame`."""
    path = "profile/_cloud_readers.py"
    text = tree[path]
    start = text.index(f"class {cls}")
    at = text.index("    def to_frame(self) -> pd.DataFrame:\n", start)
    end = text.index("\n\n\n", at) if "\n\n\n" in text[at:] else len(text)
    body = (
        "    def to_frame(self) -> pd.DataFrame:\n        return pd.read_parquet(io.BytesIO(b''))\n"
    )
    seeded = {**tree, path: text[:at] + body + text[end:]}
    assert problems(seeded) == [f"unlisted {path}::{cls}.to_frame::pandas_read:read_parquet x1"]


def test_every_routed_file_is_free_of_bare_reads(tree: dict[str, str]) -> None:
    """Routing cell: a file that calls the conversion has no hit of its own, and a bare read
    restored beside the call turns the guard red."""
    names = (
        "arrow_to_frame",
        "arrow_to_series",
        "arrow_to_frame_pair",
        "table_to_pandas_exact_ints",
    )
    routed = sorted(
        rel
        for rel, text in tree.items()
        if rel != scan.CHOKE_POINT and any(f"{n}(" in text or f"{n}," in text for n in names)
    )
    assert len(routed) >= 10, "the routed-site inventory shrank; re-measure it"
    allowed = allowlist()
    own = Counter(key[0] for key in scan.counts(tree) if key[0] in routed and key not in allowed)
    assert dict(own) == {}, "a routed file still holds a bare read outside the allowlist"
    for rel in routed:
        seeded = {**tree, rel: tree[rel] + "\n\ndef _restored(t):\n    return t.to_pandas()\n"}
        assert problems(seeded) == [f"unlisted {rel}::_restored::to_pandas x1"], rel


def test_a_provider_change_reaches_an_unchanged_consumer_with_warm_caches() -> None:
    # The scan caches per (path, text). Only the provider changes here, so the consumer's hits
    # must follow the provider's pandas binding in both directions on a warm cache.
    sources = {
        "middle.py": "from .provider import pd as frame",
        "consumer.py": "from .middle import frame\nframe.read_csv('x')",
    }
    hit = (2, ("consumer.py", "<module>", "pandas_read:read_csv"))
    for provider, expected in [
        ("pd = None", []),
        ("import pandas as pd", [hit]),
        ("pd = None", []),
    ]:
        assert scan.hits({**sources, "provider.py": provider}) == expected
