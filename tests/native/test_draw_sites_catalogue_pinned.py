"""Pins the DRAW_SITES catalogue byte for byte.

Determinism depends on the catalogue's exact contents AND order (providers and
the coverage maps index into it). The digests below were captured from the
catalogue before it was split into per-family data modules: the whole tuple's
repr, each element's repr, the ordered ids, and the coverage maps. Any edit to
an entry, a reordering, or a dropped/duplicated site fails here.
"""

from __future__ import annotations

import hashlib

from decoy_engine.execution.native import _determinism_protocol as protocol


def _digest(value: object) -> str:
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


def test_catalogue_length_and_order_are_unchanged() -> None:
    assert len(protocol.DRAW_SITES) == len(_ORDERED_IDS) == 51
    assert [site.draw_site_id for site in protocol.DRAW_SITES] == _ORDERED_IDS


def test_catalogue_repr_is_byte_identical() -> None:
    assert _digest(protocol.DRAW_SITES) == _CATALOGUE_DIGEST


def test_each_entry_is_byte_identical() -> None:
    assert [_digest(site) for site in protocol.DRAW_SITES] == _ENTRY_DIGESTS


def test_coverage_maps_and_enums_are_unchanged() -> None:
    assert _digest(protocol.MASK_STRATEGY_TO_SITE) == _MAP_DIGESTS["MASK_STRATEGY_TO_SITE"]
    assert _digest(protocol.GEN_KIND_TO_SITE) == _MAP_DIGESTS["GEN_KIND_TO_SITE"]
    assert _digest(protocol.PROVIDER_IDENTIFIER_SITES) == _MAP_DIGESTS["PROVIDER_IDENTIFIER_SITES"]
    assert _digest(sorted(protocol.FAMILIES)) == _MAP_DIGESTS["FAMILIES"]
    assert _digest(sorted(protocol.ENTROPY_ROOTS)) == _MAP_DIGESTS["ENTROPY_ROOTS"]
    assert _digest(sorted(protocol.IDENTITIES)) == _MAP_DIGESTS["IDENTITIES"]
    assert _digest(protocol.DETERMINISTIC_NO_DRAW) == _MAP_DIGESTS["DETERMINISTIC_NO_DRAW"]


def test_lookup_by_id_returns_the_catalogued_entry() -> None:
    for site in protocol.DRAW_SITES:
        assert protocol.draw_site_by_id(site.draw_site_id) is site


# Re-pinned at the GEN-C1 main merge: carries the shuffle and derive_context re-pins plus the moved gen call sites.
# Re-pinned 2026-11-09: gen.reference records the fitted fan-out shuffles on its stream.
# Re-pinned 2026-11-09: gen.statistical_per_row records the fitted cell format draws.
# Re-pinned for GEN-WINDOWED-BATCH S2: mask.windowed_date draws from the keyed index kernel (family, derivation,
# call site, provider version, notes).
# Re-pinned for FK-FANOUT E2b: gen.reference call site and fingerprint source.
# Re-pinned for GEN-NUM-SHAPE: gen.statistical_per_row call shape text.
# Re-pinned for GEN-UNIQUE E2: four unique-draw sites, the moved synthesize.py call sites, and the shared attempt limit.
# Re-pinned for GEN-TYPES E1: gen.distribution appended at the end of the catalogue.
# Re-pinned for GEN-TYPES E3: gen.lookup appended after gen.distribution.
# Re-pinned for COLUMN-SHAPE E1b: mask.date_shift call site moved to _date_shift.py::_offsets.
# Re-pinned for GEN-STREAM-ALL S2b: gen.faker_pool_selection mirrors the streamed provider pool draw.
# Re-pinned for B-6: mask.tokenize derives under the vault-scoped subkey (call site moved).
# Re-pinned for DUP-FREEZE E2: two joint_mask stream sites after mask.joint_mask_keyed_row, and the
# gen.composite_build_pool seed text names resolve_seed. MASK_STRATEGY_TO_SITE maps each strategy to
# one site, so its digest does not move.
# Re-pinned for row 24zb: mask.date_shift metadata (call site, seed text, notes) only.
# Re-pinned at the GEN-REL E1 main merge: carries row 24zb's mask.date_shift and gen.reference.
# Re-pinned at the GEN-REL E2 main merge: carries row 24zb's mask.date_shift and this slice's re-pin.
# Re-pinned for row 24ze G1: every call_site and mirror_call_sites entry is now `path::function[#n]`
# instead of `path:line`. Metadata only: the output-bearing digests below stay byte-identical.
# Re-pinned at the GEN-INHERIT E2 main merge: row 24ze G1's form plus GEN-REL's gen.reference sites.
# Re-pinned at the GEN-INHERIT E2 merge of GEN-REL E3b: gen.reference sites after the E3b merge.
# Re-pinned for GEN-REL E1: gen.reference notes and mirror call sites name the moved cardinality repair.
# Re-pinned for GEN-REL E2: gen.reference notes and mirror call sites name the self-reference tree draw.
# Re-pinned for E-F0: only the mask.text_mask_date_shift entry moves (an unparseable span now becomes
# the redaction token, not its real text), and with it the catalogue digest.
# Re-pinned at the GEN-REL E2 main merge: both changes together.
# Re-pinned at the GEN-INHERIT E2 main merge: the E-F0 date-shift entry joins the GEN-REL sites.
# Re-pinned for GEN-WINDOWED-BATCH S2 at the main merge: the windowed_date draw sites moved too.
# Re-pinned for GEN-NONFAKER-DRAWS S1: mask.faker_computed_value, mask.faker_computed_position,
# mask.faker_computed_uuid_value and mask.faker_computed_uuid_position appended at the end of the catalogue; gen.pool_nondeterministic and gen.faker_pool_selection carry
# the promoted `derive_pool_indices` name in their call sites (metadata only).
# Re-pinned for EXPR-ENGINE P1: only the mask.formula entry moves (keyed per-row seed, partitionable).
# Re-pinned for GEN-NONFAKER-DRAWS S3: gen.computed_draw appended at the end of the catalogue.
# Re-pinned for GEN-VECTOR-STREAMS S2-lite and DATE-RANGE-SENTINEL S7: gen.reference and gen.statistical_per_row gain mirror call sites (metadata only).
# Re-pinned for GEN-VECTOR-STREAMS S3: gen.reference batches the weighted draw (api_operation, call_shape, one mirror call site; metadata only).
# Re-pinned for NATIVE-THREADS-DEFAULT S2d: mask.faker_nondeterministic and mask.faker_computed_position
# move to the position_keyed_aes family (derivation text, API, call shape); FAMILIES gains that name.
# S2e: mask.categorical_nondeterministic moves too (call site, derivation text, API, call shape).
# Re-pinned for MASK-VALUE-KEYED S2 round cap: mask.categorical_deterministic names the one keyed pick
# (call site and mirror call site are keyed_categorical_picks; notes); metadata only.
# Re-pinned at the main merge: carries the no-own-value entry changes and MASK-VALUE-KEYED S1b's
# keyed pool build together.
# Re-pinned for MASK-VALUE-KEYED S3: gen.pool_deterministic mirrors the city/state/ZIP composite's keyed
# derive_index selection (mirror call site and notes); metadata only.
# Re-pinned: MVK S6 corrects value-key metadata for categorical, faker, code_set and formula.
# Re-pinned for NO-OWN-VALUE S2-bind-native: mask.faker and mask.faker_computed_value gain the native caller
# mirrors and name the own-value redraw (metadata only).
# Re-pinned for NO-OWN-VALUE S3a: gen.composite_member_draw appended at the end of the catalogue (the
# keyed composite member draw, previously only covered by file); no existing entry digest moves.
# Re-pinned: the gen.faker_pool_selection note was reworded. Metadata only.
_CATALOGUE_DIGEST = "13072e3dbf2b4eb42bc35790db83e073c7707a435885c42255d701b4013d964f"

_ORDERED_IDS = [
    "mask.shuffle",
    "mask.hash",
    "mask.categorical_deterministic",
    "mask.categorical_nondeterministic",
    "mask.fpe",
    "mask.date_shift",
    "mask.bucket_perturb",
    "mask.group_key",
    "mask.code_set",
    "mask.joint_mask_keyed_row",
    "mask.joint_mask_null_fallback",
    "mask.joint_mask_gen_row",
    "mask.text_mask_date_shift",
    "mask.text_mask_faker",
    "mask.grouped_series_monotone_walk",
    "mask.windowed_date",
    "gen.faker_per_row",
    "gen.categorical",
    "gen.reference",
    "gen.formula_per_row",
    "gen.statistical_per_row",
    "gen.null_probability",
    "gen.distribution_snapshot",
    "gen.pool_deterministic",
    "gen.pool_nondeterministic",
    "gen.composite_build_pool",
    "gen.faker_unique_retry",
    "gen.categorical_unique",
    "gen.reference_unique",
    "gen.unique_pair",
    "mask.faker",
    "gen.pool_build_faker",
    "gen.pool_build_faker_keyed",
    "gen.identifier_deterministic",
    "gen.identifier_nondeterministic",
    "gen.derive_context",
    "mask.formula",
    "gen.faker_pool_build",
    "gen.faker_pool_selection",
    "mask.faker_nondeterministic",
    "mask.tokenize",
    "gen.distribution",
    "gen.lookup",
    "mask.faker_computed_value",
    "mask.faker_computed_position",
    "mask.faker_computed_uuid_value",
    "mask.faker_computed_uuid_position",
    "gen.computed_draw",
    "gen.composite_member_draw",
    "mask.email_mask",
    "mask.ip_prefix",
]

# Re-pinned for KEY-LABEL-SEPARATION: the shuffle, fpe, code_set, joint_mask, text_mask and tokenize
# entries name their strategy root; then the categorical_deterministic, date_shift, bucket_perturb,
# grouped_series_monotone_walk, windowed_date and formula entries.
# Re-pinned for KEY-LABEL-SEPARATION: the faker, keyed pool build, computed faker and group_key
# entries name their strategy root.
# Re-pinned for DATE-NEVER-REAL: the date_shift, bucket_perturb and text_mask_date_shift entries state
# the draw that leaves out the source's own day; with them the catalogue digest.
# Re-pinned for MASK-KEEP: mask.email_mask and mask.ip_prefix appended at the end of the catalogue,
# each under its strategy root.
_ENTRY_DIGESTS = [
    "b25bf18ba0b59a34f8744f0ee7c7143de92078dc38a9a93c2f642f369917d9e7",  # mask.shuffle
    "46f06d1dbc4e5d0fbdb0eeac203fbdba6d6d157c9b4b46f0971f48d66a284e5a",  # mask.hash
    "522afdc96fd7a63db0073a5d97c92e162ed86919102f1c251c725183b293cce0",  # mask.categorical_deterministic
    "3c8fd1a965decd649f0e5758a91604578ebf6c24ded6c398924a687d0820cd49",  # mask.categorical_nondeterministic
    "f959a7ee827b926ebef0f53559d1003afe31a134bf61e163bb86cbd920b73f4b",  # mask.fpe
    "73b09db3da6c4c773f2d9feb41949fa7c5d453732aec2cf5e9f2d8dffe90b26e",  # mask.date_shift
    "cc96879a30bcf01089e6081b2e577ce864349167c2aa3f56065c80882d09a4e2",  # mask.bucket_perturb
    "2534f37c8f0938f75d8dbfc9d77973eaf83164bc62ed6fb42d7281ecb5b91602",  # mask.group_key
    "82c3d956b3ba747fcbe8c907e5aae04a4cdf6fc4e7ecefd72ae8853b50e17e23",  # mask.code_set
    "09d13be807923f514e75652acceacf9fa95818caf7b06a75936b1f37425484b1",  # mask.joint_mask_keyed_row
    "7cc41351c24ae44457459116d260eb4318778cca29fbdc6446d19c8ff026c4b4",  # mask.joint_mask_null_fallback
    "7b0cd048c0b92ee84e860f77fe1719f416a3803ddfd8c7b51718bf5f612a562b",  # mask.joint_mask_gen_row
    "89b3b72cd5fac9f8ee15eae52013e3dc2ea3c1fd1015d1976946c1cd2d1ce48d",  # mask.text_mask_date_shift
    "2f3d9bfd025a0fe762a2dd0c7d6a9b892107046ada0878486c059a7053e4cf1d",  # mask.text_mask_faker
    "003bc14202d861dac1351184c2c0dceb53fb83edb49528d3dc9f855fcdcc8702",  # mask.grouped_series_monotone_walk
    "c1444192b3aa6eeee30ced7b0874fd541220a91e165fa871f0fcdb449626f5d0",  # mask.windowed_date
    "b22ab37e973ad02b943c741bf53e598e9e213a56df6e184144ad95adeca516fd",  # gen.faker_per_row
    "c26b56c364cecf593b15abddab6bb7a4ca9ada7a578b0748f714e4637cd4c7fa",  # gen.categorical
    # gen.reference carries GEN-REL E1/E2 (relational repair, self-reference) in path::function form.
    "101f0b30e3dca03a97ac56e13787fcda647579474de85c467f4715bf6f733bf7",  # gen.reference
    "8b47094cdc123d559a1b924657ac2d84aa012ed0d92fe1a4030b763b04c55f1c",  # gen.formula_per_row
    "42824cb06c560e0b03d57b024cda93f579a3a5ed66c4168abb3c00bd4018f640",  # gen.statistical_per_row
    "c5a8c289a8a94d363e365084d2148580330cdccdc27d4144bc983f482ddaab17",  # gen.null_probability
    "fc5e96755c56b1f7e9ce4aa51d224dd3f3b0902e7ba55255f6c877dec13e5d35",  # gen.distribution_snapshot
    "a64650bc8a1288e8cf12863237c5fbb32053d361fe5bf2cf4933cac8d008f7a4",  # gen.pool_deterministic
    "010ea3080d253b49d1f8e41b0ba57b90044e9c0661f1bf7fb20e5fe39996ba83",  # gen.pool_nondeterministic
    "caa3404a13e55e577245c872ecab5fa4b67eff2e578e149815229e0914827e1d",  # gen.composite_build_pool
    "1b7a80122a1415d8db205339ae13be155654245bd097b7b3dcd4d77f46890245",  # gen.faker_unique_retry
    "931a64ec2c34e8a8fba15a40515bfd857eee935fd30dc23c5cc2f2db6c1c7694",  # gen.categorical_unique
    "60d3a8236357b837990a978b3b84fa9681dfca409cf1896d13a3cc9e30d6079e",  # gen.reference_unique
    "81257af1bd65184ee366d01bd5f28e89bb58d7c09ab47e0c0543776a945453ba",  # gen.unique_pair
    "6734fa7f7661ea38f4f79d52512954ec013438a0f384c7deb7b183fbc540740d",  # mask.faker
    "4ce1e1128d0aba6dfdb1d4d2b6f2082638e3ecdebcd6cb6cfd26670fb8cf4e07",  # gen.pool_build_faker
    "1940b5ee58624625774ee7f646b4909f509e1b9bfec59caf23d08a04a5dfff84",  # gen.pool_build_faker_keyed
    "e5e15c7f6cf521636920a2d6c4141e63ff8a49bb8256385c4a5230c577376146",  # gen.identifier_deterministic
    "c175f6bbb2e582aff8d45beee43466397a3c29ed6b0b5e8986d7863cf6909f57",  # gen.identifier_nondeterministic
    "5e6fa8311c566b1ffeb9e2d8496d76ee0bb91b37827e074b587384b90b9c3328",  # gen.derive_context
    "a983def99958c8b1a0bb248a4979815f88738b754feab05a6b2318cd2ab2b400",  # mask.formula
    "ab83162c11f2c4dbe9ca55d9c2e90f288f472fb41eb843b9284c4fa4ad71d609",  # gen.faker_pool_build
    "625536d7bea56f55aaff26e67c3fc16f0b421b7c26870e4d8db26a6c38096c15",  # gen.faker_pool_selection
    "ab21a79e571d91f55562d01fb9786b22bb28da6f0d37a4ba561bf0a1f31608fe",  # mask.faker_nondeterministic
    "bf4dc18417862669a02eef1b21496edc93d674dd997ca7e85542d2fdf80087eb",  # mask.tokenize
    "448b2f19f340635c8e5ae9505271bcf521b1f1a1e08dd48c2392847d20b88cb5",  # gen.distribution
    "853a020843acba06217afc3f99579ab0118fe54ca0b08b5316744425376a95c2",  # gen.lookup
    "8ba6a3f9ebc361eedc1b9c7bd519f1277e1cd98e1eef309542346fbce9fd0535",  # mask.faker_computed_value
    "517dcf8a4f9afb03a8dbc3897674594fa2537821a807d8d31a03669fb0783513",  # mask.faker_computed_position
    "65c51b7c098e85723e963e377037062141927eec3950fcb3bd069dabaa2579fe",  # mask.faker_computed_uuid_value
    "e1056e7c7ef8f58361c8ff9fe8c03e3f76aaa956e5f386f0ec2a92d6d3eb5bb0",  # mask.faker_computed_uuid_position
    "5245c72798c2787408831e878434dbfe100f64013efaee5bcb7d66208369c1d9",  # gen.computed_draw
    "a80cc3152e0f3803b6f9c3e69e46b2e7a5b29e3e7a20489b31aa0ad0164f2584",  # gen.composite_member_draw
    "533de2c30272f8eb83d59311857e6a525705b75172459401e7d149a469b224e8",  # mask.email_mask
    "cc29d431ee66f04320d5e9d73d465245cebf1981e5a656c4d738de0aee6b17a0",  # mask.ip_prefix
]

_MAP_DIGESTS = {
    "MASK_STRATEGY_TO_SITE": "c276be109b9a8c2ee9b084e3575b1242f21da8642c9ccea2759b88f1645257e8",
    # GEN_KIND_TO_SITE re-pinned for GEN-TYPES E1 (constant, distribution), E3 (lookup),
    # GEN-PROVIDERS E1 (provider, mapped to the existing gen.derive_context) and GEN-INHERIT E1
    # (inherit, mapped to DETERMINISTIC_NO_DRAW).
    "GEN_KIND_TO_SITE": "44971684eca62ff4ae73fdac34c988332d12ad8689da63de4974c0cf7fe19bc0",
    "PROVIDER_IDENTIFIER_SITES": "19593ad7e4ac52025cdc024aa16bdb04ab776755b83e6f7c0e546210b6fc7cd6",
    "FAMILIES": "435e1824b935cb5bd1505b4853e2b20aab9f874ecf4d7cad587a2420749cd754",
    "ENTROPY_ROOTS": "4f3fdb974258ed94e92188bd4dd456363696dba2d2a4a90a4f744c53879949f8",
    "IDENTITIES": "802762f296f31c9788f734245459e4480e13ea2a69c20cd43ab0c54b161a558a",
    "DETERMINISTIC_NO_DRAW": "1700d4ac7218adaf8022c7d6b1cd3424bf8b29871c28b67a312d9f07064e745e",
}
