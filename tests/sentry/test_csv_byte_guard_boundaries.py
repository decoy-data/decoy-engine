"""QA-CONNECT-2: every CSV parse entry reads bytes that went through the one byte guard.

The rule (refuse a NUL byte and a lone CR) lives in `decoy_engine.io.csv_bytes`. This sentry has
three parts:

1. The inventory. Every call that starts a CSV parse (`read_csv`, the guarded adapter variants,
   the Arrow `read_csv`, the record framer) under `src/decoy_engine` is listed with the boundary
   that guards it. A new parse entry, or a listed one that moved, fails until it is reviewed.
2. The boundaries. For each approved entry, the code at its boundary is read as a syntax tree:
   the cloud frame wraps its stream in `GuardedBytes` and lets the refusals cross the strict
   handle; both window readers feed every fetched piece through `ByteVet` and end it; the Arrow
   chunk reader hands the framer the guarded stream. A seeded edit that removes a guard turns
   the matching check red.

3. The width check of files with a header (`io/csv_widths.py`) sits in the same streams: the
   local handle, the cloud frame and the cloud window each count the fields of every record, and
   every pandas read passes the literal `index_col=False`, so pandas makes no row labels.

Covered shapes are the spellings a contributor writes by habit (`pd.read_csv`, the adapter,
`pa_csv.read_csv`, the framer, through any import alias). Evasion by `eval` or dynamic attribute
lookup is out of scope. Named estimates (a row estimate that splits raw lines and parses
nothing) are listed with a reason in `ESTIMATES`.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2] / "src" / "decoy_engine"

PARSE_CALLS = frozenset(
    {
        "read_csv",
        "read_csv_chunks",
        "read_csv_parser_errors",
        "read_csv_chunks_parser_errors",
        "iter_csv_records",
    }
)
# The modules that define the adapter wrappers: their own library call is the source-read
# sentry's business, and their callers are the entries listed below.
DEFINES = frozenset({"fileaccess/adapters/pandas.py"})

# (file, outermost function, call) -> the boundary that guards it (a key of BOUNDARIES)
ENTRIES: dict[tuple[str, str, str], str] = {
    ("profile/_cloud_readers.py", "_read_csv_frame", "read_csv"): "cloud_frame",
    ("profile/_cloud_readers.py", "_csv_sample_from_window", "read_csv"): "windows",
    ("profile/_csv_reader.py", "_read_whole", "read_csv"): "local_handle",
    ("profile/_csv_reader.py", "_read_whole", "read_csv_parser_errors"): "local_handle",
    ("profile/_csv_reader.py", "_read_chunks", "read_csv_chunks"): "local_handle",
    ("profile/_csv_reader.py", "_read_chunks", "read_csv_chunks_parser_errors"): "local_handle",
    ("io/bounded_reader.py", "iter_csv_chunks", "iter_csv_records"): "arrow_stream",
    ("io/bounded_reader.py", "iter_csv_chunks", "read_csv"): "arrow_stream",
}

# Estimates that split raw lines and parse nothing: (file, qualified function) -> reason.
ESTIMATES: dict[tuple[str, str], str] = {
    (
        "profile/_readers_csv.py",
        "CsvFileSource.row_count",
    ): "local row estimate from the first raw lines; it returns a flagged count, never a value, and the local compatibility rule keeps it as it was",
}


def _functions(tree: ast.AST) -> dict[str, ast.AST]:
    """Qualified name -> node for module functions and class methods."""
    found: dict[str, ast.AST] = {}
    for node in getattr(tree, "body", []):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found[f"{node.name}.{item.name}"] = item
    return found


def _called(node: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(node) if isinstance(n, ast.Call)]


def _name_of(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _reference(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and node.attr in PARSE_CALLS:
        return node.attr
    if isinstance(node, ast.Name) and node.id in PARSE_CALLS:
        return node.id
    return None


def parse_entries(sources: dict[str, str]) -> set[tuple[str, str, str]]:
    """Every function that names a parse entry, called or picked by reference (`read =
    adapter.read_csv`), through any module alias."""
    found: set[tuple[str, str, str]] = set()
    for rel, text in sources.items():
        if rel in DEFINES:
            continue
        for scope, node in _functions(ast.parse(text)).items():
            for inner in ast.walk(node):
                name = _reference(inner)
                if name is not None:
                    found.add((rel, scope, name))
    return found


def _calls_named(sources: dict[str, str], rel: str, func: str, name: str) -> list[ast.Call]:
    node = _functions(ast.parse(sources[rel])).get(func)
    assert node is not None, f"{rel}::{func} is gone"
    return [c for c in _called(node) if _name_of(c) == name]


def _unwrapped(expr: ast.expr) -> ast.expr:
    """The value inside a `cast(type, value)`: the typing seam leaves the stream unchanged."""
    if isinstance(expr, ast.Call) and _name_of(expr) == "cast" and len(expr.args) == 2:
        return expr.args[1]
    return expr


def _keyword(call: ast.Call, arg: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == arg), None)


def inventory_problems(sources: dict[str, str]) -> list[str]:
    live = parse_entries(sources)
    out = [f"unlisted {'::'.join(k)}" for k in sorted(live - set(ENTRIES))]
    out += [f"stale {'::'.join(k)}" for k in sorted(set(ENTRIES) - live)]
    for (rel, func), reason in ESTIMATES.items():
        if len(reason) < 20:
            out.append(f"estimate {rel}::{func} needs a reason")
        node = _functions(ast.parse(sources[rel])).get(func) if rel in sources else None
        if node is None or not _calls_named(sources, rel, func, "estimate_csv_rows"):
            out.append(f"stale estimate {rel}::{func}")
    return out


def _bound_from(node: ast.AST, call_name: str) -> set[str]:
    """Names assigned from a call to `call_name` inside `node`."""
    names: set[str] = set()
    for n in ast.walk(node):
        if (
            isinstance(n, ast.Assign)
            and isinstance(n.value, ast.Call)
            and _name_of(n.value) == call_name
        ):
            names.update(t.id for t in n.targets if isinstance(t, ast.Name))
    return names


def _cloud_frame(s: dict[str, str]) -> list[str]:
    rel, func = "profile/_cloud_readers.py", "_read_csv_frame"
    out: list[str] = []
    guards = _bound_from(_functions(ast.parse(s[rel]))[func], "GuardedBytes")
    handles = _calls_named(s, rel, func, "StreamHandle")
    first = [_unwrapped(h.args[0]) for h in handles if h.args]
    if not guards or not (first and all(isinstance(a, ast.Name) and a.id in guards for a in first)):
        out.append(f"{rel}::{func} does not hand StreamHandle a GuardedBytes stream")
    reads = _calls_named(s, rel, func, "read_csv")
    passthrough = [_keyword(r, "decoder_passthrough") for r in reads]
    # The predicate comes from the one place that decides, asked for nothing but named errors.
    wanted = "passes_through(headed=True, typed_fault_of=named, unnamed_decoder=False)"
    asked = {
        n.targets[0].id
        for n in ast.walk(_functions(ast.parse(s[rel]))[func])
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and ast.unparse(n.value) == wanted
    }
    if not reads or not all(isinstance(p, ast.Name) and p.id in asked for p in passthrough):
        out.append(f"{rel}::{func} read_csv does not pass the byte refusals through")
    return out + _admission(s)


def _admission(s: dict[str, str]) -> list[str]:
    """`passes_through` lets an error cross only if it is named or one of the guard's refusals."""
    rel = "profile/_csv_guard.py"
    node = _functions(ast.parse(s[rel]))["passes_through"]
    allowed = {
        "typed_fault_of(exc) is not None",
        "unnamed_decoder and is_decoder_failure(exc)",
        "headed and is_byte_refusal(exc)",
    }
    returned = [n.value for n in ast.walk(node) if isinstance(n, ast.Return)]
    for value in returned:
        if isinstance(value, ast.Lambda):
            body = value.body
            parts = body.values if isinstance(body, ast.BoolOp) else [body]
            if isinstance(body, ast.BoolOp) and not isinstance(body.op, ast.Or):
                break
            if {ast.unparse(p) for p in parts} - allowed:
                break
        elif ast.unparse(value) != "is_byte_refusal if headed else None":
            break
    else:
        return []
    return [f"{rel}::passes_through lets more than the named errors cross"]


def _windows(s: dict[str, str]) -> list[str]:
    rel = "profile/_cloud_readers.py"
    out: list[str] = []
    for func in ("_leading_window", "_csv_rows_from_ranges"):
        node = _functions(ast.parse(s[rel])).get(func)
        assert node is not None, f"{rel}::{func} is gone"
        vets = _bound_from(node, "ByteVet")
        fed = [
            c
            for c in _called(node)
            if _name_of(c) == "feed"
            and isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id in vets
            # the fetched piece itself: vetting only a lookahead byte is not enough
            and [ast.unparse(arg) for arg in c.args] == ["piece"]
        ]
        ended = [
            c
            for c in _called(node)
            if _name_of(c) == "end"
            and isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, ast.Name)
            and c.func.value.id in vets
        ]
        if not vets or not fed or not ended:
            out.append(f"{rel}::{func} does not feed every fetched piece through ByteVet")
    for cls in ("S3CsvSource", "GcsCsvSource"):
        func = f"{cls}._size_and_window"
        node = _functions(ast.parse(s[rel])).get(func)
        assert node is not None, f"{rel}::{func} is gone"
        if not [c for c in _called(node) if _name_of(c) == "_leading_window"]:
            out.append(f"{rel}::{func} does not read the window through _leading_window")
        if [c for c in _called(node) if _name_of(c) in ("_exact", "_fetch_span")]:
            out.append(f"{rel}::{func} fetches window bytes that skip the guard")
    return out


def _local_handle(s: dict[str, str]) -> list[str]:
    rel = "profile/_csv_reader.py"
    out: list[str] = []
    guarded = _calls_named(s, rel, "_guarded", "GuardedHandle")
    maps = _calls_named(s, rel, "_guarded", "byte_refusals")
    if not guarded or not maps:
        out.append(f"{rel}::_guarded does not build the guard from byte_refusals")
    reads = _functions(ast.parse(s[rel]))["_read_rows"]
    if not any(isinstance(n, ast.Name) and n.id == "_guarded" for n in ast.walk(reads)):
        out.append(f"{rel}::_read_rows does not read a headed file through _guarded")
    return out


def _arrow_stream(s: dict[str, str]) -> list[str]:
    rel, func = "io/bounded_reader.py", "iter_csv_chunks"
    node = _functions(ast.parse(s[rel]))[func]
    guards = _bound_from(node, "GuardedBytes")
    framed = _calls_named(s, rel, func, "iter_csv_records")
    first = [_unwrapped(c.args[0]) for c in framed if c.args]
    if not guards or not (first and all(isinstance(a, ast.Name) and a.id in guards for a in first)):
        return [f"{rel}::{func} does not hand the framer a GuardedBytes stream"]
    return []


def _widths_at(node: ast.AST, call: str) -> bool:
    """A call to `call` inside `node` gets a fresh `header_widths(...)` as an argument."""
    return any(
        isinstance(arg, ast.Call) and _name_of(arg) == "header_widths"
        for c in _called(node)
        if _name_of(c) == call
        for arg in [*c.args, *(k.value for k in c.keywords)]
    )


def width_problems(s: dict[str, str]) -> list[str]:
    """Every read of a file with a header counts its fields, and none infers row labels."""
    out: list[str] = []
    cloud = _functions(ast.parse(s["profile/_cloud_readers.py"]))
    if not _widths_at(cloud["_read_csv_frame"], "GuardedBytes"):
        out.append("the cloud frame does not count fields")
    window = cloud["_csv_sample_from_window"]
    checks = _bound_from(window, "header_widths")
    used = {
        c.func.attr
        for c in _called(window)
        if isinstance(c.func, ast.Attribute)
        and isinstance(c.func.value, ast.Name)
        and c.func.value.id in checks
    }
    if used != {"feed", "end"}:
        out.append("the cloud window does not count fields")
    handle = _functions(ast.parse(s["profile/_csv_guard.py"]))["GuardedHandle.library_path"]
    streams = [c for c in _called(handle) if _name_of(c) == "GuardedBytes"]
    if not streams or not all("self._check" in map(ast.unparse, c.args) for c in streams):
        out.append("the local handle does not pass its width check to the stream")
    refill = _functions(ast.parse(s["io/csv_bytes.py"]))["GuardedBytes._refill"]
    if not {"self._check.feed", "self._check.end"} <= {
        ast.unparse(c.func) for c in _called(refill)
    }:
        out.append("the guarded stream does not run its check")
    local = _functions(ast.parse(s["profile/_csv_reader.py"]))
    made = {
        t.id
        for n in ast.walk(local["_guarded"])
        if isinstance(n, ast.Assign) and any(_name_of(c) == "widths" for c in _called(n.value))
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    handles = [c for c in _called(local["_guarded"]) if _name_of(c) == "GuardedHandle"]
    if not handles or not all(made & {ast.unparse(a) for a in c.args} for c in handles):
        out.append("the local guard does not count fields")
    opened = [
        c
        for c in _called(local["_read_rows"])
        if _name_of(c) == "partial" and ast.unparse(c.args[0]) == "_guarded"
    ]
    makers = {
        t.id
        for n in ast.walk(local["_read_rows"])
        if isinstance(n, ast.Assign) and ast.unparse(n.value).startswith("partial(header_widths, ")
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    given = [_keyword(c, "widths") for c in opened]
    if not given or not all(isinstance(w, ast.Name) and w.id in makers for w in given):
        out.append("the local read does not hand the guard its width check")
    for rel, text in s.items():
        for scope, node in _functions(ast.parse(text)).items():
            for c in _called(node):
                names = [ast.unparse(e) for e in (c.func, *c.args)]
                label = _keyword(c, "index_col")
                if "pd.read_csv" in names and not (
                    isinstance(label, ast.Constant) and label.value is False
                ):
                    out.append(f"{rel}::{scope} lets pandas make row labels")
    return out


BOUNDARIES = {
    "cloud_frame": _cloud_frame,
    "windows": _windows,
    "local_handle": _local_handle,
    "arrow_stream": _arrow_stream,
}


def problems(sources: dict[str, str]) -> list[str]:
    out = inventory_problems(sources)
    for boundary in sorted(set(ENTRIES.values())):
        out += BOUNDARIES[boundary](sources)
    return out + width_problems(sources)


@pytest.fixture(scope="module")
def tree() -> dict[str, str]:
    return {p.relative_to(SRC).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")}


def swap(tree: dict[str, str], rel: str, old: str, new: str) -> dict[str, str]:
    assert tree[rel].count(old) == 1, f"{rel} no longer holds the text this seed replaces: {old!r}"
    return {**tree, rel: tree[rel].replace(old, new)}


def test_the_tree_is_clean(tree: dict[str, str]) -> None:
    assert problems(tree) == []


def test_the_walk_sees_every_listed_entry(tree: dict[str, str]) -> None:
    assert parse_entries(tree) == set(ENTRIES)


# -- seeded bypasses: each removes one guard and must turn the sentry red ------------------------

CLOUD = "profile/_cloud_readers.py"


def test_an_unguarded_new_parse_entry_is_red(tree: dict[str, str]) -> None:
    planted = "import pandas as pd\n\n\ndef sneaky(b):\n    return pd.read_csv(b)\n"
    assert problems({**tree, "profile/_seed_scratch.py": planted}) == [
        "unlisted profile/_seed_scratch.py::sneaky::read_csv",
        "profile/_seed_scratch.py::sneaky lets pandas make row labels",
    ]


def test_an_aliased_adapter_entry_is_red(tree: dict[str, str]) -> None:
    planted = (
        "from decoy_engine.fileaccess.adapters import pandas as pa\n\n\n"
        "def sneaky(h):\n    return pa.read_csv_chunks(h)\n"
    )
    assert problems({**tree, "execution/_seed_scratch.py": planted}) == [
        "unlisted execution/_seed_scratch.py::sneaky::read_csv_chunks"
    ]


def test_removing_the_guard_at_the_cloud_call_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        CLOUD,
        'with StreamHandle(cast("BinaryIO", guarded), provider) as handle:',
        "with StreamHandle(io.BufferedReader(raw, 1), provider) as handle:",
    )
    assert problems(seeded) == [
        f"{CLOUD}::_read_csv_frame does not hand StreamHandle a GuardedBytes stream"
    ]


def test_dropping_the_byte_refusal_pass_through_at_the_cloud_call_is_red(
    tree: dict[str, str],
) -> None:
    seeded = swap(tree, CLOUD, "decoder_passthrough=passes, ", "")
    assert problems(seeded) == [
        f"{CLOUD}::_read_csv_frame read_csv does not pass the byte refusals through"
    ]


def test_a_pass_through_that_lets_every_error_cross_is_red(tree: dict[str, str]) -> None:
    guard = "profile/_csv_guard.py"
    seeded = swap(tree, guard, "(headed and is_byte_refusal(exc))", "is_byte_refusal(exc) or True")
    assert problems(seeded) == [f"{guard}::passes_through lets more than the named errors cross"]


def test_removing_the_guard_at_the_window_estimator_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        CLOUD,
        'return size, _leading_window(size, fetch, "S3")',
        'return size, _fetch_span(fetch, 0, min(size, 1 << 20) - 1, "S3")',
    )
    assert problems(seeded) == [
        f"{CLOUD}::S3CsvSource._size_and_window does not read the window through _leading_window",
        f"{CLOUD}::S3CsvSource._size_and_window fetches window bytes that skip the guard",
    ]


def test_removing_the_vet_from_the_window_reader_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        CLOUD,
        "        vet.feed(piece)\n        buffer += piece\n        if len(buffer) >= size:",
        "        buffer += piece\n        if len(buffer) >= size:",
    )
    assert problems(seeded) == [
        f"{CLOUD}::_leading_window does not feed every fetched piece through ByteVet"
    ]


def test_removing_the_vet_from_the_sample_ranges_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        CLOUD,
        "            vet.feed(piece)\n            buffer += piece\n",
        "            buffer += piece\n",
    )
    assert problems(seeded) == [
        f"{CLOUD}::_csv_rows_from_ranges does not feed every fetched piece through ByteVet"
    ]


def test_handing_the_framer_the_raw_stream_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        "io/bounded_reader.py",
        'cast("BinaryIO", guarded)',
        "fh",
    )
    assert problems(seeded) == [
        "io/bounded_reader.py::iter_csv_chunks does not hand the framer a GuardedBytes stream"
    ]


def test_a_headed_local_read_that_skips_the_guard_is_red(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        "profile/_csv_reader.py",
        "reading = partial(_guarded, open_handle, compression, table, widths=widths)",
        "reading = open_handle",
    )
    assert problems(seeded) == [
        "profile/_csv_reader.py::_read_rows does not read a headed file through _guarded",
        "the local read does not hand the guard its width check",
    ]


def _check_made_by_the_guard(text: str) -> str:
    """The source of what `_guarded` assigns to `check`, however that line is written."""
    (value,) = [
        n.value
        for n in ast.walk(_functions(ast.parse(text))["_guarded"])
        if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["check"]
    ]
    segment = ast.get_source_segment(text, value)
    assert segment
    return segment


@pytest.mark.parametrize(
    ("rel", "old", "new", "problem"),
    [
        (
            CLOUD,
            '        header_widths(table or provider, ",", None),\n',
            "",
            "the cloud frame does not count fields",
        ),
        (CLOUD, "    window = widths.feed(window)\n", "", "the cloud window does not count fields"),
        (
            "profile/_csv_reader.py",
            _check_made_by_the_guard,  # whatever `_guarded` assigns to `check`
            "None",
            "the local guard does not count fields",
        ),
        (
            "profile/_csv_reader.py",
            "table, widths=widths)",
            "table)",
            "the local read does not hand the guard its width check",
        ),
        (
            "profile/_csv_guard.py",
            "self._watch, self._check)",
            "self._watch)",
            "the local handle does not pass its width check to the stream",
        ),
        (
            "io/csv_bytes.py",
            "if self._check is None else self._check.end()",
            "if self._check is None else self._vet.end()",
            "the guarded stream does not run its check",
        ),
        (
            "profile/_csv_reader.py",
            "*byte_refusals(table), watch, check)",
            "*byte_refusals(table), watch)",
            "the local guard does not count fields",
        ),
        (
            CLOUD,
            "nrows=sample_rows, index_col=False",
            "nrows=sample_rows",
            f"{CLOUD}::_csv_sample_from_window lets pandas make row labels",
        ),
    ],
)
def test_a_read_without_the_width_check_is_red(
    tree: dict[str, str], rel: str, old: str | Callable[[str], str], new: str, problem: str
) -> None:
    if callable(old):
        old = old(tree[rel])
    assert problems(swap(tree, rel, old, new)) == [problem]


def test_an_adapter_read_that_infers_labels_is_red(tree: dict[str, str]) -> None:
    rel = "fileaccess/adapters/pandas.py"
    seeded = {**tree, rel: tree[rel].replace("        index_col=False,\n", "")}
    assert problems(seeded) == [
        f"{rel}::read_csv lets pandas make row labels",
        f"{rel}::read_csv_parser_errors lets pandas make row labels",
    ]


def test_a_moved_estimate_is_stale(tree: dict[str, str]) -> None:
    seeded = swap(
        tree,
        "profile/_readers_csv.py",
        "return estimate_csv_rows(total, header_bytes, line_bytes)",
        "return None",
    )
    assert problems(seeded) == ["stale estimate profile/_readers_csv.py::CsvFileSource.row_count"]
