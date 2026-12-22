"""engine-v2 S10 slice 3b: format_rules + composite_coherence scans."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pyarrow as pa

from decoy_engine.generation.composite import load_locality_table
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from decoy_engine.validation.post._checks._composite_coherence import run_composite_coherence
from decoy_engine.validation.post._checks._format_rules import run_format_rules
from decoy_engine.validation.post._scan import ScanContext

_REG = get_default_registry()
_GRAPH = RelationshipGraph(edges=(), ordering=())
_NS = NamespaceRegistry(bindings=())


def _seed(provider: str, keep: bool = False) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy="faker",
        provider=provider,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(("keep", ["state"]),) if keep else (),
        coherent_with=(),
    )


def _ctx(
    table: str, plan_cols: tuple[tuple[str, ColumnSeed], ...], output: pa.Table
) -> ScanContext:
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=b"\x00" * 8,
            per_table=((table, TableSeed(per_column=plan_cols, per_group=())),),
        )
    )
    return ScanContext(
        plan=plan,  # type: ignore[arg-type]
        outputs={table: output},
        sources={table: output},
        profile=SimpleNamespace(tables=()),  # type: ignore[arg-type]
        registry=_REG,
        relationship_graph=_GRAPH,
        namespace_registry=_NS,
    )


class TestFormatRules:
    def test_valid_regulated_format_passes(self) -> None:
        ctx = _ctx(
            "people",
            (("ssn", _seed("synthetic_ssn")),),
            pa.table({"ssn": ["123-45-6789", "000-12-3456"]}),
        )
        outcome = run_format_rules(ctx)
        assert outcome.failed is False
        assert outcome.warnings == ()

    def test_malformed_regulated_format_hard_fails(self) -> None:
        ctx = _ctx(
            "people",
            (("ssn", _seed("synthetic_ssn")),),
            pa.table({"ssn": ["123-45-6789", "not-an-ssn"]}),
        )
        outcome = run_format_rules(ctx)
        assert outcome.failed is True  # synthetic_ssn is regulated (blocklist_validators)
        assert any(w.code == "format_rule_violation" for w in outcome.warnings)

    def test_provider_without_format_regex_skipped(self) -> None:
        ctx = _ctx(
            "people",
            (("email", _seed("person_email")),),  # faker -> format_regex is None
            pa.table({"email": ["literally anything", "x"]}),
        )
        outcome = run_format_rules(ctx)
        assert outcome.failed is False
        assert outcome.warnings == ()


class TestCompositeCoherence:
    def test_name_email_coherent_passes(self) -> None:
        cols = ("first_name", "last_name", "email")
        ctx = _ctx(
            "people",
            tuple((c, _seed("composite_name_email")) for c in cols),
            pa.table(
                {
                    "first_name": ["Anna"],
                    "last_name": ["Lee"],
                    "email": ["anna.lee@x.com"],
                }
            ),
        )
        outcome = run_composite_coherence(ctx)
        assert outcome.failed is False
        report = outcome.composite_coherence["people:composite_name_email"]
        assert report.total_rows == 1 and report.incoherent_rows == 0

    def test_name_email_incoherent_fails(self) -> None:
        cols = ("first_name", "last_name", "email")
        ctx = _ctx(
            "people",
            tuple((c, _seed("composite_name_email")) for c in cols),
            pa.table(
                {"first_name": ["Anna"], "last_name": ["Lee"], "email": ["wrong.handle@x.com"]}
            ),
        )
        outcome = run_composite_coherence(ctx)
        assert outcome.failed is True
        assert outcome.composite_coherence["people:composite_name_email"].incoherent_rows == 1

    def test_city_state_zip_in_table_passes(self) -> None:
        city, state, zip_code = next(iter(load_locality_table()))
        cols = ("city", "state", "zip")
        ctx = _ctx(
            "locations",
            tuple((c, _seed("composite_city_state_zip")) for c in cols),
            pa.table({"city": [city], "state": [state], "zip": [zip_code]}),
        )
        outcome = run_composite_coherence(ctx)
        assert outcome.failed is False
        assert (
            outcome.composite_coherence["locations:composite_city_state_zip"].incoherent_rows == 0
        )

    def test_city_state_zip_not_in_table_fails(self) -> None:
        cols = ("city", "state", "zip")
        ctx = _ctx(
            "locations",
            tuple((c, _seed("composite_city_state_zip")) for c in cols),
            pa.table({"city": ["Nowheresville"], "state": ["ZZ"], "zip": ["00000"]}),
        )
        outcome = run_composite_coherence(ctx)
        assert outcome.failed is True
        assert (
            outcome.composite_coherence["locations:composite_city_state_zip"].incoherent_rows == 1
        )


class TestLocalityKeep:
    """AT-L6: the coherence scan reads a kept state as its code."""

    @staticmethod
    def _run(provider: str, rows: dict[str, list[Any]], keep: bool, passthrough: bool = True):
        """`keep` asks for the state on the masked members. The state column is passthrough
        unless `passthrough` is false (then it is a masked member like the others)."""
        passed = dataclasses.replace(_seed(provider), strategy="passthrough", provider=None)
        cols = tuple(
            (c, passed if keep and passthrough and c == "state" else _seed(provider, keep))
            for c in rows
        )
        ctx = _ctx("t", cols, pa.table(rows))
        outcome = run_composite_coherence(ctx)
        return outcome, outcome.composite_coherence[f"t:{provider}"]

    @staticmethod
    def _row(state: str) -> tuple[str, str, str]:
        return next(t for t in load_locality_table() if t[1] == state)

    def test_a_kept_state_spelled_as_a_name_passes(self) -> None:
        city, _state, zip_code = self._row("TX")
        outcome, report = self._run(
            "composite_city_state_zip",
            {"city": [city], "state": ["Texas"], "zip": [zip_code]},
            keep=True,
        )
        assert outcome.failed is False and report.total_rows == 1

    def test_a_city_and_zip_of_another_state_beside_a_kept_state_fail(self) -> None:
        city, _state, zip_code = self._row("NC")
        outcome, report = self._run(
            "composite_city_state_zip",
            {"city": [city], "state": ["TX"], "zip": [zip_code]},
            keep=True,
        )
        assert outcome.failed is True and report.incoherent_rows == 1

    def test_an_unknown_kept_state_checks_the_city_and_zip_pair(self) -> None:
        city, _state, zip_code = self._row("NC")
        ok, _ = self._run(
            "composite_city_state_zip",
            {"city": [city], "state": ["N/A"], "zip": [zip_code]},
            keep=True,
        )
        bad, report = self._run(
            "composite_city_state_zip",
            {"city": ["Nowheresville"], "state": ["N/A"], "zip": ["00000"]},
            keep=True,
        )
        assert ok.failed is False
        assert bad.failed is True and report.incoherent_rows == 1

    def test_each_address_provider_checks_a_null_state_by_its_keep(self) -> None:
        city, _state, zip_code = self._row("NC")
        for provider, extra in (
            ("composite_city_state_zip", {}),
            ("composite_address", {"street_address": ["1 Main St"]}),
        ):
            real = {**extra, "city": [city], "state": [None], "zip": [zip_code]}
            bad = {**extra, "city": [city], "state": [None], "zip": ["00000"]}
            # Full mask with a preserved null state: the row is skipped.
            full, full_report = self._run(provider, real, keep=False)
            assert full.failed is False and full_report.total_rows == 0
            # Kept null state: the real pair passes, a corrupted pair fails.
            kept, kept_report = self._run(provider, real, keep=True)
            assert kept.failed is False and kept_report.total_rows == 1
            broken, broken_report = self._run(provider, bad, keep=True)
            assert broken.failed is True and broken_report.incoherent_rows == 1

    def test_a_masked_state_is_not_relaxed_by_keep_on_its_peers(self) -> None:
        city, _state, zip_code = self._row("TX")
        for provider in ("composite_city_state_zip", "composite_address"):
            extra = {"street_address": ["1 Main St"]} if provider == "composite_address" else {}
            named = {**extra, "city": [city], "state": ["Texas"], "zip": [zip_code]}
            unknown = {**extra, "city": [city], "state": ["N/A"], "zip": [zip_code]}
            for rows in (named, unknown):
                outcome, report = self._run(provider, rows, keep=True, passthrough=False)
                assert outcome.failed is True and report.incoherent_rows == 1

    def test_an_integer_zip_is_incoherent_for_both_providers(self) -> None:
        city, state, zip_code = self._row("TX")
        for provider in ("composite_city_state_zip", "composite_address"):
            extra = {"street_address": ["1 Main St"]} if provider == "composite_address" else {}
            rows = {**extra, "city": [city], "state": [state], "zip": [int(zip_code)]}
            for keep in (False, True):
                outcome, report = self._run(provider, rows, keep=keep)
                assert outcome.failed is True and report.incoherent_rows == 1
