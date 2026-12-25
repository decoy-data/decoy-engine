"""The Arrow CSV text reader never differs silently from the pandas reader a run uses today."""

from __future__ import annotations

import importlib.util
import random
from collections import Counter
from pathlib import Path

import pytest

from ._corpus import CASES, PACK, SUFFIX, Case
from ._generate import BATCH_SIZES, generate
from ._oracle import Read, Refused, lazy_outcome, new_outcome, old_outcome

_HAS_ZSTANDARD = importlib.util.find_spec("zstandard") is not None


def _write(tmp_path: Path, data: bytes, codec: str | None) -> Path:
    path = tmp_path / f"source.csv{SUFFIX[codec]}"
    path.write_bytes(data)
    return path


def _codecs(case: Case) -> tuple[str | None, ...]:
    return (case.codec,) if case.codec else tuple(PACK)


def _expected(case: Case, codec: str | None) -> str:
    if case.verdict.startswith("new_accepts:zstd") and _HAS_ZSTANDARD:
        return "equal"
    # pandas needs the optional zstandard package for `.zst`.
    if codec == "zstd" and case.codec is None and case.verdict == "equal" and not _HAS_ZSTANDARD:
        return "new_accepts:zstd"
    return case.verdict


def _check_old(case: Case, codec: str | None, batch_rows: int, old: Read | Refused) -> None:
    recorded = case.old
    if batch_rows == 1 and case.old_in_single_rows:
        recorded = case.old_in_single_rows
    if recorded == "same":
        recorded = case.verdict.removeprefix("refused:")
    if codec == "zstd" and case.codec is None and not _HAS_ZSTANDARD:
        recorded = "ImportError"
    assert (old.code if isinstance(old, Refused) else "reads") == recorded, (codec, batch_rows, old)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_corpus_verdicts(case: Case, tmp_path: Path) -> None:
    for codec in _codecs(case):
        data = case.data if case.codec else PACK[codec](case.data)
        path = _write(tmp_path, data, codec)
        expected = _expected(case, codec)
        for batch_rows in BATCH_SIZES:
            old = old_outcome(path, case.dialect, batch_rows)
            assert lazy_outcome(path, case.dialect, batch_rows) == old, "the oracle has drifted"
            projections: list[list[str] | None] = [None]
            if isinstance(old, Read) and len(old.names) > 1 and len(old.names) < 100:
                projections.append([old.names[-1], old.names[0]])
            for columns in projections:
                if columns is not None:
                    old = old_outcome(path, case.dialect, batch_rows, columns)
                    assert lazy_outcome(path, case.dialect, batch_rows, columns) == old
                for block in case.blocks:
                    new = new_outcome(
                        data,
                        case.dialect,
                        batch_rows,
                        block_bytes=block,
                        codec=codec,
                        columns=columns,
                    )
                    where = (codec, batch_rows, block, columns)
                    if expected == "equal":
                        assert isinstance(new, Read), (where, new)
                        assert new == old, where
                    elif expected.startswith("new_accepts:"):
                        assert isinstance(old, Refused), (where, old)
                        assert isinstance(new, Read), (where, new)
                    else:
                        assert new == Refused(expected.removeprefix("refused:")), (where, new)
                        if columns is None:
                            _check_old(case, codec, batch_rows, old)


_COUNT_DEFECTS = {"short", "long", "split", "ws_line", "unterminated"}
_EXPLAINS = {
    "source_file.column_count_mismatch": _COUNT_DEFECTS,
    "source_file.lone_cr": {"lone_cr"},
    "source_file.nul_byte": {"nul"},
    "csv_malformed:unterminated_quote": {"unterminated"},
    "csv_malformed:whitespace_line": {"ws_line"},
    "csv_malformed:header_collision": {"colliding_header"},
    "csv_record_exceeds_max_row_bytes": {"long_record", "unterminated"},
}


def _run_generated(count: int, tmp_path: Path) -> None:
    counts: Counter[str] = Counter()
    seeds = (1, 2, 3)
    path = tmp_path / "source.csv"
    for seed in seeds:
        rng = random.Random(seed)  # a reproducible corpus, not a secret
        for index in range(count // len(seeds)):
            made = generate(rng)
            path.write_bytes(made.data)
            old = old_outcome(path, made.dialect, made.batch_rows)
            if index % 7 == 0:
                assert lazy_outcome(path, made.dialect, made.batch_rows) == old, made.data
                counts["oracle compared"] += 1
            new = new_outcome(
                made.data, made.dialect, made.batch_rows, block_bytes=made.block_bytes
            )
            detail = (seed, index, made.data, made.dialect, made.block_bytes, made.defects)
            if isinstance(old, Read) and isinstance(new, Read):
                assert old == new, ("both accept and differ", detail, old, new)
                counts["equal"] += 1
            elif isinstance(old, Refused) and isinstance(new, Refused):
                counts["both refuse"] += 1
            elif isinstance(new, Refused):
                explains = _EXPLAINS.get(new.code, set())
                assert explains & made.defects, ("unexplained refusal", new.code, detail)
                counts[f"new refuses: {new.code}"] += 1
            else:
                assert made.blank_headerless_column, ("unclassified new accept", detail, old)
                counts["new accepts: headerless blank cells"] += 1
    total = sum(value for key, value in counts.items() if key != "oracle compared")
    print(f"\n{total} files")
    for key, value in sorted(counts.items()):
        print(f"  {key}: {value} ({value / total:.2%})")
    assert counts["equal"] * 2 > total, counts


def test_a_one_column_file_is_never_recorded_as_holding_a_short_row() -> None:
    # A record cannot have fewer than one field, so nothing was injected there.
    rng = random.Random(1)
    made = [generate(rng) for _ in range(3000)]
    assert [m.data for m in made if m.width == 1 and "short" in m.defects] == []


def test_generated_files_never_differ_silently(tmp_path: Path) -> None:
    _run_generated(3000, tmp_path)


@pytest.mark.slow
@pytest.mark.timeout(1800)
def test_the_full_generated_run(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    if "slow" not in request.config.getoption("-m"):
        pytest.skip("run with -m slow")
    _run_generated(21000, tmp_path)
