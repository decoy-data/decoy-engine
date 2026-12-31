"""Output digests recorded with engine code at `ENGINE_COMMIT` (S0c, GEN-PER-COLUMN).

One sha256 of the Arrow IPC bytes per output table of each fixture in `test_route_digests.py`.
The Mac and the Dell agreed on every digest. Never edit a digest to make a test pass: a different
digest is a byte change in the engine.
"""

from __future__ import annotations

ENGINE_COMMIT = "7d411754a22f39b846ee1a496400c15936c58c68"

DIGESTS: dict[str, dict[str, str]] = {
    "child_reference_before_held": {
        "c": ("8b46fb71d859f66f17997a80365d1972dfc6692977a3d992ffb752f6d0728ee6"),
        "p": ("03068f07dc7db1a2d33009a8ef986e0e2e3a9803658295942daa61e4420ae0ef"),
    },
    "held_categorical_condition_on_first": {
        "t": ("46a7e7923189054eafa960dc4ba3f288662a757dd8f907f649faa38bf179262e"),
    },
    "held_categorical_condition_on_last": {
        "t": ("0aa2e9239e173a184a76e9b2e04547fc3569597e8ccb2f471568f090eb341739"),
    },
    "held_categorical_condition_on_middle": {
        "t": ("37e1fef267a20efe3d39bac71e7992b4468bf712fae0a5c05c950d51f2324048"),
    },
    # The three `held_derived_aggregate_*` digests, 2026-12-31 (AGGREGATE-TYPES): `h` is the sum 465
    # of the counter (int64), where it was the digits of the rows joined as text.
    "held_derived_aggregate_first": {
        "t": ("c2c8f7d6fe5867d1be23ca2d12ac8fd5bb0a1a22f8e92d0d46e5cb2b5ff5650f"),
    },
    "held_derived_aggregate_last": {
        "t": ("27f45f3987e835f39519d8b61850f5707c2a4cb6573852d30e3b1dc2a72b57df"),
    },
    "held_derived_aggregate_middle": {
        "t": ("a16814fef44ee1338513170c2d765bfe3dc2018073be88d8288c8c16aa7399ba"),
    },
    "held_derived_first": {
        "t": ("9c9b15be620b831badb4b1fa5ddbc3dacbb13beb0c3a62c068441d4359e2c4b8"),
    },
    "held_derived_last": {
        "t": ("7109024574abfd1d81ebd2cf6db36eb512ab2a1ff1dce36d16e9d13a9142f842"),
    },
    "held_derived_middle": {
        "t": ("41a092ccc1c777227fbf814e7b63ab7377e9624a21442e9dcdf2acc74affd07a"),
    },
    "held_formula_first": {
        "t": ("bb12793d3a9518e144b3737ccdecc3bb027cd521e6a3e991903514949717e1d3"),
    },
    "held_formula_last": {
        "t": ("f2cac2de504398cd9789c1af340278859a0892a71000064c456ae103c9761cbc"),
    },
    "held_formula_middle": {
        "t": ("12825949acf4527ff4b3e9031cab629662e9285868df3f0efff2d577b6e9e028"),
    },
    "held_group_key_first": {
        "t": ("8b4893189aad6cde74861c86f78806d3dcd3942fac4b9f82b2e259a61737607f"),
    },
    "held_group_key_last": {
        "t": ("9998a2c3da22950a936ecbc412d5ce5cb69c4bfb8afe14a2ffbea67936fc059f"),
    },
    "held_group_key_middle": {
        "t": ("56452e2b5736d69b650c54b701ae69b4e34f157c997e7866f1371885d7e672af"),
    },
    "held_grouped_series_first": {
        "t": ("81690769f1ec9e9a512151e3de16243165a33e6a4eb4049eee77c110793bbb9b"),
    },
    "held_grouped_series_last": {
        "t": ("c616304cd5853ff36f1ba53227cfce7d3ea0fb95a30f4f3537f17eda7ff5bd25"),
    },
    "held_grouped_series_middle": {
        "t": ("4f74310cfd6345674b12fd33efd3df0fcf559edc6d95a9b3b2c21dcd067de7cb"),
    },
    "held_negative_zero": {
        "t": ("77ff247d4b5aa7a1cadbcd051556ab4b1b59490a70a539e51df3b98a19e02a55"),
    },
    "held_null_probability": {
        "t": ("54cf1b67895c597bb1a24784d3b90f95fbf596ab603296fb5f4004f5d3096ff8"),
    },
    "held_output_types": {
        "t": ("3e1a65fdc83d54952697aad2cdc4b5ee8f8c63d9bd95a608e0154971f2201295"),
    },
    "held_unique_first": {
        "t": ("f651528f7376f09cdbce469247903ef18511a429d8362f4fc365c8fdbd4021a0"),
    },
    "held_unique_last": {
        "t": ("91df12626b537a1c24c5bac321bccd5db4847020641d31ff83bbd7a4b8b5cf6d"),
    },
    "held_unique_middle": {
        "t": ("7726924601d747bfcf8d400f2edca6842f3a3120de4e9b71f30a9bdaf3012fb0"),
    },
    "kind_categorical": {
        "t": ("60190957e84f5394ecd8b09b6ab981bf7ce379bfee41b324b6b1af7dabcc99e3"),
    },
    "kind_constant": {
        "t": ("a193163827f1b654de2762138bb2ba8f9e53c93607d148def3e2205b742683a9"),
    },
    "kind_distribution": {
        "t": ("b8be7dba44e20b5bffc545b42e17b5b6c2e9309968b5674361bf5f58028dd140"),
    },
    "kind_faker": {
        "t": ("10521fc9003b35a715760d8452b0b688790336d340e64f663c284e42f3d4ac5d"),
    },
    "kind_inherit": {
        "p": ("568f90cc6e782abe0f190a776cfafcf39a6aa2c8fccd8a3560ac92e59e0b58fc"),
        "t": ("24491f4c31e6365648a1239d958e72a77f672cfd222746aec8cd006c589b14eb"),
    },
    "kind_lookup": {
        "t": ("549e38871e85214db8df7cb72e3fc4daaa7f86cff648067deceb53586db65137"),
    },
    "kind_provider": {
        "t": ("996cdd2d512d1db002b4eeff1cdb528986be7982475cd7f14656c9aef86b1639"),
    },
    "kind_reference": {
        "p": ("c8bd5de664b75373a5caff10e48a90f01cb1022bad9c80286216a878d9e7b956"),
        "t": ("358528a4de66aa87ac337d1bc67a51b227d08cd5ebb6f399ecc9c2aea8745d2a"),
    },
    "kind_sequence": {
        "t": ("c8e50b9b3eb57ff1569b5855340dae3b55951f7266deea53ebee280ae6558118"),
    },
    "kind_windowed_date": {
        "t": ("10bd2a00bfc9aa14d2b67ad2f9a638555f71c3082b60f1083f83d8790b8249e6"),
    },
    "legacy_custom_unique_faker": {
        "t": ("d60f9ad0a0448957f7f7bfa55d65f3e328f2dd3e737cbfbe7eb51c6e040d2fb6"),
    },
    "legacy_fitted_reference": {
        "child": ("08e8febc0c1dbacabc62fab8b088c8d997bc8e427e4c1aa692a7a159d7376100"),
        "par": ("2419f9264e22915cfa3ecd36972518dd6c53ecec5625210c6945b1d0c3af20b6"),
    },
    "legacy_formula_references": {
        "t": ("70824dfc2238d1872d22d1f055a50d5cdba9a3a453155c88bd0d5b6bb11b3f0a"),
    },
    "legacy_held_parent_key": {
        "c": ("26af50940cb94bce3923d6be33451566925a1f7ca8834c5c9c8b78592d47d5b7"),
        "p": ("7952b17f6dbd9393eb8cc98bb5a18ec098c2992e98d66aa9f2a1cb2943ef16b4"),
    },
    "legacy_only_formula": {
        "t": ("a2d343b193f8b2cdea5c165d34416d48fbee2ce742d3adc7e63d35a24be806b4"),
    },
    "legacy_override_unique_faker": {
        "t": ("eb6a6f1e76fbf455331b78cac25673534b566ab5f584dc238ce05a6a1401f290"),
    },
    "legacy_per_parent_aggregate": {
        "lines": ("40c37609a0ae18cef1f54dd71735aa37514f92e0fed25c18d128a5b7b7302778"),
        "orders": ("cc0f9910a94942038be0bf1a1e2f0fb6d65d29a6326bf623141c7901bec7f9b3"),
    },
    "legacy_statistical_held_formula": {
        "t": ("25796702e297c11e021d16f545f84153cdf41c0d18b0cb6c021b81be20dba962"),
    },
    "legacy_unique_pair": {
        "j": ("7e5cc5b2a4ad556da3c1b38aecb0ba5d561c1076f96148318b06215eb34ca994"),
        "pa": ("66e39058fad285a0d05beb71777267c2c0e71a0e8041783a68a1e8956f114941"),
        "pb": ("66e39058fad285a0d05beb71777267c2c0e71a0e8041783a68a1e8956f114941"),
    },
    "zero_row_child_of_held_parent": {
        "c": ("d39a2222ca9052e96ecf863564d8d6c8bee4c031e19f6955e49a546fbabcf3c4"),
        "p": ("e5afacc89d89de727f9ed3fea69ee4c0929231f41b98330cdb87914e8748d875"),
    },
    "zero_rows_held": {
        "t": ("324e7cf5d3c259b985af27dd6570a8690b276a931ea7ca3f68d75f275995c38b"),
    },
}
