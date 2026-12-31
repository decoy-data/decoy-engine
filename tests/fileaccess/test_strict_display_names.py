"""A strict handle's `display` is the safe form of its field key, in every message that prints it.
The grant is still matched on the exact key."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from decoy_engine.errors import ConfigError
from decoy_engine.fileaccess import FileRequest, FileRole, PreopenedFileAccess
from decoy_engine.profile._fixed_width_reader import read_fixed_width_handle
from tests.fileaccess.support import RootRelative

PASSWORD = "made-up-pw-93"
TABLE = f"postgres://admin:{PASSWORD}@db.internal:5432/app"
KEY = f"sources.{TABLE}.path"
SAFE = "sources.<name>.path"
LAYOUT = {"columns": [{"name": "a", "start": 0, "width": 3, "type": "int"}]}


@pytest.fixture
def world(tmp_path: Path) -> Iterator[tuple[RootRelative, Path]]:
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "in.txt").write_text("abc\n")
    (root / "sub" / "child.txt").write_text("abc\n")
    policy = RootRelative(root)
    try:
        yield policy, root
    finally:
        policy.close()


def _read(path: Path, key: str = KEY) -> FileRequest:
    return FileRequest(FileRole.SOURCE, "read", str(path), key)


@pytest.mark.parametrize(
    ("layout", "error"),
    [(LAYOUT, Exception), ({"columns": [{"name": "a"}]}, ConfigError)],
    ids=["failed-cast", "invalid-layout"],
)
def test_a_reader_message_that_shows_the_handle(
    world: tuple[RootRelative, Path], layout: dict[str, object], error: type[Exception]
) -> None:
    policy, root = world
    with policy.open_read(_read(root / "in.txt")) as handle, pytest.raises(error) as refused:
        read_fixed_width_handle(handle, layout)
    assert str(refused.value).startswith(SAFE)
    assert PASSWORD not in f"{refused.value} {refused.value.args}"


def test_every_strict_handle_has_the_safe_display(world: tuple[RootRelative, Path]) -> None:
    policy, root = world
    with policy.open_read(_read(root / "in.txt")) as handle:
        assert handle.display == SAFE
    with policy.open_dir(
        FileRequest(FileRole.SOURCE, "read_dir", str(root / "sub"), KEY)
    ) as folder:
        assert folder.display == SAFE
        with folder.open_file("child.txt") as child:
            assert child.display == SAFE
    out = policy.output_dir(FileRequest(FileRole.TARGET_OUTPUT, "write", str(root / "out"), KEY))
    assert out.display == SAFE


def test_a_preopened_grant_is_matched_on_the_exact_key(world: tuple[RootRelative, Path]) -> None:
    _, root = world
    file_fd = os.open(root / "in.txt", os.O_RDONLY)
    dir_fd = os.open(root / "sub", os.O_RDONLY | os.O_DIRECTORY)
    try:
        policy = PreopenedFileAccess(
            files={(FileRole.SOURCE, KEY): file_fd}, dirs={(FileRole.SOURCE, KEY): dir_fd}
        )
        with policy.open_read(_read(root / "in.txt")) as handle:
            assert handle.display == SAFE
        with policy.open_dir(FileRequest(FileRole.SOURCE, "read_dir", "sub", KEY)) as folder:
            assert folder.display == SAFE
    finally:
        os.close(file_fd)
        os.close(dir_fd)


def test_an_ordinary_key_is_shown_as_it_is(world: tuple[RootRelative, Path]) -> None:
    policy, root = world
    with policy.open_read(_read(root / "in.txt", "sources.account.id.path")) as handle:
        assert handle.display == "sources.account.id.path"
