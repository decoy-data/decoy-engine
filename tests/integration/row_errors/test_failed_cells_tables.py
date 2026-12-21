"""E6b: a failed cell is kept per table; a table whose row error is hidden still refuses."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.row_errors._jobs import BIG, two_code_tables


class TestFailedCellsAreTableScoped:
    def test_each_table_recovers_by_its_own_records(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = two_code_tables(
            tmp_path, second_values=[101, BIG, None], hide_second=False, mp=monkeypatch
        )
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert result.outputs["u"].column("code").to_pylist() == ["102", None]

    def test_a_table_without_a_record_still_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from decoy_engine.execution._errors import ExecutionError

        with pytest.raises(ExecutionError) as exc:
            two_code_tables(
                tmp_path, second_values=[101, BIG, None], hide_second=True, mp=monkeypatch
            )
        assert exc.value.code == "masked_output_not_convertible"
