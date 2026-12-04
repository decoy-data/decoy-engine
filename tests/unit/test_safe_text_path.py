"""F31 AE1a2: the path rules behind ``SafePath.local_display`` (plan rev 2.1, table D).

A path prints only when it reads as a local path. Anything that could carry a credential, a host
or a query is withheld. The rules run reject first, then accept.
"""

from __future__ import annotations

import string
from pathlib import Path, PureWindowsPath

import pytest

from decoy_engine._safe_text import _name
from decoy_engine._safe_text._path import local_display_text

_AZURE = "DefaultEndpointsProtocol=https;AccountName=demo;AccountKey=hunter2;EndpointSuffix=x.net"

# input -> printed text, or None when withheld
_TABLE_D: dict[str, str | None] = {
    # printed
    "relative/x.csv": "relative/x.csv",
    "C:\\data\\x.csv": "C:\\data\\x.csv",
    "C:/data/x.csv": "C:/data/x.csv",
    "C:\\x": "C:\\x",
    "dir.v2/x-1_a.csv": "dir.v2/x-1_a.csv",
    "my data/x y.csv": "my data/x y.csv",
    # withheld by the allowlist: `@`, `#`, `%`, `~`, a lone drive colon, Unicode names
    "/data/orders@2026.csv": None,
    "report#1.csv": None,
    "a%20b.csv": None,
    "~/x.csv": None,
    "C:foo": None,
    "1:/x": None,
    ":/x": None,
    "ordenes_a\u00f1o.csv": None,
    # Codex round on 5de15971: three more credential spellings
    "dir/user:CANARY PHRASE@host/file": None,
    "app/CANARY@db.example:1521/service": None,
    "x://CANARY@host/file": None,
    # withheld: network shares and every URL, `file:` included (scan_locator classes them
    # network or url; the first AE1a2 rules printed UNC and file URLs)
    "\\\\server\\share\\x.csv": None,
    "file:///data/x.csv": None,
    "file://localhost/data/x.csv": None,
    "\\\\?\\C:\\x": None,
    # withheld: URLs, hosts and userinfo
    "s3://u:p@b/k": None,
    "postgresql://u:p@h:5432/db": None,
    "https://h/x?sig=abc": None,
    "//host/share/x": None,
    "file://remote/x": None,
    "/data/x.csv?token=1": None,
    "/data/x.csv?sig": None,
    "C:/x?sig": None,
    "user:pw@host:5432/db": None,
    "host:5432/db": None,
    "orders:2026.csv": None,
    "//u:p@h:5432/db": None,
    "x://u:p@h/k": None,
    "C:/x?token=1": None,
    "\\\\u:p@host\\share\\x": None,
    " /x": None,
    "/x ": None,
    "dir/u:p@h": None,
    "dir/:p@h": None,
    "dir/u::p@h": None,
    ":p@h": None,
    "u::p@h": None,
    "C:\\data\\a:b@c": None,
    "s3:/u:p@b/k": None,
    "dir/ab://y": None,
    # rule 2b: connection-string characters
    _AZURE: None,
    "Server=h;Database=d;Password=hunter2;": None,
    "host=db password=hunter2 dbname=x": None,
    "orders;2026.csv": None,
    # shape limits
    "": None,
    "a\nb": None,
    "a\tb": None,
}


@pytest.mark.parametrize("raw", sorted(_TABLE_D), ids=lambda raw: repr(raw)[:40])
def test_table_d_row(raw: str) -> None:
    assert local_display_text(raw) == _TABLE_D[raw]


def test_a_path_object_prints_and_a_remote_one_is_withheld() -> None:
    assert local_display_text(Path("relative/x.csv")) == "relative/x.csv"
    assert local_display_text(Path("s3://u:p@b/k")) is None  # str() gives "s3:/u:p@b/k"
    assert local_display_text(PureWindowsPath("C:/data/x.csv")) == "C:\\data\\x.csv"


def test_a_file_url_with_a_credential_is_withheld() -> None:
    assert local_display_text("file://u:p@localhost/data/x.csv") is None


def test_the_length_limit_is_512_characters() -> None:
    assert local_display_text("a" * 512) == "a" * 512
    assert local_display_text("a" * 513) is None


@pytest.mark.parametrize("value", [None, 12, b"/data/x.csv", object(), ["/data/x.csv"]])
def test_a_non_path_value_is_withheld(value: object) -> None:
    assert local_display_text(value) is None


def test_a_str_subclass_is_withheld_without_running_its_methods() -> None:
    class Lying(str):
        def isprintable(self) -> bool:  # a subclass must not choose the answer
            raise RuntimeError("subclass method ran")

    assert local_display_text(Lying("/data/x.csv")) is None


def test_a_path_like_that_returns_bytes_is_withheld() -> None:
    class Bytes:
        def __fspath__(self) -> bytes:
            return b"/data/x.csv"

    assert local_display_text(Bytes()) is None


def test_any_character_outside_the_allowlist_withholds_the_path() -> None:
    allowed = set(string.ascii_letters + string.digits + " _.-/\\")
    for code in range(0x2600):
        char = chr(code)
        if char in allowed:
            continue
        for template in ("dir/{}x.csv", "{}x.csv", "dir/x.csv{}", "C:/{}x.csv"):
            assert local_display_text(template.format(char)) is None, hex(code)


@pytest.mark.parametrize(
    "text", ["a:/x", "C::/x", "C:x", "C:", "dir/C:/x", "dir:/x", "CC:/x", " :/x", "C:/x:y"]
)
def test_a_colon_prints_only_as_a_drive_prefix(text: str) -> None:
    assert local_display_text(text) is None


def test_reasons_re_exports_the_leafs_name_rule_by_identity() -> None:
    from decoy_engine import reasons

    assert reasons.approve_name is _name.approve_name
    assert reasons.MAX_NAME_LEN is _name.MAX_NAME_LEN
