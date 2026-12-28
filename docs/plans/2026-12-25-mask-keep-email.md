Status: plan

# MASK-KEEP.1: an email mask that keeps the domain or its class

Date: 2026-12-25. Base: engine `origin/main` `84a955ca9` (0.28.21).

Roadmap row: MASK-KEEP.1 (engine only, release 1.1). The strategy is opt-in. A config that does not name `email_mask` compiles to the same plan and writes the same bytes as at the base commit.

Rules consulted: engine repository rules (established methodology, validation never mutates, land the assertion test first, library code does not know its callers, module size, package fan-out, `internal/` is internal), `.importlinter` (tiers), `CODEMAP.md` ("Where Things Go"), `docs/compatibility-contract.md` (3.3, 4.7, 5), `docs/relationships.md`, dev-rules `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `reuse-first.md`, `proportionality.md`, `cross-cutting-concerns.md`, `security.md`, `testing.md`, `api-and-compatibility.md`, `documentation.md`, `catalogs/recurring-defects.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `tests/` and `docs/` are repository paths. Line counts are at the base commit.

Risk: R2. A new masking primitive that keeps part of the source value by design, new reason codes, and one row in each per-strategy registry. Rollback is a revert: nothing is persisted and no default changes.

Design in one paragraph: `email_mask` replaces the local part of an address with a keyed 20-hex token and writes, after the `@`, either the source domain in ASCII lower case (`keep: domain`) or one domain per class (`keep: domain_class`). One module in `contracts/` owns the option rule and one pure function owns the cell rule; the plan check, the handler and the catalog ask them. The token is HMAC-SHA256 under an HKDF subkey of the run's mask key whose label holds `keep`, so it is not a `hash` output and the two modes do not link. Every route either runs the one Python handler or declines with a registered code; no route has its own copy of the rule. A relationship key is accepted only when both ends carry the same rule.

## 1. The guarantee

For every cell of an `email_mask` column in a run that ends with success:

1. A null cell stays null.
2. Every other cell is written as `L@D`. `L` is 20 lower-case hex characters, a keyed function of the source cell, the namespace, `keep` and the mask key. Nothing of the source before the last `@` is written.
3. `D` is a function of the source domain and `keep` only (section 3.3). With `keep: domain_class`, a domain that is not on the committed free-mail list is never written.
4. A cell with no usable domain is written as `L@unknown.invalid`. Nothing of it is written.
5. No cell is written equal to its source cell, except in the event of section 4.3, which has probability at most `r * 2^-80` for a column with `r` cells of the shape `<20 lower-case hex>@<domain>`.
6. A config, a column type or a cell outside sections 2, 3 and 7 fails the run with a registered code before any output of that table is published. No message, warning or record holds a source value, a domain or a configured value.
7. Equal source cells give equal outputs under one mask key, namespace and `keep`, on every route and in every chunking. Two cells that differ only in the ASCII case of the domain are equal for this rule.

One exception to 2, 3 and 5, by the documented relationship rule (`docs/relationships.md`, "Orphans"): a child key cell with no matching parent key is written as the source wrote it when the relationship's `orphan_policy` is `preserve` or `warn`. Under `remap` it is written by this rule; under `fail` the run fails. Section 7.2.

What the guarantee does not cover is section 9.

## 2. The column: what is accepted and what is refused

```yaml
tables:
  - name: users
    columns:
      - name: email
        strategy: email_mask
        namespace: user_email
        provider_config:
          keep: domain_class    # or: domain
```

### 2.1 Accepted

| Position | Accepted | Meaning |
|---|---|---|
| `provider_config` | a mapping with exactly the key `keep` | |
| `provider_config.keep` | the string `domain` or the string `domain_class`. Exact: the value's type is `str` and it equals one of the two words | what is written after the `@` (3.3) |
| `namespace` | a non-blank string (the existing namespace rule) | keys the token |
| `cardinality_mode` | absent, null or `reuse` | equal cells share an output and no uniqueness is enforced, which is what the strategy does |
| `deterministic` | absent, `false` or `true` | not read. The output is deterministic for every config. The config model writes `false` for an absent key, so the two cannot be told apart and neither is refused |
| the column's type | a column whose shape is `text` (`string`, `large_string`, dictionary-encoded text), or a column whose type compile cannot see (`unknown`) | |

No other column key is accepted (2.2).

### 2.2 Refused, with the code and the stage

"Plan" means `run_config_only_checks`, `compile_plan`, and every entry that compiles before it publishes: `run_pipeline` in every `execution_mode`, `execution.run_mask_pipeline_chunked` and the native `run_mask_chunked`. A plan refusal is a `PlanCompileError` built with `_config_text.config_refusal`; its position names the table, the column and the key.

The code and the read point by entry:

- `run_config_only_checks`, `compile_plan` and `run_pipeline` give the code of the table below, `run_pipeline` before it reads any source. One exception at `run_pipeline`: a lone `error_policy` or `sentinel_to_null` is refused first with `declared_cast_contract_invalid`, and a lone `output_format` with `declared_cast_format_unknown`. The direct chunked entries give the same three codes.
- Before S5 a direct chunked entry whose masked table runs `email_mask` refuses with `plan.strategy_not_chunk_safe` and reads no chunk, whatever else is wrong with the config.
- A direct chunked entry whose masked table is another one may read that table's first chunk before it refuses, with the rule's code or with an existing chunked gate code (`chunked_fk_orphan_policy_not_remap`). It yields no output.

| Config | Code | Stage |
|---|---|---|
| `keep` missing or null; `true`, `1`, `"Domain"`, `"domain "`, `""`; a list such as `[domain]`; a mapping; a `str` subclass | `plan.email_mask_keep_invalid`, position `provider_config.keep` | plan |
| `provider_config` missing, null or not a mapping | `plan.email_mask_keep_invalid`, position `provider_config` | plan |
| any key of `provider_config` other than `keep` | `plan.email_mask_option_unknown`, position `provider_config`; the key's name is caller text and is not written | plan |
| `namespace` missing, null, blank or not a string | `plan.email_mask_requires_namespace` (a row of `REQUIREMENTS_BY_STRATEGY`) | plan |
| any other column key set to a value that is not the model's default (table below) | `plan.email_mask_setting_unsupported`, position names the key | plan |
| `cardinality_mode` other than `reuse` | `plan.email_mask_setting_unsupported`, position `cardinality_mode` | plan |
| `email_mask` as a `nested` child, in the single form or in any entry of `rules` | `plan.email_mask_unsupported_in_nested`, position the child's `strategy` | plan |
| a relationship end outside section 7 | `plan.email_mask_relationship_ends_differ` | plan |
| a column whose shape compile can see and is not `text`: integer, float, decimal, boolean, date, timestamp, and every `other` shape (binary, `string_view`, list, struct, the null type), also when every cell is null | `plan.column_shape_mismatch` (existing), from one `SHAPE_REQUIREMENTS_BY_STRATEGY` row | plan (compile with the source schema) |
| no admitted mask secret | `runtime.keyed_strategy_requires_secret` (existing) | run admission, before any source is read, in every release phase |

The other column keys. The check is an allow-list over the column's keys: a key that is not in 2.1 and is not at its model default is refused, so a key added to the config model later is refused until it is given a meaning here.

| Key | Why it is refused |
|---|---|
| `when` | a gate leaves the unselected rows as the source wrote them |
| `vault` | a vault stores the source-to-output map; the strategy offers no reversal |
| `allow_collisions` | it sets a pooled draw's reuse mode; the strategy draws from no pool |
| `coherent_with` | an `email_mask` column is not a composite member. The composite rule may refuse it first with `plan.composite_wiring_inconsistent`; either way the column is refused |
| `provider`, `backend_type`, `backend_version`, `pool_size`, `scale` | provider and pool settings; the strategy has neither |
| `dtype` | read only by the chunked relationship gate, which declines every `email_mask` edge (7.3) |
| `logical_type`, `parse_format`, `sentinel_to_null`, `error_policy`, `output_format` | the declared-cast contract; the column must already be text, the output is text, and a cell is never a row error |

### 2.3 The handler with the plan checks off

A handler driven directly (a hand-built `ColumnSeed` and `StrategyContext`) applies the same rules itself and refuses before it writes a cell:

| Fault | Code |
|---|---|
| `provider_config` is not exactly `{keep: domain | domain_class}` | `runtime.email_mask_keep_invalid`, `runtime.email_mask_option_unknown` (the wire strings of the plan codes, in the `runtime` namespace, as `truncate_keep_invalid` is) |
| `namespace` is `None` | `runtime.email_mask_requires_namespace` |
| `ctx.mask_key` shorter than `MIN_SECRET_BYTES` | `runtime.keyed_strategy_requires_secret` |
| a non-null cell that is not a `str` (bytes, bool, a number, a date), whatever the column's dtype | `runtime.email_mask_requires_text` |

A frame column with no non-null cell passes the handler whatever its dtype and stays all null (a text column that is all null often arrives as `float64`). A dictionary-encoded text column has the shape `text`: its cells are `str` and are masked, and the output is plain text; the type round-trip matrix pins the cell. A `nested` handler driven without compile hands the child a scratch frame of leaves: the child masks each text leaf by section 3 and refuses a non-text leaf, so no leaf is copied through. The nested refusal itself is a plan rule. The relationship rule (section 7) is a plan rule too; it has no execution-side guard.

On the chunked lane a column of `unknown` shape can hold a non-text cell in a chunk after the first. The handler refuses that chunk with `runtime.email_mask_requires_text`, the run fails, and no output of the table is published, the earlier chunks included (test T14c).

### 2.4 One owner

`contracts/keep_part/email_keep.py` holds the key name, the two words, `keep_problem(provider_config) -> str | None` (`None`, `keep_invalid` or `option_unknown`) and `keep_value(provider_config) -> str`. It imports nothing from the engine. `contracts` is in a tier below `plan` and `execution`, so the plan check (`plan/checks/_keep_part/_email_mask.py`), the handler and the catalog `choices` all import it downward, and `plan` imports nothing from `execution`. The plan check and the handler branch on the problem word and name their own namespace's code as a `reasons` symbol; there is no table from word to code. No other module spells the two words or tests the type of `keep`.

## 3. The cell rule

### 3.1 Reading a cell

The cell is NFC-normalized once. That one text feeds both the token and the domain parse.

The domain is the text after the last `@` (RFC 5321 section 4.1.2: a domain cannot hold `@`; a quoted local part can). Everything before it is the local part. The local part is not parsed: it is replaced whole, so a quoted form, dots, a second `@` and leading white space are all replaced.

NFC runs first, so a character that NFC maps to ASCII is read as that ASCII character: the KELVIN SIGN (U+212A) reads as `K`, in the local part and in the domain.

A domain is usable when all of these hold; otherwise the cell is malformed:

- the local part is not empty;
- at least two labels separated by `.`, each 1 to 63 characters, the whole at most 253 (RFC 1035 section 2.3.4);
- each label holds only ASCII letters, ASCII digits and `-`, and `-` is not first or last (RFC 1123 section 2.1);
- the last label holds a letter (a dotted IPv4 address is not a domain).

The test is a whole-string test, never a `$` anchor.

A domain with any non-ASCII character after NFC is not usable. An internationalised domain is kept only in its A-label form (`xn--...`), which is ASCII; the engine does no IDNA conversion (no IDNA library is a declared dependency). This also means no letter case outside ASCII, no combining mark and no invisible character can be written after the `@`.

### 3.2 What each kind of cell gives

| Source cell | `keep: domain` | `keep: domain_class` |
|---|---|---|
| null (`None`, NaN, `pd.NA`, an Arrow null) | null | null |
| `alice@acme.com` | `L@acme.com` | `L@corporate.example` |
| upper case in the domain, `Bob@GMail.COM` | `L@gmail.com`, and the same `L` as `Bob@gmail.com` | `L@gmail.com` (the list's spelling) |
| upper case in the local part, `Bob@x.com` and `bob@x.com` | two different `L` | two different `L` |
| several `@`, `a@b@acme.com` | `L@acme.com` | `L@corporate.example` |
| quoted local part, `"j d"@acme.com` | `L@acme.com` | `L@corporate.example` |
| leading white space, ` a@acme.com` | `L@acme.com` | `L@corporate.example` |
| non-ASCII local part, `ü@acme.com` | `L@acme.com` | `L@corporate.example` |
| A-label domain, `u@xn--bcher-kva.de` | `L@xn--bcher-kva.de` | `L@corporate.example` |
| non-ASCII domain, `u@bücher.de`; a domain with a zero-width or combining character | `L@unknown.invalid` | `L@unknown.invalid` |
| `x@cs.stanford.edu`, `y@ox.ac.uk` | domain kept | `L@edu.example` |
| `z@agency.gov`, `z@dwp.gov.uk`, `z@army.mil` | domain kept | `L@gov.example` |
| `x@ac.me`, `x@edu.co` (two labels) | domain kept | `L@corporate.example` |
| `x@dept.gov.xx`, `x@shop.go.to` | domain kept | `L@gov.example` (3.3) |
| `x@agency.gc.ca` | domain kept | `L@corporate.example` (3.3) |
| a vanity or one-person domain, `jane@janedoe.name` | `L@janedoe.name` (disclosed; section 4.2) | `L@corporate.example` |
| text after the domain that has the shape of labels, `bob@x.com.alice.jones` | `L@x.com.alice.jones` (disclosed; section 4.2) | `L@corporate.example` |
| no `@`; empty local part `@acme.com`; empty domain `a@`; the empty string | `L@unknown.invalid` | `L@unknown.invalid` |
| trailing dot `a@acme.com.`; trailing or inner white space; a newline; `a@[192.0.2.1]`; `a@192.0.2.1`; one label; an empty label; a 64-character label; a 254-character domain; an edge hyphen; a comment `a@acme.com (work)` | `L@unknown.invalid` | `L@unknown.invalid` |
| a non-text cell | refused (2.3) | refused (2.3) |

A malformed cell is masked, not refused: a column of real mail data holds some. Each frame the handler reads returns one count-only warning, `warning.email_mask_malformed_values`, with `malformed_count` and no value.

### 3.3 The domain written

- `keep: domain`: the usable domain with ASCII `A` to `Z` lower-cased (DNS names compare without ASCII case, RFC 4343). The spelling of a domain is not kept, only the domain.
- `keep: domain_class`, in this order, on the lower-cased domain:
  1. A domain on the free-mail list (exact match) is written as it is.
  2. Government: the last label is `gov` or `mil`; or the domain has three or more labels, the last label is two letters and the one before it is one of `gov`, `gouv`, `govt`, `gob`, `go`, `mil`.
  3. Education: the last label is `edu`; or the domain has three or more labels, the last label is two letters and the one before it is `ac` or `edu`.
  4. Everything else is `corporate`.

  The classes write `gov.example`, `edu.example` and `corporate.example`.
- A malformed cell writes `unknown.invalid` in both modes.

`.example` and `.invalid` are reserved by RFC 2606 section 2, so no class domain can be a real organisation.

The classifier is a pattern rule and not a registry, and the documentation says so in these terms. It does not check a two-letter last label against the country-code list, so `dept.gov.xx` is `gov` and a commercial name such as `shop.go.to` or `mail.ac.me` is `gov` or `edu`. It does not know a national convention outside the listed labels, so `agency.gc.ca`, `stadt.bund.de` and `trust.nhs.uk` are `corporate`. A class is a coarse label for test data. It is never a kept domain, so a wrong class writes nothing of the source domain.

### 3.4 The free-mail list

45 consumer mail providers with millions of users each, a `frozenset` of lower-case ASCII domains in `_freemail.py`, with the source of each entry in the module docstring. The list is short on purpose: a false free-mail match keeps a domain, a false corporate match only replaces one. A digest test pins it. After the release that ships it, the list is part of the determinism surface (compatibility contract 3.3): a changed list changes output for `domain_class`, so a new list ships under a new name and never by editing this one.

## 4. Privacy

### 4.1 What cannot be published

| Case | Result |
|---|---|
| the source local part | never written; `L` is 20 hex of a keyed digest |
| a cell with no usable domain | nothing of it written |
| a non-text cell or column | refused before the table is published |
| a corporate, government or education domain under `domain_class` | replaced by the class domain |
| the casing of a domain; a non-ASCII or invisible character after the `@` | not written in either mode |
| a row a predicate would leave unmasked | `when` is refused on the column |
| the strategy run per JSON leaf | refused as a nested child |
| a relationship key masked by another rule than the column declares | refused (section 7) |
| a token that anyone holding the config could recompute | refused: the strategy is in `ALWAYS_KEYED_STRATEGIES`, so a run with no admitted secret stops before any read |
| token bytes shared by a `domain` column and a `domain_class` column of the same addresses | none: `keep` is in the token's key label (section 6). Equal source addresses still form equal groups within each column |

### 4.2 What `keep` discloses, by the user's choice

`keep` is a disclosure the config author chooses. `docs/strategies.md` and `docs/what-we-cannot-prove.md` state it in these terms:

- `keep: domain` writes the real domain of every row and so the domain frequency table. A domain with few mailboxes narrows a row to few people. A personal or family domain (`janedoe.name`) or a domain that occurs once in the column can identify one person outright, with the local part masked. The engine does not count or suppress rare domains.
- `keep: domain` writes whatever follows the last `@` when it has the shape of a domain. The engine does not check that the top-level label exists. A damaged cell such as `bob@x.com.alice.jones` writes `x.com.alice.jones`.
- `keep: domain_class` writes which rows use a listed free-mail provider and which provider, and whether each other row matched the government pattern, the education pattern or neither. A listed provider that serves one country (`orange.fr`, `t-online.de`, `naver.com`) shows the likely country.
- Both modes keep equality: two rows with the same address get the same output within a namespace.
- Both modes write addresses at real domains (`domain` always, `domain_class` for free-mail rows). A system that receives the output must not send mail to it.
- A child key with no parent under `orphan_policy: preserve` or `warn` is written unmasked (section 7.2). A column that can hold such a cell cannot be the parent of an `email_mask` relationship under `remap` or `fail` (section 7.1).
- Use `domain_class` unless the exact domain is needed; use `hash` or `faker` when no part of the domain may leave.

The post-run reports show no sample of an `email_mask` column: the strategy is not in `FRESH_TEXT_STRATEGIES`, so the sample filter withholds its samples and records a count-only note. A sample would put kept domains in a report.

### 4.3 A local part that maps to itself

An output cell equals its source cell only when the source already has the shape `<20 lower-case hex>@<D>`, `D` is exactly the domain the mode would write, and the 80-bit token of that cell equals its own local part. For one such cell the probability is `2^-80`; for a column with `r` such cells it is at most `r * 2^-80` (a billion such cells: below `10^-15`). A cell of any other shape cannot equal its output: the written local part is always 20 lower-case hex characters. The token is not drawn from a set, so the redraw rule for keyed picks from a set (`/computed:own-value`) does not apply, as it does not apply to `hash` or `uuid`.

Two distinct addresses that write the same domain collide with probability about `n^2 / 2^81` for `n` distinct addresses (`10^8` addresses: about `4 * 10^-9`). The output is not collision-resolved.

### 4.4 Post-run checks

| Check | Classification | Effect |
|---|---|---|
| `leak_check` validator (`validators/_scope.py`) | `TRANSFORMATIVE` | the column tier fails a column that did not change; the cell tier fails residual identical cells over the threshold |
| post-validation leakage scan (`validation/post/_checks/_leakage.py`) | substitution (not in `_VALUE_REUSE_STRATEGIES`) | a source value found whole in the output fails under `post_validation_enforce` |
| residual-PII verifier (`verification/postmask/residual_pii.py`) | `_PRODUCES_PII_LIKE_VALUES` and `_SUBSTITUTION_STRATEGIES` | an email detector hit on the output is `info`; positional identity with the source at or above the existing rates is a warning or a fail |
| post-validation samples (`validation/post/_sample_filter.py`) | not fresh text | samples withheld |

A child key column with preserved orphans (7.2) holds source cells. The checks above grade it by their existing rates; nothing here exempts it.

## 5. Established solutions

Read on 2026-12-25 (vendor documentation, project pages and RFC text), and in the codebase (`hash`, `tokenize`, `faker` with `person_email`, `composite_name_email`, `text_mask`, `derived`, `formula`, the `keep_bin` option of `fpe`, the `keep` list of the address composites).

| Source | What it does | What this design takes |
|---|---|---|
| Delphix Email algorithm framework | splits at the domain; masks the name with a keyed algorithm; "Mask Domain With" is Replacement Text, Algorithm or Preserve Value; an input with no `@` gets the name action on the whole input | the split, a keyed name mask, and the two domain actions (preserve, fixed replacement) |
| SDV RDT `DomainBasedMapper` | a consistent map from real to fake emails; `preserved_domain` is `full` or `top`; `obfuscate_emails=True` writes random user names | a consistent keyed map; a random-looking local part, since a name-like one at a real domain can be a real mailbox |
| Tonic Structural Email generator | scrambles the characters and keeps `@` and `.`; the domain is scrambled by default; an address on a listed "excluded" domain is left as it is, local part included | a list that selects how a domain is treated. Not taken: leaving any address unmasked. Here a listed domain is kept and its local part is still replaced |
| ARX | value generalisation hierarchies: a value is replaced by its class at a chosen level | `domain_class` is one generalisation step |
| RFC 5321 4.1.2, RFC 5322 3.4.1 | addr-spec; the domain follows the last `@` | the split rule |
| RFC 1035 2.3.4, RFC 1123 2.1 | host labels: letters, digits, hyphen; 63 and 253 octets | the label rule |
| RFC 4343 | DNS names compare without ASCII case | the written domain and the token input use the ASCII lower-case domain |
| RFC 5890 | an internationalised label has an ASCII form (A-label) | only the A-label form is a usable domain |
| RFC 2606 section 2 | `.example` and `.invalid` are reserved | the class domains and the malformed domain |
| RFC 5869 section 3.2, NIST SP 800-108r1 section 4 | an HKDF `info` label separates keys by purpose | the token subkey (section 6) |
| Pydantic strict mode; YAML 1.2.2 core schema | no coercion between `bool`, `int` and `str`; the loader keeps them apart | the exact-type rule for `keep` |
| SQL `FOREIGN KEY` | a referencing column takes its values from the referenced key | a child key carries the parent's rule (section 7) |

Reuse check. `derived` has no split and no keyed function. `formula` has no secret-keyed function over the source value. `faker` with `person_email` writes name-like local parts at Faker domains from a pool. `hash` has the right derivation, but its option surface is read by the unified native route, the chunked native route, the sequential descriptor, the out-of-core kernels and the FK key vocabulary; a domain-keeping `hash` would have to be honoured or declined at each, and `hash` is a join-safe FK key whose output shape consumers rely on. `keep_bin` took that road because Luhn FPE already had every one of those readers.

Why custom code remains: a last-`@` split, a label test, a four-rule classifier, a frozen list and one handler. Each follows a source above. No dependency is added.

## 6. Determinism, keys and joins

- Subkey: `K = derive(mask_key, namespace, b"\xff\x10email_mask/key/v1" || len(keep) || keep)`. A key label starts with a byte that is not valid in UTF-8, so it is distinct from every text input. It is read inside the call so no name in the frame holds the mask key (the `tokenize_context` shape). `mask_key` is the `email_mask` strategy root.
- Token input: for a cell with a usable domain, the local part as written, `@`, and the domain in ASCII lower case; for a malformed cell, the whole NFC text. A usable input has a non-empty local part and a usable domain after its last `@`; a malformed cell never has both (`@acme.com` is malformed, its local part is empty), so the two forms cannot meet.
- Token: `DeriveContext.for_column(K, namespace).derive_source(namespace, input.encode("utf-8", "surrogatepass")).hex()[:20]`. HMAC-SHA256, one HKDF expansion per column.
- The label makes the token an HMAC under a different key from `hash`: the local part is not a prefix of the `hash` output of the same value in the same namespace, so the two columns cannot be linked by their bytes.
- `keep` is in the label: a `domain` column and a `domain_class` column of the same addresses, in one namespace, share no local part. An equality join across two columns therefore needs equal `keep` as well as equal namespace and mask key. The relationship rule (section 7) demands exactly that.
- The local part is keyed as written (RFC 5321: local parts are case-sensitive), so `Alice@acme.com` and `alice@acme.com` differ, as under `hash`. The domain is keyed without ASCII case, so `a@Acme.com` and `a@acme.com` give one output and join.
- Keyed on the whole address: `a@acme.com` and `a@globex.com` get different local parts, and two corporate addresses do not collapse in class mode.
- A key column that holds two addresses differing only in the domain's ASCII case gets two equal outputs. When a relationship is declared, the existing pre-publish key check blocks a parent key that gained duplicates, with `primary_key_duplicates_introduced`.
- The catalog says `join_safe=False`: the output is not collision-resolved and the native key vocabulary does not hold it. No pool is used.
- Registries that take a row:

| Registry | Row |
|---|---|
| `contracts/stability.py` `DERIVATION_LABELS`, compatibility contract 3.3, `docs/security/key-derivation.md` (a section beside "Token keys", with the two formulas above) | `\xff\x10email_mask/key/v1` |
| draw-site catalogue | `mask.email_mask` (family `source_keyed_hmac`, root `mask_key`, identity `source_value`, partitionable), appended last in `DRAW_SITES`; `MASK_STRATEGY_TO_SITE`; the primitive association `derive`; `docs/native/draw-site-inventory.md`; the pinned catalogue test |
| `secret_providers/_requirements.py` | `ALWAYS_KEYED_STRATEGIES` |
| `tests/sentry/secret_material_census.json` | no new entry expected; regenerated if line numbers move |
| `contracts/strategy_requirements.py` | a namespace row and a shape row (`text`, no setting, admitted `TEXT` and `UNKNOWN`) |
| `native/_capabilities.py` | row-local, not order-sensitive, not global, static output type, warning code `email_mask_malformed_values` |
| `_mixed_admission.py` `CHUNK_VARIANT_WARNING_CODES` | `warning.email_mask_malformed_values` (8.2) |
| `native/_route_decline_codes.py` `RouteDeclineCode`, `KERNEL_LESS_FAMILY` | `kernel_less_per_row_text`; `email_mask` |
| `_technique_class.py`, `contracts/distribution_behavior.py` | `pseudonymisation`; `preserves_cardinality_only`, with its fact set and null-keeping fixture |
| `plan/column_access/_declarations.py` | reads and writes its own column |
| `validators/_scope.py`, `verification/postmask/residual_pii.py` | section 4.4 |
| `support/_shape.py` `StrategyKind` | `email_mask`. `RouteFact.declines` is typed by `RouteDeclineCode`, so the support bundle admits the new decline member with no second list |
| strategy catalog | one row: `namespace_required`, `join_safe=False`, `offer_in_wizard=False`, option `keep` with `choices` from `contracts/keep_part/email_keep.py` and the example `domain_class` |
| type round-trip matrix | `STRING_OUT`; drift rows (section 13, S3) |
| reason registry | section 8.3; every new identity is `since=UNRELEASED` and is named by the changelog fragment of the slice that adds it |

## 7. Relationships

A child key column never runs its own handler: for a key that matches a parent key it takes the parent's output. A rule on the child column that differs from the parent's would be declared and not applied.

### 7.1 The rule

For every declared relationship, pair the parent's key columns with each child's key columns by position. For each pair in which either column is `email_mask`:

- both columns are `email_mask`;
- both have the same `namespace`;
- both have the same `keep`.

Otherwise the plan is refused with `plan.email_mask_relationship_ends_differ`; the position is the child column's `strategy`. This refuses, among others: a parent `email_mask` with a child `hash`, `passthrough` or `from_parent`; a parent `hash` with a child `email_mask`; two `email_mask` ends with different `keep` or different namespaces. `when` is refused on every `email_mask` column (2.2), so both ends are ungated.

A second refusal carries the same code and position: a relationship with an `email_mask` key and `orphan_policy` `remap` or `fail` whose parent column is itself a child column in another relationship under `preserve` or `warn`.

The relationship's own `namespace` is not applied to the key columns: each column's `namespace` is the one compared and used.

With equal ends, the parent's output for a key is what the child's own rule would write for the same cell, so guarantee 7 holds across the two tables.

| Shape | Rule |
|---|---|
| composite key | each position is its own pair. A position where neither column is `email_mask` is not this rule's business |
| multi-hop chain (`a.email` to `b.email` to `c.email`) | each edge is checked alone, so all three columns carry one `keep` and one namespace. A `preserve` or `warn` edge followed by a `remap` or `fail` edge is refused; `preserve` followed by `preserve`, and `remap` followed by `fail`, are accepted |
| self-reference (`t.email` to `t.manager_email`) | the same rule; both columns are in one table |
| `from_parent` on the child | refused in this row. Admitting it later is additive |
| a column that is a child in one relationship and a parent in another | both edges are checked |
| an `email_mask` column that is in no relationship | not this rule's business |

### 7.2 Orphans and nulls

| Child key cell | Written |
|---|---|
| null | null |
| matches a parent key | the parent's output for that key |
| no parent, `orphan_policy: remap` | the parent's rule applied to the cell: `L@D` by section 3 |
| no parent, `orphan_policy: preserve` | the source cell, unchanged (the documented meaning of `preserve`) |
| no parent, `orphan_policy: warn` | the source cell, unchanged, and the existing aggregated orphan warning |
| no parent, `orphan_policy: fail` | the run fails with the existing `orphan_fk_violation`; nothing is published |

`preserve` and `warn` stay accepted, subject to the second refusal of 7.1: they are the documented relationship rule for every strategy, and guarantees 1.2, 1.3 and 1.5 name the exception. `docs/strategies.md` repeats it in the `email_mask` section and points to `remap` for a column that must hold no source address.

A child cell that differs from a parent key only in the domain's ASCII case does not match it: key matching compares source cells. Under `remap` it is still written as the parent's output for that address, because the token input folds the domain's case.

The malformed-cell warning counts cells the handler reads. A child key column has no count of its own: neither matched keys nor remapped orphans are in the count.

### 7.3 Routes for a job with an `email_mask` edge

| Route | Result |
|---|---|
| `full_frame`, `sequential` | run; outputs are equal on both |
| `auto` | takes `sequential` or `full_frame` |
| chunked relationship gate | declines the edge with the existing `plan.chunked_fk_parent_strategy_not_self_mask_safe` (the gate admits `hash` only), before and after the strategy is chunk-safe |
| forced `out_of_core` | refused with the existing `out_of_core_parent_strategy_unsupported` |
| `execution_mode="stream"` | `runtime.streaming_unavailable`: the chunked gate declines and out of core refuses |

### 7.4 Dependency

A rule of the same kind for every strategy (a column at a relationship end must carry the rule its parent applies) is planned as its own row for release 1.0. This section is written to become redundant:

- If that rule is on main when slice S2 is built, S2 does not add the comparison of the two ends or its refusal tests. T4r then pins that the general rule refuses the same configs with its own code.
- If it lands after S2, it deletes the comparison and its tests and keeps T4r's configs as its own cases.
- When the general rule does not compare `keep`, the `keep` comparison stays here.
- The second refusal of 7.1 (the orphan policies of two relationships) is not part of the general rule and stays here with the code `plan.email_mask_relationship_ends_differ`.

In both orders the accepted set for `email_mask` is the same.

## 8. Routes

### 8.1 What each route does

| Route | What happens to an `email_mask` column |
|---|---|
| Full frame (pandas adapter) | the handler runs. This is the reference output |
| Unified native slice | no native operator: the column declines with `route.kernel_less_per_row_text` and the node runs the handler |
| Chunked lane, single table (`auto_chunk`) | from S5, chunk-safe: each chunk runs the handler and the output equals the full-frame output for every chunk size. Before S5 the lane declines with `strategy_not_chunk_safe` and the table runs full frame |
| `execution.run_mask_pipeline_chunked` and native `run_mask_chunked`, called directly | refuse as 2.2 says, with no output. From S5 the same per-chunk handler; the native entry records the column as `pandas_oracle` with the decline code. Before S5 both refuse with `plan.strategy_not_chunk_safe` |
| `execution_mode="stream"`, single table | from S5 the chunked lane, under the lane's existing source and sink conditions. Before S5 `runtime.streaming_unavailable` |
| `execution_mode="stream"`, FK job with the column as payload | from S5 the chunked lane when every edge passes the chunked gate; otherwise `runtime.streaming_unavailable` (out of core refuses the strategy). Before S5 `runtime.streaming_unavailable` |
| FK job, `sequential` and `full_frame`, column as payload | the handler runs per table |
| FK job, column as a key | section 7 |
| FK job, out of core, column as payload | not in the supported work set: under `auto` the job takes the sequential or full-frame route; forced `execution_mode="out_of_core"` is refused with the existing `out_of_core_strategy_unsupported` |
| Forced `out_of_core`, single table | refused by the existing eligibility rule (no relationships) |
| Mixed generate-and-mask route | declines: the warning code is chunk-variant |
| `nested` | refused at plan (2.2) |
| Generate tables | not a generate type; refused by the existing table rule |

Every merged state between the slices has one of these rows for every route: a route either runs the one handler or declines with a registered code (section 13).

### 8.2 Warnings on the chunked lane

The malformed count is per frame, so the chunked lane returns one warning per chunk that has a malformed cell. `warning.email_mask_malformed_values` is in `CHUNK_VARIANT_WARNING_CODES` from the slice that registers the handler, as `top_code_generalized` is. The counts of the chunks sum to the full-frame count.

### 8.3 Reason codes

| Namespace | Code | Kind | Module |
|---|---|---|---|
| `plan` | `email_mask_keep_invalid`, `email_mask_option_unknown`, `email_mask_setting_unsupported`, `email_mask_unsupported_in_nested`, `email_mask_relationship_ends_differ` (7.4), `email_mask_requires_namespace` | failure | `reasons/plan/_part3.py` |
| `runtime` | `email_mask_keep_invalid`, `email_mask_option_unknown`, `email_mask_requires_namespace`, `email_mask_requires_text` | failure | `reasons/runtime/_email_mask.py` (new) |
| `warning` | `email_mask_malformed_values` | warning | `reasons/warning/_part1.py` |
| `route` | `kernel_less_per_row_text`: "The strategy parses each cell as text in Python and has no native kernel." | decision | `reasons/route/_slice.py` |

The registry version does not move in these slices. Every identity is named in the changelog fragment of its slice. `docs/execution-backends.md` ("Family codes") gains `kernel_less_per_row_text` (`email_mask`). The family test's `allowed` set, the pinned member table in `tests/native/test_obs2_decline_records.py` and the per-source table in `tests/sentry/defects/test_config_rejection_codes.py` each gain the row. The shrink-only `NO_NATIVE_OPERATOR` list does not grow.

## 9. Non-goals and known limits

- No suppression or count of rare domains; no per-domain pseudonym in class mode; no kept top-level domain; no name-like local part; no kept length or shape of the local part.
- No native kernel and no out-of-core kernel. No chunked or streamed route for a job with an `email_mask` relationship key.
- No detector, starter-config, disguise or default change; `offer_in_wizard=False`.
- No IDNA conversion, no Public Suffix List, no top-level-domain list, no country-code list, no mail validation service. A non-ASCII domain is not kept. The classifier is a pattern rule (3.3).
- No `when` gate, no nested child, no one-to-one cardinality mode, no vault, no declared-cast settings, no `from_parent` child.
- An orphan child key under `preserve` or `warn` is written unmasked (7.2).
- The output is not collision-resolved (4.3).

## 10. Design notes

- Deep module: callers see one handler and one plan check; `_address.py` hides parsing, classification, the token input and composition behind `token_input(text) -> str` and `masked_address(text, keep, token) -> tuple[str, bool]`.
- One place per fact: the option words and their type rule (`contracts/keep_part/email_keep.py`), the label rule and the classes (`_address.py`), the list (`_freemail.py`), the subkey label (`_label.py`), the token width (`_handler.py`), the relationship rule (`plan/checks/_keep_part/_email_mask.py`).
- Dependencies point down: `contracts/keep_part/email_keep.py` imports nothing; `plan/checks/_keep_part/_email_mask.py` imports `contracts`, `reasons`, `_config_text` and `plan`; the handler imports `contracts` and its own package. The import-linter tiers contract and its shrink-only ignore list are unchanged.
- Open/closed: the strategy is one handler in `SCALAR_HANDLERS` and one row per registry. No route gains a branch.
- No flag arguments: `keep` selects one of two functions from a two-entry table.
- `plan/_compile.py` is at its size limit and gains no line. `check_email_mask` is called from the end of `check_required_strategy_settings`, which both compile entries already call. No name is added to `checks_passed`, so no plan changes for a config without the strategy.

## 11. Choke points

| Rule | Enforced at | Guard | Mutation that turns it red |
|---|---|---|---|
| every entry refuses a bad column before a read | `check_email_mask`, reached through `check_required_strategy_settings` | T4 over the five entries | drop the call from `check_required_strategy_settings` |
| the plan check and the handler agree on the option | both call `keep_problem` | T3, T4, T6 share one case table | accept `"Domain"` in `keep_problem`: plan and handler cells both go red |
| `plan` does not import `execution` | `.importlinter` tiers; `tests/sentry/layout/test_import_layers.py` | the layers gate | import `_address` from the plan check |
| a new column key is refused until it has a meaning | the allow-list in `check_email_mask` | T4s walks every field of `ColumnConfig` | turn the allow-list into a deny-list |
| a relationship key carries one rule at both ends | `check_email_mask` | T4r, T11 | compare `strategy` only and not `keep` |
| a nested child is seen in both forms | the walk is `plan.checks._strategy_sites.column_sites`; `tests/sentry/test_nested_site_walker.py` forbids a second walk | T4 nested cells, single and `rules` | test only `provider_config.strategy` |
| no route has its own rule | absence from `NATIVE_OPERATORS` and the out-of-core work set; `tests/sentry/defects/test_kernel_less_families.py` | T10 | remove the `KERNEL_LESS_FAMILY` row |
| every per-strategy registry has the row | the existing drift tests over `SCALAR_HANDLERS` | those tests | omit the `MASK_STRATEGY_TO_SITE` row |
| no value in a message | refusals come from `config_refusal`; `tests/sentry/defects/test_config_refusal_text.py`; codes are `reasons` symbols (`tests/sentry/test_reason_registry.py`) | T5 | interpolate the cell into the non-text error |

## 12. Placement

| File | Goes in | Map row | Sits beside |
|---|---|---|---|
| `contracts/keep_part/email_keep.py` | contracts, the tier `plan` and `execution` both read | "Versioned contracts" | `contracts/strategy_requirements.py` |
| `execution/_strategies/_email_mask/` (`__init__.py`, `_address.py`, `_freemail.py`, `_handler.py`) | a family sub-package; the directory is frozen at its module count | "Masking strategy handler". The row is edited in S1 to name the sub-package (required by `tests/sentry/layout/test_package_fanout.py` as soon as the directory exists) | `execution/_strategies/nested/` |
| `plan/checks/_keep_part/_email_mask.py` | the checks folder; `plan/` is frozen | "Plan compile and checks" | `plan/checks/_composite_keep.py`, `plan/checks/_relationship_keys.py` |
| `execution/native/protocol/draw_sites_email_mask.py` | protocol modules; `execution/native/` is frozen | "Native companion bridge" | `native/_draw_sites_tokenize.py` (the same data shape) |
| reason rows | the existing part modules of 8.3; no new reason module | "Reason codes" | |
| `tests/unit/email_mask/` | strategy tests | "Masking strategy handler" | `tests/unit/execution/test_tokenize.py` |
| `changelog.d/mask-keep-email-*.md` | one fragment per slice that changes `src/` (S1, S2, S3, S5) | "Changelog fragments" | |

## 13. Slices

Each slice lands alone and leaves main green. S2 and S3 ship in one release; no release is cut from a main that holds S2 without S3, and no slice merges before 0.1.0. Sizes are hand-written lines; generated files (proof manifest, capability matrix, baselines and their approval rows, census) are not counted. No slice is larger than about 800 hand-written lines.

What a config that names `email_mask` meets after each slice:

| After | Result |
|---|---|
| S1 | as at the base commit: no such strategy, the run fails and nothing is written |
| S2 | a column or relationship outside sections 2 and 7 is refused with its code on every entry; any other config fails as at the base commit. No handler exists, so no route can write the column |
| S3 | the strategy runs on the full-frame, unified and FK routes; the chunked lane, both direct chunked entries and `stream` decline or refuse with existing codes (8.1) |
| S4 | the same behavior; the FK and post-run promises are pinned in full |
| S5 | the chunked lane runs the column |

### S1. The option rule and the cell rule (about 700: 300 source, 400 test)

`contracts/keep_part/email_keep.py`; the package `_email_mask/` with `_address.py` and `_freemail.py` and an init that exports no handler; the CODEMAP row for the sub-package; the fragment. No registry row, no reason code, no config can reach it. Tests T1 to T3b, and a test that the subkey label does not decode as UTF-8.

Stop if: the free-mail digest differs from the pinned one; the core needs key material or pandas; `contracts/keep_part/email_keep.py` needs an import from the engine; a module outside the two packages and `CODEMAP.md` changes.

### S2. The plan rules (about 740: 260 source, 470 test, 10 changelog)

Five `plan` reason codes (all of 8.3 but `email_mask_requires_namespace`), `plan/checks/_keep_part/_email_mask.py` (option, allow-list of column keys, nested child, relationship rule), the call from `check_required_strategy_settings`, the fragment that names the codes. Tests T4, T4s, T4r, T4e and T9.

Stop if: `plan/_compile.py` needs a line; the check needs an import from `execution`; `checks_passed`, a serialized plan or a plan hash moves for a config without `email_mask`; the general relationship rule of 7.4 is on main (then cut as 7.4 says).

### S3. The handler and every registry row (about 800: 320 source, 400 test, 80 docs)

`_handler.py` and its registration in `SCALAR_HANDLERS`, together with everything a registered strategy needs to be green:

- the `runtime`, `warning` and `route` codes and `plan.email_mask_requires_namespace`, with the fragment;
- the decline: `RouteDeclineCode.KERNEL_LESS_PER_ROW_TEXT`, the `KERNEL_LESS_FAMILY` row and the three test tables of 8.3;
- the warning class: the capability row and `CHUNK_VARIANT_WARNING_CODES`;
- the type round trip: `email_mask` in `STRING_OUT`; one drift row per cell that is a refusal (every non-text source type on both routes, and every chunked cell while the chunked entries refuse the strategy), each with a dated `approved_growth` row in `scripts/dev/sentry_registry.toml`. About 80 keys, generated;
- the subkey label, the draw site and every other row of section 6;
- `docs/strategies.md` (the strategy section with 4.2 and the classifier statement of 3.3), `docs/security/key-derivation.md`, `docs/execution-backends.md`, `docs/native/draw-site-inventory.md`, the compatibility contract row, the regenerated proof manifest and capability matrix.

Tests T5 to T8, T10, T11a, T13, the namespace and shape cells of T4e, the catalog cell of T9 and the appended rows of the registry tests.

Stop if: any guard of the table at the end of this section is red with the handler registered; a shrink-only baseline other than `type-roundtrip-drift` must grow; the digest of an existing draw site moves; a route writes bytes that differ from the full-frame output; the slice passes about 850 lines (then T10 moves to S4, never a registry row: the kernel-less sentry and the type round-trip rows already pin every decline in S3).

### S4. Relationships and post-run checks, pinned in full (about 520: 0 source, 440 test, 80 docs)

`docs/what-we-cannot-prove.md`, the `email_mask` paragraph of `docs/relationships.md`. Tests T11 and T12.

Stop if: a child key cell is written by another rule than section 7.2 says; a route of 7.3 runs where it must refuse; the sample filter shows a sample; a source change is needed (S4 holds tests and docs only).

### S5. The chunked lane (about 230: 10 source, 200 test, 20 docs)

`email_mask` in `CHUNK_SAFE_STRATEGIES` and `NAMESPACE_REQUIRING_STRATEGIES`; the type round-trip baseline shrinks by the chunked text cells, their 4 approval rows are deleted, and the reason text of the other chunked cells changes to the shape refusal; `docs/execution-backends.md`; the fragment. Tests T14, T14c, T15. The pins of S3 for the chunked entries and `stream` are replaced.

Stop if: a chunked output differs from the full-frame output for any chunk size; admission needs a change outside the two vocabulary sets; the chunked relationship gate admits an `email_mask` edge.

### Guards every slice state passes

Each slice is merged only when its own state, with nothing of a later slice, passes all of these with one worker and with the full gate:

| Guard | What makes it pass in that slice |
|---|---|
| `tests/sentry/layout/test_package_fanout.py` | S1: the CODEMAP row names `_email_mask/` in the slice that creates the directory |
| import-linter 2.15 on `.importlinter` (`tests/sentry/layout/test_import_layers.py`) | S1, S2: the option rule is in `contracts`; the plan check imports nothing from `execution` |
| `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_minor_fixtures.py` | S2, S3: codes are `reasons` symbols; each fragment names its identities |
| `tests/sentry/defects/test_kernel_less_families.py`, `tests/sentry/defects/test_config_rejection_codes.py`, `tests/native/test_obs2_decline_records.py` | S3: the decline code, the family row and the test rows land with the handler |
| `tests/unit/execution/test_mixed_admission_core.py` | S3: the warning code is classified with the capability row |
| `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py`, `scripts/dev/ratchet_check.py` | S3: `STRING_OUT`, the drift rows and their approval rows. S5: the chunked text rows leave with their 4 approval rows and the chunked reasons change; no key is added |
| `tests/unit/plan/checks/test_required_settings.py`, `tests/unit/strategy_catalog/test_catalog.py`, `tests/unit/support/test_bundle_fields.py` | S3: the mapping rows, the catalog row and the not-offered set, the `StrategyKind` member. S5: the chunked namespace set |
| `tests/sentry/test_module_size.py` | every slice: no touched module passes its ceiling (the runtime codes have their own file) |

S4 changes no source, so its state is S3's.

## 14. Tests

| Id | Promise | Mutation that must fail it | Slice |
|---|---|---|---|
| T1 | Cell rule (Hypothesis, fixed seed, both modes): the output full-matches `[0-9a-f]{20}@D`; `D` is ASCII lower case and is the expected domain or class; a malformed input gives `unknown.invalid`; no source local part of 8 or more characters occurs in the output; no non-ASCII character follows the `@` | return the source domain for a corporate class; write the text after `@` on the malformed path; admit a Unicode letter in a label | S1 |
| T2 | The parse table of 3.2, one pinned cell per row, and the 253 and 63 limits at both sides; the classifier cells `ac.me`, `edu.co`, `dept.gov.xx`, `shop.go.to`, `agency.gc.ca`; `bob@x.com.alice.jones`; `token_input` folds the domain's ASCII case and keeps the local part; a KELVIN SIGN in the local part and in the domain reads as `K` after NFC | use `str.isalnum` for a label; drop the lower-casing; use `$` in place of a whole match; drop the three-label condition | S1 |
| T3 | `keep_problem` over the case table of 2.2 (`True`, `1`, `"Domain"`, `"domain "`, `""`, `None`, missing, `["domain"]`, a mapping, a `str` subclass, an extra key, a non-mapping) | test with `isinstance(keep, str)`; accept case-insensitively | S1 |
| T3b | The free-mail list: digest pinned; every entry lower-case ASCII, parseable, and not a government or education pattern | add one domain | S1 |
| T4 | Each option and nested refusal of 2.2 has its code and position through `run_config_only_checks` and `compile_plan` (with and without sources); a nested child is refused in the single form and in `rules`; the message holds no configured value | drop the call; test only the single nested form | S2 |
| T4s | Column keys: for every field of `ColumnConfig`, a non-default value on an `email_mask` column is accepted exactly when 2.1 lists it and refused otherwise with `email_mask_setting_unsupported` at that key. One cell each for `vault`, `allow_collisions`, `coherent_with`, `scale`, `pool_size`, `backend_type`, `error_policy`, `output_format`, `sentinel_to_null`, `when` | add a field to the model without a row; drop one key from the check | S2 |
| T4r | Relationship rule at plan: equal ends accepted; refused with the code and position for a different `keep`, a different namespace, child `hash`, child `passthrough`, child `from_parent`, parent `hash` with child `email_mask`; a composite key by position; a three-table chain with one differing column; a self-reference with differing columns. Chain policies: `preserve` then `fail` and `preserve` then `remap` refused; `preserve` then `preserve` and `remap` then `fail` accepted | compare `strategy` only; check the first position of a composite key only | S2 |
| T4e | The refusals of T4, T4s and T4r through `run_pipeline` in `full_frame`, `sequential`, `auto` and `stream`, `run_mask_pipeline_chunked` and native `run_mask_chunked`: `run_pipeline` before any source is read, the chunked entries with no output, each with the code of 2.2. The namespace and shape refusals join in S3 with their rows | compile after the first read on one entry | S2, S3 |
| T5 | Every error and warning of the strategy is value-free: the message, `repr`, `args`, `__cause__` and `__context__` hold no source cell; the warning detail is a count | interpolate the value; raise inside the `except` block | S3 |
| T6 | The handler alone refuses each fault of 2.3 before it writes; a mixed object column with one non-text cell is refused; a boolean column with a null is refused; an all-null column of any dtype passes; a null cell of each null kind stays null; `malformed_count` equals the number of malformed cells the handler read, nulls not counted | remove the per-cell type test; remove the short-key refusal; write a token for a null cell; count a null or a well-formed cell as malformed | S3 |
| T7 | Secret: `run_pipeline` with no secret raises `keyed_strategy_requires_secret` in both release phases, the source loader is never called and the handler is never entered; `column_is_keyed` is true | move the strategy to `KNOWN_UNKEYED_STRATEGIES` | S3 |
| T8 | Determinism and keying: the pipeline output equals an oracle computed in the test from the label, `keep` and `derive`; two runs agree; another namespace or mask key changes every local part; the same addresses under `domain` and `domain_class` share no local part; the local part is not a prefix of the `hash` output of the same value and namespace; `a@Acme.com` and `a@acme.com` give one output and `Alice@x.com` and `alice@x.com` give two; NFD and NFC spellings of a local part give one output; `a@acme.com` and `a@globex.com` differ in class mode; 10,000 distinct addresses give 10,000 outputs | key on the local part only; drop `keep` from the label; drop the case fold; drop NFC | S3 |
| T9 | Unchanged configs: for the pinned configs of the plan tests with no `email_mask`, `checks_passed`, the config-only result, the serialized plan and the plan hash equal literals captured at the base commit. In S3: the catalog row has `offer_in_wizard=False` and no starter config or disguise names the strategy | add a `checks_passed` name | S2, S3 |
| T10 | Declines: the unified slice records `kernel_less_per_row_text` and writes the reference bytes; forced out of core is refused with the existing codes (payload, key, single table); the `auto_chunk` lane declines and writes the reference bytes; both direct chunked entries refuse with `strategy_not_chunk_safe`; `stream` raises `streaming_unavailable` for a single table; the membership test reads the live registries | remove the family row; add the strategy to the out-of-core work set | S3 |
| T11a | One FK job with the column as key and as payload: `full_frame` and `sequential` write equal tables and the child key equals the parent's output | make the child run its own handler under another namespace | S3 |
| T11 | Relationships end to end, on `full_frame`, `sequential` and `auto` with `out_of_core_threshold_rows=1`, on one mixed fixture (every row of 3.2, nulls, malformed): a matched child key equals the parent's output; an orphan row under each of `remap` (masked by section 3), `preserve` and `warn` (source cell, and the orphan warning for `warn`), `fail` (`orphan_fk_violation`, nothing published); a child cell that differs from its parent only in domain case under `remap` equals the parent's output; a composite key, a three-table chain and a self-reference with equal ends; a chain `preserve` then `fail` and a chain `preserve` then `remap` are refused at plan, and `preserve` then `preserve` and `remap` then `fail` run; a parent key holding two addresses that differ only in domain case fails with `primary_key_duplicates_introduced`; mismatched ends are refused on every route before a read; forced `out_of_core` and `stream` are refused with the codes of 7.3; the unified slice on and off | make one route skip the case fold; let `preserve` rows through the handler | S4 |
| T12 | Post-run checks: the residual-PII verifier grades the email hit `info` and fails a column that is 75% unchanged; `leak_check` fails a column the strategy did not change; the leakage scan passes with free-mail domains kept, under `post_validation_enforce`; no sample of the column is in the report | remove either residual-PII row; add the strategy to `FRESH_TEXT_STRATEGIES` | S4 |
| T13 | Type round trip: every text cell of the matrix on the full-frame route is `typed:string`, the dictionary cell included; every non-text cell is a pinned refusal with its code on both routes | let a binary column through | S3 |
| T14 | Chunked lane: for chunk sizes 1, 2, 7 and one chunk, the `auto_chunk` lane, both direct entries and `execution_mode="stream"` (single table; FK job with the column as payload) write bytes equal to the full-frame output in both modes; the per-chunk malformed counts sum to the full-frame count | key the token on the chunk-local row index | S5 |
| T14c | `test_non_text_cell_in_a_later_chunk_fails_and_publishes_nothing`: a column of `unknown` shape whose first chunk is text and whose third chunk holds one integer cell fails with `runtime.email_mask_requires_text`; the target holds no output of the table and no earlier chunk | drop the per-cell type test; commit chunks as they finish | S5 |
| T15 | Chunked relationship gate: an `email_mask` edge with equal ends is declined with `chunked_fk_parent_strategy_not_self_mask_safe`; `auto` then writes the sequential output; `stream` raises `streaming_unavailable`; the direct chunked entries refuse | add the strategy to the gate's self-mask set | S5 |

Test scope:

```text
Tiers:        T0, T1 per slice
Named tests:  tests/unit/email_mask/, tests/unit/strategy_catalog/, tests/unit/plan/checks/test_required_settings.py,
              tests/native/test_draw_sites_catalogue_pinned.py, tests/native/test_draw_site_inventory_coverage.py,
              tests/native/test_column_access_surfaces.py, tests/native/test_obs2_decline_records.py,
              tests/unit/execution/test_technique_class.py, tests/unit/execution/test_mixed_admission_core.py,
              tests/unit/providers_v2/test_distribution_behavior_metadata.py,
              tests/unit/detection_verification/postscan/test_distribution_preserved_facts.py,
              tests/unit/execution/test_multi_table_gates.py, tests/unit/validators/test_leak_check.py,
              tests/unit/support/test_bundle_fields.py, tests/secret_providers/test_keyed_columns.py,
              tests/parity/type_roundtrip/, tests/unit/test_reason_registry.py
Guards:       tests/sentry/ (module size, package fan-out, import layers, kernel-less families, config rejection codes,
              strategy docs, config refusal text, reason registry, reason minor fixtures, secret census, tag census,
              proof manifest, nested site walker); scripts/dev/ratchet_check.py for the approval rows
Triggers:     a new derivation label and new reason identities: the reason-registry and tag-census suites
Full suite:   on the head of S2, S3 and S5
```

## 15. Compatibility

- Adding a strategy is additive (compatibility contract section 5). For every existing config this is class A: no output, plan, hash or warning changes.
- New public facts, all additive: the strategy name, the option `keep` with its two words, eleven reason identities and one route decline code (`since=UNRELEASED` until release prep stamps them), one `StrategyKind` member, one derivation label.
- From the release that ships the strategy, these are determinism surface (contract 3.3) and change only under class C: the label `\xff\x10email_mask/key/v1` and its `keep` framing, the token input (NFC, the domain's ASCII case fold), the 20-hex width, the label rule, the classifier rules, the three class domains, `unknown.invalid` and the free-mail list.
- A later relaxation is additive: admitting `when`, a nested child, a `from_parent` child, a kept non-ASCII domain through IDNA, a new list name, a chunked route for relationship keys.
- If the general relationship rule of 7.4 replaces `plan.email_mask_relationship_ends_differ` before the release that ships the strategy, the code is never released; after that release the code is retired by the registry's retirement rule.
