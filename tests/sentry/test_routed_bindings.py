"""P2 trusts a routed name only while its single binding is the import of the configured helper.

Every other way to bind the same name in the module must drop the routing, so the write falls
back to a baseline entry or a P2 finding. One row per binding form (plan RATCHET-BURNDOWN BD-E1b).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.sentry._routed_writes import COPY_SINK, HANDLE_WRITERS, SEEDED_NAMES, is_routed
from tests.sentry.fa.scan import scan_tree

HEADER = """\
import duckdb
import pyarrow.parquet as pq

from pf.duckdb_options import PRIVATE_COPY
from pf.scratch import open_private, precreate_private


def routed_handle(table, path):
    h = open_private(path)
    pq.write_table(table, h)


def routed_copy(path):
    conn = duckdb.connect()
    target = precreate_private(path)
    conn.execute(f"COPY (SELECT 1) TO ? ({PRIVATE_COPY})", [target])

"""

# `{N}` is the routed name under test.
BINDINGS = {
    "assign": "{N} = 1\n",
    "augassign": "{N} = 'x'\n{N} += 'y'\n",
    "annassign": "{N}: object = 1\n",
    "for_target": "for {N} in range(2):\n    pass\n",
    "with_as": "with open('f') as {N}:\n    pass\n",
    "walrus": "if ({N} := 1):\n    pass\n",
    "match_capture": "match 1:\n    case {N}:\n        pass\n",
    "match_as": "match 1:\n    case int() as {N}:\n        pass\n",
    "match_mapping_rest": "match {{}}:\n    case {{**{N}}}:\n        pass\n",
    "match_mapping_value": "match {{}}:\n    case {{'k': {N}}}:\n        pass\n",
    "match_star": "match [1]:\n    case [*{N}]:\n        pass\n",
    "param": "def other({N}):\n    pass\n",
    "kwonly_param": "def other(*, {N}=1):\n    pass\n",
    "vararg": "def other(*{N}):\n    pass\n",
    "lambda_param": "other = lambda {N}: 1\n",
    "def": "def {N}():\n    pass\n",
    "class": "class {N}:\n    pass\n",
    "global": "def other():\n    global {N}\n    {N} = 1\n",
    "nonlocal": "def other():\n    {N} = 1\n    def inner():\n        nonlocal {N}\n",
    "del": "del {N}\n",
    "except_as": "try:\n    pass\nexcept Exception as {N}:\n    pass\n",
    "second_import": "from pf.other import {N}\n",
    "wildcard_import": "from pf.other import *\n",
    "second_same_import": "from pf.{M} import {N}\n",
    "import_as": "import os as {N}\n",
}
HOME = {
    "open_private": "pf.scratch",
    "precreate_private": "pf.scratch",
    "PRIVATE_COPY": "pf.duckdb_options",
}
FUNCTION = {
    "open_private": "routed_handle",
    "precreate_private": "routed_copy",
    "PRIVATE_COPY": "routed_copy",
}


def _routed(tmp_path: Path, extra: str, name: str) -> bool:
    package = tmp_path / "pf"
    package.mkdir(exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "mod.py").write_text(HEADER + "\n" + extra, encoding="utf-8")
    sites = scan_tree(tmp_path, package="pf")[0]
    mine = [
        s
        for s in sites
        if s.function == FUNCTION[name] and (s.sink == COPY_SINK or s.sink in HANDLE_WRITERS)
    ]
    assert mine, "the seeded function was not scanned"
    return all(is_routed(s, tmp_path, SEEDED_NAMES) for s in mine)


@pytest.mark.parametrize("name", sorted(FUNCTION))
def test_control_single_import_binding_is_routed(tmp_path: Path, name: str) -> None:
    assert _routed(tmp_path, "", name)


@pytest.mark.parametrize("name", sorted(FUNCTION))
@pytest.mark.parametrize("form", sorted(BINDINGS))
def test_any_second_binding_drops_the_routing(tmp_path: Path, form: str, name: str) -> None:
    extra = BINDINGS[form].format(N=name, M=HOME[name].split(".")[-1])
    assert not _routed(tmp_path, extra, name)
