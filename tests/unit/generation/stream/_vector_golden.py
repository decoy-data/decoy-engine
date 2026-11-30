"""Output digests of `test_vector_streams`, captured on engine `origin/main` `f388ed82e`.

Each value is (resident IPC digest, Parquet-read-back IPC digest).
"""

from __future__ import annotations

GOLDEN: dict[str, tuple[str, str]] = {
    "seq_num|1|0.0": (
        "5c4840d18e17bbde6fe82a8f3097dfe1d367d17f59ce5abcef4ede517929676b",
        "5c4840d18e17bbde6fe82a8f3097dfe1d367d17f59ce5abcef4ede517929676b",
    ),
    "seq_num|1|0.3": (
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
    ),
    "seq_num|1|1.0": (
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
    ),
    "seq_num|7|0.0": (
        "c15956a80cb4cf516c2dd19fec095e74f5574951f2eab6a9fb011507bee7fe51",
        "c15956a80cb4cf516c2dd19fec095e74f5574951f2eab6a9fb011507bee7fe51",
    ),
    "seq_num|7|0.3": (
        "7c86441ebf78d15edcaf9ea8a5081e5dfb198ef84ad8a73ef56a0ad4a4a7118b",
        "7c86441ebf78d15edcaf9ea8a5081e5dfb198ef84ad8a73ef56a0ad4a4a7118b",
    ),
    "seq_num|7|1.0": (
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
    ),
    "seq_num|10001|0.0": (
        "23b254ad95ecf14fb84e535f72be3fafa3eb86ed6797ac4908f6f3970db5a329",
        "23b254ad95ecf14fb84e535f72be3fafa3eb86ed6797ac4908f6f3970db5a329",
    ),
    "seq_num|10001|0.3": (
        "c4fec14b693734ed7b876088bc30881d701e64d105d5029a6fbf73506a993c11",
        "c4fec14b693734ed7b876088bc30881d701e64d105d5029a6fbf73506a993c11",
    ),
    "seq_num|10001|1.0": (
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
    ),
    "seq_neg_num|1|0.0": (
        "08705a6c2c34efde3c9f754711446a729ca87c4c7988d265c7dbe08069cdfdb2",
        "08705a6c2c34efde3c9f754711446a729ca87c4c7988d265c7dbe08069cdfdb2",
    ),
    "seq_neg_num|1|0.3": (
        "08705a6c2c34efde3c9f754711446a729ca87c4c7988d265c7dbe08069cdfdb2",
        "08705a6c2c34efde3c9f754711446a729ca87c4c7988d265c7dbe08069cdfdb2",
    ),
    "seq_neg_num|1|1.0": (
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
    ),
    "seq_neg_num|7|0.0": (
        "b0371aa67c1a481356d507a3e8190e45e88385a193450f0675a1c04e2da8add6",
        "b0371aa67c1a481356d507a3e8190e45e88385a193450f0675a1c04e2da8add6",
    ),
    "seq_neg_num|7|0.3": (
        "7febe3b052f97cf46d1647102c60fba9b9e485abff74b73563f37bd539ad8c47",
        "7febe3b052f97cf46d1647102c60fba9b9e485abff74b73563f37bd539ad8c47",
    ),
    "seq_neg_num|7|1.0": (
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
    ),
    "seq_neg_num|10001|0.0": (
        "04dec2d2edc145db62b9c813e020f257263f0b1d1bea08163cdfb5365fa36ca9",
        "04dec2d2edc145db62b9c813e020f257263f0b1d1bea08163cdfb5365fa36ca9",
    ),
    "seq_neg_num|10001|0.3": (
        "1cc1d11b490917287fe675efd83c4087c5ed384773f27b4dfa40769e658aa76b",
        "1cc1d11b490917287fe675efd83c4087c5ed384773f27b4dfa40769e658aa76b",
    ),
    "seq_neg_num|10001|1.0": (
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
    ),
    "seq_text|1|0.0": (
        "893680f2648fbe4d40c5bd0309cfb6eb456078684e2765d17f97fcfaa0b3be18",
        "893680f2648fbe4d40c5bd0309cfb6eb456078684e2765d17f97fcfaa0b3be18",
    ),
    "seq_text|1|0.3": (
        "893680f2648fbe4d40c5bd0309cfb6eb456078684e2765d17f97fcfaa0b3be18",
        "893680f2648fbe4d40c5bd0309cfb6eb456078684e2765d17f97fcfaa0b3be18",
    ),
    "seq_text|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_text|7|0.0": (
        "53fe903f14d5b0ff968c0dd2e4908737ac5011bd2e4610863ae4af97c606fb5a",
        "53fe903f14d5b0ff968c0dd2e4908737ac5011bd2e4610863ae4af97c606fb5a",
    ),
    "seq_text|7|0.3": (
        "f0c881dd312208b2f9baba41587444fe96529e608161018278bd6e847e502ace",
        "f0c881dd312208b2f9baba41587444fe96529e608161018278bd6e847e502ace",
    ),
    "seq_text|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "seq_text|10001|0.0": (
        "f1f712a99ed98e6a3ff1697874cdd4eff94bc9d48cfb972bb9c2419f40201637",
        "f1f712a99ed98e6a3ff1697874cdd4eff94bc9d48cfb972bb9c2419f40201637",
    ),
    "seq_text|10001|0.3": (
        "0f247f3fb6a82e1003191bb58b2e768d78a59109e3d3c7e3adbc64707f89d7b8",
        "0f247f3fb6a82e1003191bb58b2e768d78a59109e3d3c7e3adbc64707f89d7b8",
    ),
    "seq_text|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "seq_pad_neg|1|0.0": (
        "142e17a7b94c8a7ee25c66d153e80331fdcfa3318b99a811bed4f627d9a2a1c0",
        "142e17a7b94c8a7ee25c66d153e80331fdcfa3318b99a811bed4f627d9a2a1c0",
    ),
    "seq_pad_neg|1|0.3": (
        "142e17a7b94c8a7ee25c66d153e80331fdcfa3318b99a811bed4f627d9a2a1c0",
        "142e17a7b94c8a7ee25c66d153e80331fdcfa3318b99a811bed4f627d9a2a1c0",
    ),
    "seq_pad_neg|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_pad_neg|7|0.0": (
        "c742cdb6f05ca7825b5abaf2e5ec556a6dd3436a2ccf369dffbd3e75a30e8f08",
        "c742cdb6f05ca7825b5abaf2e5ec556a6dd3436a2ccf369dffbd3e75a30e8f08",
    ),
    "seq_pad_neg|7|0.3": (
        "2b80a026c247754880e35376a0eb86e7906cf5de9545e2e699afbf4d62c28cd9",
        "2b80a026c247754880e35376a0eb86e7906cf5de9545e2e699afbf4d62c28cd9",
    ),
    "seq_pad_neg|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "seq_pad_neg|10001|0.0": (
        "fa553ac9d883f0deb36a4d6bad33d2ef902ccf644f773f1ce03fe8cff06e6be0",
        "fa553ac9d883f0deb36a4d6bad33d2ef902ccf644f773f1ce03fe8cff06e6be0",
    ),
    "seq_pad_neg|10001|0.3": (
        "8af673000cd4d7ea9831c8631b6d2afb42590d1ebd85909c2239687641ad94fd",
        "8af673000cd4d7ea9831c8631b6d2afb42590d1ebd85909c2239687641ad94fd",
    ),
    "seq_pad_neg|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "seq_pad_short|1|0.0": (
        "b11ea3caba9deb1c820621f218e31744281b5483ca79bbd8b051526f77872297",
        "b11ea3caba9deb1c820621f218e31744281b5483ca79bbd8b051526f77872297",
    ),
    "seq_pad_short|1|0.3": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_pad_short|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_pad_short|7|0.0": (
        "15d6bc3cfffe03a4f4422891e3c5331dec56518e92f6d449d236bd44842788bf",
        "15d6bc3cfffe03a4f4422891e3c5331dec56518e92f6d449d236bd44842788bf",
    ),
    "seq_pad_short|7|0.3": (
        "e3c12919b1ee3df3be8d1a1dac7c4ab1f09002676f2813f8d485fb6178efb61a",
        "e3c12919b1ee3df3be8d1a1dac7c4ab1f09002676f2813f8d485fb6178efb61a",
    ),
    "seq_pad_short|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "seq_pad_short|10001|0.0": (
        "ddbc54b3b4fb4c0f1ab329a32966ac046e034f3adfb8d8d4a787dd4c0cc2c8d3",
        "ddbc54b3b4fb4c0f1ab329a32966ac046e034f3adfb8d8d4a787dd4c0cc2c8d3",
    ),
    "seq_pad_short|10001|0.3": (
        "82b9a6ea59bf34262834f455cd1172b1bc1cfef000e8f7b05c2d41e87e8ff2a9",
        "82b9a6ea59bf34262834f455cd1172b1bc1cfef000e8f7b05c2d41e87e8ff2a9",
    ),
    "seq_pad_short|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "seq_pad_only|1|0.0": (
        "43d4c827f0c507c65e293af052afd72bf7f79605d5f3f8bace85fe64ee61a56e",
        "43d4c827f0c507c65e293af052afd72bf7f79605d5f3f8bace85fe64ee61a56e",
    ),
    "seq_pad_only|1|0.3": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_pad_only|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "seq_pad_only|7|0.0": (
        "c8d41b6bfd2ddc315409d9b30a0d4dd5e954b6d68c6a397141df49c270ae63ca",
        "c8d41b6bfd2ddc315409d9b30a0d4dd5e954b6d68c6a397141df49c270ae63ca",
    ),
    "seq_pad_only|7|0.3": (
        "229abbb0938e00519f11739ad74caf499163b5ecca973e195930e109f8521250",
        "229abbb0938e00519f11739ad74caf499163b5ecca973e195930e109f8521250",
    ),
    "seq_pad_only|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "seq_pad_only|10001|0.0": (
        "347bc4657dab0c4c95cbf2ad2ccdbcafd54f6fe81d19f699e862655f8ef39a4b",
        "347bc4657dab0c4c95cbf2ad2ccdbcafd54f6fe81d19f699e862655f8ef39a4b",
    ),
    "seq_pad_only|10001|0.3": (
        "fa8c9a64c96c1d4b6b174c8fb329bbdabc6680f10bf87e34506a29d59382b2ee",
        "fa8c9a64c96c1d4b6b174c8fb329bbdabc6680f10bf87e34506a29d59382b2ee",
    ),
    "seq_pad_only|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "const_int|1|0.0": (
        "0337c195a8d02a09ee92abed274d58d7d5088260f98d24c40fc7ee406bc3e761",
        "0337c195a8d02a09ee92abed274d58d7d5088260f98d24c40fc7ee406bc3e761",
    ),
    "const_int|1|0.3": (
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
    ),
    "const_int|1|1.0": (
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
        "be6281ecf23f33a69c6b7814ffe441be912008adc8af56bec577af778dbc0ec3",
    ),
    "const_int|7|0.0": (
        "d530e18f562772f352967f924129a804b0cfc9ba9ef6a8ad691264f202a6165f",
        "d530e18f562772f352967f924129a804b0cfc9ba9ef6a8ad691264f202a6165f",
    ),
    "const_int|7|0.3": (
        "9c6dcd933a3c3cd632e83adf7ad102491ed5130b312f50c5ce7ac4f934daf1dc",
        "a5f9dd85db8143d6c1463bbb136d8f0ffa86bd8a5357f31326353cd7c95a8fa2",
    ),
    "const_int|7|1.0": (
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
        "95b11f3f27c7de656f4e75087323b8a101f150ec930a4a33bbf93dd4e0b25a7f",
    ),
    "const_int|10001|0.0": (
        "697ff6e847b773bd35ac435edc395f26211298c939de30906e1d746e19a52a66",
        "697ff6e847b773bd35ac435edc395f26211298c939de30906e1d746e19a52a66",
    ),
    "const_int|10001|0.3": (
        "8038505429a5bcaa19cbe8daf583ba138716bd5006ca7761eb1b15bd8469d350",
        "41951b6727b4013af97328a6feb7634b2b3b9affe75bac42d3221ac1bd8dab9b",
    ),
    "const_int|10001|1.0": (
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
        "20c294477d292cb407daf00d1f580795d196b4f0f9f89cb06e9b2727ea1cdbeb",
    ),
    "const_str|1|0.0": (
        "21591326bc9a4dbbbd6321ffd47cd8cb3b062e75bce5bc2e7956d9596b325bc9",
        "21591326bc9a4dbbbd6321ffd47cd8cb3b062e75bce5bc2e7956d9596b325bc9",
    ),
    "const_str|1|0.3": (
        "21591326bc9a4dbbbd6321ffd47cd8cb3b062e75bce5bc2e7956d9596b325bc9",
        "21591326bc9a4dbbbd6321ffd47cd8cb3b062e75bce5bc2e7956d9596b325bc9",
    ),
    "const_str|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "const_str|7|0.0": (
        "0884c43590a68015b2149b4611d9f1abab6e26967e6d2994d75302c3524c6a5e",
        "0884c43590a68015b2149b4611d9f1abab6e26967e6d2994d75302c3524c6a5e",
    ),
    "const_str|7|0.3": (
        "cdfc47eace35685e2520966a1fd185a1cc650ceb0f806a26d4e19024766c8f02",
        "cdfc47eace35685e2520966a1fd185a1cc650ceb0f806a26d4e19024766c8f02",
    ),
    "const_str|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "const_str|10001|0.0": (
        "e6056a5698677bc2a5e31b76e42a58019c91cc2131149270b6954e796625de71",
        "e6056a5698677bc2a5e31b76e42a58019c91cc2131149270b6954e796625de71",
    ),
    "const_str|10001|0.3": (
        "dcf7dc4eacb1f777c65298cb77c075b83507cbd657bbcc750fe594b834d22fc4",
        "dcf7dc4eacb1f777c65298cb77c075b83507cbd657bbcc750fe594b834d22fc4",
    ),
    "const_str|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "const_float|1|0.0": (
        "be223083aa3ff72693b5d4cd245492c66f4d1b7fd1f3ee4715c7a48d81cbafd3",
        "be223083aa3ff72693b5d4cd245492c66f4d1b7fd1f3ee4715c7a48d81cbafd3",
    ),
    "const_float|1|0.3": (
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
    ),
    "const_float|1|1.0": (
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
    ),
    "const_float|7|0.0": (
        "928032014e83138a71976ff1576c4dba533e58f92f08cb17d9c200d4e1064218",
        "928032014e83138a71976ff1576c4dba533e58f92f08cb17d9c200d4e1064218",
    ),
    "const_float|7|0.3": (
        "8ad4cb3a9f48b40c0ae00278e24e043a98714b1ced69795f243711882a3f74cd",
        "7adde4f7f28f6859b326d0ac0e39ab93973fc9a2cbb5bf152acd835f4a2254bd",
    ),
    "const_float|7|1.0": (
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
    ),
    "const_float|10001|0.0": (
        "762b85a7224eed744d19c348249afddd68e75a57363e4a574362362946a3e2b9",
        "762b85a7224eed744d19c348249afddd68e75a57363e4a574362362946a3e2b9",
    ),
    "const_float|10001|0.3": (
        "974508717aaac8d073a9f542c9dbbeabf09b71d957c0ac7edfde4450bde2b04b",
        "1bfd3efb3a9684322e74767700129eac958e774957efe0849544abc074c433c9",
    ),
    "const_float|10001|1.0": (
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
    ),
    "const_bool|1|0.0": (
        "db51aec6c41d1c9e1b26930aab0a675209911ebb7811fc604d383ffb0872b70e",
        "db51aec6c41d1c9e1b26930aab0a675209911ebb7811fc604d383ffb0872b70e",
    ),
    "const_bool|1|0.3": (
        "db51aec6c41d1c9e1b26930aab0a675209911ebb7811fc604d383ffb0872b70e",
        "db51aec6c41d1c9e1b26930aab0a675209911ebb7811fc604d383ffb0872b70e",
    ),
    "const_bool|1|1.0": (
        "65b9235fa71ec6a49aff3989baca2b7d7cc730c43f76f1703ad8286046385271",
        "65b9235fa71ec6a49aff3989baca2b7d7cc730c43f76f1703ad8286046385271",
    ),
    "const_bool|7|0.0": (
        "f624a700dfb07cc8daf13ba9aedc223ee3a8b0e80180381418f2a4b502d66372",
        "f624a700dfb07cc8daf13ba9aedc223ee3a8b0e80180381418f2a4b502d66372",
    ),
    "const_bool|7|0.3": (
        "9cc8a04a209f5f3b9c8c1a4178a5cb6bb247cb73df35c1f205d90e48b8d4e6e9",
        "8f2cfe68455f083f7ae885f25dcdc5ee2d68c529218bc5044f25c453ce3f4c0b",
    ),
    "const_bool|7|1.0": (
        "abaeeadf852ef46ca32a6a08fe8d734d50e3a440d729bb8c2cceb05c449db527",
        "abaeeadf852ef46ca32a6a08fe8d734d50e3a440d729bb8c2cceb05c449db527",
    ),
    "const_bool|10001|0.0": (
        "ba7f5203de60b7f88eef2b852ff9ce08f7627212eebc602aecfd70e63d1530e0",
        "ba7f5203de60b7f88eef2b852ff9ce08f7627212eebc602aecfd70e63d1530e0",
    ),
    "const_bool|10001|0.3": (
        "7d73faa56b0e92175652732eea94ef9869766f41e100dfe727cda1d204d8a1f4",
        "90fb7b2bc9f999c2d05e0aefbbfd93954e65714870ac9fe277f881dd3e724c17",
    ),
    "const_bool|10001|1.0": (
        "1b573b947d912a35f06becf00159448ee0902484c64943c36902c8b672af6689",
        "1b573b947d912a35f06becf00159448ee0902484c64943c36902c8b672af6689",
    ),
    "const_none|1|0.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "const_none|1|0.3": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "const_none|1|1.0": (
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
        "a48bd3434fc7cdb0d3a049cda1876dce798dd10a2cdbe49dc5c528a1a7d95632",
    ),
    "const_none|7|0.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "const_none|7|0.3": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "const_none|7|1.0": (
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
        "3d040d620da930e7e2a89dc7901bc5d6950148171bfc30f93f6d24083426ded0",
    ),
    "const_none|10001|0.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "const_none|10001|0.3": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "const_none|10001|1.0": (
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
        "e68f36266fa7394269e6ae2f31de51a25905c9a6efd9b43c22a5df0654bd5200",
    ),
    "uniform|1|0.0": (
        "6d190571166df5aba5dbac9d5fd626793c72375fcf11288be17d52e180925ecb",
        "6d190571166df5aba5dbac9d5fd626793c72375fcf11288be17d52e180925ecb",
    ),
    "uniform|1|0.3": (
        "6d190571166df5aba5dbac9d5fd626793c72375fcf11288be17d52e180925ecb",
        "6d190571166df5aba5dbac9d5fd626793c72375fcf11288be17d52e180925ecb",
    ),
    "uniform|1|1.0": (
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
    ),
    "uniform|7|0.0": (
        "fb78e8070689e78b017ee8ee4a2b06039743576e994881ba4345a12bb597fcea",
        "fb78e8070689e78b017ee8ee4a2b06039743576e994881ba4345a12bb597fcea",
    ),
    "uniform|7|0.3": (
        "a95d8871df6a2aa811f169df31c67d90295a44309ee1f59f1a0b09245ebaa0c6",
        "a95d8871df6a2aa811f169df31c67d90295a44309ee1f59f1a0b09245ebaa0c6",
    ),
    "uniform|7|1.0": (
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
    ),
    "uniform|10001|0.0": (
        "54bd0e9ee5124e066fd13b3dbc478a819b6d8c74f5c3eb2195ae0a4dce97cdf3",
        "54bd0e9ee5124e066fd13b3dbc478a819b6d8c74f5c3eb2195ae0a4dce97cdf3",
    ),
    "uniform|10001|0.3": (
        "8a14890851faaca037db8936fce8a82d43158ac517a81f2ad7029894559b4e90",
        "8a14890851faaca037db8936fce8a82d43158ac517a81f2ad7029894559b4e90",
    ),
    "uniform|10001|1.0": (
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
    ),
    "uniform_clip|1|0.0": (
        "32aa927ecb60693382ea6b77548251209ddd800a27be9e7c88b9511564dc8ceb",
        "32aa927ecb60693382ea6b77548251209ddd800a27be9e7c88b9511564dc8ceb",
    ),
    "uniform_clip|1|0.3": (
        "32aa927ecb60693382ea6b77548251209ddd800a27be9e7c88b9511564dc8ceb",
        "32aa927ecb60693382ea6b77548251209ddd800a27be9e7c88b9511564dc8ceb",
    ),
    "uniform_clip|1|1.0": (
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
        "b385ff135df3fb958ba3561b4994d6d4e89944961169a2cccfdfc5ab954d1517",
    ),
    "uniform_clip|7|0.0": (
        "aed3a1c7cc65888ed94edfc0eed3e31464fae26d41ea7aae656cb502790f2fbd",
        "aed3a1c7cc65888ed94edfc0eed3e31464fae26d41ea7aae656cb502790f2fbd",
    ),
    "uniform_clip|7|0.3": (
        "aed3a1c7cc65888ed94edfc0eed3e31464fae26d41ea7aae656cb502790f2fbd",
        "aed3a1c7cc65888ed94edfc0eed3e31464fae26d41ea7aae656cb502790f2fbd",
    ),
    "uniform_clip|7|1.0": (
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
        "cec698bde541a5f1e06f8ec9753e5510a037314340939e94e03fb3cdd9062e5b",
    ),
    "uniform_clip|10001|0.0": (
        "5b3fe76a26c24d7f7119d349b100ccbbc0fe61870c9dcf141788d9c971976432",
        "5b3fe76a26c24d7f7119d349b100ccbbc0fe61870c9dcf141788d9c971976432",
    ),
    "uniform_clip|10001|0.3": (
        "823887040a48b4de18351c61a5eb2d9f35f748223b7d2bdb5822350d3a21e04e",
        "823887040a48b4de18351c61a5eb2d9f35f748223b7d2bdb5822350d3a21e04e",
    ),
    "uniform_clip|10001|1.0": (
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
        "d2b775237c1dc09cc02a6953b435943a31e97b2daf95d000a6f6e9c44a1a51d7",
    ),
}
