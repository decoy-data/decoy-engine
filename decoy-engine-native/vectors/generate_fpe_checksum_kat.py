"""Generate the end-to-end FPE checksum KAT corpus from the live Python oracle (K2).

`tests/kat_fpe.rs` reads `fpe_checksum_kat.json` and runs every group through the production
`fpe::fpe_transform_array` in both directions, so a wiring error in the batch path (alphabet,
radix, separator reinsertion, check digit) fails, which a direct call to the FF1 crate would miss.
A group is one batch: a config (scheme, charset, separator mode), the mask key, namespace and
tweak, and 50 rows of `source`, the Python `ciphertext` and the exact Python `inverse`.

Every identifier is valid for its scheme. Digit schemes run over the canonical and the reversed
digit charset; vin runs over ALPHANUM and over the reversed VIN alphabet. A separate group holds
the lowercase check slot: `1M8GDM9AxKP042788` encrypts under ALPHANUM and inverts to the
uppercase `X`.

Usage: `python generate_fpe_checksum_kat.py` writes the file; `--check` compares without writing.
`tests/unit/test_fpe_checksum_kat_regen.py` re-runs `build_corpus` and compares it with the
committed file.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from decoy_engine import checksums
from decoy_engine.determinism import derive
from decoy_engine.transforms.fpe import (
    FF1_KEY_LABEL,
    FF1_TWEAK_SCOPE_COLUMN,
    build_ff1_tweak,
    fpe_decrypt_value,
    fpe_encrypt_value,
)

SEED = 20261129
FORMAT_VERSION = 1
ROWS_PER_GROUP = 50
MASK_KEY = bytes(range(32))
NAMESPACE = "people.identifier"
TWEAK_COLUMN = "identifier"
_DIGITS = "0123456789"
_VIN_ALPHABET = "0123456789ABCDEFGHJKLMNPRSTUVWXYZ"
_ALPHANUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_VIN_REVERSED = "ZYXWVUTSRPNMLKJHGFEDCBA9876543210"
_PATH = Path(__file__).parent / "fpe_checksum_kat.json"

# Body lengths (value without the check digit) per scheme, cycled across the rows of a group.
_BODY_LENGTHS: dict[str, tuple[int, ...]] = {
    "luhn": (6, 9, 12, 15, 18, 21),
    "npi": (9,),
    "ean13": (12,),
    "gtin": (7, 11, 12, 13),
    "isbn13": (12,),
    "vin": (16,),
}
_DIGIT_CHARSETS = (_DIGITS, _DIGITS[::-1])
_CHARSETS: dict[str, tuple[str, ...]] = {
    "luhn": _DIGIT_CHARSETS,
    "npi": _DIGIT_CHARSETS,
    "ean13": _DIGIT_CHARSETS,
    "gtin": _DIGIT_CHARSETS,
    "isbn13": _DIGIT_CHARSETS,
    "vin": (_ALPHANUM, _VIN_REVERSED),
}
_SEPARATOR = "-"
_SEPARATOR_EVERY = 4


def _body(scheme: str, rng: random.Random, index: int) -> str:
    lengths = _BODY_LENGTHS[scheme]
    n = lengths[index % len(lengths)]
    alphabet = _VIN_ALPHABET if scheme == "vin" else _DIGITS
    body = "".join(rng.choice(alphabet) for _ in range(n))
    if scheme == "npi":
        body = rng.choice("12") + body[1:]
    elif scheme == "isbn13":
        body = rng.choice(("978", "979")) + body[3:]
    return body


def _identifier(scheme: str, body: str) -> str:
    check = checksums.calc_check_digit(scheme, body)
    return body[:8] + check + body[8:] if scheme == "vin" else body + check


def _with_separators(value: str) -> str:
    chunks = [value[i : i + _SEPARATOR_EVERY] for i in range(0, len(value), _SEPARATOR_EVERY)]
    return _SEPARATOR.join(chunks)


def _group(
    note: str, scheme: str, charset: str, preserve: bool, sources: list[str]
) -> dict[str, Any]:
    tweak = build_ff1_tweak(FF1_TWEAK_SCOPE_COLUMN, TWEAK_COLUMN)
    key = derive(MASK_KEY, NAMESPACE, FF1_KEY_LABEL)
    rows = []
    for source in sources:
        ciphertext = fpe_encrypt_value(source, key, charset, tweak, preserve, False, scheme)
        inverse = fpe_decrypt_value(ciphertext, key, charset, tweak, preserve, False, scheme)
        rows.append({"source": source, "ciphertext": ciphertext, "inverse": inverse})
    return {
        "note": note,
        "scheme": scheme,
        "charset": charset,
        "preserve_separators": preserve,
        "mask_key_hex": MASK_KEY.hex(),
        "namespace": NAMESPACE,
        "tweak_hex": tweak.hex(),
        "rows": rows,
    }


def build_corpus(engine_commit: str) -> dict[str, Any]:
    rng = random.Random(SEED)
    groups: list[dict[str, Any]] = []
    for scheme, charsets in _CHARSETS.items():
        for charset in charsets:
            for preserve in (False, True):
                ids = [_identifier(scheme, _body(scheme, rng, i)) for i in range(ROWS_PER_GROUP)]
                sources = [_with_separators(v) for v in ids] if preserve else ids
                kind = "separators" if preserve else "plain"
                note = f"{scheme}_{kind}_radix{len(charset)}_{charset[:3]}"
                groups.append(_group(note, scheme, charset, preserve, sources))
    # The check slot is excluded from the permutation and recomputed, so a lowercase check
    # character is accepted going forward and comes back uppercase going back.
    lower_slot = ["1M8GDM9AxKP042788", "1M8GDM9AXKP042788"]
    groups.append(_group("vin_lowercase_check_slot", "vin", _ALPHANUM, False, lower_slot))
    return {
        "format_version": FORMAT_VERSION,
        "provenance": {
            "generator": "decoy-engine-native/vectors/generate_fpe_checksum_kat.py",
            "engine_commit": engine_commit,
            "seed": SEED,
        },
        "groups": groups,
    }


def _head() -> str:
    git = shutil.which("git")
    if git is None:
        return "unknown"
    out = subprocess.run(  # noqa: S603 (fixed argv, no user input)
        [git, "rev-parse", "HEAD"], capture_output=True, text=True, check=False, cwd=_PATH.parent
    )
    return out.stdout.strip() or "unknown"


def main(argv: list[str]) -> int:
    existing = json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.exists() else None
    commit = existing["provenance"]["engine_commit"] if existing else _head()
    fresh = build_corpus(commit if "--check" in argv else _head())
    if "--check" in argv:
        return 0 if fresh == existing else 1
    _PATH.write_text(json.dumps(fresh, separators=(",", ":")) + "\n", encoding="utf-8")
    rows = sum(len(g["rows"]) for g in fresh["groups"])
    print(f"wrote {len(fresh['groups'])} groups and {rows} rows to {_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
