# Strategy catalog

A column's `strategy` (mask mode) or `type` (generate mode) selects how its
values are transformed or built. This page is the narrative companion to the
auto-generated API reference: what each strategy does, when to reach for it,
and the key parameters it reads from the column config.

Parameters not named here fall back to documented defaults. A value that a strategy cannot use
is refused, not ignored; "Option values" lists the options that are checked before a run.
Strategies marked "needs namespace" require a `namespace` on the column; that namespace is
what keeps masked values stable and joinable.

## Unknown options

A column's `provider_config`, and the `strategy_config` of a `nested` child, take only the options
that the strategy reads. Any other key is refused at plan compile with `strategy_option_unknown`
(`text_redact`, `text_mask` and `nested` have their own codes, given in their sections), before any value is masked. `decoy validate`, `compile_plan` and `run_pipeline` refuse the same config.
The message names the strategy, lists the options it takes and suggests the closest one. It does not
repeat the key that was written. The path names the table, the column and the mapping that holds the
key.

A `faker` column takes `pool_size`, `locale`, `letter_case` (see [Letter case](#letter-case)) and
the options of its provider:

| Provider | Options |
|---|---|
| `person_email` | `domain`, `safe` |
| `person_dob` | `minimum_age`, `maximum_age`, `tzinfo` |
| `address_zip` | `formatted` (locale `pt_BR` only) |
| `lorem_text` | `max_nb_chars`, `ext_word_list` |
| `random_int_range` | `min`, `max`, `step` |
| `random_choice` | `elements` |
| `synthetic_member_id`, `synthetic_plan_id` | `text` |
| `synthetic_mrn` | `mrn_digit_count`, `mrn_alpha_prefix`, `allow_leading_zero` |
| `synthetic_ndc` | `ndc_segment_layout` |
| `composite_name_email`, `composite_person` | `email_format`, `domain_pool` |
| `composite_city_state_zip`, `composite_address` | `keep` |
| `composite_custom` | `bundle` |
| every other built-in provider | none |

The `composite_` providers do not take `pool_size` or `locale`: their draws use a fixed pool size
and locale. A composite writes its members, so a member takes the options of the composite only,
whatever strategy it names.

An item of a `composite_custom` bundle takes `column`, `provider` and `config`, and its `config`
takes the options of the item's provider. The `bounds` of a `derived` column take `min` and `max`.

The options of a provider that you registered yourself are not checked, because the engine does not
know them. This includes a built-in provider name that you bound to your own function or adapter.
Pass the same `registry` to `run_config_only_checks` and to the run, so both know your adapter.

## Option values

These options are checked before a run, for a column and for a `nested` child. The message names the
strategy, the option and the valid values, and does not repeat the value that was written. The path
names the table, the column and the option. `decoy validate`, `compile_plan` and `run_pipeline` refuse
the same config.

| Option | Valid values | If not set | Null |
|---|---|---|---|
| `geo_generalize.type` | `zip`, `lat_lng` | refused | refused |
| `geo_generalize.cascade` | a list of the levels of `type` that ends with `suppress`; `suppress` is in it once | refused | refused |
| `geo_generalize.k_threshold` | a whole number of 2 or more | `20000` | refused |
| `fpe.preserve_separators` | `true`, `false` | `true` | refused |
| `fpe.validate_luhn` | `true`, `false`; without a `checksum`, `true` needs a charset of digits only | `false` | not set |
| `truncate.from_end` | `true`, `false` | `false` | not set |
| `code_set.code_set` | `hcpcs`, `icd10`, `mcc`, `ndc`, or your own name with a `customer:` source | refused | refused |
| `code_set.chapter_preserve` | `true`, `false` | `false` | not set |
| `code_set.mode` | `mask`, `gen` | `mask` | refused |
| `bucket_perturb.bucket` | `week`, `month`, `quarter` | `month` | refused |
| `categorical.weights` | one number for each category: finite, not negative, with a finite sum above 0. A positive weight so small that it gets no slot of the draw, below about one millionth of the total, is refused; 0 means never drawn | each category has the same chance | not set |
| `joint_mask.reference` | a shipped `joint_mask` table, or `customer:` and the path of your table | refused | refused |
| `joint_mask.key_by` | text; in mode `mask`, a column that the table declares | refused | refused |
| `faker.locale` | a locale that Faker has for the provider, in each spelling that Faker reads | the default locale | not set |
| `fpe.charset` | `digits`, `alpha`, `ALPHA`, `alphanum`, `ALPHANUM`, or a text of 2 or more different printable ASCII characters; it covers the characters that the `checksum` needs | `digits` | refused |
| `fpe.checksum` | `luhn`, `npi`, `vin`, `isbn13`, `ean13`, `gtin` | no checksum | not set |
| `fpe.fpe_join_group` | text that two or more `fpe` columns share; a `nested` child counts as a member | no group | not set |
| `truncate.length` | a whole number of 1 or more | refused | refused |
| `hash.truncate` | a whole number of 1 or more; more than 64 keeps the whole token | the whole token | not set |
| `code_set.corpus_source` | `shipped`, or `customer:` and the path of your file | `shipped` | not set |
| `bucketize.format` | `lower`, `range`, `midpoint`, in any letter case | `lower` | not set |
| `bucketize.declared_integer_output` | leave it out: the engine sets it from `logical_type` | set by the engine | not set |
| `date_shift.group_by` | a column that the table declares | no group | not set |
| `grouped_series.group_by`, `order_by` | two different columns of the table | refused | refused |
| `grouped_series.start` | a whole number | `0`, or `1` for `monotone_walk` | refused |
| `grouped_series.step`, `max_step` | whole numbers of 0 or more, with `step` not above `max_step` | `1` and `10` | refused |
| `group_key.group_by` | a column of the table | refused | refused |
| `group_key.length` | an even whole number from 8 to 64 | `16` | refused |
| `group_key.prefix` | text | empty | refused |
| `text_mask.token` | text | `[REDACTED]` | refused |
| `derived.expression` | the text of an expression, or a number | refused | refused |
| `derived.bounds` | a mapping of `min` and `max` and no other name; each is a number, the text of a number or null, and `min` is not above `max` | no bounds | not set |
| `derived_aggregate.column`, `windowed_date.anchor` | a column of the table | refused | refused |

The options of the built-in providers are checked in the same way, for a `faker` column, a composite
group and an item of a `composite_custom` bundle:

| Option | Valid values | If not set | Null |
|---|---|---|---|
| `composite_name_email`, `composite_person`: `domain_pool` | a list of one or more texts | the built-in domains | not set |
| `composite_name_email`, `composite_person`: `email_format` | text with no placeholder but `{first}`, `{last}` and `{domain}`, or one character of them, such as `{first[0]}`; each configured domain and a name of two letters have that character | `{first}.{last}@{domain}` | refused |
| `person_email.domain` | text | no fixed domain | not set |
| `person_email.safe` | `true`, `false` | `true` | refused |
| `person_dob.minimum_age`, `maximum_age` | whole numbers from 0 to 2024, with the minimum not above the maximum | `0` and `115` | refused |
| `address_zip.formatted` | `true`, `false`, with the locale `pt_BR` | `true` | refused |
| `lorem_text.ext_word_list` | a list of one or more texts that can stay below `max_nb_chars`, see below | the words of the locale | not set |
| `lorem_text.max_nb_chars` | a whole number of 5 or more | `200` | refused |
| `synthetic_member_id.text`, `synthetic_plan_id.text` | text with one or more of the placeholders `#`, `%`, `$`, `!`, `@` | `MBR########`, `PLN######` | refused |
| `synthetic_mrn.mrn_digit_count` | a whole number of 1 or more | `8` | refused |
| `synthetic_mrn.mrn_alpha_prefix` | text | empty | refused |
| `synthetic_mrn.allow_leading_zero` | `true`, `false` | `false` | not set |
| `synthetic_ndc.ndc_segment_layout` | `[4, 4, 2]`, `[5, 3, 2]`, `[5, 4, 1]`, `[5, 4, 2]` | `[5, 4, 2]` | not set |

A `lorem_text` whose word list never fits its limit cannot be drawn. With `max_nb_chars` below 25, no
text of `ext_word_list` is empty and one is shorter than the limit. From 25 on, the shortest sentence is
shorter than the limit: the shortest text in title case, two more of the shortest text, and the spaces
and full stop of the locale.

`person_email` draws with Faker when `domain` or `safe` is set, also when the `mimesis` extra is
installed, because Mimesis does not take these options.

A number or a boolean in quotes is text, so `k_threshold: "20000"` and `from_end: "false"` are
refused. Write them without quotes. A `customer:` file is opened by the run, not by `decoy validate`.

An option with a reason code of its own keeps it (for example `geo_generalize_invalid_cascade_level`).
The others are refused with `strategy_option_value_invalid`. The `locale` and the options of a provider
that you registered yourself are not checked.

## Output rules

This section is the written rule for what a mask strategy outputs. The rule defines
correct output. Agreement with the pandas route is a parity metric: a route that
differs from pandas is not wrong for that reason alone, and new native code must not copy
a pandas quirk. Where a route and the rule disagree, the rule decides. If the pandas
behavior is wrong and the fix is cheap, fix it. Otherwise record the difference in
`tests/parity/SEMANTIC_DIFFERENCES.md`.

**Output type.** `masked_output_type` (`src/decoy_engine/execution/out_of_core/_mask.py:214`)
resolves a column's Arrow type for the strategies it covers: `fpe`, `text_redact`,
`categorical`, `text_mask`, `code_set`, `bucket_perturb`, `hash`, `faker`, `truncate`,
`redact` and `passthrough`. That is the resolver's type, not a promise about every emitted
schema. `hash` and `truncate` resolve to `string`. `redact` takes the type of its replacement
value. `passthrough` keeps the source type. `faker` resolves to `string` unless its computed
draw states another type. For any other strategy the resolver raises
`out_of_core_strategy_unsupported` (`_mask.py:251`), and those strategies keep the type their
route gives today.

Known exceptions in emitted schemas: the full-frame route emits `float64` for an empty
tokenizing column and Arrow `null` for an all-null one (`_shadow_assembly.py:84`), and a
streaming passthrough can narrow `large_string` to `string` (`_mask.py:178`). Cross-route
agreement on degenerate types is planned under OS-D. An empty `group_key` column is `string`
on the native chunked route (`tests/native/test_chunked_group_key_parity.py:509`) and `float64`
on the full-frame route (`tests/physical/test_shadow_group_key.py:510`). `group_key` is outside
the resolver's domain.

**Null and NaN.** A null source cell stays null unless its section says otherwise.
`derived` fills a null target from its inputs. `group_key` gives a null group value a key
(today from its text form, see the decisions of 2026-12-02 below). NaN handling differs by route
today. A positional `faker` on the native path skips the draw for a NumPy-backed NaN and
draws for a valid Arrow-extension NaN. `code_set` maps NaN to null
(`src/decoy_engine/kernel/_code_set.py:35`). Planned for 1.x (OS-7b): a positional `faker`
reads NaN as a value on every route.

**Row count and order.** A mask keeps the row count and the row order. Job-level
quarantine is separate (see the job-level config section on validators and quarantine).

**Determinism.** Within one execution path, the same input, mask secret, namespace and config
give the same output. Across paths the values match, except for the exception in section 3.3
of the compatibility contract: Python and companion paths can normalize Unicode differently,
so the same input can give different hash tokens.

**Decided 2026-12-02.** Each rule below is the target. The current build differs
where noted, until the named slice lands.

- A null `group_by` value gets a null group key, not a key shared by all null rows. The
  current build keys a null group value from its text form (see `group_key`). The change
  lands with GROUP-KEY-NULL.
- A multi-parent foreign-key job whose parent key types differ runs sequential, not
  out-of-core, on every auto path: the full-frame estimate fits, does not fit or cannot be
  priced, and the row-count rule with byte-estimate routing off. A forced
  `execution_mode="out_of_core"` run is refused before anything is published.
- A positional `faker` treats NaN as a value. The current build decides missingness from
  the pandas dtype (`src/decoy_engine/execution/native/_faker_null_mask.py`). The change
  lands with OS-7b.
- `code_set` spells a non-string source with Python `str()`: integer `7` gives `"7"`,
  float `1.0` gives `"1.0"`, and boolean `True` gives `"True"`. This is the spelling the
  current build uses (`src/decoy_engine/kernel/_code_set.py:31`).
  Mask mode on an integer column that holds a null now spells `7` as `"7"` too, not `"7.0"`.

## Mask strategies

List each column once per table and declare each table once. A repeated column name in a
table is refused with `column_duplicate`, and a repeated table name with `table_duplicate`
(both at the later entry), because the later entry would otherwise win and a `redact` could be
silently replaced by a `passthrough`.

[capability-matrix](capability-matrix.md) lists every mask strategy and is
generated from the strategy registry. This page has a section for each of
them. `passthrough` and the internal composite handler share the last section.

### faker

Replaces each value with a synthetic value drawn from a named provider (for
example `person_email`, `person_first_name`). By default the rule is keyed by the
source value: the same source value maps to the same synthetic value within a
namespace, whatever the row order, the rows in the run or the route, which keeps
joins intact. It needs the mask secret; with none the run refuses with
`keyed_strategy_requires_secret` before it reads any source. Without a `namespace`
a column uses a scope named by its provider, locale, pool size and build config
(`kind/<provider>/<locale>/<pool_size>/<digest>`), so columns of one provider with
the same settings agree. A `namespace` (or a `namespaces:` block or relationship) outranks that
default. All value-keyed columns of one provider, locale and pool size share one built pool; the namespace only changes which entry a value picks. Adding a
`namespace` later changes that column's values once. A value-keyed draw follows
the mask key, not the job seed: changing only the seed keeps the output, and
changing the mask secret moves it. Two environments agree when they share the
mask secret (pinned by `test_f4_value_keyed_draw_ignores_the_job_seed_and_follows_the_mask_secret`
in `tests/parity/test_phase_d_faker_seq_real.py`).

A masking `faker` rule is keyed by the source value in every cardinality mode (`reuse`,
`unique`, `match_source_cardinality` and `scale_source_cardinality`), so it always needs the mask
secret. Writing `deterministic: false` on it is refused with `faker_requires_value_key`: a
position draw would give equal values different outputs and break joins. A `coherent_with` group
is keyed as a whole: the key is the tuple of all its source members (see Composite groups below).

The three set-level modes read the whole set of distinct source values, so a repeated value, a
removed duplicate or a different row order does not move a value's place.

- `unique` and `match_source_cardinality` place the distinct values one to one in the pool. The
  values are placed in a fixed order derived from the mask key. Each takes its own keyed slot, or
  the next free slot after it when an earlier value already holds that pool value. They refuse with `uniqueness_impossible` before any output when the
  pool holds fewer distinct values than the column has distinct sources. The out-of-core route
  declines them.
- `scale_source_cardinality` keeps each value's fixed draw. It then checks the whole set. At a
  scale of 1 or more every distinct source must land on its own pool value. Below 1 the distinct
  pool values drawn may not exceed the scaled target. Otherwise the run refuses with
  `uniqueness_impossible` before any output. It never repairs a collision by moving a value.

A masking `faker` pick never delivers the row's own source value (decided 2026-12-21). This holds for
pooled providers in all four modes, and for `random_choice` and `random_int_range` in `reuse`, the
only mode they accept. Nested children get the same check. `uuid` does not draw from a set, so the
check does not apply to it. When
the keyed pick lands on the row's own value, the engine makes a second keyed pick over the other
values. The second pick uses the namespace plus `/computed:own-value`. A value whose first pick was
not its own keeps its output in `reuse`. In `unique` and `match_source_cardinality` a changed pick
can move the slot of another value.

A value is also the row's own when it differs only in letter case or in outer or repeated spaces:
`RIVERA`, `rivera` and `"Rivera "` are all `Rivera`, and `STRAUSS` is `Strauß`. The comparison is
canonical caseless matching (Unicode Standard, section 3.13.5), with the dotted and the dotless i
as one letter. Accents and punctuation still keep values apart: `Jose` is not `José`, and `ONeill`
is not `O'Neill`. Numbers and dates compare as before. `code_set`, `categorical` and `shuffle` do
not use this comparison.

The replacement set must hold two values that differ under this comparison. The run refuses before
any output in three cases:

- `own_value_no_alternative`: the set holds fewer than two distinct values, or every value in it
  matches the source.
- `own_value_forced_swap`: the set holds exactly two values and the source holds one of them.
- `own_value_comparison_unproven`: for a small set, the key comparison and the leak checks disagree
  about which values are equal.

On the whole-frame and pandas routes the error names the table and column. On the native route it
reads `masking draw` and names neither. No error quotes a value.

Composite groups (`coherent_with`) follow the same rule from NO-OWN-VALUE S3a (decided 2026-12-23).
These members are picked from a pool and never delivered as the row's own source value:

| Composite | Members the rule covers | Left as is |
|---|---|---|
| `composite_name_email` | `first_name`, `last_name` | `email` is built from the delivered names, the domain pick is unchanged |
| `composite_person` | `first_name`, `last_name`, `dob` | `email` is built from the delivered names, the domain pick is unchanged |
| `composite_provider` | `provider_name`, `practice_address` | `npi` |
| `composite_custom` | every bundle slot (1 to 4) | none |
| `composite_address` | `street_address` | the locality, which has its own exclusion (see Address groups) |

The rule covers the picks named above. It does not cover `joint_mask`, which takes a whole row of the
reference table by key, or the `faker` spans of `text_mask`, which are drawn by key from the span.

A member whose source cell is null stays null. Members compare as above, so a source in capitals
never gets the same name back. The second pick uses the group namespace plus
`/computed:own-value`, and a member whose first pick was allowed keeps its output. A
`composite_custom` slot with fewer than two distinct values, or two values that include the source,
refuses with `own_value_no_alternative` or `own_value_forced_swap`. Composite errors read
`masking draw` and name no table or column, on every route, the whole-frame route included. A lone
`composite_address` or `composite_city_state_zip` column now also excludes the source values of the
group roles it does not list, so its locality can move once.

#### Letter case

`provider_config: {letter_case: upper}` sets the case of the fakes a column delivers. In a `nested`
column, write it in the `strategy_config` of the `faker` child. The words are `upper`, `lower`,
`title` and `sentence`. To keep the provider's own case, leave the key out.

| Word | Rule | `O'NEILL` | `3rd STREET` |
|---|---|---|---|
| `upper` | every letter in capitals | `O'NEILL` | `3RD STREET` |
| `lower` | every letter small | `o'neill` | `3rd street` |
| `title` | the first character of each word in title case | `O'Neill` | `3rd Street` |
| `sentence` | the first letter that begins a word in title case | `O'neill` | `3rd Street` |

The map is full Unicode case mapping of the whole value, with no locale: `straße` is `STRASSE` under
`upper`. A word is a run of letters and digits (and the marks on them), so an apostrophe or a hyphen
ends it: `title` gives `O'Neill` and `Smith-Jones`, and also `John'S`, `Mcdonald` and
`John@Example.Com`.

- The draw is the one the column makes without the option, so the output is the cased form of that
  output, except where a cased fake meets the own-value rule or a uniqueness mode.
- The own-value rule above holds for the cased fakes: none is the source value in any letter case.
- `unique`, `match_source_cardinality` and `scale_source_cardinality` count the cased values. Two
  fakes that become one count once, so raise `pool_size` on `uniqueness_impossible`.
- Rows that a `when` leaves alone keep the source text as written.
- A cased value can be longer than the plain one (`ß` becomes `SS`). A fixed-width target refuses a
  value wider than its column and publishes nothing.

These providers take it: `person_name`, `person_full_name`, `person_first_name` (and `_female`,
`_male`), `person_last_name`, `person_email`, `address_street`, `address_city`, `address_state` and
`lorem_text`. Every other strategy and provider, and a column in a `coherent_with` group, refuses
it with `letter_case_unsupported`. Any other value, `null` included, is refused with
`letter_case_invalid`. A provider that you bound to one of these names and that returns a value
which is not text stops the run with `letter_case_requires_text`. For a relationship key, see
[relationships](relationships.md#letter_case-on-keys).

A generated column takes it too, as a flat key: `{type: faker, faker_type: city, letter_case: upper}`.
The value is the cased form of the one drawn without the key, `unique: true` counts the cased text,
and a `reference` column copies the parent's cased key. These `faker_type`s take it: `first_name`,
`last_name`, `name`, `prefix` and `suffix` (each also `_female`, `_male`, `_nonbinary`), `job` (and
`_female`, `_male`), `company`, `user_name`, `address`, `street_address`, `street_name`, `city`,
`state`, `country`, `email`, `safe_email`, `free_email`, `company_email` (and the `ascii_` forms),
`word`, `sentence`, `paragraph` and `text`. Every other type refuses it with
`letter_case_unsupported`; other generators do not know the key.

- `provider`: the provider name (required). Providers come from the engine's
  default registry.
- `namespace`: scopes determinism and joinability. Omitted on a value-keyed rule, it is
  `kind/<provider>/<locale>/<pool_size>/<config digest>`, so two columns with the same
  provider and settings share fakes. Set it to keep a column's fakes apart.

Deterministic `faker` is a keyed many-to-one pick. Each source value selects one
slot of a fixed pool, so two distinct source values can share one output. With
the default pool of 10,000 slots, 1,000 distinct sources already share about 50
slots, and a name provider's pool holds fewer distinct values than its size. A
larger `pool_size` lowers the rate and a smaller one raises it. `allow_collisions`
only states this explicitly. For a one-to-one mapping inside a format domain use
`fpe`. Untruncated `hash` and `tokenize` are collision-resistant, and a
`truncate` makes collisions likely again. A `--post-validate` run reports, for
each deterministic `faker` column that is not `unique` and has no `when:`, how
many distinct source values were lost to shared outputs (the warning
`cardinality_collisions`, with counts and no values). A `when:` column is not
reported, because its unmasked rows keep their source values.

Use it for names, emails, phone numbers, addresses, and other fields where you
want realistic-looking replacements rather than a redaction.

Three providers draw their value from the key instead of a pool: `uuid`,
`random_int_range` and `random_choice`. They build no pool, so `pool_size` has no
effect on them, and they take only the `reuse` cardinality mode (`unique`,
`match_source_cardinality` and `scale_source_cardinality` are refused at compile).
Deterministic mode keys the draw on the source value and the namespace, so equal
sources give equal outputs on both sides of a key. Non-deterministic mode keys it
on the row number, never on the source value. In both modes a null source stays null.

- `uuid` writes an RFC 9562 version 4 string. It takes no arguments.
- `random_int_range` writes an integer from `provider_config` `min`, `max` and
  `step` (defaults 0, 9999 and 1; whole numbers only, `max` not below `min`,
  `step` at least 1, at most 2^56 values, all inside the signed 64-bit range).
- `random_choice` writes one of `provider_config.elements`, a non-empty list of
  strings, whole numbers, floats or booleans of one type (default `a`, `b`, `c`).
  The output column has that type.

A namespace may not contain `/computed:`; the engine adds that suffix to keep
these draws apart from pool draws in the same namespace.

A draw whose output is exact `string` (`uuid`, and `random_choice` over strings) also
runs on the sequential route's kernels, and on the out-of-core route when it is
deterministic and its source is a string. The values equal the whole-frame run.
`random_int_range` and a `random_choice` over numbers or booleans do not take those
routes, because their output is not a string: sequential masks them on the whole
frame, auto routing falls through to the whole frame, and a forced out-of-core run
refuses them before it writes anything
(`out_of_core_faker_computed_output_type_unsupported`). The chunked and unified
routes do not run computed draws; an auto-routed job runs the whole frame.

`lorem_text` builds a pool of Faker paragraphs and runs like the other pool providers.
`address_full` is still refused at compile.

### hash

Produces a deterministic, joinability-preserving token:
`derive(mask_key, namespace, value).hex()`, optionally truncated. The same source
value yields the same token within a namespace, byte-stable across runs and
processes. Nulls are preserved. Needs a namespace and a mask secret.

- `truncate`: positive int; keep only the first N hex characters.

An integer column is hashed on its exact integer values, including one that holds
nulls (a null stays null), and the token is the same on every execution route. A
conditional (`when:`) hash of an integer column is not supported yet: the job is
rejected with `gated_hash_on_integer_unsupported` before that table is masked. Hash
the whole column, or stringify it upstream and hash the text.

Use it for opaque identifiers (SSN, MRN, account number) that must remain
join-stable but not human-readable. An untruncated token is collision-resistant,
so two distinct values sharing a token is negligible but not impossible. A
`truncate` makes collisions likely again as it gets shorter.

Text normalization and the compute path. Before hashing, text is normalized
with Unicode NFC so that two encodings of the same characters hash alike. The
token is byte-stable for a given value within one compute path. The compiled
companion (Rust) and the pure-Python path can ship different Unicode versions,
so for text that contains a codepoint assigned in a Unicode version newer than
the running Python's, the two paths can produce different tokens for the same
value. The companion result is the canonical one. Plain text (ASCII, common
scripts, older emoji) hashes identically on both paths. A dataset masked
entirely on one path is internally consistent; if you first mask on a
Python-only install and later mask new rows on a companion-present install (or
the reverse), those rare values can fail to join across the two runs. To keep
such values join-stable, mask the related data on the same path.

### email_mask

Replaces the local part of an email address with a keyed token and keeps the
domain or its class. Needs a namespace and a mask secret. The init wizard does
not offer it, and no default, disguise or starter config names it.

```yaml
- name: email
  strategy: email_mask
  namespace: user_email
  provider_config:
    keep: domain_class   # or: domain
```

- `keep`: required, `domain` or `domain_class`. It is the only option.
- Output: 20 hex characters, `@`, then the domain. The token derives from the
  mask key, the namespace, `keep`, and the cell after Unicode NFC normalization
  with the domain in ASCII lower case. Equal inputs give equal outputs, the two
  `keep` words give unrelated tokens, and no token equals a `hash` output.
  Outputs are not collision-resolved.
- A cell with a usable domain is one with a non-empty part before the last `@`
  and, after it, two or more dot-separated labels of ASCII letters, digits and
  inner hyphens, at most 63 characters each and 253 in total, with a last label
  that is not all digits. Every other cell is written as
  `<token>@unknown.invalid`, and the run carries one
  `email_mask_malformed_values` warning with their count.
- `keep: domain` writes the domain in ASCII lower case. Every row keeps its real
  domain, so the domain frequencies stay, and a domain with few mailboxes, or a
  personal or family domain, can identify one person. Rare domains are neither
  counted nor suppressed. Whatever follows the last `@` is written when it has
  the shape of a domain; top-level labels are not checked.
- `keep: domain_class` writes a domain on the built-in list of large free-mail
  providers as it is, and replaces any other with `gov.example`, `edu.example`
  or `corporate.example`. The rule is a pattern. Government: a last label of
  `gov` or `mil`, or `gov`, `gouv`, `govt`, `gob`, `go` or `mil` before a
  two-letter last label in a domain of three or more labels. Education: a last
  label of `edu`, or `ac` or `edu` in the same position. Everything else is
  corporate. It shows which rows use which listed provider, and whether each
  other row matched the government pattern, the education pattern or neither.
  A provider that serves one country shows the likely country.
- Both settings write addresses at real domains (`domain_class` for free-mail
  rows), so a system that receives the output must not send mail to it. Use
  `domain_class` unless the exact domain is needed, and `hash` or `faker` when
  no part of the domain may leave.
- Nulls stay null. Every other cell must be text.
- A child key with no parent under `orphan_policy: preserve` or `warn` is left
  unmasked; use `remap` for a column that must hold no source address. The two
  ends of a relationship must declare the same `email_mask` column settings.

Refused at plan: a `keep` other than the two words
(`email_mask_keep_invalid`), another option (`email_mask_option_unknown`), a
missing namespace (`email_mask_requires_namespace`), a column setting outside
`name`, `strategy`, `namespace`, `provider_config`, `cardinality_mode` and
`deterministic` (`email_mask_setting_unsupported`), use as a `nested` child
(`email_mask_unsupported_in_nested`) and relationship ends that differ
(`email_mask_relationship_ends_differ`). A cell that is not text stops the run
with `email_mask_requires_text`.

### ip_prefix

Writes, for an IPv4 or IPv6 address, another address of the same family with the
same leading bits. Needs a namespace and a mask secret. The init wizard does not
offer it, and no default, disguise or starter config names it.

```yaml
- name: client_ip
  strategy: ip_prefix
  namespace: client_ip
  provider_config:
    keep_bits_v4: 16
    keep_bits_v6: 48
```

- `keep_bits_v4`: required, an integer from 0 to 24. The leading bits of an IPv4
  address that are kept.
- `keep_bits_v6`: required, an integer from 0 to 64. The leading bits of an IPv6
  address that are kept. These two are the only options.
- Output: the source's first `k` bits, then another host of the same prefix. It
  is never the source address, and two addresses of one family never give one
  output. Equal addresses give equal outputs under one mask key, namespace and
  keep length, in any text form, so columns join on them with no relationship
  declared.
- Text written: IPv4 in dotted decimal; IPv6 in the form of RFC 5952 with every
  field hexadecimal. An IPv4-mapped IPv6 address is read and written as IPv4.

| Source cell | Written (`keep_bits_v4: 24`, `keep_bits_v6: 64`) |
|---|---|
| null | null |
| `198.51.100.23`, `::ffff:198.51.100.23` | `198.51.100.H`, one output for both |
| `2001:DB8::1`, `2001:0db8::0001` | `2001:db8::H`, one output for both |
| `10.0.0.1`, `127.0.0.1`, `224.0.0.251` | the same `/24` with another host |
| leading zeros, white space, a zone, a prefix length, a port, brackets, a host name, a list, the empty string | `0.0.0.0` |
| a cell that is not text | the run stops |

A run that wrote `0.0.0.0` for such cells carries one
`ip_prefix_malformed_values` warning with their count.

The kept prefix is public by your choice. What is left to hide behind:

| `keep_bits_v4` | Hosts in a prefix | Candidates for one output | Rule |
|---|---|---|---|
| 0 | 4 294 967 296 | 4 294 967 295 | accepted |
| 8 | 16 777 216 | 16 777 215 | accepted |
| 12 | 1 048 576 | 1 048 575 | accepted |
| 16 | 65 536 | 65 535 | accepted |
| 24 | 256 | 255 | accepted, the longest prefix |
| 25 to 30 | 128 to 4 | 127 to 3 | refused |
| 31 | 2 | 1: the output names its source | refused |
| 32 | 1 | the output would be the source | refused |

| `keep_bits_v6` | Hosts in a prefix | Rule |
|---|---|---|
| 0 to 64 | `2^128` to `2^64` | accepted |
| 65 to 128 | below `2^64` | refused: the last 64 bits are the interface identifier (RFC 4291 section 2.5.1), which can hold a device's hardware address |

No setting admits a longer prefix.

**What this hides and what it does not**

- A prefix with few hosts in use is a small hiding place. Under
  `keep_bits_v4: 24` an output hides its source among 255 addresses; a reader who
  knows which hosts of that network exist has fewer. The engine does not count the
  hosts of a prefix or refuse a sparse one.
- The map is a secret keyed permutation, so a reader without the mask key cannot
  compute it. A reader who knows one source address and finds its row learns that
  one pair and no other.
- Equal addresses are written equal, so the most frequent output of a network is
  its most frequent source, often a gateway or a resolver.
- Distinct addresses of one family are written distinct, so counts of distinct
  addresses per prefix are exact.
- Chosen input. The map is deterministic, so someone who can put rows into the
  source before it is masked, and can read the output, learns the output of every
  address they put in. 255 such rows in one `/24` under `keep_bits_v4: 24` give
  the whole map of that network, so every other output in it is then reversed;
  `2^h - 1` rows do the same for any prefix with `h` host bits. The engine cannot
  tell such rows from others. Do not give one party both a way to add source rows
  and the masked output under the same mask key and namespace; where that cannot
  be excluded, keep a shorter prefix (the rows needed double with each bit) or use
  `hash`.

**What the kept prefix discloses**

- The kept prefix is written as it is: the network of every row, the family of
  every row, and everything that follows from a prefix (an operator, a country,
  an organisation, a private or public range).
- A `/24` kept from a small site, or a `/48` or `/64` kept from one household or
  one tenant, can identify that site with the host part masked.
- A kept IPv6 prefix can hold an IPv4 address, whole or in part. A 6to4 address
  (`2002::/16`, RFC 3056) carries one in bits 17 to 48. A Teredo address
  (`2001::/32`, RFC 4380) carries its server's IPv4 address in bits 33 to 64. An
  IPv4-embedded address under a network-specific prefix (RFC 6052 section 2.2)
  carries the IPv4 address straight after a prefix of 32, 40, 48 or 56 bits, so
  32, 24, 16 or 8 of its bits are inside the first 64. `keep_bits_v6: 32` or less
  keeps none of a Teredo or RFC 6052 address's IPv4 bits; 16 or less keeps none of
  a 6to4 address's. Under the well-known prefix `64:ff9b::/96`, and in an ISATAP
  or IPv4-compatible address, the IPv4 address is in the last 32 bits and is
  replaced.
- The output is a real-looking address inside a real network. It can be an
  address that another host uses, a network or broadcast address, or a reserved
  address. A system that receives it must not connect to it or attribute traffic
  to it.
- A cell that is not an address is written as `0.0.0.0`, so rows that held no
  address are visible as such, and one address per `0.0.0.0/k` prefix can receive
  the same text.
- Keep the shortest prefix the use needs: prefer `keep_bits_v4: 16` or less to 24,
  and `keep_bits_v6: 48` or less to 64. Use `hash` when no part of the address may
  leave.

**Cost.** The work follows the distinct addresses of a frame, grouped by kept
prefix; repeated addresses cost a lookup. The budget is 2 ms per distinct address
and 32 MB beyond the frame, for one frame of 1 000 000 rows holding 100 000
distinct IPv4 addresses spread evenly over the IPv4 space. Reference figures for
that frame, one core:

| `keep_bits_v4` | ms per distinct address | The frame |
|---|---|---|
| 24 | 0.03 | 3 s |
| 16 | 0.51 | 51 s |
| 13 | 1.30 | 130 s |

`keep_bits_v4` 13 to 15 are the costly lengths. A frame whose addresses are each
alone in their prefix costs more per address: up to 8.4 ms at 13. On the chunked
lane each chunk is a frame, so a prefix present in several chunks is paid again in
each. Keep lengths of 0 to 12, and every IPv6 length, cost under 0.5 ms per
distinct address.

The post-run reports show no sample of an `ip_prefix` column.

- A column of text type, or of a type compile cannot see, is accepted. Every
  other type is refused.
- An `ip_prefix` column cannot be a relationship key.

Refused at plan: a keep length that is missing or outside its range
(`ip_prefix_keep_invalid`), another option (`ip_prefix_option_unknown`), a
missing namespace (`ip_prefix_requires_namespace`), a column setting outside
`name`, `strategy`, `namespace`, `provider_config`, `cardinality_mode` and
`deterministic` (`ip_prefix_setting_unsupported`), use as a `nested` child
(`ip_prefix_unsupported_in_nested`) and use as a relationship key
(`ip_prefix_relationship_key_unsupported`). A cell that is not text stops the
run with `ip_prefix_requires_text`.

### tokenize

Reversible tokenization. Each distinct plaintext becomes an opaque token,
`tok_` followed by 32 hex characters, and the plaintext and token pair is
recorded in a token vault so the value can be recovered later. The engine holds
no vault. The platform that runs the job supplies one, so a job with no vault is
refused. Needs a namespace and a mask secret. See
[security/token-vault](security/token-vault.md).

- No options.
- The token derives from the mask key, the column namespace, the text after
  Unicode NFC normalization, and the vault's own derivation scope. The same
  value therefore tokenizes differently in another namespace or another vault,
  and never equals a `hash` output.
- The vault is the identity authority. If it already holds a token for the
  namespace and plaintext, that token is reused, so a value keeps its token
  across jobs.
- Nulls stay null.
- The source column must be a string or object column. A number, date or
  boolean column is refused, not converted.

Refusals, all before any row is written: `tokenize_requires_vault`,
`tokenize_requires_namespace`, `tokenize_requires_string_dtype`,
`tokenize_vault_scope_required` and `token_vault_derivation_unsupported` (the
vault has no usable derivation scope). A vault call that fails stops the run
with `tokenize_vault_error`, which names neither the value nor the token.
Untruncated tokens are collision-resistant: two distinct values sharing a token
is negligible but not impossible.

### fpe

Format-preserving encryption: the output keeps the input's shape (a 9-digit
input stays 9 digits). Built on NIST SP 800-38G FF1 (AES-256). Same value
maps to the same ciphertext within a namespace; byte-stable across runs. Needs
a namespace. FF1 requires a minimum admissible domain
(`radix ** in-charset length >= 1,000,000`); a value whose body falls short
fails the job closed (`fpe_unencryptable_domain`) rather than masking under
an undefined-security domain. See
[docs/security/de-01-ff1-adoption.md](security/de-01-ff1-adoption.md) for the
conformance claim, key/tweak model, and known leakage.

Compute path. On the out-of-core and native-chunked routes, and on the bounded
sequential (FK) route when the companion is installed, an `fpe` PAYLOAD column
on a string source with a supported config runs on the compiled kernel; the
output is byte-identical to the Python handler (FPE does not NFC-normalize, so
there is no Unicode-version nuance). A column with a checksum scheme, a
non-string type, no namespace, or an invalid charset stays on the Python
handler, as does an `fpe` column used as a foreign key. The job's
`sequential_fpe` disposition says which columns ran where.

- `charset`: a named set (for example `digits`) or an explicit character set.
  A degenerate (< 2 char) set degrades to passthrough.
- `preserve_separators`: keep non-charset separators in place (default true).
- `validate_luhn`: keep Luhn-checksum validity for digit charsets (default false).
- `checksum`: scheme name for check-digit recomputation after encryption
  (default: none). When set, `checksum` takes priority over `validate_luhn`.
  After the FF1 permutation rewrites the value body, the engine recomputes
  the check digit in place, so the masked value is valid for the named scheme
  by construction. Determinism is preserved: the same input, key, and scheme
  always produce the same output.

  FPE scheme names (`checksums.validate` and `checksums.calc_check_digit` take
  them too; `iban` is validate-only): `luhn`, `npi`, `iban`, `vin`, `isbn13`,
  `ean13`, `gtin`. The national identifier schemes in `checksums` (`gb_nhs`,
  `ca_sin`, `in_aadhaar`, `au_tfn`, `de_idnr`, `fr_nir`, `es_dni`, `es_nie`,
  `it_codice_fiscale`) are experimental and validate and calculate only; FPE
  refuses them at plan compile with `plan.fpe_checksum_unknown_scheme`. For
  these nine, `validate` accepts spaces, full-width digits and a trailing
  newline, because python-stdnum normalises the value first.

  Valid-by-construction in FPE mode: `luhn`, `npi`, `vin`, `isbn13`, `ean13`,
  `gtin`. Scheme-specific constraints: NPI output pins the 1/2 NPPES leading
  digit (NPPES allocates only 1- and 2-prefixed NPIs); VIN constrains the
  permutation to the VIN alphabet (A-Z excluding I/O/Q, plus digits 0-9, per
  NHTSA 49 CFR Part 565); ISBN-13 pins the 978/979 GS1 prefix.

  Three fail-closed behaviors (no silent passthrough of unmasked data):

  1. `iban`: raises `PlanCompileError(fpe_checksum_iban_unsupported)` at
     plan-compile and `FpeChecksumError` at runtime. Per-country BBAN
     structure enforced by `stdnum.iban.validate` cannot be satisfied by a
     free format-preservation permutation. For validation-only use, call
     `checksums.validate("iban", value)` directly; only FPE checksum mode is
     unsupported.
  2. Unknown or misspelled scheme: raises
     `PlanCompileError(fpe_checksum_unknown_scheme)` at plan-compile. There is
     no silent fallback to plain FPE.
  3. Incompatible charset: a charset missing characters required by the scheme
     (for example, `checksum: vin` with a digits-only charset, which is missing
     the letter characters VIN requires) raises
     `PlanCompileError(fpe_checksum_charset_incompatible)` at plan-compile.
     This prevents a silent no-op where values would pass through unmasked at
     runtime.

Out-of-charset values also fail closed: a value with no in-charset characters
(or, with `preserve_separators: false`, any out-of-charset character) fails
closed with `StrategyError(code=fpe_unencryptable_value)`, which wraps the
internal `FpeUnencryptableError`, rather than emitting the value unmasked or
partially masked. The engine no longer falls back to a non-invertible
covering hash for such values (that fallback was removed in DE-01); see the
[DE-01 FPE remediation design brief](https://github.com/decoy-data/decoy-engine/blob/main/docs/security/de-01-fpe-remediation-design.md)
(excluded from the built docs site; see `docs/conf.py`).

Use it when a downstream system validates the format of an identifier (credit
card, account number) and you cannot change its shape.

#### Keeping a card's BIN (`keep_bin`)

V1+ option, opt-in; no default config sets it. `keep_bin: 6` or `keep_bin: 8`
on an `fpe` column with `checksum: luhn` keeps the card's issuer prefix: the BIN,
or the ISO/IEC 7812-1:2017 8-digit IIN. So brand, issuer and country survive
masking. The digits between the prefix and the check digit are FF1-encrypted,
with the prefix appended to the tweak, and the Luhn digit is recomputed:

```yaml
- name: card_number
  strategy: fpe
  namespace: card
  provider_config:
    checksum: luhn   # required with keep_bin
    keep_bin: 6      # or 8
```

`4539 5787 6362 1486` becomes `4539 57xx xxxx xxxc`: same first six digits,
same spaces, a valid Luhn digit. Separators do not count toward the prefix.
`unmask` reverses a column only when the config proves how every non-null cell in it was made. A
column that fpe made only in part is left as it is, and the report gives it the status
`not_reversed_mixed` with a cause word. The other columns of the table are still reversed, and
`UnmaskResult.warnings` holds one line for each column that was left.

| Column | `unmask` |
|---|---|
| fpe on every row | reversed |
| fpe behind a `when:` | left, `when_gate`. Unmask the rows of the gate on their own, with a config that has no `when:` on the column |
| child of an fpe parent key, `orphan_policy: fail` | reversed with the parent's rule, also when the child says `from_parent` |
| child of an fpe parent key, `remap` | reversed; left, `orphan_policy`, when an orphan got another rule than the matched keys (a chain with no shared `fpe_join_group`) |
| child of an fpe parent key, `preserve` or `warn` | left, `orphan_policy`. If the mask run had no orphans, set `orphan_policy: fail` in the config you unmask with |
| child of a one-way parent key | `irreversible` |
| `passthrough` | `kept`: the column holds its source values. So is a child of a key the run kept. A column that a transform writes, or that a declared cast can turn into null, is `irreversible` |
| not listed under `columns` | `untouched`: the config holds no rule for it, so it is left as it is. A member of a composite key follows its parent key. When a rule masked the parent key, the report says the column may still hold the parent's masked value (a self-reference does not). A listed key that takes its value through an unlisted one says the same and is not `kept` |
| child of parent keys with different fpe rules | left, `several_parent_rules` |
| also written by a `joint_mask` group, or by another column's rule | left, `written_by_joint_mask` or `written_by_another_rule` |

A child comes back in the parent key's spelling: a float key `7654321.0` that matched the integer
`7654321` comes back as `7654321`. A composite key with one null part is masked to nulls in every
part, so the other parts are not recoverable. The report counts the rows whose key is null on every
column of the key, and none of those columns is `untouched` or `kept`.

The output is deterministic and reverses with `unmask`. An `fpe` column is reversed by the
build that masked it: `unmask` has no way to tell which build that was, and an `fpe` column masked
by another build can come back wrong with status `reversed_unverified`. Within a column,
different cards always get different masked numbers.

- Only an absent key or `null` means off. Any other value than the integer 6
  or 8 is refused at plan compile (`fpe_keep_bin_invalid`), and so is
  `keep_bin` without `checksum: luhn` and the `digits` charset
  (`fpe_keep_bin_requires_luhn`) or on a strategy other than `fpe`
  (`fpe_keep_bin_non_fpe_strategy`). Join-group members must agree on it.
- FF1 needs at least six encrypted digits, so a card needs at least 13 digits
  with `keep_bin: 6` and 15 with `keep_bin: 8`. A shorter one fails the job
  closed (`fpe_unencryptable_domain`). More than 19 digits (not an ISO/IEC 7812
  card number) fails with `fpe_checksum_unsupported`. A card that fails Luhn
  fails with `fpe_checksum_invalid_source`.
- The last four digits are not kept: they include the check digit, and a
  16-digit card would then leave too few digits for FF1.
- It runs on the Python handler on every route; every native route declines it
  with `fpe_checksum_not_native`.

What the kept prefix reveals is in
[what-we-cannot-prove.md](what-we-cannot-prove.md#a-card-mask-that-keeps-the-bin-reveals-the-issuer).

### date_shift

Shifts each date by a keyed per-value offset within a bounded range. The offset is
never 0 days, so a masked date is never the real date of its row. The offset
derives from the mask key (the admitted mask secret, at least 32 bytes), so a
run with no mask secret is refused before any source is read. Same source date
maps to the same shifted date within a namespace (without `group_by`); byte-stable
across runs for the same secret. Null values are left as-is. A non-null value that does not
parse as a date records a `format_error` row error and is never written to the
output as it came in. Needs a namespace.

- `min_days` / `max_days`: the offset range (defaults -365 and 365). If
  reversed, they are swapped. Each must be an integer from -36,500 to 36,500.
  A boolean, a float (`1.0` included), a string and a null are refused. A
  window that holds 0 uses its other days only, each with the same chance: `-30`
  to `30` gives 60 possible shifts, and `0` to `1` always gives `+1`. The window
  `min_days: 0, max_days: 0` is refused; a window with one bound at 0, or with
  one day such as `min_days: 5, max_days: 5`, is accepted.
- `jitter_days`: `N` means the range `[-N, N]`. An integer from 1 to 36,500. It
  cannot be combined with `min_days` or `max_days`. A window that breaks a rule
  is refused at plan compile (`date_shift_window_invalid`).
- `group_by`: the name of a column of the same table, such as a patient number. All
  dates of the rows with one value in that column move by the same number of days, so
  the time between two dates of one patient stays exact. Give each date column of the
  patient the same `group_by`, the same `namespace` and the same window. Somebody who
  knows one real date of a patient then knows all of them. A value written in two ways
  counts as two values. The offset comes from the source value of the column, also
  when that column is masked. A row with no value there (a null, or a text that is empty or only blanks) shifts by its own date, and the
  warning `date_shift_group_value_empty` counts such rows. A name that is not a column
  of the table is refused at plan compile (`date_shift_missing_group_by_ref`). So is
  `group_by` together with `when`, in a `nested` child, and on a foreign key column.
  Chunked runs refuse it.
- `date_format`: a strftime format. Required on a text column: a `date_shift` column of text
  without one is refused at plan compile (`date_shift_requires_date_format`), and nothing guesses
  it from the cells. It must be an explicit pattern that writes a full date, such as `%Y-%m-%d`:
  a year (`%Y`, `%y`, or `%G` in the ISO form) and a day of that year (`%j`; a month with `%d`;
  `%U` or `%W` with a weekday; `%G` with `%V` and a weekday), or `%x` or `%c`. A format without a
  full date (`%Y-%m`, `%Y`, `%m-%d`, `%d`), `mixed`, `ISO8601`, a pattern with no date directive
  (`foo`, `%H:%M:%S`) and a week form the parser refuses (see `bucket_perturb` below) are
  refused at plan compile (`date_shift_date_format_unsupported`), at the top level and in a
  `nested` child, for every column type. Both `date_shift` and `bucket_perturb` also refuse, with the same codes, a format that states a field twice (`%Y %y`, `%Y %x`, `%Y %Y`) or the day by two routes (`%j` or a week number beside `%m` or `%d`, or `%j` beside a week number); `%%` is a literal and `%p` states no field. A source column that is already a date (Parquet, DuckDB, a database or an
  Arrow table) or a zoned timestamp needs none. The column's type comes from the source schema,
  and the output keeps it: a date stays a date (a `date64` source stays `date64`, and an all-null
  chunk keeps the source type), and a zoned timestamp keeps its unit and its zone. A zoned
  timestamp moves by whole calendar days in its own zone, so its wall-clock time holds across a
  DST change, as with PostgreSQL `timestamptz + interval '1 day'`. A local time that does not
  exist moves forward, and one that occurs twice keeps the source row's DST flag. A few zones
  skipped a whole calendar day (`Pacific/Apia` skipped 2011-12-30): a shift that lands on such a
  day can return the source day. A zoned text cell (`%z` or `%Z`) keeps the UTC
  offset it was written with, whatever the other cells hold, and the literals `now` and `today`
  are format errors, not the current time. A typed date
  shifts as a calendar date, so `0001` and `9999` dates shift like any other; a date within the
  shift window of year 1 or year 9999 stops the run with `date_outside_strategy_range`. A `date_format` set on such a column is not used, and
  compile adds the warning `column_shape_format_unused`. A `date_format` that is not text is
  refused on every column. A timestamp with no time zone is refused
  at compile (`column_shape_mismatch`); cast it to a date or a zoned timestamp, or write it as
  text with a `date_format`. So is any other type (a number, a boolean, a decimal). A CSV or
  fixed-width column is always text. A top-level column whose own declared parse format supplies
  the date shape is exempt; a nested child is not. The starter writes the variant the scan
  detected, and only when every detected value parses with it; otherwise it writes `redact`.
- `preserve_values`: a list of ISO dates (`YYYY-MM-DD`) that pass through
  unchanged, for sentinels such as `9999-12-31` ("never expires") that
  downstream logic tests with `date = <sentinel>`. See
  [Sentinel dates](#sentinel-dates-preserve-values).

Use it when a date must move but stay lengths and the order of dates must survive. Set
`group_by` to the column with the patient or person ID, so that all dates of one person move
by the same number of days. A shifted date keeps a day and a month, so it does not meet the
date rule of HIPAA Safe Harbor: for dates directly related to a person, only the year may
remain. An age over 89, and a date part that shows such an age (a birth year, for example), must
be removed or grouped into one category of 90 or older.

### bucket_perturb

Coarse time-bucket generalization: moves each date to a deterministic other day
of its ISO week, calendar month, or calendar quarter. The bucket boundary
is determined by the input date; the day within the bucket is derived
deterministically from `derive(mask_key, namespace, value)`, so the same input
value always maps to the same output day. The output is never the source's own
day, and every other day of the bucket has the same chance. Needs a namespace
and a mask secret.

- `bucket` (str, required): one of `week`, `month`, or `quarter`. An invalid
  or misspelled value raises `StrategyError(bucket_perturb_invalid_config)` at
  execution time, before any row is processed (fail-closed).
- `date_format`: a strftime format. Required on a text column: a `bucket_perturb` column of text
  without one is refused at plan compile (`column_shape_required`), and nothing guesses it from
  the cells. A source column that is already a date (Parquet, DuckDB, a database or an Arrow
  table) needs none. The column's type comes from the source schema, and the output keeps it: a
  date stays a date. A `date_format` set on such a column is not used, and compile adds the
  warning `column_shape_format_unused`. A timestamp (with or without a time zone), a number, a
  boolean or a decimal column is refused at compile (`column_shape_mismatch`); cast it to a date,
  or write it as text with a `date_format`. The format must contain at least one date directive
  (`%Y`, `%m`, `%d`, ...) because the same format writes each perturbed date back. `ISO8601`,
  `mixed`, a bare `%Q` or a time-only format such as `%H:%M:%S` is rejected at compile time with
  `bucket_perturb_date_format_unsupported`, and by the handler as
  `bucket_perturb_invalid_config`. Write a concrete pattern such as `%Y-%m-%d`.
  Time, fractional-second and timezone directives are allowed but write midnight,
  zero or nothing, since the strategy perturbs the calendar date.
  The format must also be fine enough for the bucket: a `week` or `month` bucket needs a format
  that writes a day, and a `quarter` bucket one that writes a month or a day.

  | The format writes | `week` | `month` | `quarter` |
  |---|---|---|---|
  | a day (`%d`, `%j`, a weekday, `%x`, `%c`) | accepted | accepted | accepted |
  | a month and no day (`%Y-%m`, `%B %Y`, `%m`) | refused | refused | accepted |
  | a year only (`%Y`, `%y`) | refused | refused | refused |

  A week form the parser refuses is refused with every bucket, and by `date_shift`: `%U` or
  `%W` without a year and one of the weekdays `%a`, `%A`, `%w` (`%Y-W%W`, `%Y %U %u`); and,
  in a format without `%U` or `%W`, `%G` or `%V` outside the form `%G` with `%V` and a weekday,
  or beside `%Y` or `%j` (`%G-%m-%d`, `%G-W%V`, `%Y-W%V-%u`). The same rules apply to a `nested`
  child and to every column type. The code is `bucket_perturb_date_format_unsupported` at
  compile.
  A format that does not write the full date can still write the source's own text,
  because two days of the bucket read the same in it. `%Y-%m` in a `quarter` bucket is
  one case (see `quarter` below). `%d` alone in a `quarter` bucket and a weekday alone in
  any bucket are others. Use a format that writes the full date when each cell must change.

Bucket semantics:

- `week`: ISO 8601 week (Monday = day 0, Sunday = day 6). The output is one of the
  6 other days of that week.
- `month`: calendar month. The output is one of the 27 to 30 other days of that month.
- `quarter`: calendar quarter (Q1 = Jan-Mar, Q2 = Apr-Jun, Q3 = Jul-Sep, Q4 =
  Oct-Dec). The output is one of the 89 to 91 other days of that quarter. With a
  month-only format (`%Y-%m`) a quarter draw keeps
  the month about one time in three, and the draw is the same for equal source
  texts, so a column with few distinct months should use a format that writes a
  day, or another strategy.

Determinism keying: uses `derive(mask_key, namespace, value)` (HKDF-SHA256,
S3 contract) to pick one of the `bucket_size - 1` other days of the bucket per
value. Namespace-bound: two columns with different namespaces
sharing the same mask key produce independent offsets. Same `(mask_key,
namespace, value)` always produces the same output, byte-stable across runs
and processes.

Null values stay null. A non-null value that does not parse as a date is a
`format_error` row error, as it is for `date_shift`: the run fails, or the row is
quarantined when quarantine covers `format_error`. The source text is never written
out as if it were masked. A caller that reaches the strategy with no `date_format` on a
column the plan does not list as a date (a run that skipped plan compile) stops with
`bucket_perturb_requires_date_format`. The out-of-core
route has no row-error channel, so on that route a value that does not parse stops
the run with `bucket_perturb_unparseable_no_row_channel`. A date the strategy cannot compute stops the run with
`date_outside_strategy_range` unless the column lists it in `preserve_values` (see
[Date range](#date-range-and-sentinels)). That is a text or zoned column date before
1677-09-22 or after 2262-04-10, widened inward by one bucket, and on a date column a date
within one bucket of year 1 or year 9999. It is not a row error and quarantine does not
cover it.

```yaml
columns:
  - name: visit_date
    strategy: bucket_perturb
    namespace: clinical_dates
    provider_config:
      bucket: month
      date_format: "%Y-%m-%d"
```

Use it to break sub-bucket temporal precision (exact appointment day within a
month) while preserving coarse ordering and temporal density. Complementary to
`date_shift`, which preserves exact cross-record ordering but shifts all dates
by a bounded amount.

Compute path on large jobs. On the out-of-core route a string date column with an
explicit tz-free `date_format` runs on the compiled companion when it is installed;
a non-string source, a `%z`/`%Z` format, or a box without the companion takes the
Python path, and the job's `out_of_core_bucket_perturb` disposition says which ran
and why. Output is identical on both paths with two exceptions. The keyed offset
derives from the Unicode NFC-normalized value, so a `date_format` with a literal
suffix holding a codepoint newer than the running Python's Unicode version can pick
a different day on the two paths; the companion result is canonical, and ordinary
ASCII formats never differ. And the companion computes buckets on pandas Timestamps
(1677-09-21 to 2262-04-11). A date within one bucket of either bound stops the job with
`date_outside_strategy_range` on both paths, before any row is computed, so the two paths
agree. Declare such a date in `preserve_values` to keep it. The reason
`out_of_core_bucket_perturb_date_out_of_native_range` is deprecated and no longer raised.

(date-range-and-sentinels)=
#### Date range

Each `date_shift` or `bucket_perturb` column has one range of days it can compute, the same on
every route, backend and key. A cell on a declared sentinel date is kept first. Any other
date outside the range stops the run with `date_outside_strategy_range` before a row is
computed, naming the table, column and strategy and counting the dates, never showing one.
The error is not a row error, so quarantine does not absorb it. A null, or text that is not a
date, is handled as before (the format error). Every format is an explicit pattern, and pandas
alone says which kind a failed cell is: a token pandas rejects as out of bounds is a far date,
and any other failure is a format error. `strptime` only reads the day of a far date so a
declared sentinel can match it. A far date whose day it cannot read is refused.

| Column | Range |
| --- | --- |
| Text, or a zoned timestamp | 1677-09-22 to 2262-04-10, less the reach below on each side |
| Date column | 0001-01-01 to 9999-12-31, less the reach below on each side |

The reach is how far the strategy can move a date. For `date_shift` it is the resolved window:
the low edge gives up `max(0, -min_days)` days and the high edge `max(0, max_days)` days (a
reversed pair is sorted first, and `jitter_days` or the default is a window both ways). A zoned
timestamp gives up one more day on each side for its offset. For `bucket_perturb` it is 8 days
for `week`, 32 for `month` and 93 for `quarter`, on both sides. This replaces the old row error
for a shift past year 9999 and the out-of-core abort near the pandas bounds: a date that could
leave the range now stops the run, even if one key would not have moved it out.

(sentinel-dates-preserve-values)=
#### Sentinel dates (preserve_values)

`date_shift` and `bucket_perturb` accept `preserve_values`, a list of exact ISO
dates. A row whose date equals a listed date is written out unchanged; every
other row masks as it would without the option. Unset or empty behaves exactly as
before.

```yaml
provider_config:
  date_format: "%Y-%m-%d"
  preserve_values: ["9999-12-31", "2099-01-01"]
```

- `date_format` is required when `preserve_values` is set on a text column; a typed date or
  zoned timestamp column (a date only, for `bucket_perturb`) needs none, and its sentinel rows keep their source value and type.
  The sentinel is matched by calendar date, so `01/01/2099` under `%d/%m/%Y` matches `2099-01-01` and a
  time of day is ignored. `%f`, `%Z`, `ISO8601` and `mixed` are rejected with it.
- `9999-12-31` is matched explicitly. Without the option the run stops with
  `date_outside_strategy_range`. A date such as `2099-01-01` is in range, so without
  the option it is perturbed.
- A string source is emitted byte for byte. A typed date or timestamp source is
  rendered from its calendar date with `date_format`, so the output column stays
  text. The exception is `date_shift` or `bucket_perturb` on a source column that is natively a
  date (or, for `date_shift`, a zoned timestamp): its sentinel rows keep their source value and
  the column keeps its type.
- It works on every route the operator runs on (pandas, native chunked, native
  full-frame, and out-of-core for `bucket_perturb`). Preserved rows never reach the
  keyed derivation, so a sentinel next to the 1677 or 2262 bounds is safe too.
- The number of preserved rows is reported per column, never the values:
  `quality_metrics["date_preserve"]` on the pandas routes, `preserved_rows` on the
  chunked-route and unified-slice column evidence, and on the out-of-core
  `out_of_core_bucket_perturb` entry.
- `preserve_values` works together with `group_by`. A preserved row keeps its value. Every other
  row of a group shifts by the offset the group would have without the preserved rows, so a group
  with a `9999-12-31` row keeps one offset for its other dates. This runs on the pandas routes
  (full frame, auto and sequential); the native routes decline `group_by` as before.
- A declared date can also be a real date. A genuine `1900-01-01` birth date in a column that
  declares `1900-01-01` passes unmasked, because the engine cannot tell the two apart. The
  post-mask check leaves declared sentinel rows out of its source comparison, so a column that is
  mostly sentinels does not grade `fail` for them. A detector finding on such a column carries
  `declared_sentinel_rows`, the number of rows left out, and its message says so, so the
  exclusion is never silent. Any other row left unchanged still counts and still grades `fail`.
  A column with no `preserve_values` has no such field. A column with a `when` gate is not
  excluded, because a row the gate skipped is unmasked without being a declared sentinel.
  A column with a `when` gate keeps every row comparable in the post-mask check. Its declared
  sentinel rows are therefore not excluded, and its check can grade `fail`.
- Not supported, and rejected at compile time: `preserve_values` on a key that
  is part of a composite key, a same-table relationship, a multi-hop chain or a
  shared child, or on the child side of a relationship
  (`date_preserve_values_unsupported_fk_shape`). Put it on the parent key of a
  single-column relationship between two tables; the child inherits it.

#### Source dates the engine refuses at ingest

The engine judges the pandas metadata and the `date64` ticks of the Arrow table it receives, before
any pandas conversion, on every execution route and on every chunk. A `date_shift` or
`bucket_perturb` target (or a `windowed_date` anchor) that holds a `date64` time of day, or whose
stored pandas metadata would change the column, is refused with `runtime/source_date_type_unsupported`.
A lazy Parquet source is judged from its footer first, then by a column-only scan of its date and
timestamp fields.

Known limit: a table that a caller builds from a folder of Parquet files carries the pandas metadata
of one file. The engine judges that metadata, not the metadata of the other files.

#### Dates outside the calendar

A plain `date32`, `date64` or `timestamp` column holds cells that Arrow stores as integers, and some
of those integers name a day pandas and Python cannot hold. The engine refuses such a source with
`runtime/source_date_unrepresentable`. It names the table and the column, and the count stays on the
error object. No date value appears in the message.

- A cell is refused when its day is outside years 1 to 9999, when a `ns` cell is the int64 minimum
  (pandas reads it as `NaT`), or when a zoned timestamp has an unknown zone or a local time outside
  years 1 to 9999.
- This applies to every date column of every source, on every route, not only to columns a strategy
  reads. A passthrough column with year 10000 is refused as a read column is. Earlier, a passthrough
  column carried such a value through unchanged. Values inside the calendar, such as `9999-12-31`,
  still pass through exactly.
- A dictionary-encoded date column is judged by its own rule: a column a date strategy reads is
  refused by kind, and an unread one is left to the conversion as before.

### bucketize

Rounds numeric values into fixed-width bins. Deterministic by construction
(same value maps to same bucket). Null values stay null. A non-null value that
is not numeric records a `format_error` row error and is never written to the
output as it came in: the job fails, or the row is quarantined, by the
row-error policy (see
"Per-row strategy errors" below).

A number too large for a 64-bit float, such as `1e400` or `1e2147483648`, is not numeric here. One
too small, such as `1e-400`, counts as 0.

- `width`: positive bin width, or
- `preset`: a named width (`by_year`, `by_2_years`, `by_5_years`, `by_decade`,
  `by_century`, `by_thousand`, `by_ten_thousand`).
- `format`: `lower` (bin floor, default), `range` (`lo-hi`), or `midpoint`.

Use it to generalize ages, incomes, or counts into ranges.

### top_code

Top-coding and bottom-coding: folds the rare tail of a numeric column into one
label. The standard case is HIPAA Safe Harbor, where every age over 89 becomes
"90+". It is not keyed and needs no namespace.

- `preset`: `hipaa_age` sets `cap` 89 and `over_label` "90+". A preset wins over
  `cap` and `over_label`.
- `cap`: values above it become `over_label`. It must be a finite number with a
  magnitude below 2**53.
- `over_label`: the text for values above `cap` (required with `cap`).
- `floor` and `under_label`: values below `floor` become `under_label`. Set
  both or neither. `floor` must be below `cap`.

Every other number is written as text, so the column holds one type. A whole
number has no trailing `.0`, whichever route runs it. Null values stay null. A
non-null value that is not numeric records a `format_error` row error and is
never written to the output as it came in: the job fails, or the row is
quarantined, by the row-error policy. In a text or object column, a value with a
fractional part fails the whole column with `top_code_non_integral_object_column`,
because the exact tail comparison needs whole numbers. There `1e2147483648` is a whole number above
every `cap`. A whole number that no label replaces and that is too long for Python to write out (more
than 4,300 digits by default) is not numeric.
Generalized rows are
reported in the `top_code_generalized` quality warning, which carries counts and
row positions and never a value.

Refusals at compile time or before any row is read: `top_code_bounds_unresolvable`,
`top_code_missing_over_label`, `top_code_invalid_floor`,
`top_code_missing_under_label`, `top_code_under_label_without_floor`,
`top_code_floor_ge_cap`, `top_code_with_when_unsupported` (top-coding is
whole-column, so a `when:` is refused) and `top_code_unsupported_in_nested`.

### categorical

Remaps values onto a fixed pool of categories. Deterministic mode maps each
source value to a category via a keyed index (same source maps to same
category within a namespace). Non-deterministic mode ignores the source value
and picks from the pool by row position under the job seed: the same seed and
input give the same output, but equal source values do not map to equal
categories, so it does not preserve joins. A namespace is required in both
modes. Nulls are preserved.

- `categories`: the replacement pool (required).
- `weights`: per-category floats matching `categories`; picks follow the
  configured distribution. Omit for uniform.
- `from_profile`: pull categories and weights from the source column's profiled
  distribution (resolved at plan-compile time).

Use it to remap a low-cardinality field (status, region, plan type) onto a
controlled vocabulary.

Text normalization and the compute path. In deterministic mode the category is
chosen from a keyed index over the source value after Unicode NFC
normalization, so two encodings of the same characters select the same
category. The compiled companion (Rust) and the pure-Python path can ship
different Unicode versions, so for source text containing a codepoint assigned
in a Unicode version newer than the running Python's, the two paths can select
different categories for the same value. The companion result is the canonical
one. Plain text (ASCII, common scripts, older emoji) selects identically on both
paths. Only a string source column runs on the companion; a date, decimal,
timestamp or other non-string source always takes the Python path and reports
that in the job's `out_of_core_categorical` disposition. As with hash, masking
the related data on one path keeps such rare values join-stable. The bounded
sequential (FK) route also runs a deterministic string-source `categorical`
PAYLOAD column on the companion when it is installed (slice D2c-ii), with the
same normalization nuance; a non-deterministic / non-string / unbuildable-CDF
config declines to Python, as does a `categorical` column used as a foreign key.
The job's `sequential_categorical` disposition says which columns ran where.

### shuffle

Permutes the non-null values within a column, preserving the multiset and the
null positions. Deterministic mode seeds the permutation from the namespace and
needs one. Non-deterministic mode (the default) seeds it from the job seed and
the table and column names. Both draw from the mask key, so both are byte-stable across runs.

Use it to break the row-to-value linkage while keeping the column's exact value
distribution. On the parent key of a relationship it cannot mask an orphan, so
`orphan_policy: remap` is refused there when the child key is declared masked. See
[relationships](relationships.md#orphans).

On the pandas routes a flat column keeps the source Arrow type and its exact values: a null or
NaN stays in its own row, an integer above 2**53 is not rounded, and decimal, date, time,
timestamp, duration, text and binary types are not re-inferred. Text leaves as `string`. Other
columns keep the older output, which pandas re-infers: list, struct, map, view, dictionary and
extension types, a text column of 2 GB or more with 32-bit offsets, a `when:` gate, a column an
earlier step wrote, and a column that a later step reads.

### redact

Replaces every non-null value with a fixed value. Nulls are preserved. No
keying, no namespace.

- `redact_with`: the replacement value (default `REDACTED`).

A string gives a `string` column. On the pandas routes an `int` in the `int64` range, a `float`
that is not NaN and a `bool` give `int64`, `double` and `bool` columns, in every chunk, with a
nullable field. A `when:`-gated or nested call, an int outside `int64`, NaN and `None` keep the
older output, which pandas re-infers.

Use it when a column should simply be removed from view.

### text_redact

Span-level redaction for free-text columns: scans each cell with the built-in
PII detectors and replaces only the matched spans, leaving the surrounding text
intact. Deterministic by construction. This is what lets you sanitize a
`clinical_notes` column without destroying the clinical content (contrast with
`redact`, which replaces the whole cell).

- `detectors`: detector ids to run; `None` or empty list runs every built-in
  span detector (fail-safe: empty never means "redact nothing"). The built-in
  set includes `street_address` (house number + USPS Pub 28 C1 street suffix,
  pure regex, no model needed).
  `iban` reads a number in two ways. For a country in the IBAN registry it
  matches the country's length, in either case, with a valid structure and
  mod 97, and with at most 30 whitespace characters between two characters.
  The compatibility rule also matches capitals, digits and whitespace that pass mod 97 for a
  country in the engine's own list, at any IBAN length: the first four
  characters written together, then 11 to 34 such characters, 15 to 34
  letters and digits in all. A number outside both, such as `FK97` followed by
  11 zeros, is not matched. Surrounding text does not affect a
  registry-length match, while the compatibility rule reads up to 34 characters
  after the four-character head, stopping sooner at the end of the text or
  before the first character outside `A-Z`, `0-9`, and whitespace. Spans that
  overlap are one span, and national check digits are not asked for.
- `token`: replacement token (default `[REDACTED]`).
- `label_token`: when true, emit `[REDACTED:<detector_id>]` per match (the
  `token` value is ignored).
- `ner`: opt-in spaCy person-name/location detection (`true` for the default
  `en_core_web_sm`, or `{model: <name>}` for another installed model).
  Non-English models work through the same key: `de_core_news_sm`,
  `es_core_news_sm`, and the multilingual `xx_ent_wiki_sm` emit WikiNER-style
  `PER`/`LOC` labels, which map onto the same `person_name`/`location`
  detector ids. Install models separately as version-pinned wheels checked
  against a SHA-256 (the engine pins `en_core_web_sm` in `NER_MODEL_WHEELS`;
  for other models the deployment owns the version and hash), because
  byte-stable output across environments needs one model version:
  NER output is deterministic per model version, and the compiled plan stamps
  the installed version (`ner_model_version`) for the audit trail.

Option values are validated at compile; a key the strategy does not read and a
value of the wrong type are refused by `decoy validate` and `decoy run` with
`mask.text_redact_option_invalid`. The path names the option, never its value.

| Key | Accepted |
|---|---|
| `token` | a string (the empty string deletes each matched span) |
| `label_token` | `true` or `false` |
| `detectors` | null, or a list of built-in span detector ids (`email`, `iban`, `icd10`, `ipv4`, `npi`, `pan`, `ssn`, `street_address`, `url`, `us_phone`, `us_zip`); null and an empty list run every detector |
| `ner` | null, `true`, `false`, or a non-empty mapping with only `model` (a string) and `entities` (a list of `person_name` and `location`; null or empty means both) |

Types are exact: `"false"` is not `false`, `1` is not `true`, and a string is not
a one-item list. The same rule holds for a `text_redact` child of a `nested`
column (`strategy_config`).

### text_mask

`text_mask` reads `token`, `detectors`, `per_detector_strategy`,
`unmatched_span_policy`, `sub_floor_span`, `min_days`, `max_days` and `ner`. Any
other key, and an `ner` value outside the `text_redact` rule above, is refused at
compile with `mask.text_mask_option_invalid`.

Span-level PII masking for free-text columns: scans each cell with the detector library
(`iter_spans`) and masks only the PII-bearing spans,
leaving surrounding prose intact. Contrast with `redact`, which replaces the
whole cell, and with `text_redact`, which replaces every matched span with a
single fixed token. `text_mask` dispatches each span to a per-detector
strategy (`fpe` for SSN, `faker` for names, `date_shift` for dates, etc.),
so the output is more useful than blanket redaction for columns such as
clinical notes or support tickets.

- `detectors` (list or null): detector IDs to run. Null or absent runs all
  built-in span detectors. Only the built-in span detector IDs are accepted
  (`email`, `ssn`, `us_phone`, `us_zip`, `pan`, `iban`, `ipv4`, `icd10`, `npi`,
  `url`, `street_address`). Any other ID is refused at compile and in
  `decoy validate` with `mask.text_mask_detector_unknown`.
- `min_days` / `max_days` (int, defaults -365 / 365): the offset range of a span
  masked with `date_shift` (never by 0 days), under the `date_shift` bound and window rules: integers
  from -36,500 to 36,500, not both 0. If reversed, they are swapped. A value outside
  them is refused at plan compile (`date_shift_window_invalid`). A date span the
  shift would carry past year 1 or year 9999 (for example `9999-12-31` with a
  positive offset) is replaced by `token`, as an unparseable date span is. The run
  does not stop, and the output holds no part of the source date.
- `per_detector_strategy` (dict): per-detector strategy overrides. Keys are
  detector IDs; values are `fpe`, `faker`, `date_shift`, `redact`, or
  `passthrough`. Unspecified detectors fall back to the built-in
  `DETECTOR_DEFAULTS` table. A key that is not a known detector ID, and a
  detector and strategy pair that cannot run, are refused at compile with
  `mask.text_mask_detector_unknown` or `mask.text_mask_strategy_unsupported`.
  The supported pairs are:
  `fpe` on `ssn`, `us_phone`, `us_zip`, `pan`, `npi`, `fax_number`;
  `faker` on `person_name`, `first_name`, `last_name`, `address`, `location`;
  `date_shift` on `iso_date`, `us_date`, `eu_date`;
  `redact` and `passthrough` on any known detector ID.
  A date span that does not parse (for example `2024-02-30`) is replaced by
  `token`, never written through.
- `unmatched_span_policy` (`redact`, `passthrough` or `replace_with_token`, default
  `redact`): controls text in each cell
  not covered by any detector match. See the policy table below.
- `token` (str, default `[REDACTED]`): replacement token for the `redact`
  unmatched policy and for per-span `redact` dispatch.
- `sub_floor_span` (str, `"redact"` or `"synthetic"`, no default): required
  whenever the configured detectors can produce an `fpe`-dispatched span
  below FF1's minimum admissible domain (a bare 5-digit ZIP match is the
  common case; a 9-digit ZIP+4 match on the same detector still clears the
  floor and uses FF1 normally). `redact` replaces the span with `token`;
  `synthetic` replaces it with a deterministic, valid-format synthetic value
  of the span's type. Both are non-reversible. Leaving this unset raises a
  fail-closed error the first time a sub-floor span is actually matched at
  runtime (there is no plan-compile-time prediction of which values a run
  will see, and no silent default). See
  [docs/security/de-01-ff1-adoption.md](security/de-01-ff1-adoption.md) for
  why the floor exists and what handling it emits (a
  `text_mask_sub_floor_span_handled` warning, not a silent substitution).

#### Detector reachability: TIER-1 and TIER-2

The 26 detector IDs in `DETECTOR_DEFAULTS` divide into two reachability
tiers. Whether a detector's default strategy fires depends entirely on which
tier it belongs to.

| Tier | IDs | Fires under built-in path? |
|---|---|---|
| TIER 1 (11) | `email`, `ssn`, `us_phone`, `us_zip`, `pan`, `iban`, `ipv4`, `icd10`, `npi`, `url`, `street_address` | Yes. `iter_spans` produces spans for these on every call. |
| TIER 2 (15) | `person_name`, `first_name`, `last_name`, `address`, `iso_date`, `us_date`, `eu_date`, `fax_number`, `cvv`, `mrn`, `health_plan_id`, `license_num`, `vehicle_id`, `device_id`, `biometric_id` | No. `iter_spans` never emits spans with TIER-2 IDs under the built-in path. |

TIER-2 defaults are active only when spans are injected via the `extra_spans=`
parameter on `mask_cell` (for example, NER spans from
`detection.ner.iter_ner_spans`). Under the built-in path alone, person names,
free-text addresses, and dates are NOT masked, even when those detector IDs
appear in `per_detector_strategy`.

#### Unmatched span policy

| Policy | Behavior | WARNING emitted? |
|---|---|---|
| `redact` (default) | Replace unmatched text with `token`. Treats all unmatched content as potentially undetected PII. TIER-2 values (names, dates) that the built-in detectors cannot reach are tokenized instead of leaking. | No |
| `passthrough` | Pass unmatched text through unchanged. The engine emits a WARNING per cell noting that only the 11 TIER-1 detectors ran and that names, addresses, and dates not supplied via `extra_spans=` ride through in the clear. | Yes, per cell |
| `replace_with_token` | Replace unmatched text with the sentinel `[UNMATCHED]`, distinct from per-span redaction tokens. | No |

Use `passthrough` only when surrounding prose is known to contain no sensitive
content. The default `redact` is the safe choice for any column where the
TIER-1 detector set may not cover all PII present.

#### Cross-cell determinism

The `faker` and `date_shift` span strategies key each matched span by
`HMAC-SHA256(mask_key, matched_text)` (RFC 2104), where `mask_key` is the
`text_mask` strategy root of the mask secret. The key depends only on the
matched value, not on surrounding cell text, column name, or row index, so
the same name or date in two different cells always produces the same
synthetic replacement.

The `fpe` span strategy (SSN, ZIP, phone, PAN) keys independently of the
matched text: `derive(mask_key, f"text.{detector_id}", FF1_KEY_LABEL)` under the
same `text_mask` root, the
same model the column `fpe` strategy uses, with the FF1 tweak built from the
detector id. It is still cross-cell deterministic (the key and tweak don't
depend on the matched value, and the FF1 permutation itself does), but the
key derivation is per-detector, not per-plaintext.

#### Raw-value isolation

`matched_text` is consumed only to derive HMAC key material and drive the
strategy. It is never written to logs or evidence. A sentry test enforces this
invariant.

#### Overlap resolution

When two detected spans overlap, the leftmost span wins; ties on start position
resolve to the longer match (leftmost-then-longest). An earlier spec described
this as "longer-match-wins", which is imprecise: the primary sort key is start
position, not span length.

#### NER injection and carry-forwards

To reach TIER-2 classes (names, dates, etc.), supply pre-computed spans via
`extra_spans=` on `mask_cell`. Automatic handler-level NER wiring via a `ner:`
config key (the design is in `detection/ner.py`) is not yet implemented in the
column handler; deferred to SP-16/SP-19. HIPAA-pack default wiring shipped in SP-11.
The `decoy text-mask explain` CLI subcommand is deferred to SP-16/SP-19.

```yaml
# Minimal: run all 11 built-in span detectors; redact unmatched text.
columns:
  - name: clinical_note
    strategy: text_mask

# Targeted: SSN via FPE, email redacted; unmatched prose passes through.
# WARNING: passthrough emits a warning per cell and lets names and dates
# ride through in the clear unless NER extra_spans are supplied.
columns:
  - name: support_ticket
    strategy: text_mask
    provider_config:
      detectors: [ssn, email]
      per_detector_strategy:
        ssn: fpe
        email: redact
      unmatched_span_policy: passthrough
      token: "[REDACTED]"

# ZIP via FPE: a bare 5-digit match is below FF1's floor and needs a
# sub_floor_span policy; a 9-digit ZIP+4 match on the same detector clears
# the floor and always uses FF1.
columns:
  - name: address_line
    strategy: text_mask
    provider_config:
      detectors: [us_zip]
      per_detector_strategy:
        us_zip: fpe
      sub_floor_span: synthetic
```

### geo_generalize

Geographic generalization via configurable cascade levels. Two types are
supported: a ZIP cascade on record counts (`type: zip`, SP-08) and H3 hex-cell
lat/lng generalization (`type: lat_lng`, SP-08b). For each row, the strategy
attempts cascade levels in order and retains the most specific level whose
in-dataset count meets the k-threshold. If no level satisfies the threshold,
the value is suppressed.

- `type` (str, required): `zip` (ZIP cascade) or `lat_lng` (H3
  geospatial generalization, requires the `[geo]` extra: `pip install
  'decoy-engine[geo]'`).
- `cascade` (list, required): ordered list of generalization levels to attempt.
  Must include `suppress` as a terminator.
- `k_threshold` (int, default `20000`): minimum in-dataset record count for a
  generalization level to be retained. It counts rows, not people. For `type:
  lat_lng`, a lower threshold is typical because H3 resolution-9 cells cover
  only ~0.1 km2; a threshold of 5-20 is common.

Cascade levels for `type: zip`:

- `zip5`: retain the full 5-digit ZIP when at least `k_threshold` records in
  the dataset share it.
- `zip3`: generalize to the 3-digit prefix. This level is skipped for a small
  area, regardless of the in-dataset count. See "Small areas" below.
- `state`: generalize to the 2-letter state abbreviation derived from the ZIP5
  via the `us_zip5_city_state` reference table (any ZIP in its 40,977 rows maps to
  a state; a ZIP outside the table maps to an empty state). Retained when at least
  `k_threshold` records in the dataset share the same state.
- `suppress`: emit an empty string (`""`). Required as the final level; omitting
  it raises `PlanCompileError(geo_generalize_missing_suppress)`.

Which cells of a `type: zip` column are read as a ZIP code:

| Cell | Example | Result |
|---|---|---|
| 5 digits | `60601` | read as a ZIP |
| 9 digits, or 5 and 4 digits with a hyphen or one space | `606011234`, `60601-1234`, `60601 1234` | read as the ZIP `60601` |
| the same with blanks around it | ` 60601 ` | read as a ZIP |
| a number whose whole value has 5 or 9 digits | `60601` in an integer or float column | read as a ZIP |
| fewer or other digits, as text or as a number | `2134`, `12`, `6065551234` | `suppress`, counted |
| any other text, foreign postal codes included | `K1A 0B1`, `IL 60601`, `60601.0` | `suppress`, counted |
| blank or null | | empty, not counted |

A counted cell comes out as an empty string and never counts toward a level. The run
adds one `geo_generalize_zip_unreadable` warning per column, with the table and the
number of such rows (`rows`), and no value.

A ZIP that lost its leading zeros, as a spreadsheet or an integer column does to `02134`,
is not repaired: `606` can be the prefix 606 in Chicago or the ZIP `00606` in Puerto Rico,
and only the source can tell. To keep these rows, store the ZIP as text, or pad it to 5
digits before the run.

Small areas: the shipped table `us_zip3_population` holds the 2020 Census population of
each 3-digit prefix, which is the sum over all ZIP Code Tabulation Areas (ZCTAs) with the
same first three digits (U.S. Census Bureau, 2020 Census Demographic and Housing
Characteristics File, 33,774 ZCTAs of the 50 states, DC and Puerto Rico, read on
2026-12-27). `scripts/reference_tables/build_us_zip3.py` builds it. The `zip3` step never
writes a prefix when one of these is true (`zip5` counts rows only, so it can keep a full
ZIP of a small area):

- It has 20,000 people or fewer (45 CFR 164.514(b)(2)(i)(B)): 036, 059, 102, 202, 203,
  204, 205, 369, 556, 692, 753, 772, 821, 823, 878, 879, 884 and 893.
- It was on the earlier list, from 2000 Census data, and has more than 20,000 people
  now: 063, 790, 830, 831 and 890.
- The file has no ZCTA for it, so its population is not known. These are 106 prefixes:
  prefixes not in use, military mail (such as 090 to 098, 340 and 962 to 966) and the
  island areas (008 and 969).

Cascade levels for `type: lat_lng` (H3 geospatial generalization):

The target column must contain `"lat,lng"` formatted strings (e.g.
`"47.6205,-122.3493"`). Output is the H3 cell index string (not lat/lng
coordinates). Requires the optional `[geo]` extra (`h3` library). Without
it, the handler fails closed with a clear `ImportError` naming the extra.

H3 resolution scale (source: https://h3geo.org/docs/core-library/restable/):

- `h3_resolution_9`: H3 cell at resolution 9. Average edge length ~170m,
  average area ~0.105 km2.
- `h3_resolution_7`: H3 cell at resolution 7. Average edge length ~1.2km,
  average area ~5.16 km2.
- `h3_resolution_5`: H3 cell at resolution 5. Average edge length ~8.5km,
  average area ~252 km2.
- `suppress`: emit an empty string (`""`). Required as the final level.

In-dataset counts (ZIP5, ZIP3, state for zip; H3 cell at each resolution for
lat_lng) are computed once before the cascade loop, so the threshold check is
applied consistently across all rows.

Cascade decisions are recorded in a frozen `CascadeEvidence` dataclass
(a `decisions` tuple, one label per input row). When at least one row was
generalized past the top configured cascade level, the handler surfaces a
`QualityWarning` with code `geo_generalize_cascade` in
`ExecutionResult.warnings`. The warning's `rows_generalized` counts the rows that cascaded below
the top level, and one `rows_<decision>` key per decision holds its count (for example
`rows_suppressed: 2`, `rows_zip3: 5`). Neither holds a row position. The top level is the first one of
the configured cascade, so a run in which every row stays there gives no such warning. A cell of a ZIP
column that is not a ZIP code, or that is blank, took no level and does not count here: the first has
its own warning, `geo_generalize_zip_unreadable`. A `lat_lng` cell that is not a coordinate counts
under `rows_suppressed`.

Large files: with `type: zip`, no step but `zip3` before `suppress` and a `k_threshold` of
20,000 or less, no count over the column is needed. Such a column runs in chunks, so the file does
not have to fit into memory, and the output and the numbers in the warnings are the same. Any
other cascade or threshold, and a rule with `when:`, keeps the route it had.

Config validation runs at execution time, pre-mutation, fail-closed. Raises
`PlanCompileError` on unsupported `type`, empty `cascade`, or missing
`suppress`. Error codes: `geo_generalize_unsupported_type`,
`geo_generalize_invalid_cascade`, `geo_generalize_missing_suppress`.

```yaml
# ZIP cascade on record counts. `zip5` keeps a full ZIP that 20,000 rows share.
columns:
  - name: zipcode
    strategy: geo_generalize
    provider_config:
      type: zip
      cascade: [zip5, zip3, state, suppress]
      k_threshold: 20000

# Lat/lng H3 generalization (requires [geo] extra).
columns:
  - name: coordinates
    strategy: geo_generalize
    provider_config:
      type: lat_lng
      cascade: [h3_resolution_9, h3_resolution_7, h3_resolution_5, suppress]
      k_threshold: 5
```

Use `type: zip` for ZIP code columns. The ZIP rule of HIPAA Safe Harbor allows no full
ZIP code, so leave `zip5` out of the cascade when you need that rule: with it, a ZIP that
`k_threshold` rows share stays as it is. The `hipaa` disguise starts at `zip3`. Use `type: lat_lng` for coordinate-level geospatial
generalization where sub-kilometer precision must be suppressed.

### joint_mask

Replaces a set of logically coupled columns with a consistent tuple drawn from
a reference table (for example `zip`, `city`, and `state` from
`us_zip5_city_state`). Consistency holds because the output is a real
reference-table row, never assembled field-by-field; no per-column replacement
can produce a city/state pair that does not exist in the source data.

- `columns` (list, required): the output column names to write. Every name must
  appear in the reference table (the `id` column is excluded). All listed
  columns are written in a single pass.
- `reference` (str, required): shipped or customer-provided reference table
  name. Shipped tables: `us_zip5_city_state` (GeoNames postal codes, US 5-digit ZIP
  codes with city, state code and state name) and `vehicle_make_model_year` (NHTSA vPIC).
- `key_by` (str, required): name of the source column whose value drives
  HMAC-keyed row selection in mask mode. Not used in gen mode.
- `mode` (str, default `mask`): `mask` (deterministic, HMAC-keyed) or `gen`
  (seeded random, independent of source values).

Two modes:

- **Mask mode**: calls `ReferenceTable.keyed_row(str(key_by_value))`, which
  selects a row at position `HMAC-SHA256(key, key_value) % row_count` in the
  `id`-sorted table (RFC 2104), where `key` is derived from the mask key. Same
  key value and mask key always produce the same row. Null `key_by` values fall
  back to a keyed random row.
- **Gen mode**: draws row indices from `numpy.default_rng`, independent of
  source column values. Deterministic for the same mask key and DataFrame length.

The null-key fallback and gen mode seed from `derive(mask_key, namespace, source)`
under the `joint_mask` strategy root, where the source names the table, the reference and the target columns. Each
`joint_mask` group therefore draws its own stream: two groups of one run never
pick the same reference row index. `joint_mask` runs on the whole-frame route only.

Rules for `columns`, checked at plan compile (the first two and the last again when the
strategy runs):

- it is a list of non-empty column names, each named once;
- it names the column that declares the strategy;
- every name is a declared column of the same table;
- on a foreign key child, every other listed column is masked by a strategy of its own
  with no `when`, by another group, or is a foreign key child whose parent key is masked. The child takes its
  values from the parent, so its own group does not write the other columns. To mask
  them, declare the group on a column that is not a foreign key child. The group must also be
  the rule of the parent key, as for every
  [child key](relationships.md#what-the-two-key-columns-declare);
- `joint_mask` is not available as a `nested` child strategy.

A list that breaks one of the first four rules is refused with
`joint_mask_columns_invalid`, and a nested child with
`joint_mask_unsupported_in_nested`. A listed column may declare a strategy of its own.

Config validation also runs at execution time, before any data is mutated
(fail-closed). Raises `PlanCompileError` on missing `columns`, missing
`key_by`, unknown `reference`, or a column name absent from the reference table.
Error codes: `joint_mask_columns_missing`, `joint_mask_key_by_missing`,
`joint_mask_reference_missing`, `joint_mask_reference_not_found`,
`joint_mask_reference_invalid`, `joint_mask_column_not_in_reference`,
`joint_mask_columns_invalid`, `joint_mask_unsupported_in_nested`.

**Cross-version keyed-access caveat (inherited from SP-06
`ReferenceTable.keyed_row`).** `keyed_row` selects at position
`HMAC(...) % row_count` in the `id`-sorted table. This is deterministic within
a single table version. It is NOT stable if `row_count` changes (rows added or
removed): a given `key_by` value will select a different row after a row-count
change. Do not assume cross-version key stability for `joint_mask` outputs.

```yaml
columns:
  - name: zip
    strategy: joint_mask
    provider_config:
      columns: [zip, city, state]
      reference: us_zip5_city_state
      key_by: patient_id
  - name: city
    strategy: passthrough
  - name: state
    strategy: passthrough
```

Use it when a group of columns must stay internally consistent after masking
(city in state, ZIP in city).

### code_set

Replaces a code column value with a different code drawn from a named corpus
(ICD-10, HCPCS, NDC, MCC, or a customer-supplied file). The output is always a
real corpus code and always differs from the input. Technique class:
anonymisation.

Config surface (`strategy: code_set` on a column; parameters under
`provider_config:`):

- `code_set` (str, required): corpus name. Shipped corpora: `icd10`, `hcpcs`,
  `ndc`, `mcc`. For a customer corpus, provide any name here and set
  `corpus_source: customer:<path>`.
- `chapter_preserve` (bool, default `false`): when true, restrict the
  replacement candidate pool to codes in the same chapter bucket as the input.
  For ICD-10, the chapter is the first letter (`I21` maps to chapter `I`).
  See fail-closed behavior below.
- `corpus_source` (str, default `shipped`): `shipped` loads from the bundled
  corpus directory. `customer:<absolute_path>` loads a Parquet file at the
  given path. A customer corpus must have a `code` column (string) and, when
  `chapter_preserve: true`, a `chapter` column.
- `corpus_source_version` (str, optional, HC-2): pins the expected SOURCE
  release id (e.g. `"FY2024"`) of the corpus this config expects to load.
  Independently verified at load time against the loaded corpus's embedded
  `source_version` (see Provenance below) -- if they differ, or the loaded
  corpus has no `source_version` at all, the load fails closed
  (`code_set_corpus_version_mismatch`). Applies to BOTH shipped and customer
  corpora: a shipped corpus update and a customer swapping in a different
  release fail the same way. Distinct from the corpus metadata FORMAT
  version (`corpus_version` / `CORPUS_METADATA_VERSION`), which this field
  does not pin. Unset (default): no pin, today's behavior.

Two modes:

- **MASK mode** (default): picks a replacement via `HMAC-SHA256(salt, input)
  % candidate_count` over the full corpus sorted ascending by code. The
  candidate set excludes the input code, so output is never equal to input
  (domain-exclusion idiom, RFC 2104 keying, same primitive as `fpe` and
  `joint_mask`). Same input, same mask key, same corpus version always produce
  the same output.
- **GEN mode**: picks a code for each distinct source value via `derive_index`
  keyed on the `code_set` strategy root, the column namespace and the value's bytes
  (HKDF+HMAC, covered by `SEED_PROTOCOL_VERSION`). The row position plays no
  part: a value gets the same code in every row, order, subset and table that
  shares the key, namespace and corpus. A column with few distinct values gives
  few distinct codes, so code frequencies in the source carry into the output.
  An integer is keyed as an integer (`7`, not `7.0`), also in a column that
  holds a null (tested through 2**53). Two columns with different namespaces
  sharing the same mask key produce decorrelated codes. Needs a namespace on
  the column.

`chapter_preserve` fail-closed cases (both raise `PlanCompileError`,
execution-time, pre-mutation):

- Input's chapter is absent from the corpus (`code_set_chapter_absent`). No
  silent cross-chapter fallback: falling back would return a code from a
  different chapter, silently breaking the chapter_preserve invariant.
- Input's chapter bucket has only one code, which equals the input
  (`code_set_sole_member_bucket`). No valid alternative exists; a silent
  return of the input would violate the output != input guarantee.

Customer corpus (`corpus_source: customer:<path>`): a missing `code` column or
an empty corpus raises `PlanCompileError` at execution time, pre-mutation,
before any row is changed.

Shipped corpora (under `src/decoy_engine/codesets/`; the canonical list is
`CODESET_REGISTRY` in `transforms/_codeset_provenance.py` -- adding a corpus
means adding one entry there):

- `icd10` -- ICD-10-CM diagnosis codes (CDC/NCHS + CMS). Public domain.
  Chapter is the first letter of the code, per the ICD-10-CM spec.
- `hcpcs` -- HCPCS Level II procedure/supply codes (CMS). Public domain.
- `ndc` -- FDA National Drug Code Directory entries. Public domain. The
  `chapter` column is a Decoy-defined therapeutic bucket (A/B/C/D...); NDC
  has no native chapter structure, so `chapter_preserve: true` with `ndc`
  constrains to these Decoy-defined buckets, not any native NDC hierarchy.
- `mcc` -- ISO 18245 Merchant Category Codes. Public reference enumeration;
  see NOTICE.

**Licensed code sets: upload-only, never shipped (HC-2 D2b).** The clean
split: the valid code UNIVERSE (which codes exist, their format) is what the
engine ships when it is public domain; the FREQUENCY distribution (how often
each code appears) is always learned from the customer's own data, never
shipped, because real frequencies come from claims data the engine cannot
redistribute and which differ by specialty/payer/population anyway. Some
code universes are themselves licensed, not public domain -- CPT (AMA) and
APR-DRG (3M, a proprietary grouper) -- and the engine hard-refuses to ship
them: `code_set: cpt` or `code_set: apr_drg` with `corpus_source: shipped`
(or absent) raises `PlanCompileError` (`code_set_reserved_licensed_name`) at
config-validation time, before any I/O. The only legal path for a reserved
name is `corpus_source: customer:<path>` to your own separately-licensed
copy -- exactly the same customer-corpus flow documented above, just with a
reserved name. The reserved-name set (`RESERVED_LICENSED_NAMES` in
`transforms/_codeset_provenance.py`) is deliberately disjoint from
`CODESET_REGISTRY`: a reserved name is never a shipped one.

**Schema invariants (HC-2 D2c, corpus-agnostic).** Every corpus -- shipped or
customer -- must have a `code` column whose values are non-null, non-empty,
and unique (`code_set_corpus_null_code`, `code_set_corpus_empty_code`,
`code_set_corpus_duplicate_codes`); when a `chapter` column is present, it
must be populated for every row (`code_set_corpus_incoherent_chapter`). These
checks are corpus-agnostic by design -- no code-system-specific regexes, no
mandatory `description` column -- deferred until the real full corpora (HC-1
slice 2) land and their per-system format conventions are settled.

**Verifying a corpus file without a masking job (HC-2 item 1).**
`decoy_engine.transforms.code_set.verify_corpus(path)` runs the exact same
schema and provenance checks the load path runs, and returns a frozen
`CorpusVerifyReport` (`ok`, `path`, `row_count`, `provenance` summary,
`problems`) instead of raising -- the single validation source of truth a
CLI `codesets verify`/`add` command or a platform upload check can call
before registering a corpus. Like the evidence summaries above, the
provenance field carries counts and identifiers only, never raw codes.

**HC-1 (2026-07-17): these are abbreviated seeds, not full code sets.** Every
shipped file above carries `is_seed: true` in its provenance (see below) --
today's corpora are a handful of representative codes per chapter/section,
not the complete CMS/CDC/FDA/ISO data. Row counts are intentionally not
documented here (they will change when the full data replaces the seed);
call `decoy_engine.transforms.code_set.load_corpus(name)` and check
`len(...)`, or `load_corpus_provenance(name)` for the full provenance
record. Replacing the seeds with the full public code sets is a separate,
larger change (real network-fetched CMS/CDC/FDA data, its own sourcing
verification); the provenance and scale infrastructure below already exists
for that drop-in.

**Provenance and evidence surfacing (HC-1 slice 1).** Every corpus file
carries Parquet key/value metadata: `source`, `source_url`, `license`,
`citation`, `source_version` (the source's own release identifier, e.g.
`"FY2024"`), `effective_date` (ISO date the release took effect), and
`is_seed`. This is read back at load time into a typed provenance record:

- A **shipped** corpus missing any required field (`source`,
  `source_version`, `effective_date`, `license`) fails closed
  (`PlanCompileError`, code `code_set_corpus_missing_provenance`) --
  the engine ships it, so it must be able to say where the codes came from.
- A **customer** corpus (`corpus_source: customer:<path>`) may omit
  provenance entirely (logged as a warning, not an error) -- it is not
  required for the strategy to function. If a customer corpus DOES carry a
  provenance stamp, it must be complete; a partial stamp also fails closed
  (a half-filled provenance block is worse than none).

Provenance is surfaced as evidence, not as plan state: it is stamped ONLY
into `ExecutionResult.quality_metrics['code_set_corpora']`, a list of
`{code_set, source, source_version, effective_date, license, is_seed,
row_count}` entries, one per code_set column used in the job (counts and
identifiers only -- never raw codes), from the corpus actually loaded at run
time. It is never written into the Plan YAML manifest: a code corpus is
data, which may be swapped, absent, or unreachable in whatever environment
`plan_to_yaml` happens to run in, so stamping it there would make the plan
artifact non-deterministic (a swapped/absent corpus silently changes or
drops the block) for a field that does not round-trip anyway.

**Cross-version keyed-access caveat (inherited from SP-06 corpus-sort pattern).**
MASK mode selects at position `HMAC(...) % candidate_count` over the
code-sorted corpus. Deterministic within a corpus version. NOT stable if corpus
row count changes: a given input maps to a different output code after any row
is added or removed. Do not assume cross-version MASK output stability for
`code_set` columns.

**Carry-forwards (not yet built):** additional shipped corpora LOINC, CIP,
NUCC, UPC/EAN; CPT and MedDRA bring-your-own-corpus workflow documentation; an
out-of-corpus-input `QualityWarning` signal (currently, an out-of-corpus input
is silently remapped to a real code). HIPAA-pack default wiring shipped in
SP-11.

#### Full public-domain corpora (opt-in ETL)

Decoy ships a Python ETL under `scripts/codeset_etl/` that fetches, normalizes,
and writes the complete public-domain US federal healthcare code sets from their
authoritative sources (FDA, CDC, CMS). A pipeline is not limited to the tiny
shipped seed corpora; it can point `corpus_source` at the full real data.

Available corpora:

| Corpus | Source agency | ~Row count | Chapter support |
|---|---|---|---|
| `ndc` | FDA National Drug Code Directory | 217,000 | No |
| `icd10` | CDC/NCHS ICD-10-CM (FY2026) | 74,719 | Yes (22 clinical chapters) |
| `icd10pcs` | CMS ICD-10-PCS (FY2026) | 79,115 | Yes (17 sections) |
| `hcpcs` | CMS HCPCS Level II (2026Q3) | 8,725 | No |
| `msdrg` | CMS MS-DRG Definitions (v43.0) | 772 | No |

To fetch and cache a corpus:

```bash
python -m scripts.codeset_etl.update ndc
python -m scripts.codeset_etl.update icd10
python -m scripts.codeset_etl.update icd10pcs
```

Each command writes a Parquet file to the cache directory (default:
`~/.cache/decoy-engine/codesets/`; override with `DECOY_CODESET_CACHE_DIR`). A
pipeline opts in by setting `corpus_source` to the output file using the
existing customer-corpus syntax:

```yaml
columns:
  - name: drug_code
    strategy: code_set
    provider_config:
      code_set: ndc
      corpus_source: customer:~/.cache/decoy-engine/codesets/ndc.parquet
```

**Why opt-in, not bundled.** The ETL lives under `scripts/`, which the wheel
build excludes (`pyproject.toml` specifies `packages = ["src/decoy_engine"]`).
This keeps the wheel small and fetching explicit: a user who never runs the
update command sees exactly the current shipped-seed behavior, unchanged.

**License and coverage.** These five are public domain (17 U.S.C. 105, US
federal government works). Licensed code sets that coexist in this space
(CPT by the AMA, CDT Dental codes by the ADA, APR-DRG by 3M, SNOMED CT) are
never bundled; the ETL parsers reject copyrighted codes fail-closed. A customer
licensed for any of these can supply their own file via `corpus_source:
customer:<path>` just as they would for any other custom corpus.

**Chapter preservation availability.** The `chapter_preserve` config option
works for `icd10` and `icd10pcs` because every code in those corpora carries a
chapter field (ICD-10-CM has 22 clinical chapters; PCS has 17 sections derived
from each code's first character). HCPCS and MS-DRG have no chapter field in
their source data, so `chapter_preserve: true` on those corpora fails closed at
plan-compile time (`code_set_chapter_column_missing`). Set `chapter_preserve:
true` only when the corpus is known to carry a chapter column.

```yaml
# Mask ICD-10 diagnosis codes, preserving chapter grouping.
columns:
  - name: diag_code
    strategy: code_set
    provider_config:
      code_set: icd10
      corpus_source: customer:~/.cache/decoy-engine/codesets/icd10.parquet
      chapter_preserve: true

# Mask ICD-10-PCS procedure codes, preserving section (chapter).
columns:
  - name: proc_code
    strategy: code_set
    provider_config:
      code_set: icd10pcs
      corpus_source: customer:~/.cache/decoy-engine/codesets/icd10pcs.parquet
      chapter_preserve: true

# NDC, HCPCS, MS-DRG: no chapter field, chapter_preserve not applicable.
columns:
  - name: drug_code
    strategy: code_set
    provider_config:
      code_set: ndc
      corpus_source: customer:~/.cache/decoy-engine/codesets/ndc.parquet
```

Use it for diagnosis codes, procedure codes, and other controlled-vocabulary
fields where the output must be a real code from the same code system.

### truncate

Keeps the first (or last) N characters of each value; nulls preserved.

- `length`: number of characters to keep (>= 1).
- `keep`: `head` (default) or `tail`. The legacy `from_end: true` is a
  deprecated synonym for `keep: tail`.
- `mask_char`: when set, the dropped span is replaced with this single
  character repeated (output length matches input); when unset, the dropped
  span is simply removed.

A column of whole numbers can have empty cells. Each empty cell stays empty. The other cells are
read as the whole number: `7` gives `7`, and a large number keeps every digit.

Use it for "keep last 4" identifier masking and similar cuts of text. For US ZIP codes use
`geo_generalize`. `truncate` cuts the text it gets, so the number `2134` gives `213`.

### formula

Applies a user-defined expression to each value through a safe-eval boundary.
Nulls pass through.

- `formula`: the expression string (required).

A formula with no draw function is a pure function of the cell. `randint`, `choice`, `random`
and `gauss` are keyed by the mask secret, the scope and the source value, so a formula that names
one needs a mask secret. The scope is the column's namespace when it has one, and `mask.formula`
otherwise. The table, the column and the row number play no part: one value gets the same draws
in every row, order, subset, chunk and table that shares the key and scope, so the same value
always gets the same output. A column with few distinct values gives few distinct outputs, and
`value + randint(0, 9)` adds the same noise to every `7`. A formula that draws reads an integer
column as integers, also beside a null (`len(str(value))` of `7` is 1, not 3). A `nested` child
formula draws on its leaf value the same way.

A missing, empty or blank formula is refused at plan compile (`mask.formula_missing`), and so is
one that does not parse or uses syntax the evaluator cannot run (`mask.formula_invalid`). The
column is never written unchanged. A row that fails stops the job with
`mask_formula_evaluation_failed`, which names the table, column and row number but never the value.

Use it for derived transforms that none of the other strategies cover. Prefer a
purpose-built strategy where one exists.

### derived

Computes a column's value from other columns in the same row via a
closed-vocabulary Lark expression (SP-06). Works in both mask mode (replaces
an existing column value) and generate mode (computes a new column from
already-generated siblings). Deterministic by construction: same row context,
same output. No RNG is involved; there is no code branching between mask and
generate paths.

**Config (mask mode):** `strategy: derived` on a column; parameters under
`provider_config:`.

**Config (generate mode):** `type: derived` on a generate column; the same
parameters sit at the top level of the column config, not nested under
`provider_config:`.

Common parameters:

- `expression` (str, required): a closed-grammar expression. Column references
  are bare identifiers (no dots, no dunders). The permitted forms are:
  arithmetic (`+`, `-`, `*`, `/`, `//`), comparison (`==`, `!=`, `<`, `>`,
  `<=`, `>=`, `in`), logical (`and`, `or`, `not`), string concat
  (`concat(a, b, ...)`, two or more arguments), substring
  (`slice(s, start[, end])`, Python-native 0-indexed slicing -- e.g.
  `slice(firstname, -4)` for the last 4 characters), date
  (`days_between(start, end)`), ternary (`value if condition else other`,
  or `if(condition, value, other)`), and literals (integers, floats, double-quoted strings, `True`, `False`,
  `None`). Anything outside that set raises `ValidationError` at config-parse
  time, before any row data is touched. A column value that looks like an
  expression string is treated as data and is never re-evaluated.
- `bounds` (dict, optional): `{min: float, max: float}`. Clips numeric output
  after evaluation. Non-numeric results (strings, booleans, `None`) pass
  through unchanged. Bounds apply only when the expression produces a real
  number (int or float, but not bool). `min > max` is rejected at config-parse
  with `PlanCompileError(derived_bounds_inverted)`.
- `null_propagation` (str, default `explicit_null`): controls how null values
  in referenced columns are handled. A null is `None`, a float NaN of any
  type, `Decimal('NaN')`, `pd.NaT`, `numpy.datetime64('NaT')` or `pd.NA`; the
  strings `"NaT"` and `""` are values, not nulls.
  - `explicit_null` (default): output is `None` when any referenced column
    is null.
  - `sentinel`: null values in referenced columns are replaced with
    `""` before evaluation; the expression always runs.
  - `default`: null values in referenced columns are coerced to `0`
    before evaluation; the expression always runs.

Validation timing:

- Expression syntax: validated at config-parse time via `compile_expr`.
  Raises `ValidationError` before any row data is touched.
- Column-ref existence: validated at plan-compile time via
  `check_derived_column_refs` in `plan/_checks.py`. A missing column ref
  raises `PlanCompileError(derived_missing_column_ref)`.
- Cyclic references (direct and transitive, detected via DFS): same check,
  same timing. Raises `PlanCompileError(derived_cyclic_ref)`. Both checks
  run before any execution begins.

**One type per comparison.** A comparison of a column with a literal (either side), and a
column `in` a list of literals, use one type: text with a double-quoted string, a number column
with a number, a boolean column with `True`, `False` or a number. No comparison takes `None`, and
a date, timestamp, time or binary column takes no literal. Otherwise the run stops with
`plan/expression_literal_type_mismatch` before anything is published; the error gives the place of
the expression and the compared column. This covers every such comparison, whichever branch it
sits in. The type is that of the values the column holds when the expression runs, so a masked
column is judged by its masked values (a hashed number is text). Validation refuses it earlier
where the config shows the type: a column of a source table that no rule writes, and a generated
`provider`, `constant`, `categorical` or `distribution` column. A column of unknown or mixed type
is not judged, and neither is a computed operand (`k + 1 == 7`), a comparison of two columns, or
`formula`. `k == ""` under `null_propagation: sentinel` and `k == 0` under `default` (with `==`,
`!=` or `in`) test for a blank and are accepted on any column.

Row-level evaluation errors (for example `ZeroDivisionError`, `TypeError`)
fail the job. The error message names the column and row index so the
offending data can be located without re-running. There is no silent
passthrough of rows that fail evaluation.

**Security.** The SP-06 Lark grammar is the sole security boundary on this
path. The engine calls no `eval()`, `exec()`, or `__import__`. A column value
that looks like an expression string is treated as data and is never re-parsed.

In generate mode, each derived column reads from already-generated sibling
columns in declared order. Plan compile refuses a forward reference (a derived
column that references a sibling declared later in `generate_columns`) with
`generate_column_forward_reference`. Declare dependencies before the columns
that read them.

**Shipped in SP-10b:** `case_when` (closed-grammar CASE WHEN conditional
expression) and `derived_aggregate` (intra-table scalar aggregate). Neither
implements `conditioned_on`: `case_when` is a conditional expression construct
in the closed grammar; `conditioned_on` is a separate planned parameter on the
`categorical` strategy (per-row nested weight tables). For generated columns it is built as
`condition_on` with `by` on a `categorical` column (see [categorical](#categorical)).

`grouped_series`, `windowed_date` and `group_key` are built; their keys are in
the table under [Options are checked per type](#options-are-checked-per-type).

**Carry-forwards (SP-10c and later, not yet built):** FK extensions
(`cardinality`, `composite_depth`, `null_m2m`); layer-2/3 features
(`conditioned_on`, `reconciliation_pass`).

```yaml
# Mask mode: replace an existing column value using source siblings.
columns:
  - name: age_in_months
    strategy: derived
    provider_config:
      expression: "age * 12"
      bounds:
        min: 0
        max: 1500
      null_propagation: explicit_null

# Generate mode: build a column from already-generated siblings.
# Declare first_name and last_name before full_name.
generate_columns:
  - name: first_name
    type: faker
    faker_type: first_name
  - name: last_name
    type: faker
    faker_type: last_name
  - name: full_name
    type: derived
    expression: "concat(first_name, last_name)"
```

Use it to compute a column that is a deterministic function of other columns in
the same row, without writing a custom provider.

### derived_aggregate

Computes a single aggregate scalar over a named source column in the same table
and fills every row of the target column with that scalar (SP-10b /
ISO/IEC 9075-1 set-function semantics).

**Intra-table in mask mode.** A masked column aggregates a column of its own
table. In generate mode a column can instead aggregate each parent row's own
children (`parent.total = sum(child.amount)`) with `from_table` and `via`; see
"Per-parent aggregates" under the generation strategies.

Config keys:

- `op` (str, required): one of `sum`, `mean`, `min`, `max`, `count`. Any other
  value raises `PlanCompileError(derived_aggregate_op_invalid)` at config-parse
  time before any DataFrame is touched.
- `column` (str, required): name of the source column in the same table. A
  missing reference raises `PlanCompileError(derived_aggregate_missing_column_ref)`
  at plan-compile time for a masked column, and
  `PlanCompileError(generate_column_forward_reference)` for a generated one.

Works in both mask mode (`strategy: derived_aggregate` on a column with `op`
and `column` under `provider_config:`) and generate mode (`type: derived_aggregate`
with `op` and `column` as top-level generate-column keys).

Null handling follows the SQL standard (ISO/IEC 9075-1): NULLs are excluded
from sum / mean / min / max; count counts non-null rows only.

**Privacy note on min / max.** sum, mean, and count produce aggregate scalars
with no individual-row signal. min and max return an actual extremal value from
the source column, broadcast to every row; that value is a real data point from
the source. Do not assume min or max hides individual data. The GDPR technique
class defaults to pseudonymisation (conservative assumption per Art 4(5) GDPR);
override at the column level if the aggregate is demonstrably non-identifying.

```yaml
# Mask mode: fill every row of 'total_paid' with the sum of 'amount'.
columns:
  - name: total_paid
    strategy: derived_aggregate
    provider_config:
      op: sum
      column: amount

# Generate mode: fill every row of 'row_count' with the count of 'id'.
generate_columns:
  - name: row_count
    type: derived_aggregate
    op: count
    column: id
```

Use it to attach a table-level summary scalar to every row (for example: a
grand total, a mean rate, or a non-null row count computed from a sibling
column).

### group_key

Gives every row that shares a group value the same opaque key, so a group such
as a household stays linked without exposing the real group identifier. The key
is the group value passed through the keyed derivation under the `group_key` strategy root
of the mask key, in the namespace `group_key/<column>`. Two `group_key` columns therefore derive
independent keys. The column needs no `namespace` of its own, and it is refused
when the run has no mask secret.

- `group_by` (required): the column that defines the group.
- `length`: hex characters in the key. Even, from 8 to 64. Default 16.
- `prefix`: constant text put before the key. Default none.

Rows with the same `group_by` value get the same key on every run that uses the
same mask secret. A row whose group value is null gets a null key. No placeholder
text is used, so a null never shares a key with a real "None", "<NA>" or "nan" value.

Refusals at compile time: `group_key_group_by_missing`, `group_key_length_odd`,
`group_key_length_out_of_range` and `group_key_missing_group_by_ref` (the
`group_by` column is not in the table).

### grouped_series

Writes a per-group counter or walk into the column. The source value of the
column is not used.

- `group_by` and `order_by` (both required, and different columns): the first
  splits rows into groups, the second orders rows inside each group.
- `generator`: `cumcount` (default) or `monotone_walk`.
- `start`: the first value in each group. Default 0 for `cumcount`, 1 for
  `monotone_walk`.
- `step`: for `cumcount`, the gap between values. For `monotone_walk`, the
  smallest step. Default 1. It must be from 0 to `max_step`.
- `max_step`: the largest step of a `monotone_walk`. Default 10.

`cumcount` counts rows inside each group in `order_by` order and draws nothing.
`monotone_walk` never decreases inside a group. Its steps are drawn from a
stream derived from the mask key, the namespace `grouped_series/<column>` and the
group value, so a run with the same secret writes the same walk. Both
generators are treated as keyed, so a run with no mask secret is refused even
for `cumcount`.

Refusals at compile time: `grouped_series_group_by_missing`,
`grouped_series_order_by_missing`, `grouped_series_group_by_equals_order_by`,
`grouped_series_generator_invalid`, `grouped_series_step_out_of_range`,
`grouped_series_missing_group_by_ref` and `grouped_series_missing_order_by_ref`.

### windowed_date

Writes a date inside a window around an anchor date in another column of the
same row, for example a discharge date a few days after an admission date.

- `anchor` (required): the column that holds the anchor date.
- `max_days` (required): the largest offset in days, an integer from -36,500 to
  36,500.
- `min_days`: the smallest offset in days, an integer in the same range. Default 0.
  It may be negative and must not exceed `max_days`.
- A column whose `anchor`, read as text, is its own name refuses the window
  `min_days: 0` (or absent), `max_days: 0`.
- `distribution`: `uniform` (default), `early` (offsets near `min_days` are more
  likely) or `late` (offsets near `max_days` are more likely).
- `preserve_values`: a list of ISO dates (`YYYY-MM-DD`) that are sentinels when they
  appear in the anchor column, such as `9999-12-31` for "unknown admission". A row
  whose anchor is a declared date gets that same date as its derived cell, so "unknown
  admission" gives "unknown discharge". The derived column's own source value is never
  used. The row is kept and draws no offset, and every other row keeps its position, so
  it draws what it would without the sentinel rows. A declared date is not range-checked.
  Matching is by calendar day, so a datetime anchor on a declared day also matches. No
  `date_format` is needed. A declared day with a malformed clock (`9999-12-31T99:99`)
  is not a sentinel and is refused as an invalid anchor. The kept rows are counted in
  `quality_metrics["date_preserve"]`, as for `date_shift`.
- A generated `windowed_date` column accepts `preserve_values` too. When its anchor is a
  `statistical` column that declares a sentinel (see "Declared sentinel dates (statistical)" below), name the
  same date here: window admission refuses a sentinel anchor outside 1700-01-01 to 2200-12-31
  that this column does not declare, with `plan/generation_unbounded_column` on `anchor`.

The output is text in `YYYY-MM-DD` form, from anchor plus `min_days` to anchor
plus `max_days`, inclusive. The offset is drawn from a stream derived from the
mask key, the namespace `windowed_date/<column>` and the row's position in the
table, so it depends on the position and not on the anchor value. A `when:` gate
keeps each row's position in the whole table. A null anchor gives a null output.

A non-null anchor must be an ISO date or datetime with no timezone, from
1700-01-01 to 2200-12-31, unless it is a declared `preserve_values` date. Any other
anchor, or a result outside that range, stops the run: a far anchor with
`runtime.date_outside_strategy_range` (declare the date to keep it), a far result with
`runtime.windowed_date_offset_out_of_range`. The error names the row position and never the value. No row is
clamped. The column is refused when the run has no mask secret.

Refusals at compile time: `windowed_date_anchor_missing`,
`windowed_date_max_days_missing`, `windowed_date_min_exceeds_max`, `windowed_date_window_out_of_range`,
`windowed_date_days_not_int`, `windowed_date_self_anchor_window_zero`,
`windowed_date_distribution_invalid` and `windowed_date_missing_anchor_ref`.
At run time `windowed_date_position_out_of_domain` refuses a row position it
cannot encode, and `windowed_date_row_number_out_of_range` refuses a global row number below 0 or at
or above 2**62 (the offset draw keys on `2 * row + draw`).

### nested

Use `strategy: nested` on a column containing JSON documents. A single child uses
`provider_config.target` and `provider_config.strategy`. For several paths, give each rule its
target and child strategy under `provider_config.rules`. A namespace on the child applies to that
path. Without one, the child inherits the enclosing column's resolved namespace. A namespace
written on the column must agree with its block or relationship binding. When neither exists, the
child uses the same default as its flat strategy. Code-set generation requires a resolved
namespace.

Faker, categorical, code-set generation and drawing formulas select from the source leaf value
under the mask key. Code-set masking remaps the source code under that key. Repeated values share
a draw under the same scope and settings. Integer leaves remain exact beside JSON null or
fractional numbers. Each rule collects its matches across the column before applying the child.
Faker unique and match place distinct values across that batch. Scale keeps fixed draws and checks
whether the batch meets its cardinality target.

The keys of a nested `provider_config` are a closed set. The single-child form holds only `target`,
`strategy`, `strategy_config`, `namespace` and `pool_size`. The rules form holds only `rules` and
`pool_size`, and each rule holds only `target`, `strategy`, `strategy_config` and `namespace`.
`pool_size` sizes the pool of every `faker` child of the column, and needs one. Any other key is refused at
compile (`plan.nested_key_unknown` on the column's mapping, `plan.nested_rule_key_unknown` on a
rule).

A cell that is not valid JSON, repeats an object key, or is over the size or depth limit records a
`format_error` row error. The cell is not written to the output: the run fails, or the row is
quarantined when quarantine covers `format_error`.

### passthrough and structural handlers

- `passthrough`: leaves the column untouched. Use it to make an unmasked column
  explicit in the config.
- `from_parent`: for the child key column of a relationship. The column takes the value its parent
  key column received, so an unmasked parent key gives an unmasked child. See
  [relationships](relationships.md#what-the-two-key-columns-declare).
- composite: not a `strategy` you set. A group of `faker` columns that list each other in
  `coherent_with` selects one of the generation composite providers (name-plus-email,
  city-state-zip and so on).
- nested: a `strategy` you set on a column of JSON documents. See [nested](#nested).
- Composite groups (`coherent_with`) draw by source value from the mask key, so they need the
  mask secret. A row's key is the whole tuple of the group's source members, so two rows that
  share one member but differ in another draw different bundles. Members are taken in the
  provider's role order (a `composite_custom` group uses the order of its bundle slots), and a
  null member is told apart from an empty string, so the same roles give the same bundle in
  two tables whatever the columns are named. A null member stays null, and a row whose members
  are all null delivers a null bundle. A group with no `namespace` takes the kind scope of its
  provider, `kind/<composite provider>/default/10000/<digest>`, which holds no table or column
  name; a `namespaces:` or relationship binding of the whole group outranks it, and a
  `namespace:` written on a member keeps the group apart. `deterministic: false` on a member is
  refused with `faker_requires_value_key`. A picked member never delivers the row's own source
  value, and composite errors read `masking draw` on every route (see the own-value rule above).

### Address groups

`composite_city_state_zip` (`city`, `state`, `zip`) and `composite_address` (`city`, `state`,
`street_address`, `zip`) replace a whole address with one real row of the shipped locality table
(`us_zip5_city_state`, 50 states and DC). With no `keep` every member is masked, as before.

`keep: [state]` leaves the state as the source has it and draws city and zip from a row of that
state. The kept column is an ordinary `passthrough` column that sits outside the group:

```yaml
- {name: city,  dtype: string, strategy: faker, provider: composite_city_state_zip, coherent_with: [zip],  provider_config: {keep: [state]}}
- {name: state, dtype: string, strategy: passthrough}
- {name: zip,   dtype: string, strategy: faker, provider: composite_city_state_zip, coherent_with: [city], provider_config: {keep: [state]}}
```

This `keep` names columns that stay whole. It is not the `keep` option of `truncate`, which keeps
part of a value.

Rules, each refused with `composite_keep_invalid` before any source is read. The refusal path
names the table, the column and the rule.

- The provider must list the role (only `state` today), `keep` is a list of distinct role names,
  and every masked member carries the same list.
- The masked members plus the kept roles are the provider's output columns. A kept name is not
  written in `coherent_with`.
- The kept column is a plain `passthrough` column with no `when:`, and nothing else writes it: no
  `derive`, no second group, no relationship that makes it a child.
- No masked member of the group is the child of a relationship.
- Every member declares `dtype: string` or `large_string` and no parsing, sentinel or output
  contract. The kept column is delivered exactly as the reader produced it, with its Arrow type.
  Literal `N/A` in typed input stays `N/A`; the default CSV reader reads that token as null.
- No `unique` or `match_source_cardinality` on a masked member.

Draw. The row key is the whole source tuple, kept state included, written as it is: `TX` and
`Texas` select the same state but key different draws, so the two can still pick the same
address. Every draw leaves out the source row's own rows: the source state on a full mask, the
source city inside a kept state, and any row that has the source zip. A masked street is never
the source street. A null or unknown kept state (`Tex`, `N/A`, `AE`, null) keeps its value, and
the row draws city and zip from the whole table. Null members stay null.

Warnings, both value-free counts of rows: `locality_keep_unknown_value` (a null or unknown kept
state) and `locality_small_candidate_set` (fewer than 20 candidate rows). Washington, DC has 277
rows and 271 of them are named Washington, so a kept `DC` leaves at most 6 candidates and
reports the second warning.

`keep` trades privacy for realism: the state is a quasi-identifier that stays visible. This is not
a HIPAA Safe Harbor claim. To coarsen a zip instead of keeping it, see `geo_generalize`. A group
that runs on the chunked route is refused with `strategy_not_chunk_safe`, and the out-of-core
route declines it.

### Intentional collisions (allow_collisions)

A deterministic `faker` column already maps many sources onto a fixed pool, so
two distinct source values can share an output by default. How often depends on
`pool_size`. Set `allow_collisions: true` on a column to state that on purpose
(the classic "Tom and Peter both become Matt" case), for example to model a
smaller masked population. Only `fpe` is one-to-one, and only inside its format
domain. Untruncated `hash` and `tokenize` are collision-resistant.
`--post-validate` reports how many distinct source values a `faker` column lost.

```yaml
columns:
  - name: customer_name
    strategy: faker
    provider: person_first_name
    namespace: people
    allow_collisions: true
```

It is a compile-time alias for `cardinality_mode: reuse` plus `deterministic:
true`, so it requires a namespace and conflicts with an explicitly different
`cardinality_mode` (the compiler raises `allow_collisions_mode_conflict`). When
such a column is vaulted, the ambiguous source-to-masked pairs cannot be
reversed and are counted in the vault's `ambiguous_dropped`. The default
selection is the same, so this knob changes no output.

### Conditional masking (when:)

Set `when:` on a column to mask only the rows a predicate selects. The other rows
keep their source value. A blank `when:` means no condition.

The predicate picks rows by the row's ORIGINAL values, from any column. "Mask `email` only on
rows where the original `country` = 'US'" holds even when the job also masks `country`. Column
order and names do not change which rows it selects. A column the job creates (`derived`,
`group_key` and the other creating strategies) keeps reading the masked values of its drivers.

```yaml
columns:
  - name: email
    strategy: redact
    when: "country == 'DE' and consent != 'yes'"
  - name: country
    strategy: passthrough
  - name: consent
    strategy: passthrough
```

The predicate is checked against a closed grammar for every caller, so a bad one fails
before any row is masked and not mid-run. The same check runs when a config is loaded through
`PipelineConfig`, when a raw config dict is compiled (`compile_plan`, `run_config_only_checks`,
`run_pipeline` and the chunked entry points), when a stored plan is loaded (`plan_from_yaml`)
and before a compiled `Plan` is executed. A `when:` that is not a string is refused with the
same error code and is never silently dropped. The accepted forms are:

- A comparison of one column and one literal, in either order: `==`, `!=`, `<`,
  `<=`, `>`, `>=`. Example: `age >= 18` on a number column, `'DE' == country`.
- Membership in a non-empty literal list: `status in ['a', 'b']`,
  `status not in ['x']`.
- `and`, `or`, `not` and parentheses.
- A column is a bare name or `source.<name>`: the two mean the same, the column's value
  as the source held it. `masked.<name>` is parsed and refused with the error code
  `when_masked_reference_unsupported` (planned for 1.x; V1 reads original values only).
  A column name that holds a dot or another character outside ASCII letters, digits and `_`
  is written in backticks, with or without the prefix: `` `a.b` == 'x' ``,
  ``source.`first name` == 'x' ``. A quoted name holds no backtick, backslash or control
  character, and the reserved-name rule below applies to it too. `source` and `masked` are
  prefixes only before a dot: a column named `source` is still read as `source == 'web'`.
  Spaces around the dot are accepted, as in pandas: `source . status == 'x'` reads `status`.
- Literals are integers in the int64 range, finite floats, `True`, `False` and
  strings in single or double quotes. A string holds no backslash, no quote
  character and no control character.

A condition compares a column with a literal of its own type. Any other pair is refused with
`plan/when_literal_type_mismatch` for every operator, each item of an `in` or `not in` list, and
each part of `and`, `or` and `not`; the error says which edit repairs it. The type is that of the
column the condition reads: after its declared cast and the table's `transforms`, before any masking
rule.

| The column holds | Write | Refused |
|---|---|---|
| Text, and each CSV column with no `logical_type` | `code == '7'`, `code > 'M'`, `code >= ''`, `active == 'True'` | `code == 7`, `code in [7, 14]`, `active == True` |
| Numbers: integer, float or decimal, a CSV column with a number `logical_type`, or a fixed-width column whose layout says `int` or `float` | `age >= 18`, `age in [7, 14]` | `age == '18'`, `age != ''` |
| `date` (a day with no time) | `day == '2024-01-31'`, `day in ['2024-01-30', '2024-01-31']` | any text that is not a real day written `YYYY-MM-DD`, a number |
| Timestamps with no time zone | `seen >= '2024-01-31'`, `seen == '2024-01-31 08:00:00'` | a time with an offset, a text that is no time, `now`, `today`, a time with no day |
| Timestamps with a time zone | `seen >= '2024-01-31 00:00:00+00:00'` | a time with no offset, a zone name that is not known (`EST`) |
| Booleans | `active == True`, `active == 1` | `active == 'True'` |
| Times and binary data | nothing: compare another column | every literal |

To compare a CSV column by size, declare it as a number ([declared casting](declared-casting.md)):
quoted digits compare as text, so `'9' > '18'`.

A number column may be compared with `True` (1) and `False` (0). A list, a struct and a duration are
not judged.

`compile_plan` and `run_pipeline` read the types from the sources. `run_config_only_checks` knows
the CSV columns, the types of a fixed-width layout and the declared columns, and any schema given in `sources`. A column whose type is
not known before the run (one that a `derive` transform makes) is checked on its values, before the
table gives any output. A stream of chunks is judged by its known schema before the first chunk, and
is refused at the chunk where the type changes; the chunks before it are already delivered. A
per-table entry judges only the table it masks. The error carries the place of the condition in
`path`, and the compared column in `reference`. `reference` is empty for a name that is not safe to
print (for example one with a `/`).

**Types in a table's `transforms`.** A `filter` or `derive` expression follows the same rule: a
column is compared with a literal of its own type, else it is refused with
`plan/expression_literal_type_mismatch` by validation when the type is known, and otherwise with
`runtime/expression_literal_type_mismatch` before the table gives output. A calculation has the type
of its result: `first_name + 'x'` is text. A blank row counts as in a `when:`, also in an integer
column. A list takes text, numbers, `True` and `False`; `None` and a column in the list are refused.
An expression that calculates with a text column (`age * 2`, `abs(age)`) is refused with the same
code. Text joins to text: `first_name + ' ' + last_name`; a missing part gives a missing result.

A `filter`, a `derive` and a `sort` read a column by its declared `logical_type`, as a `when:` does:
with `logical_type: integer` on a CSV column, `age >= 18` and `age * 2` work, and `sort` puts 9
before 10. With `logical_type: date`, `day >= '2024-01-31'` works. The table itself keeps its text
until the declared cast, after the transforms, so `dedupe` still sees `007` and `7` as two rows. A
cell that does not parse follows the `error_policy` of the column at the first transform that reads
it ([declared casting](declared-casting.md)).

A decimal column compares with the number as it is written: `price == 1.10` finds 1.10. A
calculation with a decimal column is refused.

A text column beside a column of another type (`code == printed`) is refused too. Two columns of
other types, an attribute (`name.str`) and a column of unknown type are not judged.

**Whole numbers in a table's `transforms`** are calculated in 64 bits, whatever the size of the source
column: a derived column is `int64`, or `uint64` for a result above the `int64` range. What an operand
holds decides, so `v.fillna(0) + 1` and `v + True` count too. `//` rounds down, and `%` gives the
remainder that belongs to it. A result that fits neither type, a division by zero with `//` or `%`,
and a column of whole numbers to a negative power are refused with `runtime/derive_expression_error`
or `runtime/filter_expression_error`. `/`, and a calculation with a float, give a float, which holds
whole numbers exactly only up to 2^53. A method call follows the same limit: `v.sum()`, `v.cumsum()`,
`v.prod()`, `v.abs()` or `v.mul(3)` with a result past `int64` is refused with the same codes. A `derive` that only copies a column (`v`) keeps its type.

A gate that selects some rows leaves the others as they were, so the column holds the retained
values beside what the rule produced. They must be the same kind: text, integer, float, decimal,
boolean, temporal or binary. A rule whose output kind differs from the retained values (a
`faker` `random_int_range` or a `formula` over a text column, a string `faker` over an integer
column) is refused with `gated_string_output_on_numeric_unsupported` when some row is selected
and another row keeps a value. The refusal depends on the rows the gate selects, so a gate that
matches no row, or every row, does not trigger it. A null has no kind: a gate that selects
every non-null row may change the column's kind. An integer and a float never share a
column, with one exception: a float column may take integers that a float64 holds exactly,
that is within `-2**53` to `2**53` inclusive, and a float32 column becomes float64 when it
must. Whole-number floats may sit beside retained integers when each converts to the integer type
exactly, because a handler that reads a null reads its input as float64. A negative zero is
refused beside integers, since an integer has no sign. Any other mix is
refused, so a value is never rounded to fit. When the two sides
have different types of the same kind, the column keeps its type if the new values fit, else
it takes Arrow's common type (for example a wider decimal). A list or struct column must hold
the same kinds inside. A gated write whose output has an empty or all-null nested child beside a
typed nested column is refused, with no value in the message, as before. The error names the
table, column and strategy and the two kinds, never a value. A `categorical` rule keeps its own source-type check at ingest.

Everything else is refused with the error code `when_outside_closed_grammar`. Error messages
name the position and the construct, never the predicate text, because a predicate can embed
data values. What is refused: arithmetic, function and method calls, attributes,
subscripts, `@` references, comparing two columns, chained comparisons, `None`, empty
lists, bare references, bytes and f-string literals, a dotted name with no quote and
names with characters other than ASCII letters, digits and `_` unless they are quoted
with backticks (see the next paragraph). There is no null
check in the grammar. `x >= ''` (text column) and `x < 0 or x >= 0` (number column) select the
non-null rows, and their negations select the null rows, in every storage form of
the column. A name that pandas would not read as a column is reserved and refused as a reference: the numexpr function
names (`sin`, `abs`, `where` and the rest), the pandas eval names (`inf`, `nan`,
`index`, `columns`, `Timestamp`, `datetime`, `list`, `tuple`) and the Python
keywords. Nine more words are held back for later grammar and are refused too: `null`,
`true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith`, `endswith`. Matching
is exact and case-sensitive, so `NULL` and `Between` stay ordinary columns. Rename the
column or compare it through another one.

An integer column compares exactly on every route, including values and literals beyond
2**53, and a blank integer cell is treated as `NaN`: `!=`, `not in` and `not (...)` around a
comparison that is false for it select the blank row, and `==`, `in` and the ordering tests do
not. This holds for plain columns and for FK keys, declared integers, `date_shift` anchors,
`top_code` columns and `group_key` siblings alike. A 32-bit float column compares at its own
precision, so `rate == 0.1` and `rate in [0.1]` find the 0.1 that the column holds.

A null cell equals no literal, so `==`, `in` and
the ordering tests do not select it, while `!=`, `not in` and `not (...)` do. This holds for every
storage form of the column, also for the nullable types that Parquet written by pandas brings back
(`string`, `boolean`, `Float64`). A condition that gives no answer for a row stops the run with
`when_expression_not_boolean`. The native chunked route takes the selection from the same pandas
call the chunked pandas path makes for the same chunk, so the two agree at identical
chunking. A whole-frame run can select differently for a numeric column whose
representation depends on the rows present (an integer column with nulls is read as
floating point, so values above 2**53 compare differently); that is why the planner
auto-chunks a `when:` table only when every referenced column keeps one pandas type in
every chunk: string, large string, float of any width, timestamp, date32 or date64, plus an
integer or bool column whose null count is known to be zero (the Parquet footer or the
resident table). An integer or bool with nulls, an unknown null count, a dictionary,
decimal, nested, time or duration column keeps the table whole-frame.

Both native routes run `when:` for `hash`, `redact`, `truncate`, deterministic
`categorical`, `text_redact` (no NER), `bucket_perturb` and `date_shift` columns over a
string source: chunked execution and the unified full-frame route (a single-table
whole-frame job). A non-deterministic (seeded) `categorical` and a non-deterministic REUSE
`faker` under `when:` also run on both native routes, over a string source with string
predicate references, with output equal to the pandas route's (each selected row
keys on its full-table position). Two shapes still run on the pandas route: a `windowed_date`
column under `when:`, and a numeric-source faker under `when:`. On the unified route a
numeric-source faker or a non-string predicate reference simply declines to the full-frame
pandas route (same output); on the chunked route a positional `categorical`/`faker` whose target
or any reference is not a string is rejected with
`chunked_categorical_nondeterministic_when_not_supported` /
`chunked_faker_nondeterministic_when_not_supported`, because the per-chunk predicate
evaluation could otherwise select different rows than the whole frame. `bucket_perturb` and
`date_shift` need an explicit strftime
`date_format`, and `date_shift` needs no `group_by`. A `date_shift` value that fails to
parse in a selected row is a `format_error` row error; an unselected row keeps its value
and never errors. The predicate may
read any column, with one condition: a column that an earlier work node masks is
read after that mask by the pandas run, so a predicate that reads such a column
keeps the table on the pandas leg. Work nodes run in column-name order. Every
other strategy with `when:` runs the pandas leg, as does a table that has two
column names pandas' expression resolver reads as one. The unified route evaluates
the predicate once, with the same pandas call and on the same frame the pandas run
uses, so its selection equals the pandas run's for any column type it accepts,
numeric references included. If that evaluation raises, the job runs the pandas
leg from the start and raises that run's error. A job large enough to auto-chunk keeps a `when:`
table chunked only when the column is native-admitted, its target is a string and every column
the predicate reads is of a type listed above; otherwise it runs whole-frame. On the
auto-chunked route, passthrough columns (including the ones the predicate reads) equal the
source column exactly, so a NaN float stays NaN and `large_string` and `date64` keep their type. The chunked output
type of a native-admitted `when:` column is `string` on every chunk. The
whole-frame route keeps the type pandas infers for a column that is empty or
entirely null (Arrow `null`).

Security boundary: validation restricts a config-supplied predicate to the
grammar above. The pandas route still evaluates a validated predicate with
`DataFrame.eval` (`engine="numexpr"`, empty `local_dict` and `global_dict`), and
the native route takes its row mask from that same call. A config that skips
validation (a raw dict handed to `run_pipeline`) keeps today's behavior and is
not restricted to the grammar.

Under a `when:` predicate the keyed strategies (`faker`, `categorical`, `code_set` and a drawing
`formula`) draw from each selected row's source value, so a selected row keeps its output when the
predicate changes. A `windowed_date` column keys on the full-table row: it draws for each selected
row as if the predicate were not there, so a selected row keeps the same value when the predicate
changes. Nested children key on the leaf value. Faker `unique` and `match_source_cardinality`
place the distinct values of the rows the predicate selects, so a different predicate can change
that placement. `shuffle` and `joint_mask` depend on the order of the rows they receive.

## Generation strategies (generate mode)

In a generate table (one with `generate_columns`), each column declares a `type` instead of a `strategy`.

`sequence`, `categorical`, `faker` and `reference` columns accept `unique: true`, and a table
accepts `unique_together` for pairs of `reference` columns. See
[Unique generated columns](guides/generate-uniqueness.md).

### Options are checked per type

Each type takes a fixed set of keys, listed below. Every type also takes `name`, `type`,
`null_probability` (a number from 0 to 1) and `determinism` (`stable` or `fresh`). `unique` is
taken by the four types named above, and `pooled` by `faker` only (any other type refuses it
with `generate_option_unknown`). `generate_option_catalog()` returns this table: the columns
are `required`, `optional` and `required_when`, the common keys are `common`, and the required
keys marked "at plan compile" are also in `required_at_plan`. `decoy schema` closes each type
to its keys and lists the same required keys, and it allows `pooled` only on `faker` (other
types may carry `pooled: null`), so an editor flags a misspelt or misplaced key. A test checks
this table against `generate_option_catalog()`.

A `lookup` column takes exactly one of `file` and `codeset`: neither is `missing` on `file`, and
both is `generate_option_value_unknown` on `codeset`. The catalog lists the pair as `one_of`.

`output_type` (`int`, `decimal(n)`, `date` or `bool`) sets the type of the column written.
`distribution`, `sequence`, `grouped_series` and `derived_aggregate` take `int` or `decimal(n)`
only, `windowed_date` takes `date` only, and `reference`, `statistical` and `group_key` do not
take it.

| Type | Required | Optional | Required when |
|---|---|---|---|
| `sequence` | `start` | `step`, `prefix`, `suffix`, `pad_length`, `output_type` | |
| `faker` | `faker_type` | `locale`, `faker_kwargs`, `letter_case`, `output_type` | |
| `categorical` | `categories` | `weights`, `condition_on`, `by`, `output_type` | |
| `reference` | `reference_table`, `reference_column` | `distribution`, `weights`, `min_per_parent`, `max_per_parent`, `root_count`, `snapshot_file`, `source_column` | `weights` if `distribution: weighted` |
| `formula` | `formula` | `references`, `output_type` | |
| `statistical` | `snapshot_file` | `source_column`, `high_cardinality`, `allow_real_categories`, `other_mode`, `condition_on`, `preserve_values` | |
| `derived` | `expression` | `bounds`, `null_propagation`, `output_type` | |
| `derived_aggregate` | `op`, `column` (at plan compile) | `from_table`, `via`, `output_type` | |
| `grouped_series` | `group_by`, `order_by` | `generator`, `step`, `max_step`, `start`, `output_type` | |
| `windowed_date` | `anchor`, `max_days` | `anchor_via`, `min_days`, `distribution`, `preserve_values`, `output_type` | |
| `group_key` | `group_by` | `length`, `prefix` | |
| `constant` | `value` | `output_type` | |
| `distribution` | `family` | `low`, `high`, `min`, `max`, `output_type` | `low`, `high` if `family: uniform` |
| `lookup` | | `file`, `codeset`, `value_column`, `weight_column`, `output_type` | |
| `inherit` | `via`, `column` | | |
| `provider` | `provider` | `locale`, `field`, `group` | |

`derived_aggregate` is the one type whose required keys are checked at plan compile, not at
config parse: its transform refuses a missing `op` or `column` with `derived_aggregate_op_missing`
or `derived_aggregate_column_missing`.

Two layers refuse a bad column, and `decoy validate` and `decoy run` run both, so they refuse the
same configs:

- **Config parse** checks each key on its own: a key the type does not take
  (`generate_option_unknown`), a wrong type (`generate_option_type`), a value out of range
  (`generate_option_range`, for example `step: 0` or `null_probability: 2`), a value outside a
  fixed list (`generate_option_value_unknown`), weights that are negative, not finite, sum to 0
  or do not match the categories in length (`generate_weights_invalid`), a formula Python cannot
  parse or the evaluator cannot run (`generate_formula_invalid`), and two columns with one name
  (`generate_column_duplicate`). The location is the index path, such as
  `tables[0].generate_columns[2].weigths`.
- **Plan compile** checks what needs Faker, Arrow or the other columns: an unknown locale, faker
  type or faker keyword (`generate_locale_unknown`, `generate_faker_type_unknown`,
  `generate_faker_kwargs_unknown`), categories Arrow cannot put in one column
  (`generate_categories_mixed`), a key that names a column the table does not have
  (`derived_missing_column_ref`, `grouped_series_missing_group_by_ref`,
  `grouped_series_missing_order_by_ref`, `group_key_missing_group_by_ref`), a column the table
  has but generates later, a `windowed_date` anchor or `derived_aggregate` input that is missing
  or generated later, an `anchor_via` or parent anchor that does not exist, and a per-parent
  aggregate's `column` or `via` that the child table does not have
  (`generate_column_forward_reference`), `group_by` equal to `order_by`
  (`grouped_series_group_by_equals_order_by`), the formula rules below, `weighted` reference
  weights whose length differs from a `sequence` parent's `row_count`
  (`reference_weights_length_mismatch`; any other parent is checked against its real keys at
  run), and every other parse rule a type's transform has. Those
  keep the transform's own code, such as `derived_aggregate_op_missing`,
  `derived_bounds_inverted`, `grouped_series_generator_invalid`,
  `windowed_date_min_exceeds_max` or `group_key_length_odd`; `generate_option_invalid` is used
  only for a failure that carries no registered code. The path uses names:
  `tables.<table>.generate_columns.<column>.<key>`.

A refusal message holds the reason's fixed text and the table, column and option names. It
never holds a category, weight, formula or other option value.

### Memory floor

Before a resident generate run starts, the engine prices the bytes the generated tables must
hold, plus the seen-sets of `unique` columns. How it prices them follows the route the run will
take:

- **Arrow route** (every column eligible): each column at its Arrow size (fixed-width columns at
  their bit width, variable-width columns at one offset per row). All tables are held together,
  so their floors add up.
- **Legacy route** (any column declined): every column at one eight-byte list slot per row. The
  legacy path frees each table's slots before the next table starts, so only the largest table
  counts.

If that floor is larger than the machine's memory ceiling (the cgroup limit, else host RAM), the
run is refused with `generation_budget_exceeded`, and the message gives the bytes needed, the
bytes available and the largest table. `estimate_job_capacity` makes the same check and reports
`INSUFFICIENT` with that code, so the CLI refuses the config before a run: `decoy validate
pipeline.yaml` runs it as part of the whole pre-run gate, and `decoy validate preflight
pipeline.yaml` runs that layer alone. `decoy validate config` checks the config only and does
not run the capacity check. The floor is a lower bound, so a run that passes it can still run
out of memory. It is skipped when the run has an explicit memory budget
(the run then holds itself to that budget), when it streams eligible columns to a bounded sink,
and when the ceiling cannot be read.
`CAPACITY_REASON_CODES` in `decoy_engine.errors` lists every code that means the same verdict:
the generation budget, the out-of-core memory, fan-in, Faker pool and reorder budgets, the pool
cache budget and the isolated worker running out of memory. `CAPACITY_EXCLUSIONS` in the same
module names each other memory or budget code with the reason it is not a capacity verdict. The
full-frame OOM-risk refusals are in it: they are decided before any row is read.

### sequence

Monotonic counter.

- `start`: first value (required).
- `step`: increment, any integer but 0 (default 1).
- `prefix` / `suffix` / `pad_length`: turn the value into text, zero-padded to `pad_length`
  digits.

Use it for surrogate primary keys.

### faker

A synthetic value per row from a named faker type.

- `faker_type`: the faker generator (for example `first_name`, `email`, `job`). It must be a
  provider in the column's locale or a registered custom provider.
- `locale`: one locale or a non-empty list, each one Faker knows (`en_US` or `en-US`). A column
  without one is checked again in the run's default locale before any provider runs.
- `faker_kwargs`: keyword arguments for the provider method. For a built-in Faker method an
  unknown keyword is refused (`generate_faker_kwargs_unknown`). A registered custom provider is
  called as `fn(faker)` and never reads them, so any keyword is accepted there and ignored.

### categorical

Draws each row from a fixed category pool.

- `categories`: the pool. The values must fit one Arrow column type (`[1, 2.5]` and
  `["a", null]` do; `["a", 1]` does not).
- `weights`: optional, one non-negative number per category with a positive sum.
- `condition_on` and `by`: optional, and given together (either one alone is `missing` on the
  other). `condition_on` names an earlier column of the table, of any type except a `formula`
  with `references` (that formula is filled only after every other column is drawn); `by` maps a
  value of that column to its own mix, an entry with `weights` (for the top-level `categories`)
  or with `categories` and optional `weights`:

  ```yaml
  - {name: region, type: categorical, categories: [north, south]}
  - name: tier
    type: categorical
    categories: [basic, plus, premium]   # the fallback mix
    weights: [5, 3, 2]
    condition_on: region
    by:
      north: {weights: [2, 3, 5]}
      south: {categories: [basic, plus], weights: [9, 1]}
  ```

  Each row draws from the entry its parent value selects. The parent is matched by its text, the
  rule a fitted `condition_on` uses: `1` matches the key `"1"`, `true` matches `"True"` and a null
  parent matches `"None"`. So every `by` key must be a quoted string; a YAML `1:` or `true:` key
  is refused (`generate_option_type`, at the key's position; the message says to quote it). An
  entry with another key is `generate_option_unknown`, an entry with neither key, a `categories`
  that is not a non-empty list or a `by` that is not a mapping is `generate_option_type`, and entry
  weights follow the `weights` rule against the entry's own categories, else the top-level ones
  (`generate_weights_invalid`). Locations name an entry by position, never by its key.
  `condition_on` naming a later or missing column, or a `formula` with `references`, is
  `plan.generate_column_forward_reference`, and
  the top-level and entry categories together must fit one Arrow type
  (`plan.generate_categories_mixed`). `unique: true` with `condition_on` is
  `generate_unique_conflict`.
- A row whose parent value has no `by` entry draws from the top-level `categories` and `weights`.
  On the whole-table route the run then reports `warning.generation_condition_parent_unseen` once
  for the column, with `provider: categorical` and the same detail keys as a fitted
  `condition_on` (row counts and a capped distinct-key count, never a value). Pinned mode draws the
  same rows and raises no warning, as for a fitted `condition_on`. The streaming route declines
  the column (`categorical_condition_on`) and the run stays on the whole-table route.
- The column draws one value per row from its one seeded stream, so it consumes as many draws as a
  plain column; its seed hashes `condition_on` and `by` with the rest of the column, so its values
  differ from the plain column's. A plain `categorical` keeps its bytes and its type.
- The column's type is the type of every category it can draw (top-level and entries). The
  parent column is read as text, so a `sequence` parent stays text, as under a fitted
  `condition_on`.
- If the conditioning column is missing from the generated data at run time (a config that
  skipped the checks), the run refuses with `runtime.categorical_condition_column_unavailable`
  rather than sending every row to the fallback mix.

### reference

Draws values that reference an already-generated parent column, so a generated
child can point at a generated parent's keys.

- `reference_table` / `reference_column`: the generated parent table and column
  to draw from (both required).
- `distribution`: how draws are spread across the parent values: `random`
  (default), `sequential`, `weighted`, or `fitted` (below). Any other value is refused.
- `weights`: per-value weights, required when `distribution` is `weighted`. The list must have
  one weight per distinct parent key. Against a `sequence` parent with no nulls that is one per
  parent row, checked at plan compile; for any other parent the run checks the real key count and
  refuses a mismatch with `runtime.reference_weights_length_mismatch`. It never falls back to
  uniform draws.
- `min_per_parent` / `max_per_parent`: optional per-parent cardinality bounds
  (0 = unbounded). These bounds do not compose with `sequential`. See "Per-parent bounds" below.
- `snapshot_file` / `source_column`: only with `distribution: fitted` (below).
  Any other distribution refuses them with `config.generate_option_unknown`.
- `root_count`: only on a reference to the column's own table (see "Self-reference trees"
  below). On any other reference it is refused with `config.generate_option_unknown`.

`random` and `weighted` pick a parent for each child row on its own, so on 30
parents and 60 children almost every parent gets 1 to 4 children. A source
where a few parents hold most of the children, or many parents hold none, loses
that shape. `distribution: fitted` keeps it.

#### Per-parent bounds (`min_per_parent`, `max_per_parent`)

A positive bound is exact: every distinct parent key gets at least `min_per_parent` and at most
`max_per_parent` child rows, or the config is refused. Nothing is repaired on a best-effort basis.

With `P` distinct non-null parent keys and `N` child rows the bounds can hold exactly when
`min_per_parent * P <= N` and, with a maximum, `N <= max_per_parent * P`. Equality fits on both
sides.

| When | Refused | Code |
| --- | --- | --- |
| Validate | `min_per_parent` above a positive `max_per_parent` | `config.generate_per_parent_bounds_conflict` |
| Validate | a positive bound with `distribution: fitted` | `config.generate_fitted_reference_bounds_conflict` |
| Validate | a positive bound with `null_probability` above 0 (nulls would undo the bounds) | `config.generate_per_parent_null_conflict` |
| Validate | `max_per_parent` times the parent table's `row_count` is below the child `row_count` | `config.generate_per_parent_infeasible` |
| Run | the bounds cannot hold for the real distinct parent keys | `runtime.generate_per_parent_infeasible` |

Validate judges the maximum only, against the parent's `row_count`, which is an upper bound on
`P`. A parent column that repeats or nulls keys has fewer, so the run checks both bounds on the
keys it actually drew from. A caller that skips validation gets
`runtime.generate_fitted_reference_bounds_conflict` for a bound on a fitted column, and
`runtime.reference_bounds_unsatisfied` if a repaired column still breaks a bound. Each message is
the fixed summary plus the table and column names.

A bounded reference runs on the whole-table route. A capacity probe keeps the bounds and loosens
them to its scaled row counts, so a config that passes at full size is never refused by its probe.

#### Empty parent and `orphan_policy`

When the parent column has no non-null keys and the child has rows, a `relationships` entry whose
parent is `(reference_table, [reference_column])` and whose child is this table and column decides:

| `orphan_policy` | Result |
| --- | --- |
| `fail` | the run stops with `runtime.reference_parent_pool_empty` |
| `warn` | the column is null and one `warning.reference_parent_pool_empty` is raised, naming the table and column |
| `preserve`, `remap`, or no matching relationship | the column is null, with no warning |

The rule is the same on the in-memory, streamed and pinned routes. A pinned plan records the
policy of each covered reference column as plan metadata (`reference_policies`), so the plan
fingerprint follows the policy while the column's values and seed do not. A `fitted` column is
the exception: an empty parent always stops with `plan.reference_parent_pool_empty`, whatever the
policy.

#### Self-reference trees (`reference_table` is the column's own table)

A `reference` column whose `reference_table` is its own table is a self-reference: a manager
for each employee, a parent category for each category. The rows are generated as a forest.

```yaml
- name: employees
  row_count: 200
  generate_columns:
    - {name: id, type: sequence, start: 1}
    - name: manager_id
      type: reference
      reference_table: employees
      reference_column: id
      root_count: 1        # optional, default 1
      max_per_parent: 8    # optional
```

- The first `root_count` rows are roots: their value is null. `root_count` defaults to 1 (one
  tree) and must lie between 1 and the table's `row_count`. A table with `row_count: 0` ignores
  it.
- Every later row takes the key of a row above it, chosen uniformly (a random recursive tree,
  Smythe and Mahmoud 1995). A parent always comes earlier in the table, so every chain ends at a
  root and there is never a cycle.
- With `max_per_parent`, a row picks uniformly among the earlier rows that have fewer than
  `max_per_parent` children. No key gets more children than that. This is a degree-bounded
  variant, not the uniform recursive tree.
- The same seed gives the same tree. The column copies the key's drawn values and has the key
  column's Arrow type. A reference cannot declare `output_type`, so a key that declares one is
  refused: its cast values would match none of the copied keys.

| When | Refused | Code |
| --- | --- | --- |
| Validate | `reference_column` is not an earlier `sequence` column of the same table, or that column has `null_probability` above 0 or declares `output_type` | `config.generate_self_reference_key_invalid` |
| Validate | `distribution` other than `random`, a positive `min_per_parent`, `null_probability` above 0, `unique: true`, or the column is a `unique_together` member | `config.generate_self_reference_option_unsupported` |
| Validate | `root_count` below 1 or above a positive `row_count` | `config.generate_option_range` |
| Validate | `root_count` on a reference to another table | `config.generate_option_unknown` |
| Pinned compile | any self-reference | `plan.pinned_relational_option_unsupported` |
| Pinned execute | a self-reference in a plan that did not come from pinned compile, or a recorded `reference_policies` field that does not decode | `runtime.pinned_relational_option_unsupported` (a `GenerationError`) |

Only the self-edge is exempt from the cycle check: two tables that reference each other are
still refused as a reference cycle. A self-reference runs on the whole-table route (streaming
admission declines it with `reference_to_own_table`). A capacity probe holds an explicit
`root_count` to its scaled row count, so a config that validates at full size is never refused
by its probe.

#### Parent-anchored dates (`windowed_date` with `anchor_via`)

A child date can follow a date of its parent row: a visit after the patient's birth date, an
order after the customer's signup date.

```yaml
- name: customers
  row_count: 100
  generate_columns:
    - {name: id, type: sequence, start: 1}
    - {name: signup, type: faker, faker_type: date_of_birth}
- name: orders
  row_count: 500
  generate_columns:
    - {name: customer_id, type: reference, reference_table: customers, reference_column: id}
    - name: ordered_on
      type: windowed_date
      anchor: signup            # a column of customers, not of orders
      anchor_via: customer_id   # an earlier reference column of this table
      min_days: 1
      max_days: 365
```

- `anchor_via` names an earlier `reference` column of the same table. `anchor` is then a column
  of the table that reference points at. A column of the child table with the same name is
  never read, and the child does not need one.
- Each date is the parent row's anchor plus an offset in `min_days` to `max_days`, drawn as for
  a same-table anchor. The same seed gives the same dates.
- A null foreign key gives a null date. A foreign key whose parent row has a null anchor is
  refused, not nulled.
- Without `anchor_via`, `anchor` is an earlier column of the same table, as before.

| When | Refused | Code |
| --- | --- | --- |
| Validate | `anchor_via` is not a `reference` column, or the parent key it references is not a `sequence` column with no `null_probability` | `config.generate_parent_lookup_key_not_unique` |
| Validate | `anchor_via` is a reference to the column's own table | `config.generate_parent_lookup_self_reference` |
| Plan compile | `anchor_via` is missing or declared later, or `anchor` is not a column of the parent table | `plan.generate_column_forward_reference` |
| Pinned compile | any `anchor_via` | `plan.pinned_relational_option_unsupported` |
| Pinned execute | an `anchor_via` in a plan that did not come from pinned compile | `runtime.pinned_relational_option_unsupported` (a `GenerationError`) |
| Run | a foreign key value with no parent row | `runtime.parent_lookup_key_missing` (a `GenerationError`) |
| Run | a parent key value that occurs more than once | `runtime.parent_lookup_key_not_unique` (a `GenerationError`) |
| Run | the parent row's anchor is null | `runtime.windowed_date_parent_anchor_null` |

The date failures below apply to every `windowed_date`, generated or masked, with or without
`anchor_via`. Each is a `WindowedDateError` whose message is the fixed summary: it holds no
cell value, type name or row position.

| Failure | Code |
| --- | --- |
| The anchor is not an ISO date or datetime without a timezone, is not a date type, or is not a real calendar date | `runtime.windowed_date_anchor_invalid` |
| The anchor is outside 1700-01-01 to 2200-12-31 and not declared in `preserve_values` | `runtime.date_outside_strategy_range` (replaces `windowed_date_anchor_out_of_range`, deprecated) |
| The anchor plus its offset is outside that range | `runtime.windowed_date_offset_out_of_range` |

A column with `anchor_via` runs on the whole-table route: streaming admission declines it with
`windowed_date_anchor_via`, and a windowed read does not serve its table.

#### Per-parent aggregates (`derived_aggregate` with `from_table` and `via`)

A parent column can aggregate its own children: an order total as the sum of its line items, a
customer's order count.

```yaml
- name: orders
  row_count: 100
  generate_columns:
    - {name: id, type: sequence, start: 1}
    - name: total
      type: derived_aggregate
      op: sum
      from_table: lines   # the child table
      via: order_id       # the child's reference column back to this table
      column: amount      # a column of lines, not of orders
- name: lines
  row_count: 400
  generate_columns:
    - {name: order_id, type: reference, reference_table: orders, reference_column: id}
    - {name: amount, type: distribution, family: uniform, low: 1, high: 50}
```

- With `from_table`, `column` and `via` are columns of that child table, declared anywhere in
  it. A column of the parent with the same name is never read, and the parent does not need
  one. `via` must be a `reference` to this table whose key is an earlier `sequence` column with
  no `null_probability`.
- Each parent row gets `op` over the children whose `via` names it (SQL `GROUP BY` over the
  child with a `LEFT JOIN` from the parent). Null values are skipped, as for the same-table
  form, and a child with a null foreign key belongs to no parent.
- A parent with no children gets 0 for `sum` and `count` and a null for `mean`, `min` and `max`,
  never NaN.
- Without an `output_type` the column's Arrow type follows the op and the child column, not the
  values, even when no parent has children: `count` is `int64`, `mean` `float64`, and `sum`,
  `min` and `max` take the child column's type (a `decimal(n)` child gives that decimal).
- The column is filled after every table has been generated, and the returned parent table holds
  the filled values. No other column can read it: a same-table reader, a child's `anchor`, a
  reference, a formula or another aggregate that names it is refused at validate.
- The child column must hold numbers when the aggregate reads it. Numeric typing keeps a
  `sequence` or `faker` column text while an aggregate reads it, so such a column is refused at
  validate, before any data is read, as is a text `categorical` or `constant` and a column whose
  values the config does not type (`derived`, `formula`, `lookup`, ...). Aggregate a
  `distribution`, a `categorical` or `constant` of numbers, a `reference` copying one, or give
  the child column a numeric `output_type` (`int` or `decimal(n)`). The refusal names the child
  table, the column and the aggregate. The same-table form is unchanged.
- Without `from_table`, `column` is an earlier column of the same table, as before.

| When | Refused | Code |
| --- | --- | --- |
| Validate | `via` is not a `reference` to this table, or the key it references is not an earlier `sequence` column with no `null_probability` | `config.generate_parent_lookup_key_not_unique` |
| Validate | `via` is a reference to its own table (including `from_table` naming the parent itself) | `config.generate_parent_lookup_self_reference` |
| Validate | `via` without `from_table` | `config.generate_option_unknown` |
| Validate | `from_table` without `via` | `missing` |
| Validate | `null_probability` on the aggregate | `config.generate_per_parent_null_conflict` |
| Validate | any column input or reference that names the aggregate | `config.generate_aggregate_read_before_fill` |
| Validate | the child `column` does not hold numbers (see above) | `config.generate_aggregate_input_not_numeric` |
| Plan compile | `from_table` names no table, or `column` or `via` is not a column of it | `plan.generate_column_forward_reference` |
| Pinned compile | any per-parent aggregate | `plan.pinned_relational_option_unsupported` |
| Pinned execute | a per-parent aggregate in a plan that did not come from pinned compile | `runtime.pinned_relational_option_unsupported` (a `GenerationError`) |

A config with a per-parent aggregate runs on the whole-table route: streaming admission
declines every `derived_aggregate` column, and a windowed read does not serve its table.

#### Copying a parent column (`inherit`)

A child column can carry a value of its parent row: a claim's member state, an order line's
currency. An independent `categorical` would give claims in states their member never lived in.

```yaml
- name: members
  row_count: 50
  generate_columns:
    - {name: member_id, type: sequence, start: 1}
    - {name: state, type: categorical, categories: [CA, NY, TX]}
- name: claims
  row_count: 1000
  generate_columns:
    - {name: member_id, type: reference, reference_table: members, reference_column: member_id}
    - {name: member_state, type: inherit, via: member_id, column: state}
```

- `via` names an earlier `reference` column of the same table; `column` is then a column of the
  table that reference points at. A column of the child, or of any other table, with the same
  name is never read, and the child does not need one.
- Each row gets `column` from the parent row whose key equals the row's `via` value (a SQL
  `LEFT JOIN` on a unique key). Nothing is drawn, so the column is the same under every seed
  for the same foreign keys. It works with every reference distribution, `fitted` included.
- A null foreign key gives a null; a parent row whose value is null gives a null.
  `null_probability` applies after the copy, as on every type.
- The column has the parent column's Arrow type, nulls and declared `output_type` included,
  even when every copied value is null. `inherit` takes no `output_type` and no `unique`.
- Copies chain across tables: a `claim_lines` column can `inherit` `claims.member_state`, itself
  inherited from `members.state`. A `categorical` can condition on an inherited column.
- Numeric typing judges the copy with the column it copies: a child `formula` that reads the
  copy as text keeps the parent column text in both tables, as a reader of a `reference`
  does.

| When | Refused | Code |
| --- | --- | --- |
| Validate | `via` is not a `reference` column, or the parent key it references is not a `sequence` column with no `null_probability` | `config.generate_parent_lookup_key_not_unique` |
| Validate | `via` is a reference to the column's own table | `config.generate_parent_lookup_self_reference` |
| Validate | `via` or `column` missing | `missing` |
| Validate | `column` names a per-parent aggregate | `config.generate_aggregate_read_before_fill` |
| Validate | `unique: true` | `config.generate_unique_unsupported` |
| Plan compile | `via` is missing or declared later, or `column` is not a column of the parent table | `plan.generate_column_forward_reference` |
| Pinned compile | any `inherit` column | `plan.pinned_relational_option_unsupported` |
| Pinned execute | an `inherit` column in a plan that did not come from pinned compile | `runtime.pinned_relational_option_unsupported` (a `GenerationError`) |
| Run | a foreign key value with no parent row | `runtime.parent_lookup_key_missing` (a `GenerationError`) |
| Run | a parent key value that occurs more than once | `runtime.parent_lookup_key_not_unique` (a `GenerationError`) |

A config with an `inherit` column runs on the whole-table route: streaming admission declines
it (`family_declined:inherit`), and a windowed read does not serve its table.

#### Fitted fan-out (`distribution: fitted`)

The fan-out of a key column is how many child rows each parent key has. A
fitted reference column gives each generated parent a child count drawn from
the fan-out of the source child table.

```yaml
- name: patient_id
  type: reference
  reference_table: patients
  reference_column: patient_id
  distribution: fitted
  snapshot_file: visits.snap.json
  source_column: patient_id   # optional; defaults to the column name
```

**What the snapshot records.** `decoy fit visits.csv --fanout patient_id`
writes a `fanout` block on the `patient_id` entry of the snapshot. The CLI
option ships with the CLI release that pins this engine; from Python, pass
`fanout_columns=["patient_id"]` to `compute_distribution_snapshot` or
`distribution_snapshot_document`.

```json
"patient_id": {
  "kind": "categorical",
  "fanout": {"rows": 20, "keys": 8, "degrees": [[1, 5], [2, 1], [5, 1], [8, 1]]}
}
```

- `rows`: the non-null rows of the column.
- `keys`: the distinct non-null keys.
- `degrees`: `[children, parents]` pairs in ascending order. `[1, 5]` means 5
  keys appear on exactly 1 row. Keys compare as strings, the way the rest of
  the snapshot treats them.

The block holds counts only, never a key value, so a snapshot written with
sensitive columns withheld still keeps it. Without `--fanout` the snapshot is
unchanged. A DP snapshot never carries a fan-out.

**How children are allocated to parents.** Generation reads the pinned
snapshot bytes from the compiled Plan, never the file. With `P` unique non-null
generated parent keys and a child `row_count` of `N`:

1. Active parents: `K = round(N * keys / rows)`, clamped to at least 1 and at
   most `min(P, N)`. This keeps the source's mean children per active parent.
   If the child and parent row counts keep the source's ratio, the share of
   parents with no children comes out as in the source too, without reading
   the parent file.
2. Base degrees: the `K` values of the source degree histogram at evenly
   spaced quantiles (systematic resampling with a fixed offset). This step
   draws nothing at random. When `K` equals the source `keys`, it returns the
   source degrees exactly.
3. Scale to `N`: largest-remainder apportionment makes the degrees sum to
   exactly `N` with every active parent holding at least one child. All
   arithmetic is on integers, so every platform gets the same result.
4. Cap: no parent gets more children than the largest source parent, as long
   as `N <= K * max_degree`. When `K` was clamped to `P` and `N` is larger
   than that, the cap cannot hold and some parents exceed the source maximum.

**Assignment.** Two shuffles are the only random draws. The first assigns the
`K` degrees, plus a zero for each of the other `P - K` parents, to the parent
keys. The second shuffles the child rows. Every child key comes from the
generated parent pool (no orphans) and the column has exactly `N` rows. The
seed derives from the master key (or `seed`), the column config and the
snapshot digest, through the same derivation as every reference column, so
the same inputs give byte-identical output.

For the source above (`rows` 20, `keys` 8):

| Generated parents `P` | Child rows `N` | Result |
|---|---|---|
| 10 | 20 | degrees `8, 5, 2, 1, 1, 1, 1, 1, 0, 0`: the source exactly |
| 30 | 60 | 24 of 30 parents have children; 15 have 1, 3 have 2, 3 have 5, 3 have 8 |

Notes:

- `null_probability` applies after assignment, as on any reference column, so
  each parent loses children at random.
- Two fitted reference columns in one child table are allocated separately,
  so which patient sees which provider is not kept. A chain (`patients`,
  `visits`, `claims`) is fitted one level at a time from each child file.
- A plan with a fitted column runs on the legacy generation route; the
  streamed core declines it (admission reason `reference_fitted_fanout`).
- `random`, `sequential` and `weighted` output does not change.

**Refusals.** `fitted` never falls back to uniform draws or to an all-null
column.

| Code | When |
|---|---|
| `plan.reference_fanout_missing` | No `snapshot_file`; the source column is not in the snapshot; or its entry has no `fanout` (a snapshot fitted without `--fanout`, or any DP snapshot). Also raised at generation if no pinned fan-out reached it (a caller that skipped compile). |
| `plan.reference_fanout_invalid` | The `fanout` block breaks a rule: not an object; a count that is not a plain integer (bools, floats and numeric strings are refused, not coerced); a pair that is not two positive integers; degrees not strictly ascending; parent counts that do not sum to `keys`; children that do not sum to `rows`; or `keys` of 0. |
| `plan.reference_fanout_conflict` | `weights`, `min_per_parent` or `max_per_parent` is set; the fan-out already fixes the per-parent counts. |
| `plan.reference_parent_pool_empty` | The child table has rows but the generated parent column has no non-null keys. |
| `plan.dp_generate_fitted_fanout_unsupported` | The config declares `global_settings.dp`. The exact source fan-out would reach DP output unprotected; use `distribution: random`. |
| `plan.statistical_snapshot_unreadable`, `plan.statistical_snapshot_schema_mismatch` | The snapshot file could not be read or is not `distribution-snapshot/v1` or `/v2`. |
| `plan.statistical_snapshot_not_pinned` | A saved Plan loaded with `plan_from_yaml` no longer carries the fitted column's snapshot. |
| `plan.pinned_snapshot_file_not_statistical` | The pinned API (`compile_pinned`) takes `snapshot_file` only on statistical columns. |
| `quality.fanout_column_unknown` | At fit: a fan-out column is not in the source, or `fanout_columns` is a bare string. |
| `config.generate_unique_conflict` | `unique: true` with `distribution: fitted`. |

Messages name tables, columns and fields only, never a key value or a stored
count.

### What a plain `decoy fit` snapshot keeps

A plain snapshot (no `--include-values`) applies one floor, `MIN_RELEASE_COUNT` (10 rows), to
every column, not only the columns the profiler flags.

- A categorical label or a joint cell held by fewer than 10 rows moves into `other_count`. A bool
  column keeps its labels.
- A numeric column's `min`, `max` and histogram edges come from the 10th smallest and 10th largest
  cell, on a 1, 2 or 5 times power-of-ten grid. A quantile is kept only when 10 rows lie on each
  side of it. The histogram has one bin when the column also releases an `exact_values` or
  `quantile_grid` block. Otherwise `numeric_bins` sets the finest grid step, and the step widens
  until every non-empty bin holds at least 10 rows, so the histogram can have fewer bins than
  requested. `numeric_bins` is an int from 1 to 1000; any other value is refused with
  `quality.numeric_bins_invalid` before any histogram is computed.
- A datetime column is stored as contiguous year ranges `{start_year, end_year, count}` of at least
  10 rows each. A flagged column gets the same ranges.
- A short string column whose labels read as sentences (median of 3 or more words) is written as
  free text, with length statistics only.
- A column too small to floor (a numeric with under 20 finite cells, a categorical with every
  label under 10 rows, a datetime with no year held by 10 rows) is withheld and listed in
  `redacted_columns`. A categorical column, or a `condition_on` parent, then refuses with
  `plan.statistical_snapshot_values_redacted`. A numeric column samples one coarse interval. A
  datetime column samples its year ranges, and releases none when it has under 10 rows in all.
  `--include-values` keeps the old content.

The snapshot is `distribution-snapshot/v2` and `value_policy` is `flagged-redacted/v2`. Readers
accept `flagged-redacted/v1` and `distribution-snapshot/v1` as before.

### formula

Computes a column from an expression over the other generated columns.

- `formula`: the Python expression evaluated per row (required).
- `references`: the sibling column names the expression reads; filled in a
  single declared-order post-pass after the other columns exist.

Plan compile refuses a formula that reads a sibling not listed in `references`
(`generate_formula_reference_missing`), lists a column the table does not have
(`generate_formula_reference_unknown`), reads a name that is neither a sibling nor one
the formula scope provides, such as `abs` or `sqrt` (`round` and `random` are in the scope)
(`generate_formula_name_unknown`), wraps a sibling in braces as `{a} * 2` (`generate_formula_template_syntax`), or reads itself or a later formula
that has `references` (`generate_column_forward_reference`). Declare dependencies
before the columns that read them.

A formula with `references` is filled after every other column of the table is drawn, so only
another formula may read it. A column of any other type that reads it (a `derived` expression,
a `condition_on`, a `group_by`, an `anchor`) is refused with `generate_column_forward_reference`,
as a read of a later column is. A formula without `references` is drawn in declared order and any
later column may read it.

A formula reads each referenced column as the type the column has. A plain `sequence` (no
prefix, suffix or padding), an int or float `faker` column and a numeric `categorical`,
`constant`, `distribution` or `reference` column arrive as numbers, so `round(a / 3)` and
`a * 2` do arithmetic. The same holds when another column reads the same column as text: the
output column stays text there, and the formula still sees the number.

Text spellings of a number reference are refused at compile with
`generate_formula_number_used_as_text`. Rewrite them with `str()` or compare with a number:

| Before | After |
|---|---|
| `'ORD-' + id` | `'ORD-' + str(id)` or `f'ORD-{id}'` |
| `id.zfill(5)` | `str(id).zfill(5)` or `f'{id:05d}'` |
| `id[-4:]`, `len(id)` | `str(id)[-4:]`, `len(str(id))` |
| `id == '1'` | `id == 1` |
| `x if id else y` with a sequence from 0 | `x if id is not None else y` |

Row rules:

- A missing cell (a null from `null_probability`) in a referenced number column makes the
  result null, and the formula does not run for that row. A formula cannot replace that null.
- A missing cell in any other referenced column is bound as `""`.
- A formula that raises on any other row fails the run with
  `generate_formula_evaluation_failed`. The message names the table, the column, the row
  index and a fixed reason word, never a cell value. This includes a formula with no
  `references`.
- Reversed membership such as `'1' in id` is not refused at compile. It fails at run with
  `generate_formula_evaluation_failed`.

### derived

Computes a column from other already-generated sibling columns via the SP-06
Lark closed-grammar expression. See the `derived` mask-strategy section above
for the full config reference (expression, bounds, null_propagation),
validation timing, and security note.

In generate mode the same parameters (`expression`, `bounds`,
`null_propagation`) are top-level keys on the generate column config, not
nested under `provider_config:`. Sibling columns must be declared before the
`derived` column that reads them; plan compile refuses a forward reference with
`generate_column_forward_reference`.

### constant

Every row gets the same `value`: a string, a bool, a 64-bit integer or a finite float.

### distribution

Draws numbers from a named family, with no source file. To shape a column like a real one, use
`statistical` with a `decoy fit` snapshot instead.

- `family`: `uniform` is the only family. Others are refused with
  `generate_option_value_unknown` until a sampler gives the same bytes on arm64 and x86.
- `low` / `high`: the uniform range (both required, `high` above `low`). The family takes
  only its own keys.
- `min` / `max`: optional clip applied to each draw (`min` at most `max`).

The fitted datetime sampler behind the SDK call `ColumnGenerator.generate_column` (type
`distribution` with a `snapshot`) refuses a fitted bound outside the pandas nanosecond limits
(1677-09-21 00:12 to 2262-04-11 23:47 UTC; an exact `pd.Timestamp.min` or `pd.Timestamp.max` is
held), and a live year bin outside the snapshot's own min and max years, with
`plan/generation_unbounded_column`.
The refusal names the property (`min`, `max` or `year_bins`) and never a value. Year bins are read
as UTC years. A snapshot whose max is before its min gives null cells only when both bounds lie
inside the nanosecond range; a bound outside it is refused first.

The statistical generator refuses a live datetime year bin outside years 1 to 9999 with the same
code, on plan compile and on `sample_column`. A profile with a live 9999 bin (a `9999-12-31`
sentinel) compiles and samples: the final year ends at its last instant. Window admission still
refuses a live 9999 bin.

A fitted datetime bound the sampler cannot hold is refused with the same code before any draw, on
plan compile, on `sample_column` and on window admission: a bound with more than microsecond
precision, and a bound with a UTC offset. The text is the same on every Python version.

#### Declared sentinel dates (statistical)

A fit can count chosen calendar dates exactly. `distribution_snapshot_document(df,
include_values=True, preserve_values_by_column={"end": ["9999-12-31"]})` (and
`compute_distribution_snapshot`) writes, for each named date column, `stats.sentinels`: one
`{"date", "count"}` entry per declared day, a zero count included. The column's `min`, `max` and
`year_bins` then leave those rows out, so an outlier no longer bends the fitted range. A column of
plain `datetime.date` cells is read by calendar day, so a `9999-12-31` cell is counted once and
not dropped by a nanosecond parse. The fit holds real dates, so it needs `include_values=True`; a
redacted fit refuses the option before it writes anything.

To generate from such a snapshot, name the same dates on the column:

```yaml
- name: end_date
  type: statistical
  snapshot_file: fit.json
  preserve_values: ["9999-12-31"]
```

A declared day is drawn with probability `count / non-null count` and comes out as itself. Every
other row takes the ordinary draw, which never lands on a declared day, so the observed rate is not
raised by a second path. A column of only sentinels needs no ordinary range, and an all-null column
draws nothing. Day-resolution columns give a `date`; others give midnight of that day.

The loader refuses, value-free, a `preserve_values` that does not match the recorded days
(`plan/statistical_snapshot_schema_mismatch`), a snapshot recorded with sentinels but no
declaration, a declaration on a snapshot fitted without them (refit), a block that is malformed or
whose counts do not add up to the column, and a block in a snapshot that is not a well-formed raw
release (`plan/statistical_snapshot_values_redacted`). The legacy `distribution` strategy takes the
whole fit as `snapshot_document` with `source_column` and `preserve_values` for the same behavior;
a bare `snapshot` that holds a `stats.sentinels` block is refused.

### lookup

Draws each row from a list in a file or in a shipped code set, optionally weighted.

```yaml
- name: sku
  type: lookup
  file: data/skus.csv        # or: codeset: icd10 (exactly one of file, codeset)
  value_column: sku          # default: the first column of a file, `code` of a code set
  weight_column: units_sold  # optional
```

- `file`: a `.csv` (comma delimiter, a header row, UTF-8) or `.parquet` file. A relative path is
  read from the config file's folder. Values are the CSV cells as exact text (`NA` stays `NA`, a
  blank cell is an empty-string entry) or the Parquet column's string, integer, float or bool
  values; `output_type` casts them. A repeated value is a separate entry, so its weights add.
- `codeset`: `icd10`, `hcpcs`, `ndc` or `mcc`. The list comes from the corpus the installed
  engine ships, so the same config can give different output on another engine version. A code set
  has no numeric column, so a `weight_column` on one is refused.
- `weight_column`: finite numbers of at least zero with a positive total. A blank, text or
  negative cell is refused (`lookup_weight_invalid`). The list holds at most 1,000,000 entries.

The file is read once at compile and its bytes are kept in the plan; a run and a reloaded plan use
those bytes and never open the path again, so editing the file after compile changes nothing. The
seed follows the file's content, not its path: moving the file keeps the output, editing it
changes the output. A lookup column runs on the resident route only (a plan with one is not
streamed) and is refused in pinned mode (`pinned_lookup_unsupported`). `unique` is not taken. A
refusal names the table and column and a reason (`lookup_file_unreadable`, also for a CSV record with
a value past the last header name, `lookup_file_too_large`,
`lookup_file_format_unsupported`, `lookup_column_missing`, `lookup_file_empty`,
`lookup_weight_invalid`, `lookup_too_many_entries`, and on plan load `lookup_pinned_digest_mismatch`
and `lookup_not_pinned`), never a cell value or a path.

## Job-level config: validators and quarantine (SP-05, extended Sprint 2 honesty pack)

These two top-level blocks run after all column passes complete. They operate on
the assembled output tables, not on individual columns mid-run.

### provider

Draws each row from a provider in the masking provider registry, by the same name and through
the same adapter. Every value is text, including the providers that return a number or a date
(`random_int_range`, `person_dob`), so a formula or derived column reads it as text.

```yaml
- name: npi
  type: provider
  provider: synthetic_npi   # any scalar registry name, such as person_phone or synthetic_iban
  locale: en_US             # optional; must be a locale the provider declares
```

- `provider`: a registry name. The nine synthetic identifiers keep their check digits. An unknown
  name is refused at `decoy validate` with `generate_provider_unknown`; `composite_custom` is
  refused with `generate_provider_unsupported`.
- `locale`: refused with `generate_provider_locale_unsupported` unless the provider declares it.
  With no `locale`, the instance default applies and is checked before any draw. SSN, EIN, NPI
  and NDC declare `en_US` only; CUSIP declares `en_CA` and `en_US`.
- `field` and `group` are refused on a scalar provider (`generate_provider_field_unexpected`).
- `unique` is refused. A provider column runs on the resident route only and is refused in
  pinned mode (`pinned_provider_unsupported`). Values repeat when the provider's domain is small.
- A `faker` column with a registry name in `faker_type` is refused with
  `generate_faker_type_is_domain_provider`, which points here.
- A failure inside a draw is reported as `generation_provider_failed` with the table and column
  only, never the provider text.

#### Composite groups

A composite provider writes several coherent columns from one draw per row. Each output is its
own generate column. `field` names the output, and the columns of one table that share a
`provider` and a `group` take their values from one draw, so the email on a row is built from
that row's first and last name and the ZIP belongs to that row's state.

```yaml
- {name: first_name, type: provider, provider: composite_person, field: first_name}
- {name: last_name,  type: provider, provider: composite_person, field: last_name}
- {name: email,      type: provider, provider: composite_person, field: email}
- {name: g_first,    type: provider, provider: composite_person, field: first_name, group: guardian}
- {name: city,  type: provider, provider: composite_city_state_zip, field: city}
- {name: zip,   type: provider, provider: composite_city_state_zip, field: zip}
```

- The composites are `composite_person` (`dob`, `email`, `first_name`, `last_name`),
  `composite_name_email` (`email`, `first_name`, `last_name`), `composite_city_state_zip`
  (`city`, `state`, `zip`), `composite_address` (`city`, `state`, `street_address`, `zip`) and
  `composite_provider` (`npi`, `practice_address`, `provider_name`).
- `field` is required and must be one of the composite's outputs: `generate_provider_field_required`
  and `generate_provider_field_unknown`. Use a subset of the outputs if you like.
- `group` defaults to the provider name. Give two groups to get two people in one table. A group
  is the columns with the same provider and group in one table; two tables never share one.
- Members of a group must declare the same `locale` (or all leave it out) and the same
  `determinism`, or the run is refused with `generate_provider_group_mismatch`. A `field` may
  appear once per group (`generate_provider_field_duplicate`).
- The values of a group do not change when you reorder, rename or add columns. A group with
  `determinism: fresh` on every member changes on each run and stays coherent within the run.
- `null_probability` on a member nulls only that column.

### validators:

Declares a list of validators to run against the pipeline outputs. The engine
runs them in declared order after all column passes complete. A validator failure
fails the job by default (fail-closed).

```yaml
validators:
  - name: luhn
    columns:
      orders: [credit_card_number]
  - name: npi
    columns:
      providers: [npi_number]
  - name: iban
    columns:
      payments: [iban_field]
  - name: vin
    columns:
      vehicles: [vin_number]
  - name: fk_intact
  - name: no_orphan_children
  - name: leak_check
    columns:
      orders: [card_number, email]
    params:
      exempt: {orders: [status_code]}
      max_identical_ratio: 0.02
      min_rows: 1
  - name: regex_match
    columns:
      orders: [order_code]
    params:
      pattern: "[A-Z]{2}\\d{4}"
  - name: column_in_set
    columns:
      orders: [status]
    params:
      allowed_values: [active, inactive, pending]
      allow_null: true
  - name: parent_window_respected
    params:
      child_table: events
      child_column: event_date
      parent_table: subscriptions
      window_start_column: window_start
      window_end_column: window_end
  - name: reconciliation_holds
    params:
      parent_table: orders
      parent_column: total
      child_table: order_items
      child_column: amount
      op: sum
      tolerance: 0.01
```

Built-in validators (11):

- `luhn`: Luhn mod-10 check digit per column. Delegates to
  `checksums.validate('luhn', value)` (SP-04).
- `npi`: US National Provider Identifier check digit per column. Delegates to
  `checksums.validate('npi', value)`.
- `iban`: IBAN ISO 13616 mod-97 check digits per column. Delegates to
  `checksums.validate('iban', value)`.
- `vin`: VIN ISO 3779 check character per column. Delegates to
  `checksums.validate('vin', value)`.
- `fk_intact`: Every non-null child FK value resolves to a parent PK. Reads the
  `relationships:` block. Uses the SDV HMA1 parent-first DAG pattern.
- `no_orphan_children`: Every child row has a non-null FK value. Uses the SDV
  HMA1 parent-first DAG pattern.
- `leak_check` (Sprint 2 honesty pack): compares masked output values against
  their source values per column and flags residual source values. Established
  methodology: the Delphix/Informatica "masking verification" pre/post-value
  comparison pattern and the Great Expectations
  `expect_column_pair_values_A_to_not_equal_B` check. Two tiers: a COLUMN tier
  (every non-excluded column; `identical_ratio == 1.0` over non-null cells means
  the strategy had no effect at all) and a CELL tier (TRANSFORMATIVE strategies
  only -- `hash`, `fpe`, `redact`, `text_redact`, `faker`, `code_set`, and
  composite-bundle columns -- `identical_ratio > max_identical_ratio` flags
  residual per-row leaks, quarantinable row-by-row). `passthrough` columns,
  FK-child columns, and `when:`-gated columns are excluded by construction.
  Requires the pre-mask source table for every table in scope (passed by
  `run_pipeline` automatically); a table in scope with no source raises rather
  than silently skipping. Every column or table it does not check is recorded
  in the entry's result (`ValidatorResult.skipped`) with a registered code
  (`leak_check_skip_passthrough`, `_fk_child`, `_when`, `_exempt`,
  `_missing_column`, `_below_min_rows`, `_table_not_produced`). When `columns:`
  names a column and the check skips it, the run passes and adds one
  `QualityWarning`, `leak_check_column_not_checked`, to
  `quality_metrics["validation"]["warnings"]`. With the default scope a skip is
  recorded and raises no warning.
  One case raises no warning even when `columns:` names the column. If the run
  produces no `customers` table and `columns:` names `customers.email`, the report
  records one `leak_check_skip_table_not_produced` skip with `column=None`, and the
  warning builder filters it out. Inspect `ValidatorResult.skipped` for missing
  tables. Watching `warnings` alone misses this case.
- `regex_match`: every non-null value in the named columns matches
  `params.pattern` via `re.fullmatch` (whole-cell; GE
  `expect_column_values_to_match_regex` semantics).
- `column_in_set`: every value in the named columns belongs to
  `params.allowed_values` (str-canonicalized; GE
  `expect_column_values_to_be_in_set` semantics). `params.allow_null` (default
  `true`) controls whether null cells are findings.
- `parent_window_respected`: every child date falls within its parent's
  declared window (inclusive bounds; pairs with the `windowed_date` generate
  strategy). Reads the matching `relationships:` edge the same way `fk_intact`
  does. The engine never guesses a date type: native dates and timestamps need
  nothing, text needs a layout and numbers need a unit. Declare them per field
  in `params`: `window_start_format`, `window_end_format` and `child_format`
  (a strptime layout such as `%Y-%m-%d`), or `window_start_unit`,
  `window_end_unit` and `child_unit` (one of `day`, `s`, `ms`, `us`, `ns`). A
  text or numeric field with no declaration is refused with
  `validator_date_binding_undeclared`; a text cell that misses its layout is a
  finding.
- `reconciliation_holds`: a parent aggregate cell reconciles with its child
  rows under an absolute `params.tolerance` (default `1e-6`; pairs with the
  `derived_aggregate` strategy). `params.op` is `sum` (default) or `count`.

Parameters:

- `name` (required): one of the 11 built-in validator names above. Unknown
  names raise `ValueError` at the `validate()` call.
- `columns` (optional for FK/relationship validators): dict mapping table name
  to a list of column names. Required for `luhn`, `npi`, `iban`, `vin`,
  `regex_match`, `column_in_set`; optional scope-narrowing for `leak_check`
  (default: all non-excluded columns of every mask-kind table). Unused for
  `fk_intact`, `no_orphan_children`, `parent_window_respected`, and
  `reconciliation_holds`, which read `relationships:` instead.
- `params` (Sprint 2 honesty pack): free-form per-validator knob bag. Each
  validator validates its own `params` at run time with a loud `ValueError`
  naming the validator and the offending key.

Results are persisted to the evidence manifest under
`quality_metrics["validation"]["validators"]` as a serialised `ValidationReport`
(frozen dataclass with `passed`, `validators_run`, `findings`, `elapsed_ms`).

On the resident routes a `validators:` block does not change the route. The unified slice, the mixed route and the
physical drivers run a validator-bearing job as they run it without validators, and the run's one
validation session judges the output they produce. The streamed and bounded routes (auto-chunk
streamed to a sink, sequential foreign-key, out-of-core and the multi-table split) still keep such a
job resident. Validators do not change what a plain callable `sink` receives. The out-of-core route
writes each batch to its sink before the run's validation finishes, so use a `TransactionalSink` when
a validator failure must leave nothing published.

Fail-closed by default: any validator failure raises `ValidatorFailedError`
(exported from `decoy_engine.errors`), which carries the `ValidationReport` for
inspection. Enable `quarantine:` with the `validation_fail` trigger to route
failing rows to a JSONL file instead of failing the job.

### Per-row strategy errors (Sprint 2 honesty pack, D7/D8)

Independent of the `validators:` block, `bucketize`, `date_shift`, `top_code`
and `code_set` can each produce PER-ROW errors during masking itself (not a
post-mask check): a non-null `bucketize`/`date_shift`/`top_code` cell that fails
numeric/date coercion (`format_error`), or a `code_set` `chapter_preserve`
value that cannot be masked -- input chapter absent from the corpus, or a
sole-member chapter bucket (`mask_error`).

A cell that cannot be masked is a row error. The job either fails loud by default (`RowErrorsFailedError`,
exported from `decoy_engine.errors`, naming counts by table/column/trigger with
no cell values) or, when quarantine is enabled with the matching trigger, the
offending rows are removed from the main output and written to the quarantine
JSONL exactly like a validator finding. A cell that cannot be masked is never written to the main output.

Row-error counts are persisted to the evidence manifest under
`quality_metrics["row_errors"]` (counts by `table.column[trigger]`, no cell
values). `ExecutionResult.row_errors` carries the full `RowErrorRecord` tuple
for callers that want per-row detail before quarantine/fail-closed disposition.

### quarantine:

Routes rows that fail validation OR hit a per-row strategy error to a separate
JSONL file instead of failing the job. When active, the job continues and
completes successfully; only the failing rows are removed from the main output.

```yaml
quarantine:
  enabled: true
  output_path: /mnt/quarantine/run-2026-06-27.jsonl
  triggers:
    - validation_fail
    - format_error
    - mask_error
```

Parameters:

- `enabled` (bool, default `false`): activates the quarantine block.
- `output_path` (str, required when `enabled: true`): path for the JSONL output
  file. Must be non-empty and non-whitespace when `enabled` is `true`; an empty
  path with `enabled: true` raises at config validation to prevent silent data
  loss.
- `triggers` (list): which conditions route rows to quarantine. Three triggers
  are wired:
  - `validation_fail` (SP-05): row failed a job-level validator.
  - `format_error` (Sprint 2 honesty pack S5): a `bucketize`/`date_shift` cell
    could not be coerced/parsed.
  - `mask_error` (Sprint 2 honesty pack S6): a `code_set` value could not be
    masked under `chapter_preserve`.
  A trigger name is accepted ONLY once its producer is wired and tested (no
  pre-added names); an unrecognised trigger raises at config validation.

Each quarantined row is written as one JSON object containing all original column
values plus three metadata fields: `_quarantine_trigger` (name of the first
trigger that fired), `_quarantine_reason` (human-readable explanation from the
first finding/row-error), and `_source_table` (output table name).

A cell that fails to mask leaves the frame where its row error is drained, after the node that
raised it. The cell goes missing in the pandas frame, so a later node, a validator and a returned
table read it as missing, never as a masked value. The engine keeps the original cell, every digit
of an integer included (above 2**53, up to the unsigned 64-bit limit), for the quarantine entry of
a resident run, and builds the output column from the other rows. The quarantine entry carries the
original value in the failed column as the JSON number or text it was; a column that copied it
(a `derived` column, for example) holds null. The main output keeps its surviving rows in order.
If the failure is not covered by a quarantine trigger, the job raises `RowErrorsFailedError` before
anything is written, as for any other uncovered row error. Validators judge the output after this
step, so a validator that rejects a missing cell can fail a row whose raw value passed.

Deduplication: a row that fails multiple validators/triggers appears once in the
JSONL file (first entry wins for `_quarantine_trigger` and `_quarantine_reason`;
validator findings are ordered before row errors). `total_quarantined` counts
distinct rows removed from the main output. `counts_by_trigger` tallies per
finding/row-error and may sum higher when a row fails multiple triggers. The
JSONL file is not written when no rows are quarantined.

Quarantine state is persisted to the evidence manifest under
`quality_metrics["quarantine"]` as a serialised `QuarantineSummary` (frozen
dataclass with `enabled`, `output_path`, `counts_by_trigger`, `total_quarantined`).

Fail-closed guards (no silent data loss):

1. `enabled: true` with an empty or whitespace `output_path` raises at config
   validation. A backstop in `apply_quarantine` covers callers that bypass
   Pydantic config validation.
2. An unwired trigger name raises at config validation. A silent no-op is
   rejected up front.
3. A misconfigured FK/relationship validator (unknown parent table or column
   in `relationships:`, or an ambiguous/missing relationship edge) raises at
   `validate()` call time rather than mass-flagging every row.
4. A per-row strategy error whose trigger is NOT quarantine-enabled fails the
   job with `RowErrorsFailedError` rather than silently keeping the leaked
   value in the output (D8).

## Infrastructure: expression parser and reference tables (SP-06)

The features in this section are infrastructure built in SP-06. `joint_mask`
(SP-08), `code_set` (SP-09), `derived` (SP-10), `case_when` (SP-10b), and
`derived_aggregate` (SP-10b) are now built and documented in their strategy
sections above.

### Closed-vocabulary expression parser

Source: `src/decoy_engine/expressions/_lark_parser.py` + `grammar.lark`.

Config-supplied expressions for the `derived` strategy (SP-10, built) and
the `case_when` built-in (SP-10b, built) route through a Lark EBNF closed
grammar. The grammar is the complete security boundary: only the listed forms
can parse. Any expression outside the set raises `ValidationError` at compile
time, before any row data is touched. There is no `eval()` or dynamic code
execution on this path.

Two safety bounds are checked before parsing:

- Maximum expression length: 4096 characters.
- Maximum parenthesis nesting depth: 50 levels.

#### Permitted operator set

| Category | Permitted forms |
|---|---|
| Arithmetic | `+` `-` `*` `/` `//` |
| Comparison | `==` `!=` `<` `>` `<=` `>=` `in` |
| Logical | `and` `or` `not` |
| String | `concat(a, b, ...)` (two or more arguments) |
| Substring | `slice(s, start[, end])` (Python-native 0-indexed, half-open, negative-from-end slicing; out-of-range indices clamp rather than error, e.g. `slice(firstname, -4)` for the last 4 characters) |
| Date | `days_between(start, end)` (integer days; accepts `datetime.date` or ISO-8601 strings) |
| Conditional | `case_when(cond1, val1, ..., condN, valN, default)` -- lazy: only the conditions up to the first true one and the chosen value are evaluated, so an unchosen `100 // a` cannot raise |
| Ternary | `value if condition else other`, or the call form `if(condition, value, other)` (same node; lazy like `case_when`, and `or` / `and` short-circuit; the condition is evaluated first, so a failing condition is reported before a failing branch) |
| Literals | integers, floats, double-quoted strings, `True`, `False`, `None` |
| Column refs | bare identifiers (no dots, no dunders) |

Anything not in the table above is rejected. This includes: function calls
other than `concat`, `slice`, `days_between`, `case_when` and `if`, attribute
access (`.`), subscript syntax (`[]`), `import`, and dunder identifiers
(`__class__`, etc.).

String literals must use double quotes (`"hello"`); single-quoted strings
(`'hello'`) are not in the grammar. String escape sequences are validated at
compile time.

#### API

```python
from decoy_engine.expressions import compile_expr, evaluate, CompiledExpression

compiled: CompiledExpression = compile_expr("age + 1")   # once per column
value = evaluate(compiled, {"age": 30})                  # called at row evaluation time
```

`CompiledExpression` is immutable and safe to share across threads and rows.
`compile_expr` raises `ValidationError` on any expression outside the closed
set or outside the safety bounds. `evaluate` raises `KeyError` when a column
reference is absent from the row context.

The existing `formula` strategy continues to use `safe_eval` (simpleeval
sandbox, separate evaluator in `_safe_eval.py`). The two evaluators are
intentionally separate: `formula` uses a permissive-but-sandboxed approach;
`derived`/`case_when` use the closed-grammar approach with zero dynamic
execution surface.

### Reference-table loader

Source: `src/decoy_engine/reference_tables/`.

Reference tables are static Parquet datasets loaded once per pipeline and
used by `joint_mask` (SP-08) to look up replacement values (for example: map
a ZIP code to a canonical city/state pair, or draw a vehicle make/model from a
controlled set). The `code_set` strategy (SP-09) uses a separate corpus loader
in `decoy_engine/codesets/`, not the reference-table loader.

#### Schema convention

Every reference table must have:

- `id` column, type `int64` (enforced at load; raises `ValueError` otherwise).
  Rows are sorted ascending by `id` at load time to establish a stable,
  file-order-independent row ordering.
- Domain columns specific to the table (for example `zip`, `city`, `state`
  for the US ZIP table).

Shipped tables carry a `decoy_table_version` string in Parquet file-level
metadata. A mismatch between the file version and the engine's expected version
is logged as a WARNING; the table is still used.

#### Shipped tables

| Name | Version | Source | Content |
|---|---|---|---|
| `us_zip5_city_state` | 2.0 | GeoNames postal codes (CC BY 4.0) | 40,977 US 5-digit ZIP rows for 50 states and DC: zip, city, state, state_name. Credit: "Contains data from GeoNames, https://www.geonames.org/". Filtered, reduced to these columns, sorted and converted to Parquet. The composite address groups read this table too |
| `vehicle_make_model_year` | 1.0 | NHTSA vPIC | Vehicle make, model, year (public domain; 50-row foundation slice) |

#### Customer-provided tables

Replace a shipped table with a fuller dataset by passing a Parquet path:

```python
from pathlib import Path
from decoy_engine.reference_tables import load_table

table = load_table("us_zip5_city_state", path=Path("/data/us_zip_full.parquet"))
```

The file must follow the same schema convention: an `id` column (int64) plus
the expected domain columns.

#### API

```python
from decoy_engine.reference_tables import load_table

table = load_table("us_zip5_city_state")
row = table.row(0)                      # {"id": 10001, "zip": "10001", ...}
row = table.keyed_row("some-masked-pk") # deterministic per key_value
```

`load_table` raises `FileNotFoundError` when no shipped table exists for the
given name and no `path` is supplied. It raises `ValueError` when the file is
unreadable or lacks the required `id` column.

#### Keyed-access semantics and cross-version caveat

`ReferenceTable.keyed_row(key_value)` selects a row by reducing an
HMAC-SHA256 digest of `key_value` modulo `row_count` over the `id`-sorted row
order. Access is deterministic for a given `key_value` within a single table
version (same row count, same `id` column).

Adding or removing rows changes `row_count`, which remaps the modular index.
A given `key_value` will then select a different row. Cross-version key
stability is NOT guaranteed. `joint_mask` (SP-08) ships with this caveat
documented; operators must not assume cross-version key stability for
`joint_mask` outputs. `code_set` (SP-09) carries the same caveat: see the
cross-version caveat in the `code_set` strategy section above.
