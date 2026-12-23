"""AT-M9: a loader declaration never hides a resident schema from the declaration gate.

`_run_schemas` keeps the loader's schema for a table that a resident source and
`source_loader_schemas` both name, and `pa.Schema.equals` ignores metadata. Routing profiles the
resident table, so Door 1 judges both schemas before the merge picks one.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

import decoy_engine.profile as profile_pkg
from decoy_engine import RunTuning
from decoy_engine.execution import run_pipeline
from decoy_engine.io import SourceDateTypeUnsupportedError
from decoy_engine.profile import DeclarationRequest, prepare_declared_sources
from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider
from tests.unit.execution.source_dates._support import (
    TABLE,
    clean,
    config,
    expected_text,
    fixture,
    malformed_blob,
)


class Spy:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls = 0
        original = profile_pkg.profile_source

        def counted(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(profile_pkg, "profile_source", counted)


class Loader:
    """Declared for the table but never needed: the resident table serves it."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, name: str) -> pa.Table:
        self.calls += 1
        return clean()


def _run(resident: pa.Table, declared: pa.Schema) -> Any:
    return run_pipeline(
        config(),
        {TABLE: resident},
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
        tuning=RunTuning(byte_estimate_routing=False, probe_routing=False),
        source_loader=Loader(),
        source_loader_schemas={TABLE: declared},
    )


@pytest.mark.parametrize("name", ["Z", "B"])
def test_a_clean_declaration_does_not_hide_a_bad_resident_schema(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    resident = fixture(name)
    declared = resident.schema.remove_metadata()
    assert resident.schema.equals(declared) and resident.schema.metadata != declared.metadata
    profiled = Spy(monkeypatch)
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(resident, declared)
    assert str(caught.value) == expected_text(name)
    assert profiled.calls == 0


def test_the_equal_schema_case_is_the_one_a_merge_would_hide() -> None:
    bad, declared = malformed_blob(), clean().schema
    assert bad.schema.equals(declared)
    assert bad.schema.metadata != declared.metadata


def test_clean_metadata_on_both_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    profiled = Spy(monkeypatch)
    result = _run(clean(), clean().schema)
    assert result.outputs[TABLE].num_rows == 2
    assert profiled.calls >= 1


def test_the_resident_schema_is_judged_apart_from_the_merged_one() -> None:
    """The capability keeps the merged input alone for names: a table both name is not counted
    twice, and the resident admission input leaves no trace in `inputs`."""
    request = DeclarationRequest.for_run(config(), {TABLE: clean().schema}, {TABLE: clean().schema})
    declared = prepare_declared_sources(request, date_reads=lambda entry: frozenset({"c"}))
    assert [(i.table, i.origin) for i in declared.inputs if i.origin != "descriptor"] == [
        (TABLE, "supplied")
    ]
