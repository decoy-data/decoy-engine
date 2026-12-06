"""Write `generation/pool/_eligible.py` from `certified_pairs.json`.

The runtime cannot read the JSON (`scripts/` is not in the wheel), so the locale-pair set that
the pool predicate reads is generated here. The filter is fixed in code: keep rows with
`kwargs == {}` and drop the legacy-ten types, which pool in every locale through
`POOL_ELIGIBLE_FAKER_TYPES`.

    python scripts/faker-determinism/write_eligible.py          # rewrite _eligible.py
    python scripts/faker-determinism/write_eligible.py --check  # exit 1 when it is stale

`tests/unit/generation/pool/test_eligible_agreement.py` renders the same text in memory and
fails on any difference.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:  # loaded by file path in tests: the sibling modules need this
    sys.path.insert(0, str(HERE))

from _engine_access import _faker_pool  # noqa: E402

CERTIFIED_PAIRS_PATH = HERE / "certified_pairs.json"
ELIGIBLE_PATH = HERE.parents[1] / "src" / "decoy_engine" / "generation" / "pool" / "_eligible.py"

_HEADER = '''\
"""Locale-certified Faker pairs that may use the pool path (generated, do not edit).

Written by `scripts/faker-determinism/write_eligible.py` from `certified_pairs.json`: rows with
`kwargs == {}`, legacy-ten types dropped (they pool in every locale through
`POOL_ELIGIBLE_FAKER_TYPES`). A pair is never added by inference: it needs a harness run and a
gate round. `KEY_OPT_OUT_TYPES` lists the types whose join-key columns stay per row.
`tests/unit/generation/pool/test_eligible_agreement.py` fails when this file and the writer
disagree.
"""

from __future__ import annotations

POOL_ELIGIBLE_LOCALE_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
'''
_PAIRS_END = "    }\n)\n"
_KEY_HEAD = "\nKEY_OPT_OUT_TYPES: frozenset[str] = frozenset(\n    {\n"

# The types S1b-B adds to the pool, and the only ones the key opt-out covers: legacy-ten and
# original certified-pair columns keep pooling as join keys (GEN-STREAM-ALL, owner question Q5).
# `date` and `date_time` are clock dependent and never belong here.
GROUP_A: tuple[str, ...] = ("word", "sentence", "date_of_birth", "text", "paragraph")
GROUP_B: tuple[str, ...] = (
    "email",
    "safe_email",
    "free_email",
    "company_email",
    "user_name",
    "phone_number",
    "url",
    "domain_name",
    "ipv4",
    "street_address",
    "address",
    "postcode",
    "zipcode",
)
KEY_OPT_OUT_TYPES: frozenset[str] = frozenset(GROUP_A + GROUP_B)


def eligible_pairs(
    rows: Iterable[Mapping[str, Any]], legacy_types: frozenset[str]
) -> frozenset[tuple[str, str]]:
    """The `(faker_type, locale)` pairs the runtime may pool: no kwargs, not a legacy-ten type."""
    return frozenset(
        (row["faker_type"], row["locale"])
        for row in rows
        if row["kwargs"] == {} and row["faker_type"] not in legacy_types
    )


def render(pairs: frozenset[tuple[str, str]]) -> str:
    """The text of `_eligible.py` for `pairs`, in the form `ruff format` leaves unchanged."""
    body = "".join(
        f'        ("{faker_type}", "{locale}"),\n' for faker_type, locale in sorted(pairs)
    )
    keys = "".join(f'        "{faker_type}",\n' for faker_type in sorted(KEY_OPT_OUT_TYPES))
    return _HEADER + body + _PAIRS_END + _KEY_HEAD + keys + _PAIRS_END


def expected_text() -> str:
    """The text `_eligible.py` must hold for the committed `certified_pairs.json`."""
    rows = json.loads(CERTIFIED_PAIRS_PATH.read_text(encoding="utf-8"))
    return render(eligible_pairs(rows, _faker_pool.POOL_ELIGIBLE_FAKER_TYPES))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 when _eligible.py is stale")
    args = parser.parse_args(argv)
    text = expected_text()
    if args.check:
        if ELIGIBLE_PATH.read_text(encoding="utf-8") != text:
            print("_eligible.py is stale: run write_eligible.py", file=sys.stderr)
            return 1
        return 0
    ELIGIBLE_PATH.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
