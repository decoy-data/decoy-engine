"""MASK-VALUE-KEYED S2 sentry: every value-keyed draw takes its key bytes from `faker_key_bytes`.

The strict encoders (`_canonicalize_source`, `canonicalize_derive_source`, `hash_array`) refuse
floats and naive timestamps, so a value-replacing draw that still calls one would turn those
sources into a refusal. The scan walks the syntax tree of the draw modules and fails on a call to
one of them, by its name, an attribute spelling, or an import alias. The modules and the call
matcher are shared with the S6 sentry (`_modules.py`). One legacy call is exempt: the positional
uuid digest of `_faker_positional.py`, which no supported rule reaches since S2.
"""

from __future__ import annotations

from tests.sentry.defects.value_keyed._modules import (
    ROOT,
    VALUE_REPLACING_DRAW_MODULES,
    named_calls,
)

STRICT = frozenset({"_canonicalize_source", "canonicalize_derive_source", "hash_array"})

# (module, function, strict encoder) -> why one call there is legal. Only the positional uuid lane
# (plan section 15 keeps the code); the value-keyed lane of the same function must stay clean.
LEGACY_POSITION_DIGEST: dict[tuple[str, str, str], str] = {
    (
        "execution/_strategies/_faker_positional.py",
        "computed_mask_draw",
        "hash_array",
    ): "positional uuid digest, unreachable since S2",
}


def strict_calls(source: str) -> list[int]:
    """Line numbers of calls to a strict encoder, through its name, an attribute or an alias."""
    return [call.line for call in named_calls(source, STRICT)]


def _unexempt_lines(rel: str, source: str) -> list[int]:
    """The strict calls of one module that no legacy entry covers."""
    return [
        call.line
        for call in named_calls(source, STRICT)
        if (rel, call.function, call.name) not in LEGACY_POSITION_DIGEST
    ]


def test_the_scan_sees_a_seeded_bypass_in_every_spelling():
    assert strict_calls("_canonicalize_source(v)") == [1]
    assert strict_calls("m.hash_array(k)") == [1]
    assert strict_calls("from x import canonicalize_derive_source as c\nc(v)") == [2]
    assert strict_calls("enc = m.hash_array\nenc(v)") == [2]  # an assigned alias
    assert strict_calls("faker_key_bytes(v)") == []


def test_no_draw_module_calls_a_strict_encoder():
    bad = {
        rel: lines
        for rel in VALUE_REPLACING_DRAW_MODULES
        if (lines := _unexempt_lines(rel, (ROOT / rel).read_text(encoding="utf-8")))
    }
    assert not bad, f"key the draw with faker_key_bytes: {bad}"


def test_the_legacy_exemption_covers_only_its_own_function():
    rel = "execution/_strategies/_faker_positional.py"
    source = "def computed_mask_draw(v):\n    hash_array(v)\ndef other(v):\n    hash_array(v)\n"
    assert _unexempt_lines(rel, source) == [4]


def test_every_exemption_still_needs_its_entry():
    for rel, function, name in LEGACY_POSITION_DIGEST:
        assert (ROOT / rel).exists(), f"stale entry {rel}"
        calls = named_calls((ROOT / rel).read_text(encoding="utf-8"), STRICT)
        assert any(c.function == function and c.name == name for c in calls), (
            f"drop the entry for {rel}::{function}"
        )
