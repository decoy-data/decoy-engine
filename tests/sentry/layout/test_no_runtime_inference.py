"""Sentry: no new run-time type inference lands in ``src/`` (1.x NO-INFER-SENTRY).

A column type is declared, never guessed from cells. This guard freezes the calls that guess, so
the count can only shrink. It scans all of ``src/`` except the exact files in ``SETUP_TIME``
(deny by default: a new file or package is scanned) and counts, per enclosing function:

- ``to_numeric``, ``infer_dtype``, ``guess_datetime_format``, ``infer_objects``,
  ``convert_dtypes`` and ``csv.Sniffer``;
- ``to_datetime``, or the engine's ``parse_source_dates`` over it, without a ``format=`` keyword, and any call with ``format="mixed"`` or
  ``"ISO8601"``;
- ``read_csv`` and ``read_table`` without ``dtype=`` or ``column_types=``, ``open_csv`` without
  ``convert_options``;
- ``pyarrow.array`` without a type, ``Array.from_pandas`` without ``type``, ``Table.from_pandas``
  without a schema, and every ``Schema.from_pandas`` (a schema built from a frame is inference);
- an explicit ``dtype=None`` or ``column_types=None`` in any call;
- any of those names passed as a value (``frame.apply(pd.to_numeric)``), as ``<name>:by-reference``;
- a call to, or reference to, a function defined in a ``SETUP_TIME`` file, as
  ``via:<module.qualname>``. Nothing else is traced: a caller of a scanned helper that holds a
  site is not counted. Owner rule 2026-12-23: typing the helper clears every caller, so only the
  guessing site is a debt and a new caller of it adds nothing.

An explicit ``None`` counts as missing, and so does an argument hidden behind ``*args``.
``tests/sentry/baselines/runtime-inference.json`` is the only allowlist: ``path::function::call``
(``None`` for module level) with the occurrence ``max``. A new site, an added occurrence in a
listed function and a stale entry or count are red.

``SETUP_TIME`` is empty: every file that holds a counted site is imported by run-time code, so
none can be exempt. A file may be listed only if no scanned code reaches it.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from tests.sentry._allowlist import load_allowlist
from tests.sentry.layout import _no_infer_scan
from tests.sentry.layout._no_infer_scan import build_graph, inference_tree, module_hits, verdict

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
PACKAGE = "decoy_engine"
SETUP_TIME: tuple[str, ...] = ()

# The engine's reader over `to_datetime`: a caller that gives no format guesses, so it counts the
# same. Added here because the scan file is shared byte for byte with the CLI, which has no such name.
DATE_READER = "parse_source_dates"
_no_infer_scan._CALL_RULES[DATE_READER] = _no_infer_scan._CALL_RULES["to_datetime"]
_no_infer_scan.REFERENCE_NAMES |= {DATE_READER}
# The engine's reader over `to_numeric`: each of its callers guesses and counts as before. Its own
# one call is taken out of the count, because it stands for those callers.
NUMBER_READER = "parse_source_numbers"
NUMBER_READER_HOME = "decoy_engine.internal.pandas_compat"
NUMBER_READER_CALL = f"decoy_engine/internal/pandas_compat.py::{NUMBER_READER}::to_numeric"
_no_infer_scan._CALL_RULES[NUMBER_READER] = lambda call, qualified: ["to_numeric"]
_no_infer_scan.REFERENCE_NAMES |= {NUMBER_READER}


def number_reader_uses_at_home(src: Path, package: str, home: str) -> Counter[str]:
    """Uses of the number reader in its own module, where a bare name is not resolved by the scan."""
    found: Counter[str] = Counter()
    for hit in module_hits(build_graph(src, package), home):
        node = hit.node.func if isinstance(hit.node, ast.Call) else hit.node
        if not isinstance(node, ast.Name) or node.id != NUMBER_READER or hit.callee:
            continue
        op = "to_numeric" if node is not hit.node else f"{NUMBER_READER}:by-reference"
        found[f"{home.replace('.', '/')}.py::{hit.label}::{op}"] += 1
    return found


def baseline() -> dict[str, int]:
    return {k: e["max"] for k, e in load_allowlist("runtime-inference").items()}


def test_runtime_inference_matches_the_baseline() -> None:
    live = Counter(inference_tree(SRC, PACKAGE, SETUP_TIME))
    live += number_reader_uses_at_home(SRC, PACKAGE, NUMBER_READER_HOME)
    assert live.pop(NUMBER_READER_CALL) == 1
    assert verdict(live, baseline()) == []


def test_the_setup_time_files_exist() -> None:
    for rel in SETUP_TIME:
        assert (SRC / rel).is_file(), rel


# --- meta-tests: the guard sees seeded violations --------------------------------------------

PRELUDE = "import pandas as pd\nimport pyarrow as pa\nfrom pyarrow import Schema\n"
FILE = "pkg/mod.py"
SITE = f"{FILE}::run::"


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in {"pkg/__init__.py": "", **files}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _seed(tmp_path: Path, body: str, prelude: str = PRELUDE) -> dict[str, int]:
    source = f"{prelude}def run(frame, table):\n    {body}\n"
    return inference_tree(_write(tmp_path, {FILE: source}), "pkg")


def test_a_new_to_datetime_without_format_is_red(tmp_path: Path) -> None:
    seeded = _seed(tmp_path, "pd.to_datetime(frame.a)")
    assert verdict(seeded, {}) == [f"new site: {SITE}to_datetime:no-format x1"]


def test_the_engine_date_reader_counts_as_to_datetime(tmp_path: Path) -> None:
    prelude = PRELUDE + "from decoy_engine.contracts.calendar_dates import parse_source_dates\n"
    guessed = _seed(tmp_path, "parse_source_dates(frame.a)", prelude)
    assert guessed == {SITE + "to_datetime:no-format": 1}
    assert _seed(tmp_path, "parse_source_dates(frame.a, format='%Y-%m-%d')", prelude) == {}
    assert _seed(tmp_path, "frame.a.pipe(parse_source_dates)", prelude) == {
        SITE + "parse_source_dates:by-reference": 1
    }


def test_the_engine_number_reader_counts_as_to_numeric(tmp_path: Path) -> None:
    prelude = PRELUDE + "from decoy_engine.internal.pandas_compat import parse_source_numbers\n"
    assert _seed(tmp_path, "parse_source_numbers(frame.a)", prelude) == {SITE + "to_numeric": 1}
    assert _seed(tmp_path, "frame.a.pipe(parse_source_numbers)", prelude) == {
        SITE + "parse_source_numbers:by-reference": 1
    }


def test_a_second_caller_beside_the_number_reader_is_seen(tmp_path: Path) -> None:
    source = (
        "import pandas as pd\n\n\ndef parse_source_numbers(x):\n    return pd.to_numeric(x)\n\n\n"
        "def listed(x):\n    return parse_source_numbers(x)\n\n\n"
        "def another(x):\n    return x.pipe(parse_source_numbers), parse_source_numbers(x)\n"
    )
    root = _write(tmp_path, {FILE: source})
    live = Counter(inference_tree(root, "pkg")) + number_reader_uses_at_home(root, "pkg", "pkg.mod")
    assert live == {
        f"{FILE}::parse_source_numbers::to_numeric": 1,
        f"{FILE}::listed::to_numeric": 1,
        f"{FILE}::another::to_numeric": 1,
        f"{FILE}::another::parse_source_numbers:by-reference": 1,
    }


def test_to_datetime_with_a_declared_format_is_green(tmp_path: Path) -> None:
    assert _seed(tmp_path, "pd.to_datetime(frame.a, format='%Y-%m-%d')") == {}


def test_a_mixed_or_iso8601_format_is_red(tmp_path: Path) -> None:
    assert _seed(tmp_path, "pd.to_datetime(frame.a, format='mixed')") == {
        SITE + "to_datetime:no-format": 1,
        SITE + "format=mixed": 1,
    }
    assert _seed(tmp_path, "other(frame.a, format='ISO8601')") == {SITE + "format=mixed": 1}


def test_dtype_none_is_red_and_a_declared_dtype_is_green(tmp_path: Path) -> None:
    assert _seed(tmp_path, "pd.read_csv(path, dtype=None)") == {
        SITE + "read_csv:no-dtype": 1,
        SITE + "dtype=None": 1,
    }
    assert _seed(tmp_path, "pd.read_csv(path)") == {SITE + "read_csv:no-dtype": 1}
    assert _seed(tmp_path, "pd.read_csv(path, dtype=str)") == {}
    assert _seed(tmp_path, "pd.read_csv(path, column_types=types)") == {}


def test_a_caller_that_chooses_to_infer_is_red_whatever_the_callee(tmp_path: Path) -> None:
    """``read_csv_frame(..., dtype=None)`` forwards to a reader the scan cannot see through."""
    assert _seed(tmp_path, "read_csv_frame(path, dtype=None)") == {SITE + "dtype=None": 1}
    assert _seed(tmp_path, "read_csv_frame(path, column_types=None)") == {
        SITE + "column_types=None": 1
    }
    assert _seed(tmp_path, "read_csv_frame(path, dtype=str)") == {}


def test_an_identical_second_call_in_a_listed_function_is_red(tmp_path: Path) -> None:
    baseline_ = {SITE + "to_datetime:no-format": 1}
    one = _seed(tmp_path, "pd.to_datetime(frame.a)")
    two = _seed(tmp_path, "pd.to_datetime(frame.a); pd.to_datetime(frame.b)")
    assert verdict(one, baseline_) == []
    assert verdict(two, baseline_) == [f"added occurrence: {SITE}to_datetime:no-format 2 > 1"]


def test_a_stale_entry_and_a_stale_count_are_red(tmp_path: Path) -> None:
    stale = {SITE + "to_datetime:no-format": 2}
    assert verdict(_seed(tmp_path, "pass"), stale) == [
        f"stale entry, delete it: {SITE}to_datetime:no-format"
    ]
    assert verdict(_seed(tmp_path, "pd.to_datetime(frame.a)"), stale) == [
        f"stale count, lower max to 1: {SITE}to_datetime:no-format (max 2)"
    ]


def test_a_schema_built_from_a_frame_is_inference_without_a_table_conversion(
    tmp_path: Path,
) -> None:
    for spelling in ("pa.Schema.from_pandas(frame)", "Schema.from_pandas(frame)"):
        assert _seed(tmp_path, spelling) == {SITE + "Schema.from_pandas": 1}


def test_an_alias_of_the_schema_class_is_still_seen(tmp_path: Path) -> None:
    aliased = "from pyarrow import Schema as S\n"
    assert _seed(tmp_path, "S.from_pandas(frame)", aliased) == {SITE + "Schema.from_pandas": 1}
    rebound = "import pyarrow as pa\nS = pa.Schema\n"
    assert _seed(tmp_path, "S.from_pandas(frame)", rebound) == {SITE + "Schema.from_pandas": 1}


def test_an_untyped_table_conversion_is_red_and_a_resolved_schema_is_green(
    tmp_path: Path,
) -> None:
    assert _seed(tmp_path, "pa.Table.from_pandas(frame)") == {
        SITE + "Table.from_pandas:no-schema": 1
    }
    assert _seed(tmp_path, "pa.Table.from_pandas(frame, schema=None)") == {
        SITE + "Table.from_pandas:no-schema": 1
    }
    assert _seed(tmp_path, "pa.Table.from_pandas(frame, schema=declared)") == {}
    assert _seed(tmp_path, "pa.Table.from_pandas(frame, declared)") == {}


def test_pa_array_needs_a_type_keyword_or_a_typed_positional(tmp_path: Path) -> None:
    untyped = {SITE + "pyarrow.array:no-type": 1}
    assert _seed(tmp_path, "pa.array(values)") == untyped
    assert _seed(tmp_path, "pa.array(values, type=None)") == untyped
    assert _seed(tmp_path, "pa.array(values, *rest)") == untyped
    assert _seed(tmp_path, "pa.array(values, type=pa.int64())") == {}
    assert _seed(tmp_path, "pa.array(values, pa.int64())") == {}
    assert _seed(tmp_path, "np.array(values)", PRELUDE + "import numpy as np\n") == {}


def test_array_from_pandas_takes_its_type_in_third_position(tmp_path: Path) -> None:
    assert _seed(tmp_path, "pa.Array.from_pandas(series)") == {
        SITE + "Array.from_pandas:no-type": 1
    }
    assert _seed(tmp_path, "pa.Array.from_pandas(series, None, pa.int64())") == {}


def test_readers_that_parse_like_read_csv_need_their_types(tmp_path: Path) -> None:
    csv = "import pyarrow.csv as pacsv\nimport pyarrow.parquet as pq\nimport pandas as pd\n"
    assert _seed(tmp_path, "pd.read_table(p)", csv) == {SITE + "read_table:no-dtype": 1}
    assert _seed(tmp_path, "pd.read_table(p, dtype=str)", csv) == {}
    assert _seed(tmp_path, "pq.read_table(p)", csv) == {}
    assert _seed(tmp_path, "pacsv.open_csv(p)", csv) == {SITE + "open_csv:no-types": 1}
    assert _seed(tmp_path, "pacsv.open_csv(p, convert_options=o)", csv) == {}


def test_method_forms_and_sniffers_are_counted(tmp_path: Path) -> None:
    assert _seed(tmp_path, "frame.convert_dtypes()") == {SITE + "convert_dtypes": 1}
    assert _seed(tmp_path, "frame.a.infer_objects()") == {SITE + "infer_objects": 1}
    assert _seed(tmp_path, "pd.to_numeric(frame.a)") == {SITE + "to_numeric": 1}
    assert _seed(tmp_path, "pd.api.types.infer_dtype(frame.a)") == {SITE + "infer_dtype": 1}
    assert _seed(tmp_path, "pd.tseries.api.guess_datetime_format(x)") == {
        SITE + "guess_datetime_format": 1
    }
    assert _seed(tmp_path, "csv.Sniffer().sniff(text)", "import csv\n") == {SITE + "Sniffer": 1}


def test_a_literal_getattr_is_resolved_and_a_dynamic_one_is_counted(tmp_path: Path) -> None:
    assert _seed(tmp_path, "getattr(pd, 'to_numeric')(frame.a)") == {SITE + "to_numeric": 1}
    assert _seed(tmp_path, "getattr(pd, name)(frame.a)") == {SITE + "dynamic-call": 1}


def test_a_bare_name_bound_by_an_import_is_counted_but_a_local_def_is_not(
    tmp_path: Path,
) -> None:
    imported = "from pandas import to_numeric as n\n"
    assert _seed(tmp_path, "n(frame.a)", imported) == {SITE + "to_numeric": 1}
    local = "def to_numeric(x):\n    return x\n\n\n"
    assert _seed(tmp_path, "to_numeric(frame.a)", local) == {}


def test_module_level_sites_are_keyed_none(tmp_path: Path) -> None:
    root = _write(tmp_path, {FILE: "import pandas as pd\nX = pd.to_numeric(y)\n"})
    assert inference_tree(root, "pkg") == {f"{FILE}::None::to_numeric": 1}


def test_a_function_passed_as_a_value_is_counted_as_a_reference(tmp_path: Path) -> None:
    assert _seed(tmp_path, "frame.apply(pd.to_numeric)") == {SITE + "to_numeric:by-reference": 1}
    assert _seed(tmp_path, "list(map(pd.to_datetime, cols))") == {
        SITE + "to_datetime:by-reference": 1
    }
    assert _seed(tmp_path, "functools.partial(pd.to_datetime, format='%Y')") == {
        SITE + "to_datetime:by-reference": 1
    }
    assert _seed(tmp_path, "frame.apply(pa.Table.from_pandas)") == {
        SITE + "from_pandas:by-reference": 1
    }
    imported = "from pandas import to_numeric as n\n"
    assert _seed(tmp_path, "frame.apply(n)", imported) == {SITE + "to_numeric:by-reference": 1}


def test_a_call_is_not_also_a_reference_and_a_store_is_not_either(tmp_path: Path) -> None:
    assert _seed(tmp_path, "pd.to_datetime(frame.a, format='%Y-%m-%d')") == {}
    assert _seed(tmp_path, "frame.a.b.convert_dtypes().c") == {SITE + "convert_dtypes": 1}
    assert _seed(tmp_path, "self.read_csv = None") == {}


# --- the call-graph trace --------------------------------------------------------------------

SAMPLER = (
    "import csv\n\n\ndef sniff(text):\n    return csv.Sniffer().sniff(text)\n\n\n"
    "def wrap(text):\n    return sniff(text)\n\n\ndef verdict(text):\n    return text\n"
)
SAMPLER_FILE = "pkg/profile/_sample.py"
VIA = "via:pkg.profile._sample.sniff"


def _trace(root: Path, files: dict[str, str], skip: tuple[str, ...] = ()) -> dict[str, int]:
    base = {SAMPLER_FILE: SAMPLER, "pkg/profile/__init__.py": ""}
    return inference_tree(_write(root, {**base, **files}), "pkg", skip)


def test_run_routing_and_pre_scan_calls_into_a_setup_sampler_are_red(tmp_path: Path) -> None:
    """The plan's seed: run-time callers reach a setup sniffer by every import spelling."""
    files = {
        "pkg/execution/_route.py": (
            "from pkg.profile._sample import sniff\n\n\ndef route(t):\n    return sniff(t)\n"
        ),
        "pkg/execution/_pre_scan.py": (
            "from pkg.profile import _sample\n\n\ndef pre_scan(t):\n    return _sample.sniff(t)\n"
        ),
        "pkg/execution/_rel.py": (
            "from ..profile._sample import sniff as s\n\n\ndef rel(t):\n    return s(t)\n"
        ),
        "pkg/execution/_ref.py": (
            "from pkg.profile._sample import sniff\n\n\ndef ref(rows):\n    return list(map(sniff, rows))\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {
        f"pkg/execution/_route.py::route::{VIA}": 1,
        f"pkg/execution/_pre_scan.py::pre_scan::{VIA}": 1,
        f"pkg/execution/_rel.py::rel::{VIA}": 1,
        f"pkg/execution/_ref.py::ref::{VIA}": 1,
    }
    assert len(verdict(live, {})) == 4


def test_a_re_exported_helper_is_traced_to_its_definition(tmp_path: Path) -> None:
    files = {
        "pkg/profile/__init__.py": "from pkg.profile._sample import sniff\n",
        "pkg/execution/_route.py": (
            "from pkg.profile import sniff\n\n\ndef route(t):\n    return sniff(t)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {f"pkg/execution/_route.py::route::{VIA}": 1}


def test_a_caller_of_a_setup_time_wrapper_is_counted_by_the_wrapper(tmp_path: Path) -> None:
    """``wrap`` lives in the setup-time file, so a call to it is the counted edge."""
    files = {
        "pkg/execution/_route.py": (
            "from pkg.profile._sample import wrap\n\n\ndef route(t):\n    return wrap(t)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {"pkg/execution/_route.py::route::via:pkg.profile._sample.wrap": 1}


def test_a_caller_of_a_scanned_helper_that_holds_a_site_is_not_counted(tmp_path: Path) -> None:
    files = {
        "pkg/io/_arrow.py": (
            "import pyarrow as pa\n\n\ndef convert(f):\n    return pa.Table.from_pandas(f)\n"
        ),
        "pkg/execution/_use.py": (
            "from pkg.io._arrow import convert\n\n\ndef use(f):\n    return convert(f)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {"pkg/io/_arrow.py::convert::Table.from_pandas:no-schema": 1}


def test_a_method_forwarded_through_self_is_not_counted(tmp_path: Path) -> None:
    files = {
        "pkg/execution/_cls.py": (
            "import pandas as pd\n\n\nclass R:\n    def a(self, x):\n        return pd.to_numeric(x)\n\n"
            "    def b(self, x):\n        return self.a(x)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {"pkg/execution/_cls.py::R.a::to_numeric": 1}


def test_a_chain_of_scanned_callers_is_not_traced(tmp_path: Path) -> None:
    files = {
        "pkg/execution/_chain.py": (
            "import pandas as pd\n\n\ndef a(x):\n    return pd.to_numeric(x)\n\n\n"
            "def b(x):\n    return a(x)\n\n\ndef c(x):\n    return b(x)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {"pkg/execution/_chain.py::a::to_numeric": 1}


def test_calling_any_setup_time_function_is_counted(tmp_path: Path) -> None:
    files = {
        "pkg/execution/_route.py": (
            "from pkg.profile._sample import verdict\n\n\ndef route(t):\n    return verdict(t)\n"
        ),
    }
    live = _trace(tmp_path, files, skip=(SAMPLER_FILE,))
    assert live == {"pkg/execution/_route.py::route::via:pkg.profile._sample.verdict": 1}


def test_a_skipped_file_is_not_counted_itself(tmp_path: Path) -> None:
    assert _trace(tmp_path, {}, skip=(SAMPLER_FILE,)) == {}
    assert _trace(tmp_path / "all", {}) == {f"{SAMPLER_FILE}::sniff::Sniffer": 1}


def test_a_new_package_is_scanned(tmp_path: Path) -> None:
    files = {"pkg/brand_new/b.py": "def f(x):\n    return x.convert_dtypes()\n"}
    assert _trace(tmp_path, files, skip=(SAMPLER_FILE,)) == {
        "pkg/brand_new/b.py::f::convert_dtypes": 1
    }
