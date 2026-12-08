"""The nightly regression-gate shards: each test file belongs to exactly one shard."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests._ci_shard import SHARD_OPTION, parse_shard, selected, shard_of

ROOT = Path(__file__).resolve().parents[3]


def test_unset_keeps_everything() -> None:
    assert parse_shard("") is None
    assert selected("tests/unit/a.py", None)


@pytest.mark.parametrize("bad", ["1", "0/4", "5/4", "a/4", "1/b", "1/0", "-1/4", "1/2/3"])
def test_a_malformed_value_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match=SHARD_OPTION):
        parse_shard(bad)


def test_every_file_lands_in_exactly_one_shard() -> None:
    # A made-up path list: the partition property needs paths, not the repo's real test set
    # (the one rule for which files are tests stays in the sentry registry).
    files = [
        f"tests/{area}/test_case_{i}.py" for area in ("unit", "sentry", "e2e") for i in range(200)
    ]
    for count in (2, 4):
        for rel in files:
            owners = [i for i in range(1, count + 1) if selected(rel, (i, count))]
            assert owners == [shard_of(rel, count)]


def test_the_workflow_passes_the_shard_to_both_pytest_commands() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "shard: [1, 2, 3, 4]" in text
    assert text.count(f"{SHARD_OPTION}=${{{{matrix.shard}}}}/4") == 2
    assert "DECOY_TEST_SHARD" not in text


def _collected(*extra: str, env: dict[str, str] | None = None) -> int:
    run = subprocess.run(  # noqa: S603 - fixed argv, this interpreter
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *extra,
         "tests/sentry/parallel"],
        cwd=ROOT, capture_output=True, text=True, check=False, env={**os.environ, **(env or {})},
    )  # fmt: skip
    assert run.returncode == 0, run.stdout[-500:] + run.stderr[-500:]
    return sum("::" in ln for ln in run.stdout.splitlines())


def test_a_child_pytest_collects_its_whole_target_whatever_the_outer_run_is_sharded_to() -> None:
    """The option reaches xdist workers through their arguments, never a child session."""
    whole = _collected(f"{SHARD_OPTION}=1/1")
    assert whole > 20
    assert _collected() == whole
    # a stale value in the environment must not shard a child: the env route stays dead
    assert _collected(env={"DECOY_TEST_SHARD": "3/4"}) == whole
