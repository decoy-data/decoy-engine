# Relationships and referential integrity

When you mask a parent table and a child table that share a key, the join
between them must survive. Decoy preserves referential integrity across a
multi-table (or whole-folder) mask: the same source key maps to the same masked
key on every table that uses it, so every child row still points at the right
parent row after masking.

This page describes the contract and how to declare it.

## The contract

For a foreign-key relationship between a parent column set and a child column
set:

- Every legitimate child key (one that matches a parent key in the source) is
  masked to the same value the parent key was masked to. The join is preserved.
- The mapping is deterministic: same seed (and same key, where used) yields the
  same masked keys across runs. A masked join is byte-stable, not merely
  internally consistent within one run.
- Composite keys are resolved as a unit: a multi-column FK is matched and
  remapped as one tuple, not column by column.
- Self-referencing keys are supported: a table whose FK points back at its own
  primary key (for example `employees.manager_id -> employees.id`) preserves
  the self-join.
- Null FK values pass through as null. A null is not treated as an orphan.

## Namespaces bind the keys

The mechanism that ties a parent key and a child key together is a shared
`namespace`. Both the parent column and the child column declare the same
`namespace`, and the relationship declares it too. Masking is keyed on
`(seed, namespace, source_value)`, so identical source values under the same
namespace always map to the same masked value, which is exactly what keeps the
join intact.

If two unrelated columns must NOT collide, give them different namespaces. The
engine rejects ambiguous namespace bindings at config time.

### Generate-only relationships need no namespace

A relationship whose parent and child tables are both generate tables (tables
with `generate_columns`) masks nothing, so it needs no `namespace`. The engine
derives a private label from the parent table and key columns. The label is not
a declared namespace, is not bound to any column, and does not appear in the
plan or the seed envelope. The generated rows are the same as for the same
config without the `relationships:` block.

A relationship with a mask table on either side still needs a namespace, and
the engine refuses it with `namespace_missing`. A relationship that names a
table not listed under `tables:` is refused as before.

A generate-only config with a non-empty `relationships:` block runs on the
full-frame route. The chunked route and shadow generation decline such a
config, and the run reports the full-frame route. A pure-mask config
with relationships is routed by the FK router, which chooses among sequential,
out-of-core and full-frame. An eligible generate+mask config (one
generate-parent to mask-child edge) can route `mixed`. See
`docs/execution-backends.md`.

## What the two key columns declare

A child key column takes the value its parent key column received. Its own strategy does not run.
Write one of these on the child:

- `strategy: from_parent`, with no `when`. This is the form to use. The child follows the parent. When
  the parent key is `passthrough`, generated, or left unmasked by a `when`, the child holds the same
  unmasked value.
- the rule of the parent key, as written. The out-of-core route needs this form: it does
  not take `from_parent`.
- `strategy: passthrough`, when the parent key is not masked.

The child column must be listed: a file column that its table does not list under `columns` is
refused.

A key and its child must hold the same masked values. When the parent key is masked, a child that
declares anything else is refused at plan compile with `plan.relationship_child_rule_differs`. The
error names the child column. Write `from_parent` on it, or give it the rule of the parent key.
"As written" is judged after the column model filled its defaults: `deterministic: false` equals
leaving it out. The model fills no default inside `provider_config`.

| Child of a masked parent key | |
|---|---|
| `from_parent` with no `when` | accepted |
| the parent's `strategy`, `provider`, options and other settings, as written | accepted |
| an option in `provider_config` that only one of the two writes, also a default | refused |
| another value of a column setting, such as `deterministic` or `pool_size` | refused |
| a value of another type, such as `1` for `true` | refused |
| another strategy, provider or option | refused |
| another namespace | refused |
| `passthrough` | refused |
| any rule with a `when` of its own | refused |

A child that writes no `namespace`, and that the `namespaces` block does not name, has the one of
its parent key. `vault`, `dtype` and the parsing and casting settings are not part of the rule.

A rule on a child has to match every rule its values can come from. In a chain that is the rule at
the top and, for a relationship with `orphan_policy: remap`, the rule of its parent column, which
masks the orphans. A child of two parents is compared with both. When those rules differ, only
`from_parent` fits. A composite key is compared column by column.

A key in the middle of a chain may have a rule of its own when the relationship below it uses
`orphan_policy: remap`: that rule masks the orphans of the table below. Such a key needs a masking
rule and not `from_parent`, and it takes no `when`. The error says to keep the rule and remove the
`when`.

A child that names a masking strategy is refused at plan compile with
`plan.relationship_child_rule_mismatch` when the value it takes can be the source value:

| Parent key | Child that names a masking strategy |
|---|---|
| `passthrough`, generated, or not listed under `columns` | refused |
| any strategy with a `when` | refused, also when the child repeats the `when` |
| `truncate`, `shuffle`, `formula`, `top_code`, `bucketize`, `geo_generalize`, `text_redact`, `text_mask`, `nested`, `joint_mask`, `derived` or `derived_aggregate`, which can return a source value | accepted only with the same `strategy` and `provider_config`, written the same way |
| any other masking strategy | accepted when it is the parent's rule, written the same way |

In a chain, the parent key means the key at the top of the chain. Under `orphan_policy: remap` the
rule also applies to the strategy that the direct parent column declares, because that strategy
masks the orphans.
A single key column that its table does not list under `columns` ends a chain, because nothing
masks it.

To fix a refused config, mask the parent key, or write `from_parent` on the child. A date that the
parent lists in `preserve_values` is kept in the child too. A child key cannot list
`preserve_values`, so it has to be `from_parent` under such a parent.

The check reads the config only. It refuses a config that can publish a source value, whether or not
the data of the day would show it.

### A column that two keys share

A composite child key is masked as one unit. When another relationship reads one of its columns as
a parent key, that column has to be masked first, and the run cannot guarantee it when both are in
one table or in tables that reference each other. An example is a tenant id on both sides of a
self-reference: `(tenant, id)` to `(tenant, manager)`. If the column is masked, the config is
refused at plan compile with `plan.relationship_key_order_unsupported`. Leave the shared column
unmasked (`passthrough`) on every table that has it.

A chain that goes on to a later table, such as users, orders and items with one masked tenant id,
is accepted, and the sequential route runs it. The full-frame route refuses it with the same code
when its order would read the tenant id too early. That order depends on the table names.

A table can also have two composite child keys that share a column, such as `(tenant, user)` and
`(tenant, product)`. With an unmasked tenant id every route runs it. With a masked one only the
out-of-core route does: use `execution_mode: auto`, which picks that route when it admits the job.
The full-frame and sequential routes refuse the job before a table is masked, also when `auto`
chose them. They also refuse a job where another rule writes a masked column of a composite child key. A
`joint_mask` group and a composite provider such as `composite_name_email` are examples.

### A key that is a number in one file and text in another

A CSV file gives an ID as text. A Parquet file can hold the same ID as a number. Decoy masks the
two differently, so the masked keys do not join. Name the column on the Parquet source, and Decoy
reads it as the text of its digits:

```yaml
sources:
  customers:
    type: file
    format: parquet
    path: ./customers.parquet
    read_as_text: [cust_id]
  orders:
    type: file
    format: csv
    has_header: true
    path: ./orders.csv
```

`cust_id: 7000001` in the Parquet file then masks and joins like `7000001` in the CSV file, on every
route, in a scan, a profile and a `subset:`. The setting works for a Parquet file on disk, on S3 and
on Google Cloud Storage. The relationship check of a scan reads local files only, so it skips a
relationship with an end on S3 or Google Cloud Storage.

`decoy init` writes the line for each integer column of a Parquet file that it hashes, also when the
scan has only that file. So two pipelines, one over the Parquet file and one over the CSV file, can
give one ID the same masked value. They do so when both columns have the same namespace and the same
`hash` settings, both runs have the same mask secret, and the ID is spelled the same in both files.

`init` uses the column name as the namespace. If the two files spell the name differently and you
scaffold them apart, set one namespace in both:

```yaml
# customers.yaml, from customers.parquet with the column cust_id
- {name: cust_id, strategy: hash, namespace: cust_id}
# visits.yaml, from visits.csv with the column custId
- {name: custId, strategy: hash, namespace: cust_id}   # init wrote: namespace: custId
```

`init` leaves the line out when a related key must stay a number, such as a decimal or an integer in a
fixed-width file. The relationship then joins number with number, and the note says so.

A decimal column needs no line: `hash` reads its digits. A number without decimal places gets the
masked value of the same ID stored as text. With decimal places it does not, so `123.00` and `123`
are two IDs.

`init` writes a new config, so it finds no condition in it. If you add a `when`, a transform or a subset
that names a number column, a later review of that config adds no line for the column. The note says
that the condition needs quotes first.

- The column must be stored as whole numbers: an integer type, or a decimal type with scale 0. Any
  other type is refused with `source_file.read_as_text_unsupported` before a row is read. A text
  column stays as it is, and an empty cell stays empty.
- The column is text for every rule and in the output. A condition needs quotes:
  `when: cust_id == '7000001'`.
- Zeros in front are not added. `00123` in a CSV file and `123` in a Parquet file do not join.
- A table that you pass to `run_pipeline`, a source loader or a chunked entry must hold the column as
  text already. A number there is refused, because it can be rounded before Decoy sees it.
- Set it for each run that shares the key. A file that you masked without the setting does not join a
  file that you mask with it.

Decoy refuses a relationship when no key of one end can equal a key of the other
(`plan.relationship_key_types_differ`), because every child row would be an orphan.

You meet this most with a generated parent. A generated `sequence` is text, and a Parquet child often
holds the ID as an integer. Add `read_as_text` to the source of the child:

```yaml
sources:
  orders:
    type: file
    format: parquet
    path: ./orders.parquet
    read_as_text: [cust_id]
tables:
  - name: customers
    row_count: 100
    generate_columns:
      - {name: cust_id, type: sequence, start: 1}
```

To keep integers in both files, give the sequence `output_type: int` instead. Decoy compares the
two types of each key column, also in a composite key. `decoy validate` refuses the config when it can
see both types: those of a file, a `logical_type`, `read_as_text`, and a generated column whose type
the config fixes. If only the data shows the type, as for a derived column, the run refuses before it
masks the child table. The table-by-table route has masked the parent by then. A transactional sink
publishes nothing; a plain function that you pass as the sink keeps the tables it was given. The error
names the column to change:

| The number is in | Change |
|---|---|
| a Parquet file, as whole numbers | add the column to `read_as_text` |
| a fixed-width file | set `type: str` for the column in the layout |
| a table that you pass to `run_pipeline` | pass the column as text |
| a generated table | generate text: a `sequence` without `output_type` is text |
| a column that a transform derives | write the expression so that it gives text, for example `num + ''` with `num` in `read_as_text`, or give the other end the same type |

Integers, decimals, floats and booleans match each other. A date does not match a timestamp, a
timestamp with a time zone does not match one without, and binary matches only binary. Store or read
both ends with the same type. A `logical_type` must be the same on both ends; that is a rule of its
own (`plan.declared_type_strategy_incompatible`). A column with only empty cells and no type in the file is not refused.

Two columns that share a `namespace` without a relationship are not refused when one is a number and
the other text and they are in different tables. The compiled plan has the warning `plan.namespace_key_types_differ`.

## Orphans

An orphan is a child row whose key has no matching parent. The `orphan_policy`
on the relationship decides what happens:

- `preserve`: keep the orphan's key as-is. Legitimate keys are still remapped to
  their masked parent; only the orphan rows are left at their original value.
- `remap`: route the orphan key through the parent's masking strategy, so it
  gets a fresh masked value (it will not round-trip to any real parent).
- `warn`: keep the orphan, and emit one aggregated warning reporting the orphan
  row count.
- `fail`: abort the run with an `orphan_fk_violation` error. Use this when the
  source is supposed to be clean and any orphan is a data problem.

Every relationship must name one of these four policies; the config is rejected
if a relationship omits it.

A key that `preserve` or `warn` kept is a key of that table for the relationships below it. It
matches there, so it is not an orphan again, and it stays unmasked in the tables below. A
relationship below that promises more is refused at plan compile with
`plan.relationship_orphan_policy_unmasked`:

- `remap`, when the child is `from_parent` or names a masking strategy.
- `fail`, when the child names a masking strategy.

Give both relationships `preserve` or `warn`, or use `remap` or `fail` on the one above.

`remap` cannot mask an orphan when the parent key is `shuffle` (one key shuffled alone keeps its
value) or is itself a child key declared `passthrough`. The same code refuses such a `remap` when
its child is `from_parent` or repeats the `shuffle` rule. (A child with another masking strategy
is refused by the rule above, with its code.) A `remap` or `fail` relationship further down is
refused as it is below `preserve` or `warn`.

A masked column of a composite child key can be in another child key too: a second composite key, or
a key of its own such as `orders.tenant` to `tenants.id`. The policies of those relationships have
to agree: `preserve` and `warn` go together, and so do `fail` and `remap`. A mix is refused with the
same code, because the shared cell cannot be both kept and masked.

`unmask` reverses an fpe child key with the parent's rule under `fail` and `remap`. Under `preserve`
and `warn` it leaves the child column masked, because a masked key and a kept orphan can look the
same. See the `unmask` table in [strategies](strategies.md).

## Checked before anything is published

Whenever relationships are declared, or `post_scan.integrity` is true, the post-scan gate
compares the declared keys of the output with those of the inputs before the run commits. A
primary key that gained duplicates or nulls, or a foreign key that gained orphans the inputs did
not already have, blocks the run: nothing is published and the error carries the report.
Orphans the inputs already held do not block.

The gate reads the output in batches. On a streamed route it reads the sink's staged files back
one row group at a time, so the check does not need the whole output in memory. With
`post_scan.integrity: true` and regex detectors the column suite runs the same way, and a finding
of severity `fail` withholds the run as a failed key check does. A model detector, or
`post_scan.ner_findings: fail`, needs the values resident: those runs stay on the resident route
with the reason `route.post_scan_models_resident`, and `execution_mode: stream` refuses them.

A `passthrough` column that still matches a detector is a `warning` in the report, for every kind
of sensitive value. A warning does not withhold the run. If the column is meant to stay unmasked,
add a `post_scan.dismissed` entry that names its `table`, `column`, `detector_id`, `source` and
`strategy: passthrough` (and `model_id` and `model_version` for a model finding). The finding then
reads `info` with `dismissed: true`. The `policy_validation` section still lists the column as
`info`, because `passthrough` has no mask to check. A finding raised because output values equal
their source cannot be dismissed. `post_scan.ner_findings: fail` does not turn the warning on a
`passthrough` column into a `fail`.

Some rows are kept on purpose. Two cases are recognized:

- A rule with `when:` keeps the rows outside its condition. The column checks judge only the rows
  the condition selects. `hash`, `redact` and `tokenize` cannot return a value unchanged, so for
  them one selected row that still holds its source value and matches a detector fails. The same
  holds for `text_redact` where a detector the rule lists matches. Other strategies, and a detector
  the rule does not list, keep the rates a column without `when:` has.
- A child key whose whole chain keeps every row (each parent is `passthrough` or has no rule, has
  no `when:`, and no orphan is replaced) is kept whole. The parent's `post_scan.dismissed` entry
  does not have to be repeated for it.

Such a column gets a `warning` in `policy_validation` with the number of kept rows, or a failure
that states that number. Where the run removed rows or the column could not be compared, the
`policy_validation` finding says that instead and gives no number. A detector hit in the kept rows is a `warning` in `residual_pii` with the
number of matches. A `post_scan.dismissed` entry names a column, not rows, so on a column that is
partly replaced it also covers the replaced rows.

Every other child key is judged in full: a chain that replaces some rows (a parent with `when:`,
orphans kept by `preserve` or `warn` under a replaced key, parents that differ), a key of several
columns that holds a null, or a table with `transforms` up the chain. Such a column can be withheld
although the run did what the config says. When a parent has a `when:`, the failing finding names
that parent. A `when:` column is also judged in full when another rule writes it or its table has
`transforms`.

The check before a run (`decoy_engine.verification.check_unmasked_columns`) reads the same entries,
also without `post_scan.integrity`. It names a key column that a parent link leaves as it is, such
as a child of a kept parent, a child of a generated parent or an orphan under `preserve` or `warn`.
It also names a column whose rule is not proven to take out every value of a detected kind. A rule
that replaces each value, such as `hash`, `faker` or `fpe` over a charset that holds the value's
characters, is proven. A rule that computes its output from the value, such as `bucketize`,
`top_code`, `formula` or a long `truncate`, is named for you to confirm.

A sink the engine cannot read back (anything but its own staged Parquet sink) keeps its route and
receives the output when only relationships are declared; the gate is then deferred and the result
carries `quality_metrics["post_scan_gate_deferred"]`. An explicit `post_scan.integrity: true` is
never deferred: with such a sink, or with a transform-bearing table on a staged commit, the run is
refused (`runtime.post_scan_integrity_sink_unreadable`,
`runtime.post_scan_integrity_transforms_unsupported`) before anything is published.

A caller that wants such a linked run checked sets `gate_checks_written_keys = True` on the sink,
for that run only. It asks for the check, so a run that would write to the sink without it is
refused (`runtime.post_scan_integrity_sink_unreadable`), with nothing published: a strict stream
(`execution_mode="stream"`), a job the check does not cover, or a sink without `write`, `commit` and
`abort`. Leave the attribute off to stream linked tables unchecked. The check covers a pure masking
job on the sequential or out_of_core route whose keys are written as text
(`decoy_engine.config.written_keys_admitted` says whether a job qualifies). A declared type on a
column that is not a key qualifies when one table could stream it, and so does a `redact` with a
number as its replacement. The engine keeps a copy
of the declared key columns as they are written and judges it before the commit, so nothing is
published on a block. A disk that fills while the keys are kept fails the run and publishes nothing.

## Row errors and referential integrity

A row-level masking error (for example an uncoercible `date_shift` cell) on a
FK parent-key column is quarantined out of the parent output. A child row that
references exactly that errored key is cascade-quarantined too, regardless of
`orphan_policy`: the child's masked value is never the raw errored key, and the
child row is removed (covered) or the job fails loud (uncovered), consistently
with the parent's own disposition. This holds for cross-table FK relationships,
composite keys, multi-hop chains, and self-referencing keys alike; a
self-referencing table where one row errors and another row references it will
have both rows removed together (the failing parent and its only referrer),
which keeps the two dispositions consistent rather than leaving a dangling
self-reference.

**Accepted limitation (when-gated duplicate parent key).** When a `when` gate
leaves a parent FK-key row unmasked AND that same raw key value ALSO appears on
a different parent row that row-errored, a child referencing that key value
resolves (via the identity-map contract) to the raw value carried by the
when-gate-unmasked parent row. This is NOT a quarantine escape: the raw value
is present in the child ONLY because the user's `when` gate deliberately left
that duplicate parent row unmasked, so it is ALREADY present in the parent
output. Net-new exposure is NIL. Enforcing "cascade even on a when-gated
duplicate" would break referential integrity: the child would point to
null/quarantine while the parent row survives with the raw key, producing a
dangling reference for a row the user intentionally chose to leave unmasked.
The identity-map contract (an unmasked parent key maps to itself, and children
mirror it) is the correct behavior; this case is documented, not enforced.

## Declaring relationships

Add a `relationships` block to the config. Each entry names a parent (table plus
columns), one or more children, the `orphan_policy`, and the shared `namespace`.
The parent and child columns must also carry that `namespace` in their own
column config.

```yaml
relationships:
  - parent: {table: customers, columns: [customer_id]}
    children:
      - {table: orders, columns: [customer_id]}
    orphan_policy: preserve
    namespace: customer_identity
```

For a composite key, list every column on both sides; the tuples must be the
same length:

```yaml
relationships:
  - parent:
      table: enrollments
      columns: [member_id, plan_id, effective_date]
    children:
      - table: claims
        columns: [member_id, plan_id, effective_date]
    orphan_policy: fail
    namespace: enrollment_identity
```

The engine builds an ordering over the tables so each parent is masked before
its children, then runs them in that order. You do not order the tables
yourself; declaring the relationship is enough.

When the parent table is generated, its key must be provably unique, or `decoy validate`
and `decoy run` refuse the config with `plan.relationship_parent_not_unique`. Any of these
shows it: `row_count` of at most 1, a `sequence` column with a non-zero `step`, `unique: true`
on a key column, or a `unique_together` entry that lists exactly the key columns.

See [recipes](recipes.md) recipe (b) for a full folder-masking config, and
[determinism](determinism.md) for what "byte-stable across runs" depends on.

## Subsetting a referentially-intact slice

Full-dataset relationship preservation, above, is not always what you want.
Sometimes you need a small, referentially-intact SLICE of a multi-table
Parquet dataset instead of the whole thing, for example "2% of `customers`,
plus every `order`/`order_item` that belongs to them, nothing orphaned."
`decoy_engine.subset` (Sprint G) builds that slice as a pre-mask stage: pick a
seed, close it over the SAME `relationships` graph declared above, then write
the filtered Parquet. Masking runs unchanged on the subsetted output.

A pipeline run (`run_pipeline`, and `run_pipeline_isolated` and
`run_job_with_governor` through it) applies a `subset:` block itself: it selects the
closed rows from the sources first, stages the survivors, then masks and generates only
those rows. Resident tables and lazy Parquet or CSV sources both work; `subset_request="skip"`
runs the full sources. Tables no seed reaches pass through whole. For the kept rows the
masked values match the full run for value-keyed strategies; `shuffle`, ordinal-keyed faker
and categorical, windowed and grouped strategies and cardinality-driven ones (MATCH, SCALE,
UNIQUE pools) give valid but different values. Quarantine row positions number the subset
rows. `quality_metrics["subset"]` records the counts and a fingerprint. The chunked
entries, `compile_plan` called directly, `probe_peak_bytes` and a `source_loader` run refuse
a subset config with `config.subset_run_unsupported`. `decoy subset`, `plan_subset` and
`run_subset` are unchanged and still need Parquet paths.

### How the closure works

Seed selection (a deterministic `sample`, a `filter` predicate, or an
explicit `keys` list) picks a starting row set on one or more root tables.
From there, the closure engine walks the same FK edges the `relationships`
block declares, in two directions, to a fixpoint:

- **Downward (cascade):** a child row whose FK key matches a surviving parent
  row survives.
- **Upward (parent completeness):** a parent row whose key is referenced by a
  surviving child's non-null FK key survives too, so a child is never left
  pointing at a parent that got left out of the slice.

This is the standard graph-reachability-to-a-fixpoint pattern: semi-naive
Datalog fixpoint evaluation, equivalently a Kleene/Knaster-Tarski monotone
fixpoint over a finite powerset lattice. Termination follows from
monotonicity, not from the schema being acyclic: a row already in the
survivor set can never be re-added, so a self-reference or a mutual
A -> B -> A cycle reaches the same no-growth exit an acyclic schema does; no
special-casing for cycles is needed. Upward parent completeness is ON by
default, since silently leaving a dangling FK behind is the failure mode this
feature exists to prevent; turning it off for a given edge requires an
explicit acknowledgement (`allow_dangling=True`) because it can orphan a
child.

### Fan-out safety: dry-run first, hard-fail on budget, never truncate

A closure can fan out further than expected (a popular parent pulls in a lot
of downstream rows). Two protections:

- **Dry-run/estimate is a first-class operation, not a debug flag.** Calling
  `plan_subset` returns the exact per-table row counts the closure would
  produce, with no Parquet write and no read of any non-key column, so an
  operator sees the blast radius before committing to anything.
- **A fan-out budget hard-fails before any materialization.** The budget is
  both a total-output-row cap and a per-table cap (a multiple of the total
  seed row count). If the closure would exceed either cap, the run fails
  closed with no partial Parquet written and no truncation: truncating a
  surviving set after the fact would re-introduce the exact orphans the
  closure exists to prevent.

The subset evidence manifest (`subset-manifest.json`, written alongside the
output) records counts, edges traversed and their direction, and the budget
outcome, but never a raw key value and never a raw filter-predicate literal;
a `filter`-mode seed keeps its predicate's column and operator in the
manifest, and the literal value is redacted.

### Scope

- **Parquet only.** A non-Parquet source fails fast with a specific message
  ("convert to Parquet for subsetting"), both at config-validation time and
  at preflight; there is no degraded full-load fallback.
- **File/batch datasets only.** Database sources are deferred, not
  designed-for.
- **Manual relationship declaration only**, the same `relationships` block
  described above; there is no automatic FK/schema inference for subsetting
  (or for masking).
- **Polymorphic FKs are unsupported**: there is no clean `PlanRelationship`
  representation for a column whose parent table varies row to row.
- **Memory-bounded by the full-frame FK execution path** for this release: a
  subsetting job holds one table at a time during materialization, but a
  single table's frame is still loaded whole. A future sequential per-table
  eviction path will compose with this without a redesign once it merges.

See the CHANGELOG "Sprint G FK-aware subsetting core" entry for the full
module-by-module breakdown.

## Known limitations and follow-ups (S2+)

**RI-consistency audit (non-blocking).** When a row is cascade-quarantined for a
masking error on one FK parent-key column, it is excluded from that column's
parent key-map. However, a DIFFERENT parent-key column on the same table might
see that row as a valid parent (because the error was in a different column).
This is not a quarantine escape (the errored row is removed from output), but it
is a semantic gap: a child referencing the second column would resolve to a row
that does not exist in the parent output (dangling reference). The design intent
is that an entire row erroring on ANY parent-key column should exclude it from
ALL parent maps on that table. An audit + fix is needed; see
`docs/backlog/s2-fk-leak-remediation-r3-guide.md` section 7.

**Cross-table FK cycles (decided for V1).** A mutual cycle (A references B, B
references A) ran successfully under full-frame before S2. `run_pipeline`'s S2
routing detects such cycles and falls back to the full-frame route automatically
(`decide_execution_route`, `src/decoy_engine/execution/_pipeline_routing.py`).
The fallback runs only when full-frame memory admission passes. Otherwise the run
is rejected before read (`fk_full_frame_oom_risk_rejected`), because no bounded
route supports cycles. That is the V1 behavior. First-class cycle support on the
bounded routes is a V2 candidate. See `docs/backlog/s2-fk-leak-remediation-r3-guide.md`
section 6.
