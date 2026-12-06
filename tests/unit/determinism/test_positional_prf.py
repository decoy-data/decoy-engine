"""Known answers and key separation for the positional PRF reference (NATIVE-THREADS-DEFAULT S2a).

The expected values come from `decoy-engine-native/vectors/positional_prf_kat.json`. Every case is
also recomputed here from `cryptography` AES-ECB and HKDF used directly, so the module under test
is checked against a third computation and not only against its own generator.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from decoy_engine.determinism import (
    POSITIONAL_SITES,
    DeriveContext,
    DeterminismError,
    PositionalPrfContext,
    derive_positional_indices,
    positional_prf_key,
)

KAT_PATH = (
    Path(__file__).resolve().parents[3]
    / "decoy-engine-native"
    / "vectors"
    / "positional_prf_kat.json"
)
TAG = "positional-prf/v1"
SALT = b"decoy-engine/positional-prf/v1"
ROOT8 = bytes(range(8))
ROOT32 = bytes(range(32))
MULTIBYTE = "café.地区"


# --- strict model of the known-answer file ---------------------------------------------------


def _hex(value: Any, *, size: int | tuple[int, ...]) -> bytes:
    sizes = (size,) if isinstance(size, int) else size
    if not isinstance(value, str) or len(value) // 2 not in sizes or len(value) % 2:
        raise ValueError("hex field has the wrong shape")
    return bytes.fromhex(value)


def _int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("expected an int")
    return value


def _pos(value: Any) -> int:
    if not isinstance(value, str) or not value.isdigit():
        raise ValueError("position must be a decimal string")
    return int(value)


@dataclass(frozen=True)
class KeyCase:
    root: bytes
    namespace: str
    key: bytes


@dataclass(frozen=True)
class IndexCase:
    name: str
    root: bytes
    namespace: str
    site: str
    code: int
    positions: list[int]
    pool_size: int
    expected: list[int]


@dataclass(frozen=True)
class ErrorCase:
    name: str
    root: bytes
    namespace: str
    pool_size: int
    code: str


def load_kat(raw: dict[str, Any]) -> tuple[list[KeyCase], list[IndexCase], list[ErrorCase]]:
    if raw.get("tag") != TAG:
        raise ValueError("unknown positional PRF tag")
    keys = [
        KeyCase(_hex(c["root_hex"], size=(8, 32)), c["namespace"], _hex(c["key_hex"], size=32))
        for c in raw["key_cases"]
    ]
    indexes = [
        IndexCase(
            c["name"],
            _hex(c["root_hex"], size=(8, 32)),
            c["namespace"],
            c["site"],
            _int(c["code"]),
            [_pos(p) for p in c["positions"]],
            _int(c["pool_size"]),
            [_int(i) for i in c["expected_index"]],
        )
        for c in raw["index_cases"]
    ]
    errors = [
        ErrorCase(
            c["name"],
            bytes.fromhex(c["root_hex"]),
            c["namespace"],
            _int(c["pool_size"]),
            c["expected_error_code"],
        )
        for c in raw["error_cases"]
    ]
    return keys, indexes, errors


RAW = json.loads(KAT_PATH.read_text(encoding="utf-8"))
KEY_CASES, INDEX_CASES, ERROR_CASES = load_kat(RAW)


# --- the third computation -------------------------------------------------------------------


def third_key(root: bytes, namespace: str) -> bytes:
    ns = namespace.encode("utf-8")
    return HKDF(
        algorithm=SHA256(), length=32, salt=SALT, info=len(ns).to_bytes(4, "big") + ns
    ).derive(root)


def third_indices(
    root: bytes, namespace: str, code: int, positions: list[int], pool_size: int
) -> list[int]:
    enc = Cipher(algorithms.AES(third_key(root, namespace)), modes.ECB()).encryptor()  # noqa: S305
    out = []
    for position in positions:
        block = code.to_bytes(8, "big") + position.to_bytes(8, "big")
        out.append(int.from_bytes(enc.update(block)[:8], "big") % pool_size)
    return out


# --- known answers (A7, Python half) ---------------------------------------------------------


def test_kat_covers_the_plan_vectors() -> None:
    assert {len(c.root) for c in KEY_CASES} == {8, 32}
    assert MULTIBYTE in {c.namespace for c in KEY_CASES}
    assert {c.code for c in INDEX_CASES} == {1, 2, 3}
    positions = {p for c in INDEX_CASES for p in c.positions}
    assert {0, 1, 2**32, 2**64 - 1} <= positions
    assert {1, 7, 10_000, 2**31} <= {c.pool_size for c in INDEX_CASES}


def test_canonical_inventory_ids_resolve_to_their_codes() -> None:
    pos = np.arange(3, dtype=np.uint64)
    for inventory_id, code in (
        ("mask.faker_nondeterministic", 1),
        ("mask.categorical_nondeterministic", 2),
        ("mask.faker_computed_position", 3),
    ):
        got = derive_positional_indices(
            ROOT8, "n", site=inventory_id, positions=pos, pool_size=1000
        )
        assert got.tolist() == third_indices(ROOT8, "n", code, [0, 1, 2], 1000)


def test_site_table_is_the_plan_table() -> None:
    assert dict(POSITIONAL_SITES) == {
        "mask.faker_nondeterministic": 1,
        "mask.categorical_nondeterministic": 2,
        "mask.faker_computed_position": 3,
    }
    assert {c.site: c.code for c in INDEX_CASES} == dict(POSITIONAL_SITES)


@pytest.mark.parametrize("case", KEY_CASES, ids=lambda c: f"{len(c.root)}-{c.namespace}")
def test_key_matches_kat_and_third_computation(case: KeyCase) -> None:
    assert positional_prf_key(case.root, case.namespace) == case.key
    assert third_key(case.root, case.namespace) == case.key


@pytest.mark.parametrize("case", INDEX_CASES, ids=lambda c: c.name)
def test_indices_match_kat_and_third_computation(case: IndexCase) -> None:
    got = derive_positional_indices(
        case.root,
        case.namespace,
        site=case.site,
        positions=np.array(case.positions, dtype=np.uint64),
        pool_size=case.pool_size,
    )
    assert got.dtype == np.uint64
    assert got.tolist() == case.expected
    assert (
        third_indices(case.root, case.namespace, case.code, case.positions, case.pool_size)
        == case.expected
    )


def test_context_matches_the_function_and_is_reusable() -> None:
    ctx = PositionalPrfContext.for_namespace(ROOT32, "pool.city")
    pos = np.arange(50, dtype=np.uint64)
    first = ctx.indices("mask.categorical_nondeterministic", pos, pool_size=1000)
    again = ctx.indices("mask.categorical_nondeterministic", pos, pool_size=1000)
    direct = derive_positional_indices(
        ROOT32, "pool.city", site="mask.categorical_nondeterministic", positions=pos, pool_size=1000
    )
    assert first.tolist() == again.tolist() == direct.tolist()


def test_empty_positions_give_an_empty_array() -> None:
    out = derive_positional_indices(
        ROOT8,
        "n",
        site="mask.faker_nondeterministic",
        positions=np.empty(0, np.uint64),
        pool_size=5,
    )
    assert out.shape == (0,)
    assert out.dtype == np.uint64


def test_pool_size_one_is_all_zero_and_results_stay_in_range() -> None:
    pos = np.arange(1000, dtype=np.uint64)
    one = derive_positional_indices(
        ROOT8, "n", site="mask.faker_nondeterministic", positions=pos, pool_size=1
    )
    assert not one.any()
    seven = derive_positional_indices(
        ROOT8, "n", site="mask.faker_nondeterministic", positions=pos, pool_size=7
    )
    assert int(seven.max()) < 7
    assert set(seven.tolist()) == set(range(7))


def test_site_root_and_namespace_each_change_the_draw() -> None:
    pos = np.arange(2000, dtype=np.uint64)

    def draw(root: bytes, ns: str, site: str) -> np.ndarray:
        return derive_positional_indices(root, ns, site=site, positions=pos, pool_size=2**40)

    base = draw(ROOT8, "n", "mask.faker_nondeterministic")
    for other in (
        draw(ROOT8, "n", "mask.categorical_nondeterministic"),
        draw(bytes(8), "n", "mask.faker_nondeterministic"),
        draw(ROOT8, "m", "mask.faker_nondeterministic"),
    ):
        assert float(np.mean(other != base)) > 0.99


# --- key separation (A8) ---------------------------------------------------------------------


def _hmac_key(root: bytes, namespace: str) -> bytes:
    return DeriveContext.for_column(root, namespace)._hmac_key


def test_prf_key_differs_from_the_hmac_keys() -> None:
    prf = positional_prf_key(ROOT32, "foo")
    assert prf != _hmac_key(ROOT32, "foo")
    assert prf != _hmac_key(ROOT32, "decoy/positional-prf/v1foo")


def test_length_prefix_separates_namespaces() -> None:
    assert positional_prf_key(ROOT32, "ab") != positional_prf_key(ROOT32, "a")
    # Without the 4-byte prefix the info of "ab" would be a prefix-extension of "a".
    unprefixed = HKDF(algorithm=SHA256(), length=32, salt=SALT, info=b"ab").derive(ROOT32)
    assert positional_prf_key(ROOT32, "ab") != unprefixed


# --- refusals and value-free errors (P6) -----------------------------------------------------


@pytest.mark.parametrize("case", ERROR_CASES, ids=lambda c: c.name)
def test_refusals_match_the_kat_codes(case: ErrorCase) -> None:
    with pytest.raises(DeterminismError) as info:
        derive_positional_indices(
            case.root,
            case.namespace,
            site="mask.faker_nondeterministic",
            positions=np.arange(3, dtype=np.uint64),
            pool_size=case.pool_size,
        )
    assert info.value.code == case.code


def test_pool_size_is_checked_before_the_root() -> None:
    with pytest.raises(DeterminismError) as info:
        derive_positional_indices(
            bytes(16),
            "n",
            site="mask.faker_nondeterministic",
            positions=np.zeros(1, np.uint64),
            pool_size=0,
        )
    assert info.value.code == "pool_size_invalid"


def test_unknown_site_and_bad_positions_are_refused() -> None:
    with pytest.raises(ValueError, match="unknown positional site"):
        derive_positional_indices(
            ROOT8, "n", site="nope", positions=np.zeros(1, np.uint64), pool_size=5
        )
    with pytest.raises(TypeError, match="uint64"):
        derive_positional_indices(
            ROOT8,
            "n",
            site="mask.faker_nondeterministic",
            positions=np.zeros(1, np.int64),
            pool_size=5,
        )


def test_errors_carry_no_root_key_or_position() -> None:
    root = bytes.fromhex("a1b2c3d4e5f60718")
    key_hex = positional_prf_key(root, "n").hex()
    with pytest.raises(DeterminismError) as info:
        derive_positional_indices(
            root,
            "",
            site="mask.faker_nondeterministic",
            positions=np.array([987654321], dtype=np.uint64),
            pool_size=5,
        )
    text = f"{info.value!s} {info.value!r}"
    for secret in (root.hex(), key_hex, "987654321"):
        assert secret not in text
    assert info.value.__context__ is None
    # No engine frame the traceback keeps still holds the root.
    tb = info.value.__traceback__
    while tb is not None:
        if "decoy_engine" in tb.tb_frame.f_code.co_filename:
            assert root not in tb.tb_frame.f_locals.values()
        tb = tb.tb_next


# --- strict model of the file ----------------------------------------------------------------


def test_strict_model_refuses_a_bad_file() -> None:
    with pytest.raises(ValueError, match="unknown positional PRF tag"):
        load_kat({**RAW, "tag": "positional-prf/v2"})
    bad_key = json.loads(json.dumps(RAW))
    bad_key["key_cases"][0]["key_hex"] = "ab"
    with pytest.raises(ValueError, match="hex field"):
        load_kat(bad_key)
    bad_int = json.loads(json.dumps(RAW))
    bad_int["index_cases"][0]["pool_size"] = True
    with pytest.raises(ValueError, match="int"):
        load_kat(bad_int)
    bad_pos = json.loads(json.dumps(RAW))
    bad_pos["index_cases"][0]["positions"][0] = True
    with pytest.raises(ValueError, match="position"):
        load_kat(bad_pos)


def test_kat_file_is_stable_text() -> None:
    assert (
        hashlib.sha256(KAT_PATH.read_bytes()).hexdigest()
        == hashlib.sha256((json.dumps(RAW, indent=2) + "\n").encode()).hexdigest()
    )
