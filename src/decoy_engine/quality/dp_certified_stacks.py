"""The certified DP lock fingerprints, one set per CPython patch, and nothing else.

Release prep (`scripts/release/stamp_release.py`, through `scripts/release/dp_rows.py`) adds rows to
this file every release and never removes one, so it is kept apart from the gate logic in
`dp_provenance.py`: that module stays a fixed size and this one carries only data. The sets must
stay checked-in literals, never values computed at import time (see `dp_provenance`, "The STATIC
certified manifest"). `dp_provenance._CERTIFIED_STACKS` keys these sets by the certified platform.
"""

from __future__ import annotations

CERTIFIED_ROWS: dict[str, frozenset[str]] = {
    "3.12.16.final": frozenset(
        {
            # decoy-engine dev/CI profile (`uv sync --frozen --extra dev --extra lint --extra vault
            # --extra cloud`, Python 3.12.16). Re-pin from a fresh sync (installed_distribution_set,
            # compute_lock_fingerprint). A stamp moves only the engine version; old snapshots stay.
            "3e8e6056f72048a7188298fe237eca45be5af98895596dbbfcb64253671a5724",
            "f1fc6aad0f12afa74fdf8e7826b0651f98bf56158e71117471c5606086bef3a2",
            "3e4405224230864d30ca1bf9d4c5af7e44fb94075144228779ca93bc7eec686a",
            "27a0b771e5b74653f64ce14e664a57858135c5ea51483b94d3044ab23beb8f9c",
            "cc9d180de95a5f22a11b6aac83024b7d7a417d5e9ea7150dacd92fdb7ddd5717",
            "2b4545302e05c290a0d4f0ab6cdc1dc91972e9669833be09dee27a923a470b5a",
            "559c51df562d30572a278684591ec250552c0a10d0680092795803ceb60754b7",
            "5065a914f06fcac20056b227e59571a1d4ce549c1a5e269b21634f8d98642ddb",
            "350ed4223e25a8e38b1134cb04c401464b4f9f2293023a3b56565e7b57d7af64",
            "eb600a460c6ed4441b0e45df2d3e481c2770938fbad409929a956919c3aa262a",
            "05a824199668c00bd417e12b2c702098f042a5d3a032c3bf2e9451cf54474032",
            "2a11e9c18531aa9c31d2b8105022f0cc87f00e57c55ab05e060ad807a0dd1e3f",
            "2faf85349bdf0060afe297cf2ba62cb783bb12bee74e5e08ee52df976a29befb",
            "5e761ae56426efdf5e78070a71b45536fae0167248283e41787c04586efd0158",
            "e5cdc357009c80d4016d83e260569d60b136584a19f3afeb30baf139de736e67",
            "ba78db50077712a590f9601fe89f2cb74adf89645a4c83d36f8f6d85c5cdb07b",
            "758743edeae0b3a704d087b3b4461ce2954ef61d42b4b590e9a14ea0003aa288",
            "9238d9d70aeadad441baaa36e4e1f4e8e80e96bd486c95eda20603e98a172f92",
            "ade23af09cdcd6322c649f4a332cefde333663185556358e7daa577a41d9f600",
            "e393756e05d2eade539ee30a62d819b11cd3dc81b9410c52a47f392f7a8e7b75",
            "4db139f86b68b01d93b1bc9650ad72b3dcf8f78a82623adaff8d1fbe1bf1793c",
            "29740bf4fa3c3cbb74f59a6e01c573deab5ab23ef8428fd96396f17c22b1ac20",
            "4e0a13e34c0bb910fd72013ed36abce33875dd5629fc3ae2fe858f460ecf5d88",
            "f16d90e0e4e24ccbd08c68f7d5ff8e7492ca8afe33fecdf863ece930769840f5",
            # decoy-cli pristine RUNTIME profile: the Linux x86_64 release bundle on CPython
            # 3.12.16. Its set is the CLI runtime lock, the engine, the CLI, the native companion and the
            # NER model. Release prep stamps one row per CLI release here, newest first.
        }
    ),
    "3.10.20.final": frozenset(
        {
            # decoy-engine dev/CI profile (`uv sync --frozen --extra dev --extra lint --extra vault
            # --extra cloud`, Python 3.10.20). Re-pin from a fresh sync (installed_distribution_set,
            # compute_lock_fingerprint). A stamp moves only the engine version; old snapshots stay.
            "88026d1f7ca62aaed3f22e01ad3b161a2df379cfefb92ae37952e73511dc2a85",
            "a22aeac1b1730ecc2a69c9a7e000ef03b5a1b8cc6e22d5e7dfab24053e90c851",
            "7c54474978fdc2b163dcce70864736e51aa2e6720e9cecf5f92f4767be602c77",
            "cd275c1ab5df8dec6c6875674ff3f054d09b8c6398bbe6652c7af4d9047447fd",
            "d8b1e3dd2c7e9163d0c483a839c8aa6863a0c43f1c2166e3ccbd66ca4210b6ef",
            "ad6812101e75cc604c63e7817655fa7994b454399aa91f3fd0e1e44b53a12ae1",
            "24396bea466eeb9a0fa42a58e1c32955e5cb4f401dbb6b2fc8c4a50d2816103c",
            "44e9d62c5414bb8fd29355baf84f773f4d2123e941339eac662320a744ee43a2",
            "50fb03e5d9e3b07d1a96832d0bd04d477f946163df5e9640261294d1cf2c70a8",
            "bd681777896eb40160fd8f4f238b30b9ea201684ed2d611cd95855dd6d986fe0",
            "1a40671f677f0c54c25c7448591e056734274d9c97a19068b6ac6f1c398fcac4",
            "9b00d1f9514f8eb99e8f0dcd7a7c5622ab664ada5850bcad5177a7db11883072",
            "48dc265714d8874b4abf04a2e37779b044c3647306ccfb62ef9ece649ecc23fd",
            "ecfe28a04fb5a65d4bc7a9c00ba51d2df642e30148e2f45a8702e6767120d48c",
            "9663ac0b8ad7dfef3d635a8d3f848722169209fd03c293af4a7b453cfbcb3204",
            "bd14c8a5cc2d3896547f743150fdf35d340c1f2e95e923dcba6c00065bb53cfd",
            "de716a40f24aec0d103467665b0a2cd4a9eaa4682e581c2907a7e732218363e2",
            "376aa20958b1df452478752ec08a5634adfafc4b80fcaeef01c69869b1aad87d",
            "8e4bb9802809c624b81bac40e84ecd660c6e54e39fb2b80a6920789128d89d6e",
            "b2d12cff2b9b1cb32a7fdd14227befe5b7767a389de47a8d1b3ebd70822c9be1",
            "0a373cf26022ec43eb0cb60f89026d9e5878471110b7263f5c28d4bde2fc4897",
            "0e2e91aab6ea145c7531ff0068f05097068c8e56c0ba9a69cfcc1fd4a5d5e6bd",
            "decae234fdd19a744ec2eea4da4b42c906359400b6eda07e475cfcc321a92f5c",
            "9dba072fe68a9047392848f3a0eaac3dedcdf496beda7965c10059b868a9fc00",
            "883833b50ebe1262aff8afcfb4c92a577b18541c03636185b903748ec83351b3",
            "f921d069fb3cd5baebc6940de37076103ba6a663c977db346c81fd6cdcbfc326",
            "044f8c7b26dfaac7e0bc3973ee3a355e64379ede67a596410aceed74acf6c366",
            "bdec8dd8c27cfa533b9cea788c7254b66957977f9670c7004a4dc90028929224",
            "e738e729ab9d2ad7710ab51cb774adb274ffa3256cf4c4ef4cea1fcbd1790b44",
            "5253dc7923b3bbe72ca7866460aa3d556735851ffb304534834c7103fd665950",
            "fcf186c32c5dd41eba586238760f12c481171e908082dbc31d3295b387be7cf0",
            "4560f601e6f299e4c586ce9d795dbaea8e14ac5dc8b5d0e1310b57913e25eac9",
            "176aff0bf8727f2fe64e0bddd4febb487aeaa05daa97547143ec6cc4230200cc",
            "78af2b5a1bb11c826f1d3918f705dc7edada72a081804e74d55e37938d8300b6",
            "7d1c1a2a2be450a59fa17d810663a7bfe5e825204cca99bfe039ba12b6226aed",
            "b9b42047dc09ce89593e0be2dc6f7125a91af661bbb644b3a27342c84fd44ab0",
            "31ecf94503eff107631191426072eee757af72a2229ab594d2fc2e8e6bfac7b1",
            "5a76ea92769d62cb0124d89d24c2ec0e4116828e34e0611d80bf5e36edef1a23",
            "502037cad62e1e645a666eb088b0bc9f69fec82d2ac980b0c2d52a2cc707a7f1",
            "c12baeadc1c64e00df81c3d359ec58eaeef24a7d62a02c2d31098c37bfaa5241",
            "f9708482fe4f95139ce9a1272f0110b38b8de83e8d2a567cca5b5f7c1f1ad2bf",
            # unicodedata2 17.0.1 lock (KEY-ONE E3), engine 0.28.16.
            "ec701b76a1c985e54335a54e3f0fc5250b617198caed8b842f6a8b1dfdf3190b",
            # decoy-cli pristine RUNTIME profile: engine + CLI (typer/rich/duckdb) + the DP closure, no dev
            # tooling, pinned in the CLI repo's requirements-certified.txt (reproduce: `--no-dev` install on
            # 3.10.20, then cert_smoke.py). All stay, newest first; 0.28.0 lacks joserfc.
            "e5f853ce49cb1940bfaa716f15e28c1e4164a4839af11a2709d82d0897694c0f",
            "0f6266e4afa9c05f426e230ab3dd6eefb332b27e67fc6962d9d91938d284da89",
            "86b55a57119ea10f3cc8f0e34d15adc81a126e687adb9b6339d2fe321e45260e",
            "3ae8fbfa54d4e95d55b87ebad3f3ed9ad878c2bdcb807c6791d05894a75cfe78",
            "a43e8b218ac949759aac1c1a33756c0e723428b4516e99965e560a2c57db23af",
            "a616d5545e429500dd0307af0816054dc6b865eb01df1ba45bb07ccc5077fdfd",
            "e3e0193c568e81f72f601d00dbd758487f0197ec1340213fb5c61512d7dabf18",
            "913d2d01f21524d3806694cc54d1380d60aee1723041bfd244218a427a10a9a8",
            "afd36f52a363f4ac2a16937cdbd11c08a0004f2f60dd0c199aa12c28d7164495",
            "1c3334f81322cb9d39175be1e668da2a4c0643a63e9389716ac489f0fcff10e9",
            "96193b839a4501cd9a93c0154a75b04fa1e45d3e7836588efdec09a7143e7a14",
            "b086180cf5896356a2cbe00ed22f0ebdf128584eb734631bc58efcddb778d8f5",
            "46dfd424c5f4191bce03c6eb0403986aba99d1ffd4f9123151fcc47676dc795b",
            "5252dd0caf1bcf7207cbedc01490a2abb761c0a65fedbb3bc41d2b8a3737772f",
            "1aa87845c3d04911ee46facb223c044c8f447bedc369599e3ecc69cf52362fb9",
            "4a1765c991568cd68b07a079d5f85b897df0b50251c2106eb11d1af08671bda1",
            "a4aad6c7f862083285736bdac3e176baff40b382439429e7abd2c46ec615acaf",
            "228ed71e6f0a6ba9d62c25abeff6e668a53a8851d68e313a2f946367b33d631a",
            "44aaa90fef509a80a7c3def099592c6c4326d47d8bbf79d9043171f8e3a61ba9",
            "b61dcfd6431f18667d85921b8aa71a78ccc92ebff0dfd46c76b8e04c4bd17c02",
            "00f45dee9db696a2951d0a66e4fb67e7918008682dfb00d966ef2faebc804d5c",
            "e7b15fa4f275ef7f7d981a6a84298015423182848ca29bfb11995fdcae3fc092",
            "c479d1def48ac303249d4917cc1baf49fa640adad05824d3512329d93be4420e",
            "789b1eae03d7cd382f34e704aa510d1b9559178223f4d170fffd20f724de2e9f",
            "dceac0cd1161a28d6c2c949cf88531d08ad5348c0d460f9bc44f83d02818dee3",
            "c80550ef3c56387ba81dd1a9ff709cb24a7ee7b55d607a01a43613a8a550045a",
            "620a48a5b979d483aa3522900590c4fe5a376aeb9cedbd16a415639522c1204b",
            "73acf493827ce8dbd72c6da486eb4f30e72a66cf7abb90b0127cef3e14f75eec",
            "1db3e3daf52c2b3944393f8a90e98d7519f50540191c6aefc9a987d097a2998f",
            "d5898d1ff084203f455907d8648e59e0156e320d0e5a12ba1e22aeba8ad6675d",
            "aa038ddd1d2e783042e34c75c313921f19b8e1dc580559cf8d5081ed19ea11e1",
            "725f80a30807dee263ee9404c05829d4947870b2600ab0a165c0fa7951b91268",
            "795732eb0808001d9c4591f3693637187637bb383a87b8caa95b8f2f269f9211",
            "b643894ded2ab84c4a0a9d9032a1de3d2330db89161f231e509024428b7533f3",
            "a7b40d54f68488ecbcc253c35a03517eefc456625a9b0240470e765e2bbc4476",
        }
    ),
}
