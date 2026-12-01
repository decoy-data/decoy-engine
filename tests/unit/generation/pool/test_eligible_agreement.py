"""GEN-STREAM-ALL A1: the generated eligible set keeps the old pairs, and the writer agrees with it.

`pool/_eligible.py` is written by `scripts/faker-determinism/write_eligible.py` from
`certified_pairs.json`. The 135 pairs that S1b-A moved out of `_faker_pool.py` keep the digest they had as a literal.
S1b-B adds only pairs of the group A and B types.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from decoy_engine.execution.physical._shadow_generation import SHADOW_ADMISSIBLE_FAKER_TYPES
from decoy_engine.generation import _faker_pool, _reproducibility
from decoy_engine.generation.pool import POOL_ELIGIBLE_LOCALE_PAIRS, _eligible

ENGINE_ROOT = Path(__file__).resolve().parents[4]
WRITER_PATH = ENGINE_ROOT / "scripts" / "faker-determinism" / "write_eligible.py"

# SHA-256 of the sorted pair list, JSON-encoded with compact separators, taken from the 135-pair
# `POOL_ELIGIBLE_LOCALE_PAIRS` literal in `_faker_pool.py` on main before the move (2026-11-30).
OLD_LITERAL_PAIR_COUNT = 135
OLD_LITERAL_PAIR_DIGEST = "ef720ce70726fbfefd29321e9945a57544940798c861e414705f787cf39b7572"

# The 183 `golden_digests.json` entries of the 40 old types, as they stood before S1b-B.
OLD_GOLDEN_COUNT = 183
OLD_GOLDEN_DIGEST = "3e9ad1cb9ecc55f9b930db05f4810513b43e7f8d54bcf17cddd6abf32c03570f"
GOLDEN_PATH = ENGINE_ROOT / "scripts" / "faker-determinism" / "golden_digests.json"

LOCALES = ("de_DE", "en_GB", "en_US", "es_ES", "fr_FR")

# Section 2 item 4: identifier types never pool.
IDENTIFIER_TYPES = frozenset(
    {"uuid4", "ssn", "credit_card_number", "iban", "ean", "isbn10", "isbn13", "license_plate"}
)


def _load_script(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_writer() -> ModuleType:
    return _load_script("write_eligible", WRITER_PATH)


writer = _load_writer()
NEW_TYPES = frozenset(writer.GROUP_A + writer.GROUP_B)


def _pair_digest(pairs: frozenset[tuple[str, str]]) -> str:
    encoded = json.dumps(sorted(pairs), separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def test_eligible_module_is_the_writer_output() -> None:
    """The committed file is byte for byte what the writer renders for the committed JSON."""
    assert Path(_eligible.__file__).read_text(encoding="utf-8") == writer.expected_text()


def test_eligible_set_equals_the_filtered_certified_rows() -> None:
    rows = json.loads(writer.CERTIFIED_PAIRS_PATH.read_text(encoding="utf-8"))
    expected = frozenset(
        (row["faker_type"], row["locale"])
        for row in rows
        if row["kwargs"] == {} and row["faker_type"] not in _faker_pool.POOL_ELIGIBLE_FAKER_TYPES
    )
    assert expected == _eligible.POOL_ELIGIBLE_LOCALE_PAIRS


def test_the_old_135_pairs_are_a_subset_and_the_difference_is_group_a_and_b() -> None:
    """S1b-B adds pairs of the writer's group A and B types and changes no old pair."""
    new_types = frozenset(writer.GROUP_A + writer.GROUP_B)
    pairs = _eligible.POOL_ELIGIBLE_LOCALE_PAIRS
    old = frozenset(p for p in pairs if p[0] not in new_types)
    assert len(old) == OLD_LITERAL_PAIR_COUNT
    assert _pair_digest(old) == OLD_LITERAL_PAIR_DIGEST
    expected = {(t, loc) for t in new_types if t != "zipcode" for loc in LOCALES}
    expected.add(("zipcode", "en_US"))  # the only locale zipcode certified in
    assert pairs - old == expected
    assert len(expected) == 76


def test_the_key_opt_out_types_are_the_writers_group_a_and_b() -> None:
    assert frozenset(writer.GROUP_A + writer.GROUP_B) == _eligible.KEY_OPT_OUT_TYPES
    assert not _eligible.KEY_OPT_OUT_TYPES & _faker_pool.POOL_ELIGIBLE_FAKER_TYPES


def test_golden_digests_that_existed_before_s1b_b_are_unchanged() -> None:
    """The mechanical stop: a changed old entry means the Faker pin or a pair moved."""
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    kept = {k: v for k, v in golden.items() if k.split("|")[0] not in NEW_TYPES}
    assert len(kept) == OLD_GOLDEN_COUNT
    encoded = json.dumps(sorted(kept.items()), separators=(",", ":")).encode("utf-8")
    assert hashlib.sha256(encoded).hexdigest() == OLD_GOLDEN_DIGEST


def test_one_set_object_reaches_every_caller() -> None:
    assert POOL_ELIGIBLE_LOCALE_PAIRS is _eligible.POOL_ELIGIBLE_LOCALE_PAIRS
    assert _faker_pool.POOL_ELIGIBLE_LOCALE_PAIRS is _eligible.POOL_ELIGIBLE_LOCALE_PAIRS


def test_no_eligible_type_reads_the_clock_or_is_an_identifier() -> None:
    types = {faker_type for faker_type, _ in _eligible.POOL_ELIGIBLE_LOCALE_PAIRS}
    assert not [t for t in types if _reproducibility.is_clock_dependent_faker_type(t)]
    assert not types & IDENTIFIER_TYPES


def test_the_writer_drops_a_legacy_ten_row() -> None:
    legacy = _faker_pool.POOL_ELIGIBLE_FAKER_TYPES
    rows = [
        {"faker_type": "first_name", "locale": "en_US", "kwargs": {}},
        {"faker_type": "bs", "locale": "en_US", "kwargs": {}},
        {"faker_type": "bs", "locale": "de_DE", "kwargs": {"x": 1}},
    ]
    assert writer.eligible_pairs(rows, legacy) == {("bs", "en_US")}


def test_shadow_admissible_set_is_the_legacy_ten() -> None:
    assert SHADOW_ADMISSIBLE_FAKER_TYPES == _faker_pool.POOL_ELIGIBLE_FAKER_TYPES
    paired = {faker_type for faker_type, _ in _eligible.POOL_ELIGIBLE_LOCALE_PAIRS}
    assert not paired & SHADOW_ADMISSIBLE_FAKER_TYPES


@pytest.mark.parametrize("faker_type", sorted(_faker_pool.POOL_ELIGIBLE_FAKER_TYPES))
def test_the_legacy_ten_pool_in_a_locale_the_json_never_names(faker_type: str) -> None:
    named = {locale for _, locale in _eligible.POOL_ELIGIBLE_LOCALE_PAIRS}
    assert "pt_BR" not in named
    assert _faker_pool.pool_eligible(faker_type, "pt_BR", _faker_pool.N_THRESHOLD, opted_out=False)


def test_the_default_matrix_covers_every_committed_golden_key_and_certified_pair() -> None:
    """A run of the default matrix must reproduce both files, or it silently drops rows."""
    driver = _load_script("check_determinism", WRITER_PATH.with_name("check_determinism.py"))
    matrix = {(t, loc) for t in driver.DEFAULT_TYPES for loc in driver.DEFAULT_LOCALES}
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert {tuple(k.split("|")[:2]) for k in golden} <= matrix
    rows = json.loads(writer.CERTIFIED_PAIRS_PATH.read_text(encoding="utf-8"))
    assert {(r["faker_type"], r["locale"]) for r in rows} <= matrix
    assert set(writer.GROUP_A + writer.GROUP_B) <= set(driver.DEFAULT_TYPES)
