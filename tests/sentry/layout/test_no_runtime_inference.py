"""Sentry: no new run-time type inference lands outside the setup-time paths (1.x NO-INFER-SENTRY).

A column type is declared, never guessed from cells. This guard freezes the calls that guess, so
the count can only shrink. It scans all of ``src/`` except ``SETUP_TIME`` (deny by default: a new
package is scanned) and counts, per enclosing function:

- ``to_numeric``, ``infer_dtype``, ``guess_datetime_format``, ``infer_objects``,
  ``convert_dtypes`` and ``csv.Sniffer``;
- ``to_datetime`` without a ``format=`` keyword, and any call with ``format="mixed"`` or
  ``"ISO8601"``;
- ``read_csv`` without ``dtype=`` or ``column_types=``;
- ``pyarrow.array`` without a type, ``Array.from_pandas`` without ``type``, ``Table.from_pandas``
  without a schema, and every ``Schema.from_pandas`` (a schema built from a frame is inference);
- any of those names passed as a value (``frame.apply(pd.to_numeric)``), as ``<name>:by-reference``;
- a call to, or reference to, a ``SETUP_TIME`` function that holds a counted site, as
  ``via:<module.qualname>`` (one hop, exact resolved identity). Run-time code cannot borrow a
  setup-time sampler through a helper; a configured detector verdict is not a sniffer call and
  is not counted.

An explicit ``None`` counts as missing, and so does an argument hidden behind ``*args``.
``tests/sentry/baselines/runtime-inference.json`` is the only allowlist: ``path::function::call``
(``None`` for module level) with the occurrence ``max``. A new site, an added occurrence in a
listed function and a stale entry or count are red.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry._allowlist import load_allowlist
from tests.sentry.layout._no_infer_scan import (
    inference_sites,
    inference_tree,
    skipped_forwarders,
    verdict,
)

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"

# Setup-time code: scan, profile and detect tooling that reads cells to propose a config for a
# person to review. Run-time packages are everything else.
SETUP_TIME: tuple[str, ...] = (
    "decoy_engine/profile/",
    "decoy_engine/profiling/",
    "decoy_engine/detection/",
    "decoy_engine/data_discovery.py",
)

SITE = "decoy_engine/execution/run.py::run::"


def baseline() -> dict[str, int]:
    return {k: e["max"] for k, e in load_allowlist("runtime-inference").items()}


def live_sites() -> dict[str, int]:
    return inference_tree(SRC, SETUP_TIME)


def test_runtime_inference_matches_the_baseline() -> None:
    assert verdict(live_sites(), baseline()) == []


# --- meta-tests: the guard sees seeded violations --------------------------------------------

PRELUDE = "import pandas as pd\nimport pyarrow as pa\nfrom pyarrow import Schema\n"


def _seed(body: str) -> dict[str, int]:
    source = f"{PRELUDE}def run(frame, table):\n    {body}\n"
    return {f"decoy_engine/execution/run.py::{k}": v for k, v in inference_sites(source).items()}


def test_a_new_to_datetime_without_format_is_red() -> None:
    assert verdict(_seed("pd.to_datetime(frame.a)"), {}) == [
        f"new site: {SITE}to_datetime:no-format x1"
    ]


def test_to_datetime_with_a_declared_format_is_green() -> None:
    assert _seed("pd.to_datetime(frame.a, format='%Y-%m-%d')") == {}


def test_a_mixed_or_iso8601_format_is_red() -> None:
    assert _seed("pd.to_datetime(frame.a, format='mixed')") == {
        SITE + "to_datetime:no-format": 1,
        SITE + "format=mixed": 1,
    }
    assert _seed("other(frame.a, format='ISO8601')") == {SITE + "format=mixed": 1}


def test_dtype_none_is_red_and_a_declared_dtype_is_green() -> None:
    assert _seed("pd.read_csv(path, dtype=None)") == {SITE + "read_csv:no-dtype": 1}
    assert _seed("pd.read_csv(path)") == {SITE + "read_csv:no-dtype": 1}
    assert _seed("pd.read_csv(path, dtype=str)") == {}
    assert _seed("pd.read_csv(path, column_types=types)") == {}


def test_an_identical_second_call_in_a_listed_function_is_red() -> None:
    baseline = {SITE + "to_datetime:no-format": 1}
    one = _seed("pd.to_datetime(frame.a)")
    two = _seed("pd.to_datetime(frame.a); pd.to_datetime(frame.b)")
    assert verdict(one, baseline) == []
    assert verdict(two, baseline) == [f"added occurrence: {SITE}to_datetime:no-format 2 > 1"]


def test_a_stale_entry_and_a_stale_count_are_red() -> None:
    baseline = {SITE + "to_datetime:no-format": 2}
    assert verdict(_seed("pass"), baseline) == [
        f"stale entry, delete it: {SITE}to_datetime:no-format"
    ]
    assert verdict(_seed("pd.to_datetime(frame.a)"), baseline) == [
        f"stale count, lower max to 1: {SITE}to_datetime:no-format (max 2)"
    ]


def test_a_schema_built_from_a_frame_is_inference_without_a_table_conversion() -> None:
    for spelling in ("pa.Schema.from_pandas(frame)", "Schema.from_pandas(frame)"):
        assert _seed(spelling) == {SITE + "Schema.from_pandas": 1}


def test_an_alias_of_the_schema_class_is_still_seen() -> None:
    source = "from pyarrow import Schema as S\ndef run(f):\n    return S.from_pandas(f)\n"
    assert dict(inference_sites(source)) == {"run::Schema.from_pandas": 1}
    rebound = "import pyarrow as pa\nS = pa.Schema\ndef run(f):\n    return S.from_pandas(f)\n"
    assert dict(inference_sites(rebound)) == {"run::Schema.from_pandas": 1}


def test_an_untyped_table_conversion_is_red_and_a_resolved_schema_is_green() -> None:
    assert _seed("pa.Table.from_pandas(frame)") == {SITE + "Table.from_pandas:no-schema": 1}
    assert _seed("pa.Table.from_pandas(frame, schema=None)") == {
        SITE + "Table.from_pandas:no-schema": 1
    }
    assert _seed("pa.Table.from_pandas(frame, schema=declared)") == {}
    assert _seed("pa.Table.from_pandas(frame, declared)") == {}


def test_pa_array_needs_a_type_keyword_or_a_typed_positional() -> None:
    assert _seed("pa.array(values)") == {SITE + "pyarrow.array:no-type": 1}
    assert _seed("pa.array(values, type=None)") == {SITE + "pyarrow.array:no-type": 1}
    assert _seed("pa.array(values, *rest)") == {SITE + "pyarrow.array:no-type": 1}
    assert _seed("pa.array(values, type=pa.int64())") == {}
    assert _seed("pa.array(values, pa.int64())") == {}
    assert _seed("np.array(values)") == {}


def test_array_from_pandas_takes_its_type_in_third_position() -> None:
    assert _seed("pa.Array.from_pandas(series)") == {SITE + "Array.from_pandas:no-type": 1}
    assert _seed("pa.Array.from_pandas(series, None, pa.int64())") == {}


def test_method_forms_and_sniffers_are_counted() -> None:
    assert _seed("frame.convert_dtypes()") == {SITE + "convert_dtypes": 1}
    assert _seed("frame.a.infer_objects()") == {SITE + "infer_objects": 1}
    assert _seed("pd.to_numeric(frame.a)") == {SITE + "to_numeric": 1}
    assert _seed("pd.api.types.infer_dtype(frame.a)") == {SITE + "infer_dtype": 1}
    assert _seed("pd.tseries.api.guess_datetime_format(x)") == {SITE + "guess_datetime_format": 1}
    assert _seed("csv.Sniffer().sniff(text)") == {SITE + "Sniffer": 1}


def test_a_bare_name_bound_by_an_import_is_counted_but_a_local_def_is_not() -> None:
    imported = "from pandas import to_numeric as n\ndef run(x):\n    return n(x)\n"
    assert dict(inference_sites(imported)) == {"run::to_numeric": 1}
    local = "def to_numeric(x):\n    return x\ndef run(x):\n    return to_numeric(x)\n"
    assert not inference_sites(local)


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


CONVERT = "def f(x):\n    return x.convert_dtypes()\n"


def test_a_new_package_is_scanned_and_the_setup_time_paths_are_not(tmp_path: Path) -> None:
    rels = (
        "decoy_engine/execution/a.py",
        "decoy_engine/brand_new_pkg/b.py",
        "decoy_engine/config/c.py",
        "decoy_engine/profile/d.py",
        "decoy_engine/profiling/e.py",
        "decoy_engine/detection/f.py",
        "decoy_engine/data_discovery.py",
    )
    _tree(tmp_path, dict.fromkeys(rels, CONVERT))
    assert sorted(inference_tree(tmp_path, SETUP_TIME)) == [
        "decoy_engine/brand_new_pkg/b.py::f::convert_dtypes",
        "decoy_engine/config/c.py::f::convert_dtypes",
        "decoy_engine/execution/a.py::f::convert_dtypes",
    ]


def test_module_level_sites_are_keyed_none() -> None:
    assert dict(inference_sites("import pandas as pd\nX = pd.to_numeric(y)\n")) == {
        "None::to_numeric": 1
    }


def test_a_function_passed_as_a_value_is_counted_as_a_reference() -> None:
    assert _seed("frame.apply(pd.to_numeric)") == {SITE + "to_numeric:by-reference": 1}
    assert _seed("list(map(pd.to_datetime, cols))") == {SITE + "to_datetime:by-reference": 1}
    assert _seed("functools.partial(pd.to_datetime, format='%Y')") == {
        SITE + "to_datetime:by-reference": 1
    }
    assert _seed("frame.apply(pa.Table.from_pandas)") == {SITE + "from_pandas:by-reference": 1}


def test_a_reference_through_an_imported_bare_name_is_counted() -> None:
    source = "from pandas import to_numeric as n\ndef run(x):\n    return x.apply(n)\n"
    assert dict(inference_sites(source)) == {"run::to_numeric:by-reference": 1}


def test_a_call_is_not_also_a_reference() -> None:
    assert _seed("pd.to_datetime(frame.a, format='%Y-%m-%d')") == {}
    assert _seed("frame.convert_dtypes()") == {SITE + "convert_dtypes": 1}
    assert _seed("frame.a.b.convert_dtypes().c") == {SITE + "convert_dtypes": 1}


def test_an_assignment_target_named_like_an_inference_call_is_not_a_reference() -> None:
    assert _seed("self.read_csv = None") == {}


SAMPLER = (
    "import csv\n\n\ndef sniff(text):\n    return csv.Sniffer().sniff(text)\n\n\n"
    "def verdict(text):\n    return text\n"
)


def test_a_setup_time_function_that_holds_a_counted_site_is_a_forwarder(tmp_path: Path) -> None:
    _tree(tmp_path, {"decoy_engine/profile/_sample.py": SAMPLER})
    assert skipped_forwarders(tmp_path, SETUP_TIME) == {"decoy_engine.profile._sample.sniff"}


def test_run_routing_and_pre_scan_calls_into_a_setup_sampler_are_red(tmp_path: Path) -> None:
    """The plan's seed: run-time callers reach a setup sniffer by absolute, aliased and relative import."""
    files = {
        "decoy_engine/profile/_sample.py": SAMPLER,
        "decoy_engine/execution/_route.py": (
            "from decoy_engine.profile._sample import sniff\n\n\n"
            "def route(text):\n    return sniff(text)\n"
        ),
        "decoy_engine/execution/_pre_scan.py": (
            "from decoy_engine.profile import _sample\n\n\n"
            "def pre_scan(text):\n    return _sample.sniff(text)\n"
        ),
        "decoy_engine/execution/_rel.py": (
            "from ..profile._sample import sniff as s\n\n\ndef rel(text):\n    return s(text)\n"
        ),
        "decoy_engine/execution/_ref.py": (
            "from decoy_engine.profile._sample import sniff\n\n\n"
            "def ref(rows):\n    return list(map(sniff, rows))\n"
        ),
    }
    live = inference_tree(_tree(tmp_path, files), SETUP_TIME)
    via = "via:decoy_engine.profile._sample.sniff"
    assert live == {
        f"decoy_engine/execution/_route.py::route::{via}": 1,
        f"decoy_engine/execution/_pre_scan.py::pre_scan::{via}": 1,
        f"decoy_engine/execution/_rel.py::rel::{via}": 1,
        f"decoy_engine/execution/_ref.py::ref::{via}": 1,
    }
    assert len(verdict(live, {})) == 4


def test_calling_a_setup_time_function_with_no_counted_site_is_not_counted(tmp_path: Path) -> None:
    files = {
        "decoy_engine/profile/_sample.py": SAMPLER,
        "decoy_engine/execution/_route.py": (
            "from decoy_engine.profile._sample import verdict\n\n\n"
            "def route(text):\n    return verdict(text)\n"
        ),
    }
    assert inference_tree(_tree(tmp_path, files), SETUP_TIME) == {}


def test_an_annotated_alias_of_the_schema_class_is_still_seen() -> None:
    source = "import pyarrow as pa\nS: type = pa.Schema\ndef run(f):\n    return S.from_pandas(f)\n"
    assert dict(inference_sites(source)) == {"run::Schema.from_pandas": 1}


def test_the_setup_time_set_names_real_paths() -> None:
    for rel in SETUP_TIME:
        assert (SRC / rel).exists(), rel
