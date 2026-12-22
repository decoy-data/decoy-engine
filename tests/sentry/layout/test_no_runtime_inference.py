"""Sentry: no new run-time type inference lands in the run-time packages (1.x NO-INFER-SENTRY).

A column type is declared, never guessed from cells. This guard freezes the calls that guess, so
the count can only shrink. In the packages named by ``SCOPE`` it counts, per enclosing function:

- ``to_numeric``, ``infer_dtype``, ``guess_datetime_format``, ``infer_objects``,
  ``convert_dtypes`` and ``csv.Sniffer``;
- ``to_datetime`` without a ``format=`` keyword, and any call with ``format="mixed"`` or
  ``"ISO8601"``;
- ``read_csv`` without ``dtype=`` or ``column_types=``;
- ``pyarrow.array`` without a type, ``Array.from_pandas`` without ``type``, ``Table.from_pandas``
  without a schema, and every ``Schema.from_pandas`` (a schema built from a frame is inference).

An explicit ``None`` counts as missing, and so does an argument hidden behind ``*args``.
``tests/sentry/baselines/runtime-inference.json`` is the only allowlist: ``path::function::call``
with the occurrence ``max``. A new site, an added occurrence in a listed function and a stale entry
or count are red. Setup-time detectors (scan, init) live outside ``SCOPE`` on purpose.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry.layout._no_infer_scan import inference_sites, load_counts, scan_tree, verdict

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
BASELINE = ROOT / "tests" / "sentry" / "baselines" / "runtime-inference.json"

SCOPE: tuple[str, ...] = tuple(
    f"decoy_engine/{package}/"
    for package in (
        "execution",
        "generation",
        "generators",
        "transforms",
        "internal",
        "validators",
        "verification",
        "quality",
        "io",
        "contracts",
    )
)

SITE = "decoy_engine/execution/run.py::run::"


def live_sites() -> dict[str, int]:
    return scan_tree(SRC, inference_sites, SCOPE)


def test_runtime_inference_matches_the_baseline() -> None:
    assert verdict(live_sites(), load_counts(BASELINE)) == []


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


def test_only_the_run_time_packages_are_scanned(tmp_path: Path) -> None:
    for rel in ("execution/a.py", "profile/b.py", "config/c.py"):
        path = tmp_path / "decoy_engine" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def f(x):\n    return x.convert_dtypes()\n", encoding="utf-8")
    assert scan_tree(tmp_path, inference_sites, SCOPE) == {
        "decoy_engine/execution/a.py::f::convert_dtypes": 1
    }
