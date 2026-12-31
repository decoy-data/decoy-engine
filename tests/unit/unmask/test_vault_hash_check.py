"""Without a statement about the vault, a value comes back only when its hash is the cell.

The config that says `hash` today may not be the config that made the file, and the vault may not
be the file's own. A full-length hash can be computed again, so nothing is taken on the config's
word.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.vault import VaultWriter, load_vault
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.unmask._vault_cases import CASES, Run, cells, mask, mask_case, unmask

UNVERIFIED = "vault_reversed_unverified"
HASHED = CASES["hash"].column


def _report(result: Any, column: str = "v", table: str = "t") -> Any:
    return next(r for r in result.columns if (r.table, r.column) == (table, column))


def _now_says_hash(run: Run) -> None:
    for table in run.config["tables"]:
        for column in table["columns"]:
            if column["name"] == "v":
                column.update(strategy="hash", provider_config={})


@pytest.mark.parametrize("vault_origin", [None, "stated"])
def test_a_config_that_changed_to_hash_gives_no_other_original(
    tmp_path: Path, vault_origin: str | None
) -> None:
    old = mask_case(tmp_path / "old", CASES["redact"], {"v": ["alice", "alice"]})
    other = mask_case(tmp_path / "other", CASES["redact"], {"v": ["bob"]})
    _now_says_hash(old)

    result = unmask(old, other.vault, vault_origin=vault_origin)

    report = _report(result)
    if vault_origin == "stated":  # the caller's word holds, as before
        assert cells(result.outputs["t"], "v") == ["bob", "bob"]
        return
    assert cells(result.outputs["t"], "v") == ["REDACTED", "REDACTED"]
    assert (report.restored, report.left_masked) == (0, 2)
    assert report.status == "vault_miss"
    assert "hash" in report.detail and "bob" not in report.detail


def test_the_cells_that_match_come_back_beside_the_ones_that_do_not(tmp_path: Path) -> None:
    run = mask_case(tmp_path / "run", CASES["hash"], {"v": ["heidi", "ivan"]})
    other = mask_case(tmp_path / "other", CASES["redact"], {"v": ["bob"]})
    token = cells(run.masked["t"], "v")[0]
    mixed = Run(
        run.config, run.source, {"t": pa.table({"v": [token, "REDACTED", "zzz"]})}, run.vault
    )
    result = unmask(mixed, _merged_vault(tmp_path / "both.bin", run, other))

    assert cells(result.outputs["t"], "v") == ["heidi", "REDACTED", "zzz"]
    report = _report(result)
    assert (report.restored, report.left_masked) == (1, 2)
    assert report.status == UNVERIFIED
    assert report.detail.endswith(
        "from the run of these values; 1 of 3 values have a vault entry that does not hash to "
        "them; left masked; 1 of 3 values not in the vault; left masked"
    )


@pytest.mark.parametrize(
    "values",
    [
        pa.array([0, 7, -12, 2**62], pa.int64()),
        pa.array([True, False]),
        pa.array([Decimal("1.50"), Decimal("-3.00")], pa.decimal128(10, 2)),
        pa.array([dt.date(2024, 1, 31), dt.date(1999, 12, 1)], pa.date32()),
        pa.array(
            [dt.datetime(2024, 1, 31, 10, 0, 1, 5), dt.datetime(2024, 6, 1)],
            pa.timestamp("us", tz="UTC"),
        ),
        pa.array(["", " 7", "007", "True"]),
        pa.array([dt.datetime(2024, 1, 31, 10, 0, 1)], pa.timestamp("s", tz="America/New_York")),
        pa.array([dt.time(10, 30), dt.time(0, 0, 0, 5)], pa.time64("us")),
    ],
    ids=["int", "bool", "decimal", "date", "timestamp", "text", "zoned", "time"],
)
def test_the_values_of_every_hashable_type_still_come_back(
    tmp_path: Path, values: pa.Array
) -> None:
    run = mask(tmp_path, {"t": ({"v": values}, [HASHED])})

    result = unmask(run)

    assert cells(result.outputs["t"], "v") == cells(run.source["t"], "v")
    assert _report(result).left_masked == 0


def test_a_gate_removed_from_the_config_changes_no_raw_cell(tmp_path: Path) -> None:
    gated = {**HASHED, "when": "keep == 'n'"}
    columns = [gated, {"name": "keep", "strategy": "passthrough"}]
    run = mask(tmp_path / "run", {"t": ({"v": ["heidi", "ivan"], "keep": ["n", "y"]}, columns)})
    other = mask_case(tmp_path / "other", CASES["redact"], {"v": ["bob"]})
    del run.config["tables"][0]["columns"][0]["when"]
    token, raw = cells(run.masked["t"], "v")

    own = unmask(run)
    assert cells(own.outputs["t"], "v") == ["heidi", raw]
    assert (_report(own).restored, _report(own).left_masked) == (1, 1)

    holds_redacted = Run(run.config, run.source, {"t": pa.table({"v": ["REDACTED"]})}, run.vault)
    assert cells(unmask(holds_redacted, other.vault).outputs["t"], "v") == ["REDACTED"]


def test_a_child_key_is_checked_under_its_parents_namespace(tmp_path: Path) -> None:
    child = {"name": "v", "strategy": "from_parent", "namespace": "own", "vault": True}
    edge = {
        "parent": {"table": "p", "columns": ["v"]},
        "children": [{"table": "c", "columns": ["v"]}],
        "orphan_policy": "fail",
        "namespace": "ns",
    }
    run = mask(
        tmp_path,
        {"p": ({"v": ["heidi", "ivan"]}, [HASHED]), "c": ({"v": ["ivan", "heidi"]}, [child])},
        relationships=[edge],
    )

    result = unmask(run)

    assert cells(result.outputs["c"], "v") == ["ivan", "heidi"]
    assert _report(result, table="c").left_masked == 0


def test_one_spelling_of_a_text_comes_back_as_it_was_written(tmp_path: Path) -> None:
    decomposed = unicodedata.normalize("NFD", "café")
    run = mask_case(tmp_path, CASES["hash"], {"v": [decomposed]})

    assert cells(unmask(run).outputs["t"], "v") == [decomposed]


def test_two_spellings_of_one_text_stay_masked(tmp_path: Path) -> None:
    decomposed = unicodedata.normalize("NFD", "café")
    composed = unicodedata.normalize("NFC", decomposed)
    run = mask_case(tmp_path, CASES["hash"], {"v": [decomposed, composed]})
    token = cells(run.masked["t"], "v")[0]

    result = unmask(run)

    assert cells(result.outputs["t"], "v") == [token, token]
    assert _report(result).left_masked == 2


def _merged_vault(path: Path, *runs: Run) -> str:
    key = THROWAWAY_KEY_PROVIDER.mask_key()
    writer = VaultWriter(key)
    for run in runs:
        for (namespace, masked), source in load_vault(run.vault, key)[0].items():
            writer.add([(namespace, masked, source)])
    writer.write(str(path))
    return str(path)


# Texts that read as a timestamp which has no UTC form.
EDGE_TEXTS = ["0001-01-01 00:00:00+01:00", "9999-12-31 23:00:00-01:00"]


@pytest.mark.parametrize("text", EDGE_TEXTS)
def test_a_text_at_the_edge_of_the_calendar_comes_back(tmp_path: Path, text: str) -> None:
    run = mask_case(tmp_path, CASES["hash"], {"v": [text, "heidi"]})

    assert cells(unmask(run).outputs["t"], "v") == [text, "heidi"]


@pytest.mark.parametrize("text", EDGE_TEXTS)
def test_a_wrong_edge_text_stays_masked_beside_a_good_row(tmp_path: Path, text: str) -> None:
    run = mask_case(tmp_path / "run", CASES["hash"], {"v": ["heidi"]})
    other = mask_case(tmp_path / "other", CASES["redact"], {"v": [text]})
    token = cells(run.masked["t"], "v")[0]
    mixed = Run(run.config, run.source, {"t": pa.table({"v": [token, "REDACTED"]})}, run.vault)

    result = unmask(mixed, _merged_vault(tmp_path / "both.bin", run, other))

    assert cells(result.outputs["t"], "v") == ["heidi", "REDACTED"]
    assert (_report(result).restored, _report(result).left_masked) == (1, 1)


def test_a_child_that_spells_its_parents_number_shorter_stays_masked(tmp_path: Path) -> None:
    """1.2 joins 1.20 and takes its token. The vault holds `1.2`, which does not hash to it."""
    child = {"name": "v", "strategy": "from_parent", "namespace": "own", "vault": True}
    edge = {
        "parent": {"table": "p", "columns": ["v"]},
        "children": [{"table": "c", "columns": ["v"]}],
        "orphan_policy": "fail",
        "namespace": "ns",
    }
    parents = pa.array([Decimal("1.20"), Decimal("2.20")], pa.decimal128(20, 2))
    children = pa.array([Decimal("2.2"), Decimal("1.2")], pa.decimal128(20, 1))
    run = mask(
        tmp_path,
        {"p": ({"v": parents}, [HASHED]), "c": ({"v": children}, [child])},
        relationships=[edge],
    )

    result = unmask(run)

    assert cells(result.outputs["p"], "v") == ["1.20", "2.20"]
    assert cells(result.outputs["c"], "v") == cells(run.masked["c"], "v")
    assert _report(result, table="c").status == "vault_miss"
    stated = unmask(run, vault_origin="stated")
    assert cells(stated.outputs["c"], "v") == ["2.2", "1.2"]


def test_the_vault_of_another_run_can_give_its_own_spelling(tmp_path: Path) -> None:
    """The check is a hash match of the normal form, and two spellings share one."""
    decomposed = unicodedata.normalize("NFD", "café")
    composed = unicodedata.normalize("NFC", decomposed)
    run = mask_case(tmp_path / "a", CASES["hash"], {"v": [decomposed]})
    other = mask_case(tmp_path / "b", CASES["hash"], {"v": [composed]})

    assert cells(unmask(run, other.vault).outputs["t"], "v") == [composed]
