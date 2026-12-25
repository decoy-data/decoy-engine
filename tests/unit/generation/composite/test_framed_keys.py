"""MASK-VALUE-KEYED S3: the keyed input of the six composite generators.

`generate_bundle(source=...)` is the public scalar path: each present value keys through
`faker_key_bytes`, and its results for text and the integer 42 are pinned below as recorded on the
S2 head, before the keyed input existed. The masking handler passes the framed tuple as `frames=`,
which the generator takes as given: the bytes go to `derive` unchanged, never encoded a second time.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import pandas as pd
import pytest

from decoy_engine.determinism import derive_index
from decoy_engine.generation.composite import (
    COMPOSITES,
    CompositeError,
    CompositePerson,
    load_locality_table,
)
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.providers_v2._adapter import ProviderSpec

SEED = bytes(range(32))
NS = "ns/ref"
BUNDLE = [
    {"column": "a", "provider": "person_first_name"},
    {"column": "b", "provider": "person_last_name"},
]
CANARY = "Zq-secret-canary-91"

# Recorded on engine main with MASK-VALUE-KEYED S2 (0f00053c7), before the keyed input existed.
# The three locality composites were re-recorded by GEO-KEEP G0 (2026-12-21), when the locality
# table grew from 50 rows to the GeoNames table.
S2_SCALAR_REFERENCE: dict[str, dict[str, list[str]]] = json.loads(
    """
{
 "composite_address/int42": {
  "street_address": [
   "2251 Lucas Mount",
   "8603 Daniel Walks"
  ],
  "city": [
   "Warroad",
   "Gramling"
  ],
  "state": [
   "MN",
   "SC"
  ],
  "zip": [
   "56763",
   "29348"
  ]
 },
 "composite_address/text": {
  "street_address": [
   "3807 Kimberly Spring",
   "025 Veronica Lodge Suite 516"
  ],
  "city": [
   "Danvers",
   "Cochecton"
  ],
  "state": [
   "MN",
   "NY"
  ],
  "zip": [
   "56231",
   "12726"
  ]
 },
 "composite_city_state_zip/int42": {
  "city": [
   "Silverpeak",
   "Strawberry"
  ],
  "state": [
   "NV",
   "CA"
  ],
  "zip": [
   "89047",
   "95375"
  ]
 },
 "composite_city_state_zip/text": {
  "city": [
   "Ceres",
   "East Aurora"
  ],
  "state": [
   "NY",
   "NY"
  ],
  "zip": [
   "14721",
   "14052"
  ]
 },
 "composite_custom/int42": {
  "a": [
   "Justin",
   "Kristi"
  ],
  "b": [
   "Clark",
   "Pittman"
  ]
 },
 "composite_custom/text": {
  "a": [
   "Ashley",
   "Gordon"
  ],
  "b": [
   "Medina",
   "Roth"
  ]
 },
 "composite_name_email/int42": {
  "email": [
   "heather.hawkins@mail.example.com",
   "marilyn.thompson@example.com"
  ],
  "first_name": [
   "Heather",
   "Marilyn"
  ],
  "last_name": [
   "Hawkins",
   "Thompson"
  ]
 },
 "composite_name_email/text": {
  "email": [
   "ronnie.parrish@example.net",
   "michelle.boyd@mail.example.com"
  ],
  "first_name": [
   "Ronnie",
   "Michelle"
  ],
  "last_name": [
   "Parrish",
   "Boyd"
  ]
 },
 "composite_person/int42": {
  "dob": [
   "1952-01-17",
   "1982-09-11"
  ],
  "email": [
   "heather.hawkins@mail.example.com",
   "marilyn.thompson@example.com"
  ],
  "first_name": [
   "Heather",
   "Marilyn"
  ],
  "last_name": [
   "Hawkins",
   "Thompson"
  ]
 },
 "composite_person/text": {
  "dob": [
   "1921-04-15",
   "1993-06-25"
  ],
  "email": [
   "ronnie.parrish@example.net",
   "michelle.boyd@mail.example.com"
  ],
  "first_name": [
   "Ronnie",
   "Michelle"
  ],
  "last_name": [
   "Parrish",
   "Boyd"
  ]
 },
 "composite_provider/int42": {
  "npi": [
   "2079539203",
   "1122319365"
  ],
  "provider_name": [
   "Adam King",
   "Ryan Acosta"
  ],
  "practice_address": [
   "Lyndell, PA 19354",
   "Princeton, NJ 08540"
  ]
 },
 "composite_provider/text": {
  "npi": [
   "1271518726",
   "2371932163"
  ],
  "provider_name": [
   "Jonathan Carr",
   "Karen Sampson"
  ],
  "practice_address": [
   "Trussville, AL 35173",
   "Woods Hole, MA 02543"
  ]
 }
}
"""
)


def _generator(name: str) -> Any:
    config = {"bundle": BUNDLE} if name == "composite_custom" else {}
    return COMPOSITES[name].factory(NS, None, config)


def _spec(seed: bytes | None = SEED) -> ProviderSpec:
    return ProviderSpec(locale=None, deterministic=True, namespace=NS, seed=seed, extra={})


def _bundle(gen: Any, spec: ProviderSpec, count: int, **kw: Any) -> dict[str, pd.Series]:
    """`generate_bundle`, giving a framed call the typed member inputs it requires.

    All-null members block nothing, so a framed address draw equals the scalar draw here."""
    if kw.get("frames") is not None and "member_sources" not in kw:
        roles = gen.output_columns
        kw["member_sources"] = {r: pd.Series([None] * count, dtype=object) for r in roles}
    return gen.generate_bundle(spec, count, **kw)


def _as_text(bundle: dict[str, pd.Series]) -> dict[str, list[str]]:
    return {c: [str(x) for x in s] for c, s in bundle.items()}


@pytest.mark.parametrize("name", sorted(COMPOSITES))
@pytest.mark.parametrize(("label", "values"), [("text", ["alpha", "beta"]), ("int42", [42, 7])])
def test_the_scalar_path_keeps_its_s2_results(name: str, label: str, values: list[Any]) -> None:
    out = _bundle(
        _generator(name),
        _spec(),
        len(values),
        source=pd.Series(values, dtype=object),
        deterministic=True,
    )
    assert _as_text(out) == S2_SCALAR_REFERENCE[f"{name}/{label}"]


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_framed_keys_reach_derive_unchanged(name: str) -> None:
    """Text `alpha` keys as the bytes `alpha`, so passing those bytes as a frame draws the same
    bundle. A generator that encoded the frame again would not match."""
    gen = _generator(name)
    scalar = _bundle(gen, _spec(), 1, source=pd.Series(["alpha"], dtype=object), deterministic=True)
    framed = _bundle(gen, _spec(), 1, frames=[b"alpha"], deterministic=True)
    assert _as_text(framed) == _as_text(scalar)


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_raw_bytes_given_as_scalar_data_stay_scalar_data(name: str) -> None:
    gen = _generator(name)
    as_data = _bundle(
        gen, _spec(), 1, source=pd.Series([b"alpha"], dtype=object), deterministic=True
    )
    encoded = _bundle(gen, _spec(), 1, frames=[faker_key_bytes(b"alpha")], deterministic=True)
    raw_frame = _bundle(gen, _spec(), 1, frames=[b"alpha"], deterministic=True)
    assert _as_text(as_data) == _as_text(encoded)
    assert _as_text(as_data) != _as_text(raw_frame)


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_a_null_frame_is_a_null_bundle(name: str) -> None:
    out = _bundle(_generator(name), _spec(), 2, frames=[None, b"k"], deterministic=True)
    assert all(pd.isna(s.iloc[0]) for s in out.values())
    assert not any(pd.isna(s.iloc[1]) for s in out.values())


def test_a_fractional_float_and_a_naive_timestamp_key_through_the_scalar_path() -> None:
    gen = _generator("composite_name_email")
    for value in (1.5, pd.Timestamp("2001-01-02 03:04:05")):
        scalar = _bundle(
            gen, _spec(), 1, source=pd.Series([value], dtype=object), deterministic=True
        )
        framed = _bundle(gen, _spec(), 1, frames=[faker_key_bytes(value)], deterministic=True)
        assert _as_text(scalar) == _as_text(framed)


def test_city_state_zip_selects_the_derive_index_slot() -> None:
    """The framed path draws the locality row `derive_index` picks over the whole table, the same
    slot the scalar path takes for the value's key bytes."""
    gen = _generator("composite_city_state_zip")
    table = load_locality_table()
    frame = b"\x01\x00\x00\x00\x05alpha\x00"
    slot = derive_index(SEED, NS, frame, pool_size=len(table))
    out = _bundle(gen, _spec(), 1, frames=[frame], deterministic=True)
    assert (out["city"].iloc[0], out["state"].iloc[0], out["zip"].iloc[0]) == table[slot]
    scalar = _bundle(gen, _spec(), 1, source=pd.Series(["alpha"], dtype=object), deterministic=True)
    scalar_slot = derive_index(SEED, NS, b"alpha", pool_size=len(table))
    assert (scalar["city"].iloc[0], scalar["state"].iloc[0], scalar["zip"].iloc[0]) == table[
        scalar_slot
    ]


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_non_deterministic_generation_still_works(name: str) -> None:
    spec = ProviderSpec(locale=None, deterministic=False, namespace=None, seed=SEED[:8], extra={})
    out = _bundle(_generator(name), spec, 3)
    assert all(len(s) == 3 for s in out.values())


def _assert_value_free(exc: BaseException) -> None:
    text = f"{exc} {exc!r}"
    secret = SEED
    for form in (CANARY, CANARY.encode().hex(), repr(CANARY.encode()), secret.hex(), repr(secret)):
        assert form not in text


@pytest.mark.parametrize("name", sorted(COMPOSITES))
class TestRefusals:
    def test_both_inputs_are_refused_without_a_value(self, name: str) -> None:
        with pytest.raises(CompositeError) as exc:
            _bundle(
                _generator(name),
                _spec(),
                1,
                source=pd.Series([CANARY], dtype=object),
                frames=[CANARY.encode()],
                deterministic=True,
            )
        assert exc.value.code == "deterministic_requires_source_and_seed"
        _assert_value_free(exc.value)

    def test_neither_input_is_refused(self, name: str) -> None:
        with pytest.raises(CompositeError) as exc:
            _bundle(_generator(name), _spec(), 1, deterministic=True)
        assert exc.value.code == "deterministic_requires_source_and_seed"

    def test_a_missing_seed_is_refused(self, name: str) -> None:
        with pytest.raises(CompositeError) as exc:
            spec = ProviderSpec(locale=None, deterministic=False, namespace=None, seed=None)
            _bundle(_generator(name), spec, 1, frames=[b"k"], deterministic=True)
        assert exc.value.code == "deterministic_requires_source_and_seed"

    def test_a_wrong_key_count_is_refused_with_counts_only(self, name: str) -> None:
        with pytest.raises(CompositeError) as exc:
            _bundle(
                _generator(name), _spec(), 3, frames=[CANARY.encode(), b"x"], deterministic=True
            )
        # city/state/zip folds the count check into its input guard; the others name the mismatch.
        expected = (
            "deterministic_requires_source_and_seed"
            if name == "composite_city_state_zip"
            else "source_length_mismatch"
        )
        assert exc.value.code == expected
        _assert_value_free(exc.value)

    def test_a_bad_seed_error_does_not_carry_the_key(self, name: str) -> None:
        with pytest.raises(Exception) as exc:
            _bundle(
                _generator(name), _spec(b"short"), 1, frames=[CANARY.encode()], deterministic=True
            )
        _assert_value_free(exc.value)


@pytest.mark.parametrize("name", sorted(set(COMPOSITES) - {"composite_city_state_zip"}))
def test_a_wrong_source_count_is_refused_with_counts_only(name: str) -> None:
    """City/state/zip leaves this check to the pool sampler, so it is not in this table."""
    with pytest.raises(CompositeError) as exc:
        _bundle(
            _generator(name),
            _spec(),
            3,
            source=pd.Series([CANARY], dtype=object),
            deterministic=True,
        )
    assert exc.value.code == "source_length_mismatch"
    assert "1" in str(exc.value) and "3" in str(exc.value)
    _assert_value_free(exc.value)


def test_a_malformed_custom_bundle_item_is_refused_without_its_value() -> None:
    with pytest.raises(CompositeError) as exc:
        COMPOSITES["composite_custom"].factory(NS, None, {"bundle": [CANARY]})
    assert exc.value.code == "composite_custom_bundle_item_shape"
    _assert_value_free(exc.value)


@pytest.mark.parametrize("name", sorted(COMPOSITES))
@pytest.mark.parametrize("deterministic", [True, False])
def test_frames_without_member_sources_are_refused_before_any_draw(
    name: str, deterministic: bool
) -> None:
    gen = _generator(name)
    with pytest.raises(CompositeError) as exc:
        gen.generate_bundle(_spec(), 1, frames=[CANARY.encode()], deterministic=deterministic)
    assert exc.value.code == "deterministic_requires_source_and_seed"
    _assert_value_free(exc.value)
    partial = {"city": pd.Series(["x", "y"], dtype=object)}
    with pytest.raises(CompositeError) as exc:
        gen.generate_bundle(
            _spec(), 1, frames=[b"k"], deterministic=deterministic, member_sources=partial
        )
    assert exc.value.code == "deterministic_requires_source_and_seed"


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_a_member_source_of_the_wrong_length_is_refused_without_its_value(name: str) -> None:
    """Every required role is present and exactly one Series has the wrong length, so only the
    length check can refuse. The canary sits in that Series and must not reach the message."""
    gen = _generator(name)
    roles = sorted(gen.output_columns)
    sources = {r: pd.Series([None], dtype=object) for r in roles}
    sources[roles[0]] = pd.Series([CANARY, CANARY], dtype=object)
    with pytest.raises(CompositeError) as exc:
        gen.generate_bundle(_spec(), 1, frames=[b"k"], deterministic=True, member_sources=sources)
    assert exc.value.code == "deterministic_requires_source_and_seed"
    _assert_value_free(exc.value)


@pytest.mark.parametrize("name", ["composite_city_state_zip", "composite_address"])
def test_a_kept_state_without_its_typed_source_is_refused_missing_kept_state(name: str) -> None:
    """A kept role with no typed source would be read as null, and the draw could leave the
    state. The refusal comes before any draw and names no value."""
    gen = _generator(name)
    spec = ProviderSpec(
        locale=None, deterministic=True, namespace=NS, seed=SEED, extra={"keep": ["state"]}
    )
    frame = CANARY.encode()
    member_sources = {"city": pd.Series(["Austin"], dtype=object)}
    for deterministic in (True, False):
        with pytest.raises(CompositeError) as exc:
            gen.generate_bundle(
                spec,
                1,
                frames=[frame],
                deterministic=deterministic,
                member_sources=member_sources,
            )
        assert exc.value.code == "deterministic_requires_source_and_seed"
        _assert_value_free(exc.value)


_DRAW_NAMES = (
    "derive",
    "derive_index",
    "derive_pool_indices",
    "derive_index_batch",
    "derive_slots",
)


def _count_draws(monkeypatch: pytest.MonkeyPatch, gen: Any) -> list[str]:
    """Wrap every derive entry the generator's module imported; each call lands in the list."""
    calls: list[str] = []
    module = sys.modules[type(gen).__module__]
    for attr in _DRAW_NAMES:
        real = getattr(module, attr, None)
        if real is None:
            continue

        def wrapped(*a: Any, _real: Any = real, _attr: str = attr, **k: Any) -> Any:
            calls.append(_attr)
            return _real(*a, **k)

        monkeypatch.setattr(module, attr, wrapped)
    return calls


def _full_sources(gen: Any, count: int) -> dict[str, pd.Series]:
    return {r: pd.Series([None] * count, dtype=object) for r in gen.output_columns}


def _refused_code(gen: Any, **kw: Any) -> str:
    with pytest.raises(CompositeError) as exc:
        gen.generate_bundle(_spec(), 1, **kw)
    _assert_value_free(exc.value)
    return str(exc.value.code)


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_a_map_missing_one_output_column_is_refused_before_any_draw(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Masking needs a typed source for every output column, not only the kept roles."""
    gen = _generator(name)
    calls = _count_draws(monkeypatch, gen)
    for missing in gen.output_columns:
        sources = {c: s for c, s in _full_sources(gen, 1).items() if c != missing}
        code = _refused_code(gen, frames=[b"k"], deterministic=True, member_sources=sources)
        assert code == "deterministic_requires_source_and_seed"
    assert calls == []


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_a_framed_call_that_is_not_deterministic_is_refused(name: str) -> None:
    gen = _generator(name)
    code = _refused_code(
        gen, frames=[b"k"], deterministic=False, member_sources=_full_sources(gen, 1)
    )
    assert code == "deterministic_requires_source_and_seed"


@pytest.mark.parametrize("name", sorted(COMPOSITES))
@pytest.mark.parametrize("deterministic", [True, False])
def test_member_sources_without_frames_are_refused(name: str, deterministic: bool) -> None:
    """A stray map must not switch a source or pool call onto the masking branch."""
    gen = _generator(name)
    code = _refused_code(
        gen,
        source=pd.Series(["alpha"], dtype=object),
        deterministic=deterministic,
        member_sources=_full_sources(gen, 1),
    )
    assert code == "deterministic_requires_source_and_seed"


def test_person_with_optional_fields_refuses_a_framed_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sex pick would replace the first name that the keyed member draw owns."""
    gen = CompositePerson(coherent_namespace=NS, optional_fields=frozenset({"sex", "age"}))
    calls = _count_draws(monkeypatch, gen)
    code = _refused_code(
        gen, frames=[b"k"], deterministic=True, member_sources=_full_sources(gen, 1)
    )
    assert code == "deterministic_requires_source_and_seed"
    assert calls == []
