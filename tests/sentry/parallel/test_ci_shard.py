"""The nightly regression-gate shards: each test file belongs to exactly one shard."""

from pathlib import Path

import pytest

from tests._ci_shard import SHARD_ENV, parse_shard, selected, shard_of

ROOT = Path(__file__).resolve().parents[3]


def test_unset_keeps_everything() -> None:
    assert parse_shard("") is None
    assert selected("tests/unit/a.py", None)


@pytest.mark.parametrize("bad", ["1", "0/4", "5/4", "a/4", "1/b", "1/0", "-1/4", "1/2/3"])
def test_a_malformed_value_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match=SHARD_ENV):
        parse_shard(bad)


def test_every_file_lands_in_exactly_one_shard() -> None:
    files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")]
    assert len(files) > 100
    for count in (2, 4):
        for rel in files:
            owners = [i for i in range(1, count + 1) if selected(rel, (i, count))]
            assert owners == [shard_of(rel, count)]


def test_the_workflow_shard_count_matches_the_env_value() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "shard: [1, 2, 3, 4]" in text
    assert f"{SHARD_ENV}: ${{{{ matrix.shard }}}}/4" in text
