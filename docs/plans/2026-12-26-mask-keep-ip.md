Status: plan

# MASK-KEEP.3: an IP address mask that keeps a network prefix

Date: 2026-12-26. Base: engine `origin/main` `84a955ca9` (0.28.21).

Roadmap row: MASK-KEEP.3 (engine only, release 1.1). The strategy is opt-in. A config that does not name `ip_prefix` compiles to the same plan and writes the same bytes as at the base commit.

Rules consulted: the engine repository rules (established methodology, validation never mutates, land the assertion test first, library code does not know its callers, module size, package fan-out, `internal/` is internal), `.importlinter` (tiers), `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/compatibility-contract.md` (3.3, 4.7, 5), `docs/relationships.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `tests/` and `docs/` are repository paths. Line counts are at the base commit.

Risk: R2. A new masking primitive that keeps part of the source value by design, new reason codes, two derivation labels and one row in each per-strategy registry. Rollback is a revert: nothing is persisted and no default changes.

Design in one paragraph: `ip_prefix` writes, for an IPv4 or IPv6 address, another address of the same family with the same first `k` bits, where `k` is the configured keep length of that family. The remaining bits (the host part) are replaced: the hosts of one kept prefix are put in a keyed order and each host is written as the host that follows it in that order, the last followed by the first. The order comes from FF1 when the host part has 20 bits or more and from ranked AES weights when it has 8 to 19. The map is a bijection of each prefix's hosts with no host mapped to itself. One module in `contracts/` owns the option rule and one package owns the cell rule; the plan check, the handler and the catalog ask them. Every route either runs the one Python handler or declines with a registered code.

## 1. The guarantee

For every cell of an `ip_prefix` column in a run that ends with success:

1. A null cell stays null.
2. A cell that is an address (section 3.1) is written as the canonical text (3.4) of an address of the same family. Its first `k` bits are the source's first `k` bits, where `k` is `keep_bits_v4` or `keep_bits_v6`.
3. Nothing of the source after bit `k` is written. The host part written is a keyed function of the family, the kept prefix, the source host part, the namespace and the mask key. Two source addresses that share more than `k` leading bits give outputs that share bits beyond `k` only as two different hosts chosen without regard to the sources do.
4. The address written is never the source address.
5. A text cell that is not an address is written as `0.0.0.0`. Nothing of it is written.
6. No cell is written equal to its source cell. There is no exception: 4 covers an address cell, and a cell that is not an address is never the text `0.0.0.0`.
7. Within one column, two different addresses of one family give two different outputs.
8. A config, a column type or a cell outside sections 2 and 3 fails the run with a registered code before any output of that table is published. No message, warning or record holds a source value or a configured value.
9. Equal addresses give equal outputs under one mask key, one namespace and one keep length of the address's family, on every route and in every chunking. Every text form of one address is equal for this rule (3.1).

What the guarantee does not cover is section 9.

## 2. The column: what is accepted and what is refused

```yaml
tables:
  - name: sessions
    columns:
      - name: client_ip
        strategy: ip_prefix
        namespace: client_ip
        provider_config:
          keep_bits_v4: 16
          keep_bits_v6: 48
```

`198.51.100.23` is written as another address in `198.51.0.0/16`, for example `198.51.37.204`. `2001:db8:12:3400::9` is written as another address in `2001:db8:12::/48`.

### 2.1 Accepted

| Position | Accepted | Meaning |
|---|---|---|
| `provider_config` | a mapping with exactly the keys `keep_bits_v4` and `keep_bits_v6` | both are required: a column can hold either family, and no keep length is assumed |
| `provider_config.keep_bits_v4` | an integer from 0 to 24. Exact: the value's type is `int`; `true`, `24.0` and `"24"` are not | the leading bits of an IPv4 address that are kept. 0 keeps the family only |
| `provider_config.keep_bits_v6` | an integer from 0 to 64, by the same type rule | the leading bits of an IPv6 address that are kept |
| `namespace` | a non-blank string (the existing namespace rule) | keys the map |
| `cardinality_mode` | absent, null or `reuse` | equal cells share an output |
| `deterministic` | absent, `false` or `true` | not read. The output is deterministic for every config. The config model writes `false` for an absent key, so the two cannot be told apart and neither is refused |
| the column's type | a column whose shape is `text` (`string`, `large_string`, dictionary-encoded text), or a column whose type compile cannot see (`unknown`) | |

No other column key is accepted (2.2).

### 2.2 Refused, with the code and the stage

"Plan" means `run_config_only_checks`, `compile_plan`, and every entry that compiles before it reads: `run_pipeline` in every `execution_mode`, `execution.run_mask_pipeline_chunked` and the native `run_mask_chunked`. A plan refusal is a `PlanCompileError` built with `_config_text.config_refusal`; its position names the table, the column and the key.

| Config | Code | Stage |
|---|---|---|
| `keep_bits_v4` or `keep_bits_v6` missing or null; a bool, a float, a string, a list, a mapping, an `int` subclass; a negative integer | `plan.ip_prefix_keep_invalid`, position the key | plan |
| `keep_bits_v4` from 25 to 32 or above; `keep_bits_v6` from 65 to 128 or above (the small host space rule, 4.2) | `plan.ip_prefix_keep_invalid`, position the key | plan |
| `provider_config` missing, null or not a mapping | `plan.ip_prefix_keep_invalid`, position `provider_config` | plan |
| any key of `provider_config` other than the two | `plan.ip_prefix_option_unknown`, position `provider_config`; the key's name is caller text and is not written | plan |
| `namespace` missing, null, blank or not a string | `plan.ip_prefix_requires_namespace` (a row of `REQUIREMENTS_BY_STRATEGY`) | plan |
| any other column key set to a value that is not the model's default (table below) | `plan.ip_prefix_setting_unsupported`, position names the key | plan |
| `cardinality_mode` other than `reuse` | `plan.ip_prefix_setting_unsupported`, position `cardinality_mode` | plan |
| `ip_prefix` as a `nested` child, in the single form or in any entry of `rules` | `plan.ip_prefix_unsupported_in_nested`, position the child's `strategy` | plan |
| an `ip_prefix` column at either end of a declared relationship (section 7) | `plan.ip_prefix_relationship_key_unsupported`, position the column's `strategy` | plan |
| a column whose shape compile can see and is not `text`: integer, float, decimal, boolean, date, timestamp, and every `other` shape (binary, `string_view`, list, struct, the null type), also when every cell is null | `plan.column_shape_mismatch` (existing), from one `SHAPE_REQUIREMENTS_BY_STRATEGY` row | plan (compile with the source schema) |
| no admitted mask secret | `runtime.keyed_strategy_requires_secret` (existing) | run admission, before any source is read, in every release phase |

The other column keys. The check is an allow-list over the column's keys: a key that is not in 2.1 and is not at its model default is refused, so a key added to the config model later is refused until it is given a meaning here.

| Key | Why it is refused |
|---|---|
| `when` | a gate leaves the unselected rows as the source wrote them |
| `vault` | a vault stores the source-to-output map; the strategy offers no reversal |
| `allow_collisions` | it sets a pooled draw's reuse mode; the strategy draws from no pool |
| `coherent_with` | an `ip_prefix` column is not a composite member. The composite rule may refuse it first with `plan.composite_wiring_inconsistent`; either way the column is refused |
| `provider`, `backend_type`, `backend_version`, `pool_size`, `scale` | provider and pool settings; the strategy has neither |
| `dtype` | read only by the chunked relationship gate; an `ip_prefix` column is in no relationship |
| `logical_type`, `parse_format`, `sentinel_to_null`, `error_policy`, `output_format` | the declared-cast contract; the column must already be text, the output is text, and a cell is never a row error |

### 2.3 The handler with the plan checks off

A handler driven directly (a hand-built `ColumnSeed` and `StrategyContext`) applies the same rules itself and refuses before it writes a cell:

| Fault | Code |
|---|---|
| `provider_config` is not exactly the two keys with values in range | `runtime.ip_prefix_keep_invalid`, `runtime.ip_prefix_option_unknown` |
| `namespace` is `None` | `runtime.ip_prefix_requires_namespace` |
| `ctx.mask_key` shorter than `MIN_SECRET_BYTES` | `runtime.keyed_strategy_requires_secret` |
| a non-null cell that is not text (an integer, bytes, a bool, a float, a date), whatever the column's dtype | `runtime.ip_prefix_requires_text` |

A cell is text when it is a `str` or an instance of a subclass of `str` (`numpy.str_` is one). It is read by its characters, as the plain `str` with the same characters is.

An integer is not read as a 32-bit address and bytes are not read as a packed address: both are refused. A frame column with no non-null cell passes the handler whatever its dtype and stays all null. A dictionary-encoded text column has the shape `text`: its cells are masked and the output is plain text. A `nested` handler driven without compile hands the child a scratch frame of leaves: the child masks each text leaf by section 3 and refuses a non-text leaf, so no leaf is copied through. The nested refusal and the relationship refusal are plan rules.

On the chunked lane a column of `unknown` shape can hold a non-text cell in a chunk after the first. The handler refuses that chunk with `runtime.ip_prefix_requires_text`, the run fails, and no output of the table is published, the earlier chunks included (test T14c).

### 2.4 One owner

`contracts/keep_part/ip_keep.py` holds the two key names, the two ranges, `keep_problem(provider_config) -> str | None` (`None`, `keep_invalid` or `option_unknown`), `keep_problem_key(provider_config) -> str | None` (the key the position names) and `keep_bits(provider_config) -> tuple[int, int]`. It imports nothing from the engine. `contracts` is in a tier below `plan` and `execution`, so the plan check (`plan/checks/_keep_part/_ip_prefix.py`), the handler and the catalog import it downward, and `plan` imports nothing from `execution`. The function names and the two problem words are those of `contracts/keep_part/email_keep.py`. The plan check and the handler branch on the problem word and name their own namespace's code as a `reasons` symbol; there is no table from word to code. No other module spells the key names, the ranges or the type test.

## 3. The cell rule

### 3.1 Reading a cell

A cell is an address when it is text (2.3) of at most 45 ASCII characters, holds no `%`, and is one of:

- IPv4 in dotted decimal: four fields of 1 to 3 ASCII digits, each from 0 to 255, with no leading zero in a field of two or three digits (RFC 3986 section 3.2.2, `dec-octet`);
- IPv6 in any of the three text forms of RFC 4291 section 2.2: full, compressed with one `::`, or with dotted decimal in the last 32 bits. Hexadecimal digits in either case, 1 to 4 per field.

The reader is the standard library `ipaddress.ip_address`, given a plain `str`, behind the three tests above (text, length and ASCII, no `%`). The engine supports one Python minor version; the table of 3.2 is pinned by a test, so a change of the library's reading turns the test red.

The address is the number, not the text. `2001:DB8::1`, `2001:db8:0:0:0:0:0:1` and `2001:0db8::0001` are one address.

An IPv4-mapped IPv6 address (`::ffff:0:0/96`, RFC 4291 section 2.5.5.2) is the IPv4 address in its last 32 bits: `::ffff:198.51.100.23`, `::FFFF:c633:6417` and `198.51.100.23` are one IPv4 address, read with `keep_bits_v4` and written in dotted decimal. No other IPv6 address is read as IPv4.

No range is read apart. Private, loopback, link-local, multicast, reserved, documentation, unspecified and broadcast addresses are addresses and are masked by the same rule.

### 3.2 What each kind of cell gives

`H` stands for a replaced host part.

| Source cell | Written (`keep_bits_v4: 24`, `keep_bits_v6: 64`) |
|---|---|
| null (`None`, NaN, `pd.NA`, an Arrow null) | null |
| `198.51.100.23` | `198.51.100.H` |
| `::ffff:198.51.100.23`, `::FFFF:c633:6417` | the same output as `198.51.100.23` |
| `2001:DB8::1`, `2001:db8:0:0:0:0:0:1`, `2001:0db8::0001` | one output, `2001:db8::H`, lower case |
| `10.0.0.1`, `127.0.0.1`, `169.254.1.1`, `224.0.0.251`, `192.0.2.1`, `255.255.255.255`, `0.0.0.0` | the same `/24` with another host: `10.0.0.H`, `127.0.0.H`, and so on |
| `::`, `::1` | another address in `::/64` |
| `64:ff9b::198.51.100.23` (NAT64, the well-known prefix), `::198.51.100.23` (IPv4-compatible) | IPv6, by `keep_bits_v6`; the embedded IPv4 address is in the host part and is replaced; written in hexadecimal fields |
| `2002:c633:6417::1` (6to4), `2001:0:c633:6417::1` (Teredo) | IPv6, by `keep_bits_v6`; the kept prefix can hold an embedded IPv4 address (4.3) |
| leading zero, `198.051.100.23`, `01.2.3.4` | `0.0.0.0` |
| leading, trailing or inner white space; a newline | `0.0.0.0` |
| a zone, `fe80::1%eth0`, `fe80::1%25en0` | `0.0.0.0` |
| a prefix length, `198.51.100.0/24`; a port, `198.51.100.23:443`, `[2001:db8::1]:443`; brackets, `[2001:db8::1]` | `0.0.0.0` |
| an integer in text, `3325256727`; hexadecimal or octal fields, `0xC6.0x33.0x64.0x17`; fewer than four fields, `198.51.100` | `0.0.0.0` |
| a non-ASCII digit, `１９８.51.100.23`, `198.51.100.٢٣`; any non-ASCII character | `0.0.0.0` |
| a field above 255; five hexadecimal digits in a field; two `::`; more than 45 characters | `0.0.0.0` |
| a list, `198.51.100.23, 203.0.113.9`; a host name; `-`; the empty string | `0.0.0.0` |
| a cell that is not text | refused (2.3) |

A cell that is not an address is masked, not refused: a column of real log data holds some. Each frame the handler reads returns one count-only warning, `warning.ip_prefix_malformed_values`, with `malformed_count` and no value.

`0.0.0.0` is "this host on this network" (RFC 1122 section 3.2.1.3; RFC 6890): it is never a destination. It is an address in canonical text, so a cell that is not an address can never equal it.

### 3.3 The host part written

For a family of `w` bits (32 or 128) and keep length `k`, the host part has `h = w - k` bits and a kept prefix has `N = 2^h` hosts.

1. `E` is a keyed bijection from the hosts of this prefix onto `0 .. N-1` (section 6).
2. The host written for a source host `x` is `E^-1((E(x) + 1) mod N)`.

In words: the hosts of the prefix stand in a keyed order, and each is written as the next one, the last as the first. For `N >= 2` the next host is never the host itself, so guarantee 4 holds by construction; the smallest `N` accepted is 256. The map is a bijection of the prefix's hosts, so guarantee 7 holds by construction. It is one cycle through all `N` hosts.

`E` is chosen by `h` alone:

| `h` | `E` | Reached by |
|---|---|---|
| 20 to 128 | FF1 over the `h` host bits (radix 2), with the family, `k` and the prefix in the tweak | `keep_bits_v4` 0 to 12; every `keep_bits_v6` |
| 8 to 19 | the rank of the host in the order of `AES-256(T, host index)` over all `N` hosts, `T` a key of this prefix | `keep_bits_v4` 13 to 24 |

FF1 is not used below 20 bits: NIST SP 800-38G Rev. 1 (second public draft) requires `radix^minlen >= 1 000 000`. The ranked weights are the prefix cipher of Black and Rogaway, defined for small domains.

Each kept prefix has its own order. The same host part under two prefixes, or under two namespaces, is written as unrelated hosts.

### 3.4 The text written

- IPv4: dotted decimal, no leading zeros.
- IPv6: RFC 5952 section 4. Lower case, no leading zeros in a field, `::` for the longest run of two or more zero fields (the first on a tie). All eight fields are hexadecimal: no output uses dotted decimal inside an IPv6 address.
- The output holds no zone, no prefix length, no port and no white space.

The output does not show how the source wrote the address: its case, its zero compression, its leading zeros, or whether an IPv4 address came in the mapped form.

## 4. Privacy

### 4.1 What cannot be published

Section 1 states what is never written; sections 2 and 7 state each refusal; section 6 states what is in the key material.

### 4.2 Small host spaces

The kept prefix is public by the config author's choice, so a reader of the output knows that the source is one of the other `N - 1` addresses of the same prefix. This is the limit of what any prefix-keeping mask can hide (NIST SP 800-38G Rev. 1 Appendix A.1: a guess succeeds with probability `g / N` for `g` guesses).

| `keep_bits_v4` | Hosts `N` | Candidates for one output | Rule |
|---|---|---|---|
| 0 | 4 294 967 296 | 4 294 967 295 | accepted |
| 8 | 16 777 216 | 16 777 215 | accepted |
| 12 | 1 048 576 | 1 048 575 | accepted; the last length on FF1 |
| 16 | 65 536 | 65 535 | accepted; ranked weights |
| 24 | 256 | 255 | accepted; the longest prefix accepted |
| 25 to 30 | 128 to 4 | 127 to 3 | refused |
| 31 | 2 | 1: the output names its source | refused |
| 32 | 1 | the output would be the source | refused |

| `keep_bits_v6` | Hosts `N` | Rule |
|---|---|---|
| 0 to 64 | `2^128` to `2^64` | accepted, FF1 |
| 65 to 128 | below `2^64` | refused: the last 64 bits are the interface identifier (RFC 4291 section 2.5.1), which can hold a device's hardware address |

The rule: a config must leave at least 8 host bits for IPv4 and 64 for IPv6. A longer prefix is refused at plan with `plan.ip_prefix_keep_invalid`. There is no setting that admits it.

Within the accepted range the engine promises exactly this and no more:

- A prefix with few hosts is a small hiding place. Under `keep_bits_v4: 24` an output hides its source among 255 addresses; a reader who knows which hosts of that network exist has fewer. The engine does not count the hosts of a prefix or refuse a sparse one.
- The map is a secret keyed permutation, so a reader without the mask key cannot compute it. A reader who knows one source address and finds its row learns that one pair and no other: no other address's host is derived from it.
- Equal addresses are written equal, so the most frequent output of a network is its most frequent source (often a gateway or a resolver).
- Distinct addresses are written distinct: there are no collisions inside a family (guarantee 7), so counts of distinct addresses per prefix are exact.
- Chosen input. The map is deterministic, so someone who can put rows into the source before it is masked, and can read the output, learns the output of every address they put in. 255 such rows in one `/24` under `keep_bits_v4: 24` give the whole map of that network, the last pair following from the others: every other output in it is then reversed. `2^h - 1` rows do the same for any prefix with `h` host bits. The engine cannot tell such rows from others. Advice: do not give one party both a way to add source rows and the masked output under the same mask key and namespace; where that cannot be excluded, keep a shorter prefix (the rows needed double with each bit) or use `hash`.

### 4.3 What `keep_bits` discloses, by the user's choice

`docs/strategies.md` and `docs/what-we-cannot-prove.md` state it in these terms:

- The kept prefix is written as it is: the network of every row, the family of every row, and everything that follows from a prefix (an operator, a country, an organisation, a private or public range).
- A `/24` kept from a small site, or a `/48` or `/64` kept from one household or one tenant, can identify that site with the host part masked.
- A kept IPv6 prefix can hold an IPv4 address, whole or in part. A 6to4 address (`2002::/16`, RFC 3056) carries one in bits 17 to 48. A Teredo address (`2001::/32`, RFC 4380) carries its server's IPv4 address in bits 33 to 64. An IPv4-embedded address under a network-specific prefix (RFC 6052 section 2.2) carries the IPv4 address straight after a prefix of 32, 40, 48 or 56 bits, so 32, 24, 16 or 8 of its bits are inside the first 64. Advice: `keep_bits_v6: 32` or less keeps none of a Teredo or RFC 6052 address's IPv4 bits; 16 or less keeps none of a 6to4 address's. Under the well-known prefix `64:ff9b::/96`, and in an ISATAP or IPv4-compatible address, the IPv4 address is in the last 32 bits and is replaced.
- Equality, distinct counts and frequencies per prefix are kept (4.2).
- The output is a real-looking address inside a real network. It can be an address that another host uses, a network or broadcast address, or a reserved address. A system that receives the output must not connect to it or attribute traffic to it.
- A cell that is not an address is written as `0.0.0.0`, so the rows that held no address are visible as such, and one address cell per `0.0.0.0/k` prefix can receive the same text.
- Advice: keep the shortest prefix the use needs. Prefer `keep_bits_v4: 16` or less to 24, and `keep_bits_v6: 48` or less to 64. Use `hash` when no part of the address may leave.

The post-run reports show no sample of an `ip_prefix` column: the strategy is not in `FRESH_TEXT_STRATEGIES`, so the sample filter withholds its samples and records a count-only note.

### 4.4 An IPv6 output inside the mapped block

An IPv6 output can fall inside `::ffff:0:0/96` only when the source is an IPv6 address inside `::/k` that is not itself mapped. For one such source the probability is `2^-(96-k)`: at most `2^-32`, at `keep_bits_v6: 64`. The output is written in hexadecimal fields (`::ffff:c633:6417`), is not the source, and differs in text from every IPv4 output of the column.

### 4.5 Post-run checks

| Check | Classification | Effect |
|---|---|---|
| `leak_check` validator (`validators/_scope.py`) | `TRANSFORMATIVE` | the column tier fails a column that did not change; the cell tier fails residual identical cells over the threshold |
| post-validation leakage scan (`validation/post/_checks/_leakage.py`) | row-level, `LeakMode.ROW_EQUAL` (one row in `internal/row_level_leak.py`) | a row whose output equals its own source cell counts; above the existing ratio the scan fails under `post_validation_enforce` |
| residual-PII verifier (`verification/postmask/residual_pii.py`) | `_PRODUCES_PII_LIKE_VALUES` and `_SUBSTITUTION_STRATEGIES` | an address detector hit on the output is `info`; positional identity with the source at or above the existing rates is a warning or a fail |
| post-validation samples (`validation/post/_sample_filter.py`) | not fresh text | samples withheld |

No threshold, rate or verdict of any check changes, for `ip_prefix` or for any other strategy. A correct run has zero rows equal to their source, so every positional check passes with its existing limits.

The leakage scan reads a row-level column row by row only when the output and the row-aligned source have the same number of rows. When they differ it compares value sets, and for this strategy that comparison fails a correct run: inside a kept prefix an output is often another row's source address (a column holding every host of a `/24` but one counts 255). The scan then fails closed; it never passes a column it could not read by row. On the routes that write an `ip_prefix` column and run the scan (full frame, and a relationship job with the column as payload, routed full frame) a row that quarantine removes is removed from the aligned source too, so the counts are equal; test T12 pins a dense prefix beside a sibling column that quarantines a row on both routes. The chunked lanes do not run the scan.

## 5. Established solutions

Surveyed: standards, papers and vendor documentation; in the codebase, `fpe` with FF1 and its `keep_bin` option, `hash`, `tokenize`, `faker` with the `ipv4` type, `text_mask` and its sub-floor replacement, the keyed own-value rule of pooled draws, the positional AES function of `determinism/_positional_prf.py`.

| Source | What it does | What this design takes |
|---|---|---|
| Crypto-PAn (Xu, Fan, Ammar, Moon, 2002) | a keyed map of addresses, bit by bit: two addresses that share a prefix of any length `p` get outputs that share a prefix of length `p` | the goal of keeping a network prefix. Not taken: the relation at every length. Here only the first `k` bits are kept and nothing beyond them |
| Fan, Xu, Ammar, Moon, "Prefix-preserving IP address anonymization: measurement-based security evaluation" (2004); Mohammady et al., arXiv 1810.10464 | attacks apply to every prefix-preserving scheme; such schemes are "vulnerable to adversaries with prior knowledge about some network flows" | the reason for not keeping structure beyond the stated prefix: a known address must reveal nothing of its neighbours |
| IETF draft-denis-ipcrypt-14 (2026-08-24) | deterministic, prefix-preserving and non-deterministic address encryption; an IPv4 address and its IPv4-mapped form give one output; "prefix-preserving encryption intentionally reveals network structure"; for IPv4 format preservation it names FF1 | mapped IPv6 is IPv4 (3.1); FF1 for a format-preserving map; the wording of the trade-off in 4.3 |
| NIST SP 800-38G Rev. 1, second public draft (February 2025), section 4 and Appendices A and G | FF1 is the one approved method; `radix^minlen >= 1 000 000` is a requirement; a guess succeeds with probability `g / radix^len`; tweaks separate instances | FF1 only for host parts of 20 bits or more; the kept prefix in the tweak; the wording of 4.2 |
| Black and Rogaway, "Ciphers with Arbitrary Finite Domains" (2002), Method 1 | prefix cipher for a small domain `[0, k-1]`: compute `E_K(0) ... E_K(k-1)`, replace each by its ordinal position; as good as the block cipher; cost `O(k)` once | the ranked AES weights for host parts of 8 to 19 bits. Method 2 (cycle walking) is not taken: its cost grows with `2^(20-h)` per address |
| Sattolo's algorithm | a uniformly distributed cycle of maximal length; no element stays in its position | the property aimed at: one cycle through the hosts of a prefix. The map here is not that algorithm. It is a step of one position along a keyed order, composed in `_host_order.py` (section 10) |
| RFC 4291 sections 2.2, 2.5.1, 2.5.5.2; RFC 5952 sections 4 and 5; RFC 3986 section 3.2.2; RFC 6890; RFC 3056, RFC 4380, RFC 6052 section 2.2 | the text forms, the 64-bit interface identifier, the mapped block, the canonical text, `dec-octet`, the special-purpose registry, the IPv6 formats that embed an IPv4 address | the reader (3.1), the IPv6 limit of 64 (4.2), the writer (3.4), `0.0.0.0` (3.2), the embedded-address advice (4.3) |
| RFC 5869 section 3.2, NIST SP 800-108r1 section 4 | an `info` label separates keys by purpose | the two labels of section 6 |
| Pydantic strict mode; YAML 1.2.2 core schema | no coercion between `bool`, `int`, `float` and `str` | the exact-type rule for the two keep lengths |

Reuse check. `fpe` over the text of an address cannot keep a bit prefix or the 0-to-255 range of a field. `faker` with `ipv4` draws from a pool, is not a bijection and keeps no prefix. `hash` keeps nothing. `text_mask` redacts an `ipv4` span. `truncate` keeps characters, not bits, and makes all hosts of a network one value. The sub-floor replacement of `text_mask` is keyed but not a bijection. The `keep_bin` option of `fpe` is the nearest shape (a kept leading part, the rest under FF1, the kept part in the tweak) and is followed for the FF1 path.

Why custom code remains: reading and writing an address (standard library), a successor step, ranked weights and one handler. FF1, AES, HKDF and HMAC come from `transforms/fpe.py`, `determinism` and the `cryptography` package. No dependency is added and no cipher is written.

## 6. Determinism, keys and joins

### 6.1 Keys

- Scope of a prefix: `S = family (one byte, 4 or 6) || k (one byte) || the kept prefix in ceil(k / 8) bytes, big-endian, unused low bits zero`.
- FF1 path: `K = derive(mask_key, namespace, b"\xff\x10ip_prefix/key/v1")`, 32 bytes, the FF1 key (AES-256). The tweak is `build_ff1_tweak(FF1_TWEAK_SCOPE_IP_PREFIX, hex(S))`, with a new scope byte beside the three in `transforms/fpe.py`. `E(x)` is `fpe_encrypt_value` over the `h` bits of `x` as text of `0` and `1`, most significant first, with the charset `01`; `E^-1` is `fpe_decrypt_value`. The deployed FF1 profile (key size, radix, the domain floor, tweak length) is enforced by those functions.
- Weights path: `T = derive(mask_key, namespace, b"\xff\x10ip_prefix/table/v1" || S)`, 32 bytes. The weight of host `i` is the 128-bit number `AES-256(T, i as a 16-byte big-endian block)`, one block per host. AES is a permutation, so the `N` weights are distinct. `E(x)` is the rank of the weight of `x` among them. The host written for `x` is therefore the host with the next larger weight, and the host with the smallest weight for the host with the largest.
- Both key sources are purpose sources (the bytes `0xFF 0x10`, then the label). No UTF-8 text holds `0xFF`, so no cell that another keyed strategy canonicalises can equal one. In the source each is written with `purpose_source(...)`, so the tag census reads the printable name.
- `mask_key` is the `ip_prefix` strategy root. The handler passes each derived key straight into the call that uses it and binds no key bytes to a name. The three functions that take a key as a parameter are in 6.3.
- `k` and the family are in `S`: a column that keeps 16 bits and one that keeps 24 share no host order. Two columns write equal outputs for equal addresses of a family exactly when they share the mask key, the namespace and that family's keep length. Tables join on such columns with no relationship declared.
- The address is keyed as a number, so every text form of one address joins (guarantee 9).
- The catalog says `join_safe=False`: the native key vocabulary does not hold the strategy and it is not a relationship key. No pool is used.

### 6.2 Two ways to the next weight, one result

For the hosts `x_1 .. x_m` of one kept prefix that a frame holds, the weights of all `N` hosts are computed once (one AES call over `N` blocks). Then:

| Hosts of the prefix in the frame | Way | Work after the weights |
|---|---|---|
| `m <= min(N / 64, 128)` | direct: for each `x_j`, one pass over the weights for the smallest weight larger than that of `x_j` (the smallest of all when there is none) | `m` passes, no sort |
| otherwise | table: sort the weights once, write each host's successor into an array of `N` entries, read `m` entries | one sort |

Both give the same host for every `x`: the choice changes cost and never bytes (test T1d). The direct way compares the first 64 bits of each weight. When two weights it has to tell apart are equal in those bits, it gives no answer and the prefix takes the table, which orders by all 128 bits. The limit `min(N / 64, 128)` is one constant expression in `_host_order.py`; it is not determinism surface and can move without a change of output.

### 6.3 Registry rows

Every per-strategy row this work adds, each named here once. "Slice" is the slice that adds it (section 13).

| Registry | Row | Slice |
|---|---|---|
| `tests/sentry/secret_material_census.json`; `tests/sentry/baselines/secret-material-census.json`; `scripts/dev/sentry_registry.toml`, `approved_growth` of `secret-material-census` | three entries, each `arrival: parameter`, verdict `wiped`: `determinism/_block_weights.py::aes_block_weights::key`, `execution/_strategies/_ip_prefix/_host_order.py::ff1_next::key`, `..._host_order.py::table_next::key`. The body of each function is one `try` whose `except BaseException:` is `del key` then `raise`, with nothing before the `try`. One dated `approved_growth` row per entry | S2 |
| `CODEMAP.md` | "Masking strategy handler" names `_ip_prefix/`; the `src/decoy_engine/determinism/` row names the AES block weights | S2 |
| reason registry, `plan` | `ip_prefix_keep_invalid`, `ip_prefix_option_unknown`, `ip_prefix_setting_unsupported`, `ip_prefix_unsupported_in_nested`, `ip_prefix_relationship_key_unsupported` in `reasons/plan/_part3.py` | S3 |
| reason registry, `plan` | `ip_prefix_requires_namespace` (the code of the `REQUIREMENTS_BY_STRATEGY` row) | S4 |
| reason registry, `runtime` | `ip_prefix_keep_invalid`, `ip_prefix_option_unknown`, `ip_prefix_requires_namespace`, `ip_prefix_requires_text` in `reasons/runtime/_ip_prefix.py`, a new part beside `_nested_rules.py`, star-imported by `reasons/runtime/__init__.py` (the three numbered parts have no room for four codes) | S4 |
| reason registry, `warning` | `ip_prefix_malformed_values` in `reasons/warning/_part1.py` | S4 |
| reason registry, `route`; `RouteDeclineCode` | `kernel_less_per_row_text` ("The strategy parses each cell as text in Python and has no native kernel.") and the enum member `KERNEL_LESS_PER_ROW_TEXT`, shared with `email_mask`. The slice that registers the first of the two handlers adds both; the other finds them and adds its family row only | S4 if absent |
| `native/_route_decline_codes.py` `KERNEL_LESS_FAMILY` | `ip_prefix` under `KERNEL_LESS_PER_ROW_TEXT`; with it one row each in `docs/execution-backends.md` ("Family codes"), the `allowed` set of `tests/sentry/defects/test_kernel_less_families.py`, the member table of `tests/native/test_obs2_decline_records.py` and the per-source table of `tests/sentry/defects/test_config_rejection_codes.py`. The shrink-only `NO_NATIVE_OPERATOR` list does not grow | S4 |
| `contracts/stability.py` `DERIVATION_LABELS`; compatibility contract 3.3; `docs/security/key-derivation.md` (a section with the formulas of 6.1) | `ip_prefix/key/v1`, `ip_prefix/table/v1` | S4 |
| `transforms/fpe.py` | `FF1_TWEAK_SCOPE_IP_PREFIX = 0x04` (one line; the module goes from 587 to 588) | S2 |
| draw-site catalogue: `native/protocol/draw_sites_ip_prefix.py`, spliced last into `DRAW_SITES` by `native/_determinism_protocol.py` (three lines: the import, the splice, the `MASK_STRATEGY_TO_SITE` row) | `mask.ip_prefix`: family `source_keyed_hmac`, root `mask_key`, identity `source_value`, partitionable, no variable draws; `docs/native/draw-site-inventory.md`; the pinned catalogue and inventory tests | S4 |
| draw-site provider: `IP_PREFIX_PRIMITIVE = {"mask.ip_prefix": "derive"}` in the same data module, merged into `_SOURCE_KEYED_PRIMITIVE` in `native/_draw_site_providers.py` (two lines, 330 to 332) | the existing `SourceKeyedHmacProvider` with the `derive` primitive. It reproduces the keyed derivation of the site, `derive(mask_key, namespace, source)`, `source` being the key label (FF1 path) or the table label followed by `S` (weights path); the FF1 and AES arithmetic is the handler's, as the `mask.fpe` provider reproduces the key only. No provider class is added, so the provider adds no census entry. One scenario and one digest in `tests/native/test_draw_site_providers_golden.py`; the golden scenario's source is the table label and a scope | S4 |
| `secret_providers/_requirements.py` | `ALWAYS_KEYED_STRATEGIES` | S4 |
| `contracts/strategy_requirements.py` | a namespace row and a shape row (`text`, no setting, admitted `TEXT` and `UNKNOWN`) | S4 |
| `native/_capabilities.py` | row-local, not order-sensitive, not global, static output type, warning code `ip_prefix_malformed_values`. The row is nine lines with no comment line: with E3 on main the module is at 591 and reaches 600. | S4 |
| `_mixed_admission.py` `CHUNK_VARIANT_WARNING_CODES` | `warning.ip_prefix_malformed_values` (8.2) | S4 |
| `_technique_class.py`; `contracts/distribution_behavior.py` | `pseudonymisation`; `preserves_cardinality_only`, with its fact set and null-keeping fixture | S4 |
| `plan/column_access/_declarations.py` | reads and writes its own column | S4 |
| `validators/_scope.py` | `TRANSFORMATIVE` (4.5) | S4 |
| `internal/row_level_leak.py` `ROW_LEVEL` | `"ip_prefix": LeakMode.ROW_EQUAL` (4.5) | S4 |
| `verification/postmask/residual_pii.py` | `_PRODUCES_PII_LIKE_VALUES` and `_SUBSTITUTION_STRATEGIES` (4.5). The module is at 600 lines and stays there: the first set takes the name on its existing line (93 characters); the second, once it holds both `email_mask` and `ip_prefix`, is written without its redundant annotation, `_SUBSTITUTION_STRATEGIES = frozenset({"faker", "date_shift", "fpe", "email_mask", "ip_prefix"})` (95 characters, one line, the inferred type is the annotated one); with `ip_prefix` alone the annotated line fits (97 characters) | S4 |
| `support/_shape.py` `StrategyKind` | `ip_prefix` | S4 |
| strategy catalog (`SCALAR_HANDLERS`) | one row: `namespace_required`, `join_safe=False`, `offer_in_wizard=False`, two `int` options, both required, with the examples 16 and 48 | S4 |
| type round-trip matrix; `type-roundtrip-drift` baseline and its `approved_growth` rows | `STRING_OUT`; one drift row per cell that is a refusal (every non-text source type on both routes, and every chunked cell while the chunked entries refuse the strategy). About 80 keys, generated | S4; S6 removes the chunked text rows |
| `CHUNK_SAFE_STRATEGIES`, `NAMESPACE_REQUIRING_STRATEGIES` | `ip_prefix` | S6 |

Not a row: the `pandas-imports` baseline. The handler imports no pandas: `run` takes the frame as `Any`, reads the column with `tolist()` and `isna().tolist()`, and assigns a list. `_address.py`, `_host_order.py` and `contracts/keep_part/ip_keep.py` import no pandas either.

Every new reason identity is `since=UNRELEASED` and is named by the changelog fragment of the slice that adds it. The registry version does not move in these slices.

## 7. Relationships

An `ip_prefix` column is refused at either end of a declared relationship, as a parent key or a child key, in a single or a composite key, with `plan.ip_prefix_relationship_key_unsupported`. The position is the `strategy` of the `ip_prefix` column; when both ends are `ip_prefix` it is the child's.

The refusal stands on its own. Whatever general rule the plan checks apply to the two ends of a relationship (for example that a child key is `from_parent` or repeats its parent's rule), a config that satisfies that rule with `ip_prefix` at either end is refused with this code.

Why it is a refusal and not a rule of equal ends:

- A child key column takes its parent's output and does not run its own rule, so the child's `keep_bits` would be declared and not applied.
- Under `orphan_policy: preserve` or `warn` a child key with no parent is written as the source wrote it. Guarantee 6 has no exception.
- A child key column is compared with its source by value set, which fails a correct run of this strategy (4.5).

What takes its place: two columns with one namespace and equal keep lengths write equal outputs for equal addresses (6.1), in any tables and on any route. A join on them holds with no declaration, and an address with no partner in the other table is masked like every other.

| Shape | Rule |
|---|---|
| `ip_prefix` as a payload column of a table that is in a relationship through other columns | accepted; the handler runs per table |
| `ip_prefix` in a composite key, at any position | refused |
| a self-reference on an `ip_prefix` column | refused |
| `from_parent` on a child whose parent column is `ip_prefix` | refused |

Admitting `ip_prefix` as a relationship key later is additive. It needs an equal-ends rule, a row-level reading of child keys in the leakage scan, and a stated exception for preserved orphans.

## 8. Routes

### 8.1 What each route does

| Route | What happens to an `ip_prefix` column |
|---|---|
| Full frame (pandas adapter) | the handler runs. This is the reference output |
| Unified native slice | no native operator: the column declines with `route.kernel_less_per_row_text` and the node runs the handler |
| Chunked lane, single table (`auto_chunk`) | from S6, chunk-safe: each chunk runs the handler and the output equals the full-frame output for every chunk size. Before S6 the lane declines with `strategy_not_chunk_safe` and the table runs full frame |
| `execution.run_mask_pipeline_chunked` and native `run_mask_chunked`, called directly | compile first (2.2). From S6 the same per-chunk handler; the native entry records the column as `pandas_oracle` with the decline code. Before S6 both refuse with `plan.strategy_not_chunk_safe` |
| `execution_mode="stream"`, single table | from S6 the chunked lane, under the lane's existing source and sink conditions. Before S6 `runtime.streaming_unavailable` |
| `execution_mode="stream"`, relationship job with the column as payload | from S6 the chunked lane when every edge passes the chunked gate; otherwise `runtime.streaming_unavailable`. Before S6 `runtime.streaming_unavailable` |
| Relationship job, `sequential` and `full_frame`, column as payload | the handler runs per table |
| Relationship job, column as a key | refused at plan (section 7) |
| Relationship job, out of core, column as payload | not in the supported work set: under `auto` the job takes the sequential or full-frame route; forced `execution_mode="out_of_core"` is refused with the existing `out_of_core_strategy_unsupported` |
| Forced `out_of_core`, single table | refused by the existing eligibility rule (no relationships) |
| Mixed generate-and-mask route | declines: the warning code is chunk-variant |
| `nested` | refused at plan (2.2) |
| Generate tables | not a generate type; refused by the existing table rule |

Every merged state between the slices has one of these rows for every route: a route either runs the one handler or declines with a registered code (section 13).

### 8.2 Warnings on the chunked lane

The malformed count is per frame, so the chunked lane returns one warning per chunk that has a cell that is not an address. The counts of the chunks sum to the full-frame count.

### 8.3 Cost

The Python handler works on the distinct addresses of a frame, grouped by kept prefix, one prefix after another. Rows that repeat an address cost a dictionary read. Nothing is kept from one prefix to the next, from one frame to the next or from one run to the next.

Workload `W`: one frame of 1 000 000 rows holding 100 000 distinct IPv4 addresses spread evenly over the whole IPv4 space, one core. It is the least favourable spread: at `keep_bits_v4: 24` almost every address is alone in its prefix, and at 13 every prefix is present with about 12 addresses. `W6` is the same with IPv6 addresses.

Budget, for every accepted keep length: at most 2 ms per distinct address of `W` (200 s for the frame), and at most 32 MB of memory beyond the frame and its output. The guarantees of section 1 are the correctness guard: T1 and T1d hold for both ways of 6.2.

Reference figures, one core, median of repeated runs after one warm-up run (the largest single figure in brackets):

| `keep_bits_v4` | Host bits | Weights of one prefix | Sort of one prefix | One direct pass | Limit `m` | `W`: ms per distinct address | `W`: frame |
|---|---|---|---|---|---|---|---|
| 24 | 8 | 0.012 ms | 0.02 ms | 0.004 ms | 4 | 0.03 | 3 s |
| 16 | 16 | 0.72 ms | 11.7 ms | 0.038 ms | 128 | 0.51 | 51 s |
| 13 | 19 | 6.1 ms | 126 ms | 0.67 ms (0.80) | 128 | 1.30 | 130 s |
| 0 to 12 | 20 to 32 | FF1, two calls per distinct address | | | | 0.2 | 20 s |
| every `keep_bits_v6` (`W6`) | 64 to 128 | FF1, two calls per distinct address | | | | 0.3 to 0.5 | 30 to 50 s |

The limit is where the two ways cost the same for one prefix: the sort costs as much as 6 direct passes at 8 host bits, 135 at 13, 311 at 16 and 188 at 19, and `min(N / 64, 128)` is below that at every length. With the direct way a prefix that holds one address of the frame costs 0.8 ms at `keep_bits_v4: 16` and 8.4 ms at 13, against 12.3 ms and 134 ms with the table alone.

Other shapes of data, same handler:

| Data | Cost |
|---|---|
| every host of one prefix in one frame (table way) | 0.11 ms for a `/24`, 1.1 ms for a `/20`, 21 ms for a `/16`, 200 ms for a `/13`: 0.3 to 0.4 µs per distinct address |
| a frame of any size, any accepted IPv4 keep length | never more AES blocks than there are IPv4 addresses (`2^32`, about 50 s), since each prefix present costs its `N` weights once |
| the worst per-prefix cost | `keep_bits_v4: 13` with more than 128 hosts of a prefix in the frame: one sort, 134 ms. All 8 192 such prefixes: 18 minutes, for a frame of more than a million distinct addresses |
| the chunked lane | each chunk is a frame: a prefix present in `c` chunks is paid `c` times. A chunk with `d` distinct addresses in `p` prefixes costs `p` weights computations plus, for each prefix, either its direct passes (at most the limit) or one sort, from the columns above |
| transient memory per prefix | the blocks, the weights and the order of one prefix: 25 MB at 19 host bits, 3 MB at 16, under 1 MB at 12 and below, by either way. It is released before the next prefix. The table way holds its array of `N` entries (2 MB at 19 host bits) for the reads of that prefix |

Guard, in the default gate (T15): a count of work, not a clock. Over a spy on `aes_block_weights`, `_successor_table`, the one function of `_host_order.py` that sorts, and the FF1 functions it pins that a frame computes the weights of a prefix once and not once per address or per row; that no sort runs for a prefix at or under the limit and exactly one above it; that FF1 runs twice per distinct address and not per row; and that a frame of 100 000 rows with 100 distinct addresses makes the calls of a frame of 100 rows. `tests/benchmark/test_ip_prefix_bench.py` (marker `benchmark`, informational) runs a tenth of `W` at keep 24, 16, 13 and 8 and of `W6` at 64, and prints the median and the largest time per distinct address beside the budget.

`docs/strategies.md` states the budget, the table above for 24, 16 and 13, and that `keep_bits_v4` 13 to 15 are the costly lengths.

## 9. Non-goals and known limits

- No prefix relation beyond the stated `k` bits. No keep length per row, per range or per address class. No default keep length.
- No keep length above 24 for IPv4 or above 64 for IPv6, under any setting.
- No reversal: `vault` is refused and `unmask` reports the column as irreversible. The map is a bijection, so a keyed reversal can be added later.
- No relationship key (section 7). No `when` gate, no nested child, no declared-cast settings.
- No native kernel and no out-of-core kernel. No cache of weights or tables across prefixes, chunks or runs.
- No detector, starter-config, disguise or default change; `offer_in_wizard=False`. The `ipv4` detector keeps its `faker` default.
- No reading of a zone, a port, a prefix length, a bracketed form, an integer, packed bytes, a host name or a list of addresses. Such a cell is written as `0.0.0.0` (text) or refused (not text).
- No count or suppression of sparse prefixes (4.2). No range is passed through or treated apart. No defence against chosen input (4.2).
- The cells that are not addresses share one output, which one address per column can also receive (4.3).

## 10. Design notes

- Deep module: callers see one handler and one plan check. `_address.py` hides reading and writing behind `read_address(cell) -> Address | None` and `write_address(address) -> str`. `_host_order.py` hides both forms of `E` and both ways of 6.2 behind `ff1_next(key, scope, bits, hosts) -> hosts` and `table_next(key, bits, hosts) -> hosts`.
- The docstring of `_host_order.py` says what is cited and what is not. Cited: FF1 (NIST SP 800-38G) and the ranked weights (Black and Rogaway, Method 1) as the permutation `E`. Its own: the step `x -> E^-1((E(x) + 1) mod N)`, a composition over that permutation, with the argument in one line: it is a bijection because `E`, adding 1 modulo `N` and `E^-1` are bijections, and it has no fixed point for `N >= 2` because `E(x) + 1` is not `E(x)` modulo `N` and `E^-1` is injective.
- `determinism/_block_weights.py` holds the one new AES call, `aes_block_weights(key, count)`: the `count` AES-256 blocks of the indices `0 .. count-1` as a `(count, 2)` array of big-endian 64-bit words. It sits beside `_positional_prf.py`, which makes the same kind of call (one ECB block per input) for positional draws, so the `cryptography` cipher import stays inside `determinism` and `transforms`, and `_ip_prefix/` imports neither `cryptography` nor pandas. `_positional_prf.py` is not changed: its key comes from another salt and its block holds a site code. The docstring of `_block_weights.py` cites FIPS 197 as that module's does.
- One place per fact: the option keys, ranges and type rule (`contracts/keep_part/ip_keep.py`); the text rule and `0.0.0.0` (`_address.py`); the boundary of 20 bits, the scope bytes, the successor step and the limit of 6.2 (`_host_order.py`); the two labels (`_handler.py`); the column allow-list, the nested walk and the relationship key pairs (`plan/checks/_column_rules.py`, shared with `email_mask`); the relationship refusal (`plan/checks/_keep_part/_ip_prefix.py`).
- Dependencies point down: `contracts/keep_part/ip_keep.py` imports nothing; `plan/checks/_keep_part/_ip_prefix.py` imports `contracts`, `reasons`, `_config_text` and `plan`; the handler imports `contracts`, `transforms/fpe.py`, `determinism` and its own package. The import-linter tiers contract and its shrink-only ignore list are unchanged.
- Open/closed: the strategy is one handler in `SCALAR_HANDLERS` and one row per registry. No route gains a branch. The two forms of `E` are two functions selected by `h`; the successor step is written once per form.
- No flag arguments: the family and `h` select functions; the way of 6.2 is chosen inside `table_next` from the number of hosts.
- No reason code is an argument. The shared column rules return the position that breaks a rule, or nothing; each strategy's check raises with its own `reasons` symbol. No function of this work takes or forwards a code, so the adapter list of `tests/sentry/test_reason_registry.py` does not grow.
- `plan/_compile.py` gains no line. `check_ip_prefix` is called from the end of `check_required_strategy_settings`, beside `check_email_mask`. No name is added to `checks_passed`, so no plan changes for a config without the strategy.
- Pattern followed: `keep_bin` in `transforms/_fpe_checksum.py` for the FF1 path (kept part in the tweak, the profile enforced by the FF1 wrapper); `email_mask` for the plan check, the option owner in `contracts/`, the label module shape and the slice order.

## 11. Choke points

| Rule | Enforced at | Guard | Mutation that turns it red |
|---|---|---|---|
| every entry refuses a bad column before a read | `check_ip_prefix`, reached through `check_required_strategy_settings` | T4e over the entries | drop the call from `check_required_strategy_settings` |
| the plan check and the handler agree on the option | both call `keep_problem` | T3, T4, T6 share one case table | accept `25` in `keep_problem`: plan and handler cells both go red |
| no host maps to itself, and the map is a bijection | the successor step in `_host_order.py` | T1 (exhaustive on the weights path, sampled on FF1) | write `E^-1(E(x))`; write `E(x)` without the step back |
| the direct way and the table way agree | `table_next` | T1d | take the next larger weight by the first 64 bits with no answer for a tie |
| FF1 never runs below its domain floor | the boundary constant in `_host_order.py`; `fpe_encrypt_value` refuses a shorter body | T1b | set the boundary to 16 |
| no key bytes in a frame a traceback keeps | the three `wiped` functions of 6.3 | `tests/sentry/test_secret_material_census.py` | bind a key to a name before the `try` |
| `plan` does not import `execution` | `.importlinter` tiers; `tests/sentry/layout/test_import_layers.py` | the layers gate | import `_address` from the plan check |
| a new column key is refused until it has a meaning | the allow-list in `plan/checks/_column_rules.py`, one for both strategies | T4s walks every field of `ColumnConfig` | turn the allow-list into a deny-list |
| a nested child is seen in both forms | the walk is `plan.checks._strategy_sites.column_sites`; `tests/sentry/test_nested_site_walker.py` forbids a second walk | T4 nested cells, single and `rules` | test only `provider_config.strategy` |
| no relationship end is `ip_prefix` | `check_ip_prefix` over the shared key pairs | T4r | check the child end only |
| no route has its own rule | absence from `NATIVE_OPERATORS` and the out-of-core work set; `tests/sentry/defects/test_kernel_less_families.py` | T10 | remove the `KERNEL_LESS_FAMILY` row |
| every per-strategy registry has the row | the existing drift tests over `SCALAR_HANDLERS` | those tests | omit the `MASK_STRATEGY_TO_SITE` row |
| no value in a message | refusals come from `config_refusal`; `tests/sentry/defects/test_config_refusal_text.py`; codes are `reasons` symbols (`tests/sentry/test_reason_registry.py`) | T5 | interpolate the cell into the non-text error |
| no check is loosened for the strategy | the three classification rows of 4.5 | T12, T9 | add the strategy to `_REUSES_SOURCE_VALUES` or `_VALUE_REUSE_STRATEGIES` |
| cost follows distinct addresses and prefixes, not rows | the grouping in `_handler.py`; the limit in `_host_order.py` | T15 | compute the weights per address; sort for every prefix |

## 12. Placement

| File | Goes in | Map row | Sits beside |
|---|---|---|---|
| `contracts/keep_part/ip_keep.py` | contracts, the tier `plan` and `execution` both read | "Versioned contracts" | `contracts/keep_part/email_keep.py` |
| `determinism/_block_weights.py` | the determinism package | the `src/decoy_engine/determinism/` row | `determinism/_positional_prf.py` |
| `execution/_strategies/_ip_prefix/` (`__init__.py`, `_address.py`, `_host_order.py`, `_handler.py`) | a family sub-package; the directory is frozen at its module count | "Masking strategy handler", edited in S2 to name the sub-package (`tests/sentry/layout/test_package_fanout.py` requires it as soon as the directory exists) | `execution/_strategies/_email_mask/` |
| `plan/checks/_column_rules.py` | the checks folder; `plan/` is frozen | "Plan compile and checks" | `plan/checks/_strategy_sites.py` |
| `plan/checks/_keep_part/_ip_prefix.py` | the checks folder | "Plan compile and checks" | `plan/checks/_keep_part/_email_mask.py` |
| `execution/native/protocol/draw_sites_ip_prefix.py` | protocol modules; `execution/native/` is frozen | "Native companion bridge" | `native/_draw_sites_tokenize.py` (the same data shape: the site and its primitive) |
| `reasons/runtime/_ip_prefix.py` | a reason part module | "Reason codes" | `reasons/runtime/_nested_rules.py` |
| `tests/unit/ip_prefix/`, `tests/benchmark/test_ip_prefix_bench.py` | strategy tests; benchmarks | "Masking strategy handler" | `tests/unit/email_mask/`, `tests/benchmark/_fpe_checksum_bench.py` |
| `changelog.d/mask-keep-ip-*.md` | one fragment per slice that adds behavior or a public name (S2, S3, S4, S6) | "Changelog fragments" | |

## 13. Slices

Each slice lands alone and leaves main green. S3, S4 and S5 ship in one release; no release is cut from a main that holds S3 without S4 or S4 without S5, and no slice merges before 0.1.0. Sizes are hand-written lines; generated files (proof manifest, capability matrix, baselines and their approval rows, the census file) are not counted. No slice is larger than 800 hand-written lines.

Order with MASK-KEEP.1 (`email_mask`), whose slices are named E1 to E5 here:

| This slice | Needs on main first | Why |
|---|---|---|
| S1 | E2 | it moves code out of `plan/checks/_keep_part/_email_mask.py` |
| S2 | nothing | |
| S3 | S1 | |
| S4 | S2, S3 | |
| S5 | S4 | |
| S6 | S5 | |

S4 and E3 (the `email_mask` handler) can land in either order: the one that lands second finds `route.kernel_less_per_row_text` and the enum member, and each registry both touch takes one appended row from each. E4 and E5 do not depend on this row and this row does not depend on them.

### S1. The shared column rules (220: 110 source, 110 test)

A `refactor` commit with no changelog fragment: no behavior and no public name changes.

`plan/checks/_column_rules.py` takes what `plan/checks/_keep_part/_email_mask.py` holds and both strategies need. No function in it takes, holds or raises a reason code:

| Function | Returns |
|---|---|
| `columns(config)` | each `(table name, column mapping)`, as `_columns` does |
| `refusal(at)` | the `Refusal` for a position (`config_refusal(at, Problem.NOT_ALLOWED)`) |
| `column_at(table, column, key)` | the position of a column key |
| `nested_child_at(table, col, strategy)` | the position of the first nested child with that strategy, in the single form or in `rules`, or `None` |
| `unsupported_setting_at(table, col, accepted_keys)` | the position of the first column key that is outside `accepted_keys` and not at its model default, or of a `cardinality_mode` other than `reuse`, or `None` |
| `key_pairs(config)` | each `(relationship index, orphan policy, parent column, child column)` by key position |

`_email_mask.py` keeps its option rule, its equal-ends rule and every `raise refusal_error(reasons.plan.EMAIL_MASK_..., refusal(at))`, and asks the shared functions for the position. Tests: the `email_mask` plan tests pass unchanged; T0 pins the shared functions with a strategy name that does not exist.

Stop if: an `email_mask` test needs an edit; a refusal's code, position or text changes; a shared function needs a code or a strategy's `reasons` symbol; `tests/sentry/test_reason_registry.py` needs an adapter row; the shared module needs an import from `execution`.

### S2. The cell rule (730: 270 source, 450 test, 10 changelog)

`determinism/_block_weights.py` (45); the package `_ip_prefix/` with `_address.py` (80), `_host_order.py` (135, with the docstring of section 10); `transforms/fpe.py` (the one constant) and an init that exports no handler (10); the S2 rows of 6.3 (the three census entries with their baseline and `approved_growth` rows, the two CODEMAP edits); the fragment. `_host_order.py` takes key bytes as arguments and derives nothing. No reason code, no label, no handler; no config can reach it. Tests T1, T1b, T1c, T1d, T2 and the `_host_order` cells of T15.

Stop if: a host maps to itself or two hosts share an output for any `h`; the two ways of 6.2 differ for any host; FF1 is reached with fewer than 20 bits; the census derives an entry that 6.3 does not name, or one of the three does not hold the verdict `wiped`; the reader needs a second parser beside the standard library; a file changes outside `determinism/_block_weights.py`, `transforms/fpe.py` (the one constant), the package, its tests, the census file, its baseline, `scripts/dev/sentry_registry.toml`, `CODEMAP.md` and the fragment.

### S3. The option rule and the plan rules (740: 220 source, 510 test, 10 changelog)

`contracts/keep_part/ip_keep.py` (70); the five `plan` codes of 6.3; `plan/checks/_keep_part/_ip_prefix.py` (option, the shared allow-list, the shared nested test, the relationship refusal; each `raise` names its own symbol); the call from `check_required_strategy_settings`; the fragment that names the codes. Tests T3, T4, T4s, T4r, T4e and T9.

Stop if: `plan/_compile.py` needs a line; the check needs an import from `execution`; `contracts/keep_part/ip_keep.py` needs an import from the engine; `checks_passed`, a serialized plan or a plan hash moves for a config without `ip_prefix`; an `email_mask` refusal changes.

### S4. The handler and its registry rows (780: 330 source, 380 test, 70 docs and changelog)

`_handler.py` (150) and its registration in `SCALAR_HANDLERS`, with every S4 row of 6.3 (180 source lines: `reasons/runtime/_ip_prefix.py` 40, `draw_sites_ip_prefix.py` 40, the other rows one to ten lines each). Docs: the strategy section of `docs/strategies.md` in the form the strategy-docs guard needs (options, the cell table of 3.2, the limits of 4.2 in one table), `docs/security/key-derivation.md`, and the one-row edits 6.3 names; the regenerated proof manifest and capability matrix. Tests T5 to T8, T13, the frame cells of T15, the namespace and shape cells of T4e, the catalog cell of T9, and the appended rows of the registry tests.

Stop if: any guard of the table at the end of this section is red with the handler registered; the census derives an entry for `_handler.py` (a key is then bound to a name: pass it as an argument instead); the handler needs a pandas import; a shrink-only baseline other than `type-roundtrip-drift` must grow; the digest of an existing draw site or provider moves; `residual_pii.py` passes 600 lines; a route writes bytes that differ from the full-frame output; the slice passes 800 lines (then T13's hand-written cells move to S5, never a registry row).

### S5. Post-run checks, routes and disclosure text, pinned in full (620: 0 source, 500 test, 120 docs)

`docs/strategies.md` gains 4.2 and 4.3 in full (the chosen-input property, the embedded IPv4 formats, the advice) and the cost of 8.3; `docs/what-we-cannot-prove.md`; the `ip_prefix` paragraph of `docs/relationships.md`. Tests T10, T11, T12 and `tests/benchmark/test_ip_prefix_bench.py`.

Stop if: a check passes a column the handler did not change; a check fails a correct run of a dense prefix, with or without a quarantined row; a verdict changes for a config without `ip_prefix`; a source change is needed (S5 holds tests and docs only; a route that does not align its source is repaired in its own slice first).

### S6. The chunked lane (230: 10 source, 200 test, 20 docs and changelog)

The S6 rows of 6.3: the two vocabulary sets; the type round-trip baseline shrinks by the chunked text cells, their approval rows are deleted, and the reason text of the other chunked cells changes to the shape refusal; `docs/execution-backends.md`; the fragment. Tests T14 and T14c. The pins of T10 for the chunked entries and `stream` are replaced.

Stop if: a chunked output differs from the full-frame output for any chunk size; admission needs a change outside the two vocabulary sets.

### Guards every slice state passes

Each slice is merged only when its own state, with nothing of a later slice, passes all of these with one worker and with the full gate:

| Guard | What makes it pass in that slice |
|---|---|
| `tests/sentry/layout/test_package_fanout.py` | S2: the CODEMAP row names `_ip_prefix/` in the slice that creates the directory |
| `tests/sentry/test_secret_material_census.py`, `scripts/dev/ratchet_check.py` | S2: the three entries, their verdicts and their approval rows land with the functions. S4: no entry is derived |
| import-linter on `.importlinter` (`tests/sentry/layout/test_import_layers.py`) | S1 to S3: the option rule is in `contracts`; the plan checks import nothing from `execution` |
| `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_minor_fixtures.py` | S1: no shared function takes a code. S3, S4: codes are `reasons` symbols; each fragment names its identities |
| `tests/sentry/layout/test_no_pandas_import.py` | S2, S4: the new modules import no pandas |
| `tests/native/test_draw_sites_catalogue_pinned.py`, `tests/native/test_draw_site_inventory_coverage.py`, `tests/native/test_draw_site_providers_golden.py`, `tests/native/test_draw_sites_assembly.py` (family count list) | S4: the site has its provider from the primitive row, so the registry builds at import; the appended rows; the allow-list row for `protocol/draw_sites_ip_prefix.py` in `test_draw_site_inventory_coverage.py` |
| the three decline tests of 6.3; `tests/unit/execution/test_mixed_admission_core.py` | S4: the family row, the test rows and the warning class land with the handler |
| `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py`, `scripts/dev/ratchet_check.py` | S4: `STRING_OUT`, the drift rows and their approval rows. S6: the chunked text rows leave with their approval rows; no key is added |
| `tests/unit/plan/checks/test_required_settings.py`, `tests/unit/strategy_catalog/test_catalog.py`, `tests/unit/support/test_bundle_fields.py` | S4: the mapping rows, the catalog row and the not-offered set, the `StrategyKind` member. S6: the chunked namespace set |
| `tests/unit/validators/test_leak_check.py`, `tests/unit/validation/test_source_scans.py` | S4: the classification row and the `ROW_LEVEL` row |
| `tests/sentry/test_module_size.py` | every slice: no touched module passes its ceiling (`residual_pii.py` stays at 600, `fpe.py` at 588, `_draw_site_providers.py` at 332, `_capabilities.py` at 600) |

S5 changes no source, so its state is S4's.

## 14. Tests

| Id | Promise | Mutation that must fail it | Slice |
|---|---|---|---|
| T0 | The shared column rules, with a strategy name that is not registered: `unsupported_setting_at` returns nothing exactly for the keys of 2.1 and a position for every other field of `ColumnConfig` at a non-default value; `nested_child_at` sees the single form and `rules`; `key_pairs` yields composite keys by position | return early for an unknown strategy | S1 |
| T1 | The host map, for every `h` from 8 to 19 on one prefix (exhaustive) and for `h` in 20, 24, 32, 64, 80, 128 (Hypothesis, fixed seed): the output keeps the first `k` bits; no host maps to itself; the map of a prefix is a bijection; on the weights path it is one cycle of length `N`; two prefixes and two namespaces give unrelated orders (at most chance agreement). The keep length in the scope: `10.0.0.0` under `keep_bits_v4: 13` and under 16 has the same prefix bytes (`0a 00`), and the weights of the hosts 0 to 65 535 under the two differ in every position | drop the successor step; drop the prefix from the scope; drop `k` from the scope (the weights of the two lengths are then equal) | S2 |
| T1b | The boundary: `h = 19` computes weights and calls no FF1; `h = 20` calls FF1 and computes no weights; FF1 is never called with a body shorter than 20 | move the boundary | S2 |
| T1c | Only the stated prefix is kept: for 2 000 source pairs that share a `/28` under `keep_bits_v4: 16`, and under `keep_bits_v4: 8`, the mean number of leading bits the outputs share beyond `k` is below 2 (it is 12 and 20 in the sources) | apply the bit-by-bit rule of a prefix-preserving map | S2 |
| T1d | The two ways of 6.2 agree: for every `h` from 8 to 12 every host, and for `h` in 13, 16, 19 a fixed sample of 2 000 hosts, the direct way and the table give the same successor, the host with the largest weight included. With weights built in the test so that two are equal in their first 64 bits, in three separate cells (the queried host ties with another; two candidates tie for the next weight; the two smallest tie at the wrap-around), the direct way gives no answer and `table_next` returns the table's host; a tie that does not matter to the queried host leaves the direct answer. `table_next` with `m` at the limit and at the limit plus one returns equal hosts for the hosts both hold | take the first of two tied weights; skip the wrap to the smallest weight; compare signed | S2 |
| T2 | The table of 3.2, one pinned cell per row, through `read_address` and `write_address`: every text form of one address reads as one number; mapped IPv6 reads as IPv4; each row of the malformed part reads as not an address; `numpy.str_("198.51.100.23")` reads as the address `198.51.100.23`; the writer pins of 3.4, with `::ffff:c633:6417` written in hexadecimal fields | strip white space before reading; accept a zone; write the mapped form for an IPv4 address; test `type(cell) is str` in the reader | S2 |
| T3 | `keep_problem` over the case table of 2.2 (missing, null, `True`, `24.0`, `"24"`, `-1`, 25, 32, 65, 128, a list, a mapping, an `int` subclass, an extra key, a non-mapping), and the accepted bounds 0, 24 and 64 | test with `isinstance(value, int)`; accept 25 | S3 |
| T4 | Each option and nested refusal of 2.2 has its code and position through `run_config_only_checks` and `compile_plan` (with and without sources); a nested child is refused in the single form and in `rules`; the message holds no configured value | drop the call; test only the single nested form | S3 |
| T4s | Column keys: for every field of `ColumnConfig`, a non-default value on an `ip_prefix` column is accepted exactly when 2.1 lists it and refused otherwise with `ip_prefix_setting_unsupported` at that key. One cell each for `vault`, `allow_collisions`, `coherent_with`, `scale`, `pool_size`, `backend_type`, `error_policy`, `output_format`, `sentinel_to_null`, `when` | add a field to the model without a row; drop one key from the check | S3 |
| T4r | Relationships at plan: refused with the code and position for `ip_prefix` as parent with equal `ip_prefix` child, as parent with a `hash`, `passthrough` or `from_parent` child, as child of a `hash` parent, at the second position of a composite key, in a self-reference; under each of the four orphan policies. Accepted: `ip_prefix` as a payload column of a parent and of a child table | check the child end only; check the first key position only | S3 |
| T4e | The refusals of T4, T4s and T4r through `run_pipeline` in `full_frame`, `sequential`, `auto` and `stream`, `run_mask_pipeline_chunked` and native `run_mask_chunked`, before any source is read. The namespace and shape refusals join in S4 with their rows | compile after the first read on one entry | S3, S4 |
| T5 | Every error and warning of the strategy is value-free: the message, `repr`, `args`, `__cause__` and `__context__` hold no source cell and no key byte; the warning detail is a count; no log record of the run holds a source cell | interpolate the value; raise inside the `except` block of the reader | S4 |
| T6 | The handler alone refuses each fault of 2.3 before it writes; an integer column, a bytes cell and a mixed object column with one non-text cell are refused; a column of `numpy.str_` cells is masked cell for cell as the same column of `str` cells; an all-null column of any dtype passes; a null cell of each null kind stays null; `malformed_count` equals the number of text cells that are not addresses, nulls not counted | remove the per-cell type test; read an integer as an address; write a host for a null cell; refuse or write `0.0.0.0` for a `str` subclass | S4 |
| T7 | Secret: `run_pipeline` with no secret raises `keyed_strategy_requires_secret` in both release phases, the source loader is never called and the handler is never entered; `column_is_keyed` is true | move the strategy to `KNOWN_UNKEYED_STRATEGIES` | S4 |
| T8 | Determinism and keying, through the pipeline: the output equals an oracle computed in the test from the labels, the scope bytes, `derive`, the FF1 functions and AES (the oracle sorts; the fixture has prefixes under and over the limit of 6.2); two runs agree; another namespace or mask key changes the outputs; guarantee 6 over a fixture with every row of 3.2 (no output cell equals its source cell); 10 000 distinct addresses of each family give 10 000 outputs; two columns with one namespace and equal keep lengths agree cell by cell; neither label decodes as UTF-8 | key the weights without the prefix; drop the `0xFF` byte | S4 |
| T9 | Unchanged configs: for the pinned configs of the plan tests with no `ip_prefix`, `checks_passed`, the config-only result, the serialized plan and the plan hash equal literals captured at the base commit. In S4: the catalog row has `offer_in_wizard=False`, no starter config or disguise names the strategy, and the `ipv4` detector's default is unchanged | add a `checks_passed` name | S3, S4 |
| T10 | Declines: the unified slice records `kernel_less_per_row_text` and writes the reference bytes; forced out of core is refused with the existing codes (payload, single table); the `auto_chunk` lane declines and writes the reference bytes; both direct chunked entries refuse with `strategy_not_chunk_safe`; `stream` raises `streaming_unavailable` for a single table; the membership test reads the live registries | remove the family row; add the strategy to the out-of-core work set | S5 |
| T11 | A relationship job with the column as payload in the parent and in the child table: `full_frame`, `sequential` and `auto` with `out_of_core_threshold_rows=1` write equal tables; the two payload columns, with one namespace and equal keep lengths, agree for equal addresses, and an address with no partner is masked; the unified slice on and off | make one route skip the mapped-form rule | S5 |
| T12 | Post-run checks, under `post_validation_enforce`: a column holding all 256 addresses of one `/24` under `keep_bits_v4: 24` passes the leakage scan, `leak_check` and the residual-PII verifier with no warning; the same column beside a sibling column whose declared cast quarantines one row passes too, with 255 rows written, on the full-frame route and as a payload column of a relationship job, routed full frame; a column the handler did not change fails each check; a column with 10% of its rows unchanged fails the leakage scan and warns in the verifier; no sample of the column is in the report; for a fixed config without `ip_prefix`, the report of every check equals a literal captured at the base commit | add the strategy to `_REUSES_SOURCE_VALUES`; remove the `ROW_LEVEL` row; add the strategy to `FRESH_TEXT_STRATEGIES`; hand the scan the source with the quarantined row still in it | S5 |
| T13 | Type round trip: every text cell of the matrix on the full-frame route is `typed:string`, the dictionary cell included; every non-text cell is a pinned refusal with its code on both routes | let a binary column through | S4 |
| T14 | Chunked lane: for chunk sizes 1, 2, 7 and one chunk, the `auto_chunk` lane, both direct entries and `execution_mode="stream"` (single table; relationship job with the column as payload) write bytes equal to the full-frame output, for a fixture whose prefixes are over the limit of 6.2 in the full frame and under it in a chunk; the per-chunk malformed counts sum to the full-frame count | keep weights across chunks under the wrong prefix | S6 |
| T14c | `test_non_text_cell_in_a_later_chunk_fails_and_publishes_nothing`: a column of `unknown` shape whose first chunk is text and whose third chunk holds one integer cell fails with `runtime.ip_prefix_requires_text`; the target holds no output of the table and no earlier chunk | drop the per-cell type test; commit chunks as they finish | S6 |
| T15 | Cost, by counts of work (8.3). `_host_order` cells: one `aes_block_weights` call per `table_next` call; no sort at or under the limit, one above. Frame cells: one `table_next` call per kept prefix and two FF1 calls per distinct address of the frame; a frame of 100 000 rows with 100 distinct addresses makes the calls of a frame of 100 rows | compute the weights per address; sort for every prefix; mask per row | S2, S4 |

Test scope:

```text
Tiers:        T0, T1 per slice
Named tests:  tests/unit/ip_prefix/, tests/unit/email_mask/ (S1), tests/unit/strategy_catalog/,
              tests/unit/plan/checks/test_required_settings.py, tests/native/ (the draw-site and decline tests of 6.3),
              tests/native/test_column_access_surfaces.py,
              tests/unit/execution/test_technique_class.py, tests/unit/execution/test_mixed_admission_core.py,
              tests/unit/providers_v2/test_distribution_behavior_metadata.py,
              tests/unit/detection_verification/postscan/test_distribution_preserved_facts.py,
              tests/unit/validators/test_leak_check.py, tests/unit/validation/test_source_scans.py,
              tests/unit/support/test_bundle_fields.py, tests/secret_providers/test_keyed_columns.py,
              tests/parity/type_roundtrip/, tests/unit/test_reason_registry.py
Guards:       tests/sentry/ (module size, package fan-out, import layers, no pandas import, kernel-less families,
              config rejection codes, strategy docs, config refusal text, reason registry, reason minor fixtures,
              secret census, tag census, proof manifest, nested site walker); scripts/dev/ratchet_check.py
Triggers:     a new AES call site with key parameters (S2: secret census); two derivation labels and new reason
              identities (S3, S4: reason-registry and tag-census suites)
Full suite:   on the head of S1, S3, S4 and S6
```

## 15. Compatibility

- Adding a strategy is additive (compatibility contract section 5). For every existing config this is class A: no output, plan, hash, warning or check verdict changes. S1 moves code and changes no refusal.
- New public facts, all additive: the strategy name, the options `keep_bits_v4` and `keep_bits_v6` with their ranges, eleven reason identities (twelve when this work is the one that adds `route.kernel_less_per_row_text`), `since=UNRELEASED` until release prep stamps them, one `StrategyKind` member, two derivation labels, one FF1 tweak scope, one draw site.
- From the release that ships the strategy, these are determinism surface (contract 3.3) and change only under class C: the two labels, the scope bytes, the tweak framing, the FF1 body (bits, most significant first, charset `01`), the weights (the AES block of a host index, compared as 128-bit numbers), the boundary of 20 bits, the successor step, the reading rule of 3.1 (the mapped rule and the `str` subclass rule included), the writing rule of 3.4 and `0.0.0.0`.
- Not determinism surface: which of the two ways of 6.2 computes a successor, and the limit between them.
- A later relaxation is additive: a relationship key, a `when` gate, a nested child, a keyed reversal, reading a zone or a port, a native kernel.
- A later keep length above the limits of 4.2 is not a relaxation of form: it changes what the strategy promises and needs its own decision.
