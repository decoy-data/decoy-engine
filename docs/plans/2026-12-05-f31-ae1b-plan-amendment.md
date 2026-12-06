# F31 AE1b plan amendment: the engine renderer and its closed text sources

Status: plan

Rules consulted: README routing table, 00-universal, risk-and-exceptions (recorded exceptions),
development-loop (PLAN), cross-cutting-concerns (choke point and guard), security, testing (test
depth), catalogs/recurring-defects (3, 5, 10, 11); owner notes on the V1 threat model, sentries
over prose and the F31 priority.

Amends: `2026-11-24-f31-audit.md`, slice AE1b, as written in "AE1 rev 2", "rev 2.1" and
"rev 2.2". Those sections are on `origin/plan/f31-audit` (`49e35eca6`). The copy of the plan on
engine main stops at revision 3 and still describes the old class registry. Where this doc and
rev 2.2 disagree, this doc wins. Base: engine main `74786bb5d` (#963). Every line reference
below is to that commit. Risk: R2 (privacy logic, cross-cutting).

Revision 2 (Dennis R1 on `7d758ca5`: AE1b1 GO, AE1b2 GO after D1 to D3, AE1b3 NO-GO on V1-1).
Folded in: V1-1 (the route for CLI-defined errors), D1 (two ref functions, no field argument), D2
(the ref sentry reads positional arguments and splats), D3 (the summary sentry bans `declare` and
`replace`), D4 (the pickle claim), L1 (the body hash). D5 and L2 are in V2-LOG.

Revision 3 (advisor pass after Codex R2 on `fb61db0a`: AE1b1 GO, AE1b2 and AE1b3 NO-GO on five
V1 findings). AE1b1 does not change. For AE1b2 and AE1b3: reference ids are no longer printed
(V1-1 of Codex), the summary lookup accepts a `ReasonCode` (V1-2), summaries come from a catalog
snapshot taken at import (V1-3), the closed-source hash has a defined form (V1-4), and the AC1 case
builds each CLI error through its real producer (V1-5). This removes D1, D2 and most of D3 with the
code they guarded. Where an earlier revision note and the text below disagree, the text wins.

## Why the plan changes

The AE1b builder stopped on a gap. `render_failure` must return `SafeText`. Three of its parts are
text that is fixed but not written as a literal at the call:

- the summary of a reason code, read from the reason registry (`reasons/_record.py:276`);
- the type label, read from `safe_error_type` (`safe_output/_exception.py:82`);
- `object_ref` and `storage_ref`, read from the reason context (`reasons/_record.py:96`). Revision
  3 stops printing these; see "Reference ids are not printed".

The leaf on main has no entry for them. `SafeText.const` and `SafeText.literal_template` take a
literal (`_safe_text/__init__.py:220`, `:227`). A slot takes only a `SafeName` or a `SafePath`
(`_safe_text/__init__.py:259`), and those mint only for `MINT_CALLERS`, which is empty and pinned
at 0 (`_safe_text/_mint.py:21`, `tests/unit/test_safe_text_mint.py:35`). A slot does not take a
`SafeText` either, so the renderer cannot even join two safe parts.

Rev 2 item 5 gave the renderer a private `_mint` "with the same gate". Rev 2.1 replaced item 5 and
did not carry that sentence, so AE1a2 shipped without it.

Three anchors in the plan also drifted:

| Plan text | Main today |
|---|---|
| `SafeText.template(..., counts=...)` | `SafeText.literal_template(fmt, *, names, paths)`; no count slot |
| `SafeText` in `safe_output/_render.py` | `SafeText` in `decoy_engine._safe_text`; `safe_output/__init__.py:27` does not export it |
| a value-free class registry seeded by rule | rev 2 deleted it; no module holds one and none is added here |

"Registry" in this doc always means the reason registry (`reasons/_registry.py`). It is seeded
by the catalog modules at import, as today. This slice adds no second registry.

## Options considered

| Option | Result |
|---|---|
| A. Wrap each catalog summary in `SafeText.const` so the existing literal proof covers it | Works with no new trust. Rejected on cost: 1,600 literal declarations in 40 catalog files (AST count at `74786bb5d`). Three catalog parts are already at 586 to 595 lines against the 600-line rule, every feature branch edits these files, and labels and refs would still have no route |
| B. A generated module of `SafeText.const` copies of the summaries | Rejected: a second copy of every summary (class 5), and one more file every reason change must regenerate |
| C. List the `_render` helpers in `MINT_CALLERS` | Rejected: `SafeName` refuses most summaries (128 characters, no `/` or `:`), so a text mint is needed anyway, and the pinned list grows |
| D. Prove a summary at run time by parsing the catalog source | Rejected: the engine ships inside a bundle that may hold no source files, and a miss turns every coded error into a bare label |
| E. Closed sources: one new leaf entry that only two fixed functions can call. Each function reads its own closed set and takes no text from its caller | Chosen |

No option gives labels a literal. A label is a class name picked at run time from a closed
set. So some new entry is needed. E
keeps it as small as it can be and leaves `MINT_CALLERS` at 0.

## Established solutions

No new online search was run for this amendment. It fills a gap in a design whose search is
recorded in "AE1 rev 2, Established solutions" (PEP 675, Semgrep and Pysa, Django `mark_safe`,
markupsafe, Error Prone `@CompileTimeConstant`, Go `safehtml`). Two of those sources give the
pattern used here:

| Source | Pattern | Use here |
|---|---|---|
| markupsafe `Markup.format` | a slot takes only a value that is already safe | the `texts` and `counts` slots |
| Go `safehtml` and its `uncheckedconversions` package | the safe type is built from constants; the few other conversions sit in one small reviewed package and each call is audited | `CLOSED_SOURCES`: two functions in one module, pinned, with a sentry on every call |

Custom code that remains: the gate on `from_closed_source` (about 15 lines on the existing
code-object check) and two lookup functions.

## Guarantee and non-goals

Guarantee: `render_failure(exc)` returns an exact `SafeText` made only of (a) a string literal in
engine source, (b) the registry summary of a declared reason, (c) a label from the closed
`SafeErrorType` set, and (d) the `SafeText` a `DecoyError` was raised with. It never
reads `str(exc)`, `exc.args`, a reason context or an exception attribute other than that stored
`SafeText`. Anything it cannot prove is left out, and the result falls to the label.

Non-goals: reference ids in failure text (V2-LOG); deliberate evasion inside engine code (V1 threat model); migrating raise sites to
`SafeText` (AE1c1, AE1c2); the public strict-check entry `strict_checks()` (AC0 guarantee 2); any
new reason code.

## Design

### 1. The leaf composes safe parts (no new trust)

In `src/decoy_engine/_safe_text/__init__.py`:

- `literal_template(fmt, *, names=None, paths=None, texts=None, counts=None)`. A `texts` slot
  takes an exact `SafeText`. A `counts` slot takes an exact `SafeCount`. `_slot_text` (`:259`)
  gains the two rows. Its other rules do not change: a wrong type, a plain `str` or `int`, an
  unknown slot or a slot named in two mappings prints `<withheld>` and raises `TypeError` under
  strict.
- `SafeCount(_Minted)` with `SafeCount.item_count(n)`. `n` must be an exact `int` (not `bool`)
  from 0 to 10**15. It uses the same listed-caller gate as `SafeName.identifier` (`:192`). The
  engine lists no caller. The CLI registers its own through `register_mint_callers`. This is the
  `SafeCount` rev 2 item 4 put off until a slice needed it. AC1 needs it.
- `SafeText.clipped(limit)`, an instance method. It returns the same text when it fits, else the
  first `limit` characters plus `...`. `limit` must be an exact `int` of 1 or more. A piece of
  safe text is safe, so this has no gate. AC1 uses it for its 500-character cap.

A join needs no new method. A caller folds with
`SafeText.literal_template("{a}, {b}", texts={"a": acc, "b": item})`.

### 2. Closed sources (the one new trust point)

New leaf module `src/decoy_engine/_safe_text/_closed.py` (stdlib only):

```python
CLOSED_SOURCES: Final = frozenset({
    "decoy_engine.safe_output._closed_text:safe_reason_summary",
    "decoy_engine.safe_output._closed_text:safe_error_label",
})
```

`SafeText.from_closed_source(text)` accepts `text` only when all of these hold:

- the calling frame runs the code object of a function named in `CLOSED_SOURCES`. The check is
  `_mint._runs` (`_safe_text/_mint.py:62`), the same code-object comparison the mints use;
- `text` is an exact `str`, printable, 1 to 512 characters. The longest summary on main is 282.

Anything else is refused like every other leaf refusal (`_refuse`, `:132`). `CLOSED_SOURCES` is
not `MINT_CALLERS`. `register_mint_callers` cannot add to it, a closed source cannot mint a name,
and a mint caller cannot call `from_closed_source`.

New module `src/decoy_engine/safe_output/_closed_text.py` holds the two functions. Each is a
module-level function with `# pragma: no mutate block` on its `def` line (rev 2.1 "Mints"), and
each looks its text up itself:

| Function | Reads | Returns |
|---|---|---|
| `safe_reason_summary(namespace, code) -> SafeText \| None` | `reasons.catalog_spec(namespace, code)`, the import-time snapshot below. Each argument must be an exact `str` or an exact `ReasonCode` (`reasons/_types.py:122`), the `str` subclass every engine code is. The argument is only a lookup key; the text comes from the snapshot | the summary; `None` for an unknown pair, a known code under the wrong namespace, a reason declared after import, or any other argument type |
| `safe_error_label(exc) -> SafeText` | `safe_error_type(exc).value` (`safe_output/_exception.py:82`) | the label; `SafeText.const("Exception")` if the leaf refuses |

A caller can pass a reason identity or an exception. It cannot pass text to print. A cell value
given as `code` finds no entry and prints nothing. These are the two public operations that AC0
guarantee 2 asks for, with the same names and results.

The catalog snapshot (Codex V1-3). `reasons/_registry.py` gains `freeze_catalog()` and
`catalog_spec(namespace, code)`. `reasons/__init__.py` calls `freeze_catalog()` once, as its last
statement, after every catalog module it imports (`reasons/__init__.py:16`) has declared its
reasons. The call copies `_SPECS` into a private read-only mapping (`MappingProxyType` over a
copy). `catalog_spec` reads only that copy. A reason declared later, by any spelling
(`_registry.declare`, a `Declarer`, `_catalog.runtime(owner)(code, summary)` inside a handler), is
still registered for every other use, but it is not in the snapshot, so its summary can never be
sealed. A second `freeze_catalog()` call is a no-op. `declare` itself does not change, so tests
that declare fixture reasons keep working.

### Reference ids are not printed (Codex V1-1)

Revisions 1 and 2 printed `object_ref` and `storage_ref`. That is removed. `ReasonContext.from_payload`
(`reasons/_record.py:153`) reads untrusted input, `approve_ref` checks form only (`_SAFE_REF`,
`reasons/_record.py:38`, accepts `123-45-6789`), and a caller can hand a decoded context to
`capture_failure` (`reason_adapter.py:430`). The renderer then holds a real `ReasonRecord` with a
ref of unknown origin. No sentry on producers can prove where those bytes came from. So the
renderer never reads `record.context`. A coded error prints its summary alone. The refs still go
out where they go today, in the structured reason payload. Printing them in text needs a ref type
that records its producer; that is a later slice (V2-LOG).

Two sentries prove the two sets (summaries, labels) stay closed. Each has a baseline and a row in
`scripts/dev/sentry_registry.toml`, added in the slice that adds the sentry.

| Sentry (`tests/sentry/safe_output/`) | Rule | Baseline |
|---|---|---|
| `test_closed_sources.py` | `.from_closed_source` appears under `src/` only as a direct call inside a `CLOSED_SOURCES` function, never in a nested function, lambda or comprehension, and never saved. Each key names exactly one module-level function. The key in the baseline carries a hash of the function in a form this sentry defines (Codex V1-4): the function name, then `ast.unparse` of its arguments node, of each decorator, of its return annotation and of each body statement except a leading docstring, joined by newlines, SHA-256, first 16 hex characters. It does not hash `ast.dump` of the `FunctionDef`, because Python 3.12 adds a `type_params` field there. The closed sources hold no f-string, whose unparse differs by version. An edit to the name, a parameter, a default, a decorator or the body is a new key and the ratchet asks for an owner row. The same committed baseline must pass on 3.10, 3.11 and 3.12 (`pyproject.toml:13`) | `closed-sources.json`, 2 entries |
| `test_reason_summary_literals.py` | Import `decoy_engine.reasons` and read the snapshot. Every summary in it (`reasons/_types.py:91`) must equal a string constant in a file under `src/decoy_engine/reasons/`, be printable and fit 512 characters. An f-string is not a constant, so a built summary fails. The set this sentry checks is the set `safe_reason_summary` can seal, so no static ban on `declare`, `Declarer` or `replace` calls is needed: a later registration is outside both | `reason-summary-literals.json`, empty |

The summary check is derived from the snapshot the engine itself reads, not from a name match on
catalog calls, so a declaration form the walk does not model still fails closed (recurring
defect 5).

### 3. The renderer

New module `src/decoy_engine/safe_output/_render.py`. It carries `_GENERIC_REASONS`,
`_coded_text`, the cause walk (depth 8, cycle safe) and the dispatch from `35bf22559`
(`origin/feat/f31-ae1-render`), with every string join replaced by a literal template.

- `_render_coded(exc)`: `record = reason_from_exception(exc)` (`reason_adapter.py:149`; read only).
  A generic reason (`decoy.UNEXPECTED_ERROR`, `decoy.UNREGISTERED_REASON`, `config.UNTAGGED`) gives
  `None`. Otherwise the text is `safe_reason_summary(record.namespace, record.code)` and nothing
  else. `record.context` is never read.
- `_render_declared(exc)`: `safe_text_of(exc)`, nothing else.
- `_render_cause(exc)`: the first coded error on the `__cause__` chain gives
  `"{label} caused by: {cause}"`.
- `_render_label(exc)`: `safe_error_label(exc)`.
- `render_failure(exc) -> SafeText`: the first helper that returns an exact `SafeText`, in the
  order coded, declared, cause, label. Any error in a helper gives the label. A failing label
  gives `SafeText.const("Operation failed.")`. It never raises and never returns `WITHHELD`.

`DecoyError` (`_error_base.py:30`) gains an `__init__`. When the first argument is an exact
`SafeText` it keeps it as `self._safe_text` and passes `str(text)` on, so `str(exc)` and `exc.args`
stay as today. Pickling keeps the stored text only for a class that uses the default exception
pickle, which carries `__dict__`. A class with its own `__reduce__` rebuilds from the arguments it
names, so its stored text is lost after a round trip and it renders as its label in the parent
process (D4). That fails closed. AE1c lists those classes and fixes each when it migrates its
raises. `safe_text_of(exc)` in `_error_base.py` returns that value when `exc`
is a `DecoyError` and the stored object is an exact `SafeText`, else `None`. It reads
`exc.__dict__` and runs no code of the exception. `_error_base` may import the leaf: it sits one
tier above `_safe_text` (`.importlinter:25`, `:26`).

Producer fixes carried from `35bf22559`:

- `reasons/_identity.py:54` raises `UnknownReasonError(SafeText.const("unknown reason"))`. Today
  the message copies the namespace and code it was given. The raise also moves out of the
  `except KeyError` block, so `__context__` is `None` (recurring defect 3; `from None` alone
  keeps it).
- The subset collision message at `config/_pipeline.py:559` still copies `src.path` on main. It
  changes to name the source only. A5 covers it.

### 4. Exports

`safe_output/__init__.py:27` adds `SafeText`, `SafeName`, `SafePath`, `SafeCount`, `WITHHELD`,
`register_mint_callers`, `safe_reason_summary`, `safe_error_label`, `safe_text_of` and
`render_failure`. `_safe_text/__init__.py:38`
adds `SafeCount`. The engine root `__all__` does not change.

### 5. CLI-defined errors (V1-1)

The engine renderer covers engine exceptions only. `safe_text_of` reads a `DecoyError` and nothing
else, and `safe_error_type` labels a class outside its closed set `Exception`
(`safe_output/_exception.py:82`). The CLI's own errors subclass plain `Exception`
(`decoy/_atomic.py:147`, `_config_file.py:92`, `_resources.py:90`, `cli/gate/_run.py:49`,
`cli/io/_layout_errors.py:23`), so `render_failure` on one of them gives `Exception` whatever
text it was raised with.

Route chosen: (b). The CLI reads its own stored `SafeText` before it calls the engine. This is the
`message_of(exc)` and `label_of(exc)` pair the AC1 plan already defines in `decoy/_safe_messages.py`:

1. a CLI-defined class keeps the `SafeText` it was raised with and answers `safe_label()` with a
   `SafeText.const` of its own name;
2. `message_of(exc)` returns that stored text for a CLI class, and `label_of(exc)` its label;
3. only an exception that is not CLI-defined goes to `render_failure(exc)` or
   `safe_error_label(exc)`.

Route (a), rebasing the CLI errors on `DecoyError`, is rejected. It would make every CLI error an
engine-family exception, so `reason_adapter` could classify it differently, and it would import
the engine at CLI startup, which the AC1 startup contract forbids (AC1 AT-12).

The engine side pins its half with case F10. The CLI side pins the other half with one AC1 case,
named in "What AC1 consumes".

## Owner decision needed

One item needs a recorded owner decision before AE1b2 starts:

- **`CLOSED_SOURCES`, a new fixed list of two functions that may turn registry text into
  `SafeText`.** It is not `MINT_CALLERS`, and that pin stays at 0. It is still a new trust point
  of the same kind, so it gets the same treatment: an exact pin, a body hash per function and an
  owner row for any change. If the ratchet asks for approval of the first two keys, the builder
  stops and hands the keys to the orchestrator.

Defaults taken, no sign-off asked:

- Reference ids are not printed. This is the cut the owner question already offered, now the
  default. It needs no sign-off; printing refs later would.
- `SafeCount` uses the existing gate. No engine function is listed.

## Choke points and guard tests

| Rule | Choke point | Guard test | Mutation that must turn it red |
|---|---|---|---|
| a slot holds only an already safe type | `_slot_text` | T1, T2 | accept a plain `str` in a `texts` slot |
| only a closed source turns looked-up text into `SafeText` | `SafeText.from_closed_source` and its code-object check | C1, C3; `test_closed_sources.py` | drop the `CLOSED_SOURCES` check |
| a reason summary is a literal in the catalog | the import-time catalog snapshot | `test_reason_summary_literals.py` | declare a reason with an f-string summary in a scratch catalog |
| exception text reaches a caller only through the renderer | `render_failure` | F2, F5; the engine canary corpus | make `_render_declared` read `str(exc)` |

Each guard walks the real artifact: the syntax tree of every module under `src/`, or the live
registry. None reads a hand list.

## Design notes

- Principle applied: one place per fact. A summary stays in the catalog, a label in
  `SafeErrorType`. Each closed source reads its fact where it is and
  no copy is made. The pain it avoids: a second table that must be kept in step by hand.
- Principle applied: dependency direction. The leaf knows nothing of reasons or exceptions. It
  holds only the names of the two functions allowed to call it, as `_mint.py:24` already holds
  the name of the CLI registrar.
- Pattern followed: Go `safehtml` `uncheckedconversions` (see "Established solutions").
- No flag argument switches behavior. Each renderer helper is a separate function so a mutation can target it.
- New structure: two modules in `safe_output/`, one in the leaf. No new package.

## Class table

| # | Class | Applies here | Structure that closes it | Test | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | text that reaches `SafeText` without proof | typed slots only; `from_closed_source` gated by code object; closed sources take no text | C1 to C6, S1, S2, F1, F5, H | drop the `CLOSED_SOURCES` check in `from_closed_source` |
| 2 | Cleanup missing on an exit path | a failure inside the renderer while an error is handled | `render_failure` catches its own errors and falls to the label, then to a literal | F6 | let a helper error escape `render_failure` |
| 3 | Stale state | a summary that stops being a literal; a reason declared after import; a closed source edited later | the catalog snapshot and its sentry; the body hash in `closed-sources.json` | R1, R2 | declare a reason with an f-string summary; edit a closed source body |
| 4 | Route parity | `render_failure`, `safe_reason_summary` and `safe_error_label` showing different text for one input | the renderer calls the same two functions the facade exports | F1, F5 against S1, S2 | make `_render_label` build its own label |
| 5 | Referential integrity | a summary copied or resolved by code alone | one lookup, `reasons.catalog_spec(namespace, code)`; no copy | S1 wrong-namespace case; F1 varied summary | resolve with `lookup(code)`; hard-code a summary |
| 6 | Untrusted producer | third-party exception text; a reason context decoded from a payload; a CLI-defined class that stores its own text | exception text and `record.context` are never read; `safe_text_of` reads a `DecoyError` only | F5 `ArrowInvalid`, F1 decoded-ref case, F10 | print `record.context.object_ref` after the summary |
| 7 | Check then use (TOCTOU) | N/A: the renderer reads one exception object once and opens no file | none | none | none |
| 8 | Weak tests and overclaimed evidence | a test that passes because the path never ran | each case asserts the exact text and the exact `SafeText` type before it asserts a canary is absent | F9, H | a case that asserts only absence |
| 9 | Behavior-preserving refactor drift | `DecoyError.__init__` under every engine exception | `str`, `args` and pickle asserted equal for plain and `SafeText` first arguments | E1; full suite on the AE1b3 head | pass the `SafeText` object on in `args` |
| 10 | Frozen contract drift | public census; reason registry; `UnknownReasonError` text | no reason code added; root `__all__` unchanged; facade names added to the census in the same diff | `test_public_census.py`, `test_root_surface.py`, `test_reason_baseline_frozen.py` | export a name without its census entry |

## Enumerations

### Fields

| Set | Members | Owner |
|---|---|---|
| Slot kinds | `names` (`SafeName`), `paths` (`SafePath`), `texts` (`SafeText`), `counts` (`SafeCount`) | `_slot_text`, `src/decoy_engine/_safe_text/__init__.py:259` |
| Closed sources | `safe_reason_summary`, `safe_error_label` | `_safe_text/_closed.py` |
| Renderer outcomes | coded; declared; coded cause; label; fixed fallback | `safe_output/_render.py` |

### Routes

| Route | Entry |
|---|---|
| Engine in-process failure text | `render_failure(exc)`, which reads the reason through `src/decoy_engine/reason_adapter.py:149` |
| A reason shown without an exception (CLI blocked-run branch) | `safe_reason_summary(namespace, code)` |
| A label shown alone (CLI notify summary, sink-miss fallback) | `safe_error_label(exc)` |
| A CLI-defined error | not an engine route: the CLI `message_of` and `label_of` read the class's own stored text first (section 5) |
| Engine canary corpus | `tests/_f31_canary.py:122` picks `render_failure` up from the facade with no edit |

### Exit paths

| Path | Outcome |
|---|---|
| Coded error | summary alone, also when the captured record carries refs |
| Generic reason on a `DecoyError` raised with `SafeText` | that text |
| Uncoded error with a coded cause | label, `caused by:`, the cause's summary |
| A CLI-defined or other non-`DecoyError` class, even one that stores a `SafeText` | label, which is `Exception` for a class outside the closed set |
| Anything else | label |
| A helper raises, or the leaf refuses a part | label |
| The label fails | `Operation failed.` |
| `from_closed_source` called from an unlisted function | `WITHHELD` and one value-free warning; `TypeError` under strict |

### FK shapes

N/A: the slice handles text, not keys, and no FK shape is read or written.

### Output surfaces

| Surface | Change |
|---|---|
| `str(exc)` of a `DecoyError` | none |
| `UnknownReasonError` text (`src/decoy_engine/reasons/_identity.py:54`) | now the fixed text `unknown reason` |
| Engine logs | one value-free warning per call site on a refused closed-source call |
| Any CLI or run output | none until AC1 calls the renderer |

## Reuse inventory

| Need | Reused | Not built |
|---|---|---|
| Caller check | `_mint._runs` and `_caller_frame` (`_safe_text/_mint.py:62`, `_safe_text/__init__.py:87`) | a second frame walk |
| Refusal and strict behavior | `_refuse` (`_safe_text/__init__.py:132`) | a new warning path |
| Reason lookup | `reasons.catalog_spec` over the registry's own specs; `reason_from_exception` | a summary copy; a call to `capture_failure` (`reason_adapter.py:430`) |
| Label | `safe_error_type` | a second label set |
| Renderer body and tests | `_coded_text`, the cause walk, the dispatch and `test_render.py` from `35bf22559` | a rewrite |
| Baseline growth control | `scripts/dev/ratchet_check.py` and `sentry_registry.toml` rows | a custom pin file |

## Frozen contracts

- Reason registry: read only. No code is added and no summary changes.
- `decoy-safe-output/v1` (`safe_output/_event.py`): untouched.
- Public census: the ten facade names above are added, documented internal until 1.0. The slice
  runs `tests/sentry/release/test_public_census.py`, `test_public_signatures.py` and
  `test_root_surface.py`.
- `MINT_CALLERS` pin: stays 0. `tests/unit/test_safe_text_mint.py:35` and `:383` are not edited.
- `.importlinter` and the layer snapshot: no new top-level module, so no edit.
- Exception pickling: a `DecoyError` raised with `SafeText` pickles to the same `args`. The stored
  text survives only under the default exception pickle. A class with a custom `__reduce__`
  loses it and renders as its label (D4).

## Acceptance tests

Written first, in each slice's test files. A case marked (R) is red on main for the stated
reason. Every case runs under the strict fixture (`tests/conftest.py:130`) and again in production
mode, where a refusal must give `<withheld>` or `WITHHELD` and no canary in the text or in
`caplog`. Seeds A1 to A16, A24 and tests E, F and H of rev 2 and rev 2.1 stay as written, with
"registered" read as "declared".

AE1b1, `tests/unit/test_safe_text_compose.py` and `tests/sentry/safe_output/`:

| Id | Case |
|---|---|
| T1 (R) | a `texts` slot prints an exact `SafeText`; a plain `str`, a `SafeName` and `WITHHELD` in `texts` are withheld. Red on main: no `texts` parameter |
| T2 (R) | `SafeCount.item_count(3)` from a listed fixture function prints `3` in a `counts` slot; from an unlisted function it is withheld; `True`, `-1`, `3.0`, `"3"`, an `int` subclass and 10**15 + 1 are withheld; a plain `int(row["pin"])` in `counts` is withheld |
| T3 | a slot named in two of the four mappings is withheld |
| T4 (R) | `clipped`: text under the limit is equal; over it gives the first `limit` characters plus `...`; `limit` of `0`, `-1`, `True` or `"5"` is refused; the result is an exact `SafeText` and the source is unchanged |
| T5 | a `SafeCount` round-trips through `pickle` |
| T6 | literal sentry seeds: `literal_template(name, texts={})` is red; `x.clipped(n)` is not flagged |
| G (R) | `test_mint_callers.py` (rev 2.1 test G): `.identifier`, `.local_display` and `.item_count` under `src/` only as a direct call in a `MINT_CALLERS` function; seeds for a comprehension, a lambda, a generator expression, a nested function and a saved reference are each red |

AE1b2, `tests/unit/test_safe_text_closed.py`, `tests/unit/safe_output/test_closed_text.py` and the two sentries:

| Id | Case |
|---|---|
| C1 (R) | `from_closed_source("CANARY")` from an unlisted function is refused and the canary is in no log line. Red on main: no such method |
| C2 | each of the two listed functions gets its text |
| C3 | a same-named function in another module, a nested function, a lambda and a function saved before `importlib.reload` are refused |
| C4 | a key registered through `register_mint_callers` cannot call `from_closed_source`; a closed source cannot mint a `SafeName` |
| C5 | `CLOSED_SOURCES` equals the two keys exactly; the `MINT_CALLERS` pin test is unchanged and green |
| C6 | a non-`str`, a `str` subclass, an empty string, 513 characters and a string with a newline are refused |
| S1 (R) | a registered pair gives its exact summary as an exact `SafeText`, with the code given as a plain `str` and as the engine's `ReasonCode` (`reasons.runtime.UNIQUENESS_IMPOSSIBLE`, Codex V1-2); an unknown pair, a known code under the wrong namespace, an `int`, another `str` subclass and a canary as `code` give `None`; patch one snapshot summary and the new text appears. Codex V1-3: after import, declare a reason with a canary summary through `_catalog.runtime(owner)(code, summary)`; `reasons.find` returns it and `safe_reason_summary` gives `None` |
| S2 (R) | `ValueError("bad 123-45-6789")` gives `ValueError`; an unlisted subclass with a canary name and message gives `Exception`; an exception whose `__str__` raises gives its label |
| R1 (R) | summary sentry: a snapshot entry planted with a summary built at run time is a finding; main is clean; the sentry reads the snapshot, not `_SPECS` (a reason declared in the test after import is not reported and not sealable) |
| R2 (R) | closed-source sentry: `.from_closed_source` in a scratch module, in a lambda inside a listed function and as a saved reference are findings; a key with no function is a finding; a changed default argument, an added decorator, an added parameter and an edited body each change the key; a changed docstring does not; Codex V1-4: the committed baseline passes unchanged on 3.10, 3.11 and 3.12 |

AE1b3, `tests/unit/safe_output/test_render.py` (carried) and `tests/unit/test_error_base_safe_text.py`:

| Id | Case |
|---|---|
| F1 (R) | a coded production error gives its summary: `GenerationError` raised with `reasons.runtime.UNIQUENESS_IMPOSSIBLE` (`generation/pool/_errors.py:116`) gives that code's exact catalog summary (Codex V1-2); patch the snapshot summary and the new text appears. Codex V1-1: decode a context whose `object_ref` is the canary `123-45-6789` with `ReasonContext.from_payload`, pass it to `capture_failure` with a registered reason, then render; the text is the exact summary alone |
| F2 | an uncoded `DecoyError` raised with `SafeText.const` gives that text; with a plain `str` canary it gives the label; A24: a subclass whose `__str__` and `__repr__` return a canary gives exactly its stored text |
| F3 | a coded production error that also carries a canary `SafeText` gives the summary (dispatch order) |
| F4 | `ValueError` raised from a coded cause gives `ValueError caused by: <summary>`; a cause cycle and a chain deeper than 8 give the label |
| F5 | `ValueError("bad 123-45-6789")` gives `ValueError`; `pyarrow.ArrowInvalid` with a canary gives its label |
| F6 | a raising `__str__`, a helper patched to raise and a label patched to raise: label, label, `Operation failed.` |
| F7 | inside an open `failure_scope()`, rendering leaves `scope.first` unchanged and `_lookup_captured(exc)` (`reason_adapter.py:371`) as it was |
| F8 | an uncoded error that classifies as `UNEXPECTED_ERROR` does not print that summary |
| F10 | V1-1: a class that subclasses plain `Exception`, is outside the closed label set and stores a `SafeText` in `_safe_text` renders as `Exception`. The engine does not read it; the CLI route in section 5 does |
| F9 | over the whole seed sweep the result is an exact `SafeText`, in both modes |
| E1 (R) | `DecoyError(SafeText.const("x"))`: `str` is `x`, `args` is `("x",)`, `safe_text_of` returns the text; a plain `str` gives `None`; `WITHHELD` gives `None` and an empty `str`; a subclass with its own `__init__`; a `pickle` and a `ProcessPoolExecutor` round trip keep the text for a class with the default pickle; D4: one uncoded production class with a custom `__reduce__` loses the stored text on the round trip, `safe_text_of` gives `None` and `render_failure` gives its label, never a canary; a `str` planted in `__dict__["_safe_text"]` gives `None` |
| A4 (R) | `get_reason("postgresql://u:CANARY@h/db", "x")`: the rendered text, `str`, `args`, `__cause__` and `__context__` hold no canary |
| A5 | the subset collision message names the source only |
| H | production sweep of every seed above: no canary in the text, in `caplog` or in the one warning per site |
| K | `tests/security/test_f31_canary_corpus.py` passes with the render surface now present |

## Mutations

Each must turn a named test red on the slice head, rerun after the last code change (recurring
defect 9). The two closed sources are excluded from `mutmut` by their pragma, so these are
applied by hand and the PR body records each result.

| Slice | Mutation | Red |
|---|---|---|
| AE1b1 | accept a plain `str` in a `texts` slot | T1 |
| AE1b1 | accept `bool` in `item_count`; drop its caller gate | T2 |
| AE1b1 | make `clipped` return a plain `str` | T4 |
| AE1b2 | drop the `CLOSED_SOURCES` check | C1, C3 |
| AE1b2 | let `MINT_CALLERS` or registered keys pass the closed-source check | C4 |
| AE1b2 | resolve the summary with `lookup(code)` | S1 |
| AE1b2 | seal `type(exc).__name__` or `str(exc)` in `safe_error_label` | S2 |
| AE1b2 | require an exact `str` code in `safe_reason_summary` | S1, F1 (Codex V1-2) |
| AE1b2 | read `_SPECS` instead of the snapshot in `catalog_spec` | S1 (Codex V1-3) |
| AE1b2 | hash only the function body in the closed-source key | R2 |
| AE1b3 | append `record.context.object_ref` to the coded text | F1 (Codex V1-1) |
| AE1b3 | make `safe_text_of` read any exception's `_safe_text` | F10 |
| AE1b2 | compare summaries against constants from all of `src/` instead of `reasons/` plus a planted match | R1 |
| AE1b3 | make `_render_declared` read `str(exc)` | F2 |
| AE1b3 | swap the coded and declared helpers | F3 |
| AE1b3 | call `capture_failure(exc)` in `_render_coded` | F7 |
| AE1b3 | keep the `SafeText` object in `args` | E1 |
| AE1b3 | restore the copied namespace and code in `UnknownReasonError` | A4 |

## Failure modes

| Failure | Detection | Response |
|---|---|---|
| A new reason is declared with a built summary | R1 sentry | write the summary as a literal |
| A summary longer than 512 characters or with a control character | R1 sentry | shorten it; at run time the code prints its label only |
| A third function wants `from_closed_source` | C5 pin and R2 ratchet | owner decision, then a new key and row |
| A caller captures a failure with a context decoded from a payload | F1: the renderer never reads the context | none needed |
| A reason is declared after import | `catalog_spec` does not hold it; S1 | declare it in a catalog module |
| A closed source runs under a tool that swaps code objects | refused at run time; text falls to the label | keep the pragma; AE1b2 checks the exclusion in one mutation run |
| A `DecoyError` subclass has a custom `__reduce__` | E1: the stored text is lost across a pool worker; label | AE1c lists these classes and carries the text in each `__reduce__` |
| A CLI-defined error reaches `render_failure` | F10: `Exception` | the CLI calls `message_of` first (section 5) |
| A `DecoyError` subclass does not call `super().__init__` | `safe_text_of` gives `None`; label | AE1c converts the class when it migrates its raises |

## Pre-mortem

Assume the slices shipped and a value still reached `SafeText`. Likely causes and what stops each:

| Failure | Stopped by |
|---|---|
| A builder calls `from_closed_source` from a helper next to the renderer | the run-time gate refuses it; R2 flags it before review |
| A closed source gains a `text` parameter "for reuse" | the body hash changes, so the ratchet needs an owner row; C2 to C4 pin the signatures |
| A reason is registered at run time with a value in its summary | the snapshot is taken once at import and `safe_reason_summary` reads nothing else; S1 |
| A ref carries a cell value that looks like an identifier | refs are not printed; F1 decoded-ref case |
| Coded errors render as bare labels in the shipped bundle | S1 and F1 assert the exact summary under strict and in production mode; AC0 repeats the check on the installed wheel |
| `DecoyError.__init__` breaks an exception with an odd constructor | E1 and the full suite on the AE1b3 head |

## Placement and size

| File | Directory | Layout line | Sits beside | Lines |
|---|---|---|---|---|
| `_closed.py` (new) | `src/decoy_engine/_safe_text/` (5 modules, 6 after) | `CODEMAP.md:28`, the provenance leaf | `_mint.py` | ~35 |
| `__init__.py` (edit) | `src/decoy_engine/_safe_text/` | same | | 283 to ~345 |
| `_closed_text.py`, `_render.py` (new) | `src/decoy_engine/safe_output/` (6 modules, 8 after; limit 25) | `CODEMAP.md:286`, "Safe output boundary": `safe_output/_<output concern>.py` | `_exception.py` | ~50, ~90 |
| `_registry.py`, `__init__.py` (edit) | `src/decoy_engine/reasons/` | the reason registry, no new file | | `_registry.py` 234 to ~250 |
| `_error_base.py` (edit) | `src/decoy_engine/` | root private module, no new file | | 48 to ~75 |
| unit tests | `tests/unit/`, `tests/unit/safe_output/` | `CODEMAP.md:286`, tests column | `test_safe_text_mint.py` | see slices |
| three sentries (one in AE1b1), two baselines | `tests/sentry/safe_output/`, `tests/sentry/baselines/` | `CODEMAP.md:187` | `test_safe_text_literals.py` | see slices |

No module passes 600 lines and no size ceiling moves. Public names added: ten on the
`safe_output` facade (listed under "Exports"), none on the engine root.

## Slices

Three slices, in order. Each is about one builder day.

| Slice | Content | Needs | Tier | Size |
|---|---|---|---|---|
| AE1b1 | leaf: `texts` and `counts` slots, `SafeCount`, `clipped`; `test_mint_callers.py`. Tests T1 to T6, G | nothing; can start now | R2 | ~70 src, ~260 test |
| AE1b2 | `_safe_text/_closed.py`, `from_closed_source`, the catalog snapshot in `reasons/_registry.py`, `safe_output/_closed_text.py` (two functions), the two sentries with baselines and registry rows, facade exports except the renderer. Tests C1 to C6, S1, S2, R1, R2 | AE1b1; the owner decision on `CLOSED_SOURCES` | R2 | ~120 src, ~300 test |
| AE1b3 | `DecoyError.__init__`, `safe_text_of`, `_render.py`, the two producer fixes, renderer exports. Tests F1 to F10, E1, A4, A5, H, K and the rev 2 seeds | AE1b2 | R2 | ~130 src, ~360 test |

AE1b1 and AE1b2 add names only and change no existing text, so each may merge to main on its own.
AE1b3 keeps rule L18 of rev 2.1: it merges in one stack with AE1c2, and no engine
release tag sits between it and AE1c2. AE1c1 is a dev tool with no change under `src/`
(`2026-12-06-f31-ae1c1-codemod.md` on `plan/f31-ae1c1-1206`), so it may merge to main on its own
before this stack; the stack then runs that plan's AT-6 again on its own head, the first tree
where `DecoyError` has an `__init__`. AC0's tag check uses the AE1b3 merge commit as "AE1b".

Test depth: T0 on the touched file's tests per edit, T1 impact-selected per commit, T2 at the gate
on the exact head. AE1b2 adds sentry baselines and registry rows, so it also runs the whole
`tests/sentry/` tree and `scripts/dev/ratchet_check.py`. AE1b3 changes the base of every engine
exception and its pickle form (a serialization trigger), so it runs the full suite against the
saved main baseline. Tests run on the test nodes, never on the devbox.

## What AC1 consumes

All from `decoy_engine.safe_output`, at the AC0 pin:

| Name | From | AC1 use |
|---|---|---|
| `SafeText.const`, `SafeText.literal_template` | AE1a1 (exported in AE1b2) | fixed messages and templates |
| `texts=` slot | AE1b1 | typed composition and joins of existing `SafeText` |
| `SafeCount.item_count`, `counts=` slot | AE1b1 | counts in the pre-run gate summary; the caller is a registered CLI key |
| `SafeText.clipped(500)` | AE1b1 | the one 500-character cap in the CLI `render` |
| `SafeName.identifier`, `SafePath.local_display`, `register_mint_callers`, `WITHHELD` | AE1a2 (exported in AE1b2) | name and path slots; the CLI registrar |
| `safe_reason_summary(namespace, code)` | AE1b2 | the blocked-run branch; `None` selects the CLI's local fallback |
| `safe_error_label(exc)` | AE1b2 | `label_of` for a non-CLI exception; the notify summary |
| `render_failure(exc)`, `safe_text_of(exc)` | AE1b3 | every message that quoted `str(exc)` of an engine error. `safe_text_of` reads engine errors only |
| nothing from the engine | AC1 itself | CLI-defined errors: `message_of(exc)` returns the `SafeText` the CLI class stored and `label_of(exc)` its `safe_label()`, both before any engine call (section 5) |
| `strict_checks()`, `strict_checks_enabled()` | AC0 (not in this amendment) | the CLI strict fixture |

AC0 guarantee 2 said it would add the two typed operations "if no AE slice does". AE1b2 now does,
so AC0 only checks them on the wheel.

One case is added to AC1 for V1-1, in `tests/unit/run/test_fail_safe_text.py` (AC1 AT-2). It
builds each of the five CLI classes through its real producer, not with a made-up message
(Codex V1-5), and drives it through `fail()`:

| Class | Built through | Must still show |
|---|---|---|
| `AtomicWriteError` | its code and errno, with the text from `describe()` | the description for that code |
| `ResourceError` | `where` and a code | the place and the code |
| `ConfigFileError` | `ConfigFileError.from_problems()` | the first problem and the count of the rest |
| `PreRunCheckError` | `PreRunCheckError.from_result()` | the gate summary; exit metadata unchanged |
| `LayoutError` | its descriptor | the `<code>: <message>` prefix, once |

For each row the case asserts the exact human line, the exact JSON `error` and the notify label.
The expected strings are today's output on CLI main wherever that output holds no value; AC1 fixes
them in its own plan, which owns those texts. The producers and their text are as the Codex review
read them at CLI `a31d7e0b`; this doc did not re-read the CLI. Two mutations must each fail on their
own: make `message_of` call `render_failure` first, and make `label_of` call `safe_error_label`
first.

The AC1 text "the registry summary and refs for a coded error" changes to "the registry summary
for a coded error". The refs stay in the JSON reason payload, as today.

## Docs and changelog

- `CHANGELOG.md:10`, under Unreleased, one entry per slice. AE1b1 and AE1b2: "Added", internal
  names on `decoy_engine.safe_output`, no behavior change. AE1b3: "Added" for `render_failure`
  and `safe_text_of`; "Changed" for the `UnknownReasonError` text. No "Breaking for consumers"
  line: `str(exc)`, `args` and every reason code stay the same.
- `docs/compatibility-contract.md`, beside the locator entry at `:1696`: the facade names, each
  marked internal until 1.0, and the rule that only the two closed sources may call
  `from_closed_source`.
- `docs/frozen-surfaces.md`: no row. Nothing here is frozen.
- `CODEMAP.md:28` (the leaf row) and `:286` (the safe output row): add the new modules and the
  two new sentries.
- The plan on main is behind `origin/plan/f31-audit`. Merging that branch's plan doc is a
  separate docs commit, not part of these slices.

## Unverified

- This was a source review. No test or mutation in this doc has run.
- No new online search was run (see "Established solutions").
- Whether `ratchet_check.py` asks for an approval row for the first keys of a new baseline was
  not run. AE1b2 runs it first.
- The `# pragma: no mutate block` exclusion is read from the rev 2.1 note, not from a run. No
  function on main carries it yet.
- The body-hash key form for `closed-sources.json` is new to this repo. If the ratchet's key
  rules refuse it, AE1b2 keeps plain keys and adds a hash check in the sentry itself.
- That every catalog module is imported by `reasons/__init__.py` before the snapshot is taken was
  read from the import list, not run. If one loads later, its reasons render as labels and S1 on
  a code from that module goes red.
- `ast.unparse` giving the same text for the two closed sources on 3.10, 3.11 and 3.12 was not
  run. R2 checks it on all three.
- The counts (1,600 declarations, 40 files, longest summary 282) are AST
  reads at `74786bb5d`, not a run of the registry.

## V2-LOG

- Reference ids in failure text. They need a ref type that records its producer and survives
  `capture_failure`, so a ref decoded from a payload is told apart from one the engine set. Until
  then they are not printed.
- Summaries sealed where they are declared, so the renderer would hold no conversion at all
  (option A). Revisit if the catalog files are ever rewritten by a codemod for another reason.
- D5: the `SafeCount` gate checks the caller, not the value. A listed CLI function could pass a
  number read from data. The AC3 tagger over listed functions is the place to check it. Not
  designed here.
- L2: the ids E1, F and H here reuse letters from rev 2. Rename them if it is cheap when the
  plan docs are merged.
- The full list of `DecoyError` classes with a custom `__reduce__` (D4) goes to AE1c.
- A `getattr(SafeText, "from_closed_source")` by string is not seen by the sentry. The run-time
  gate still refuses it.

## Builder brief additions

- Rulebooks: the ones on the "Rules consulted" line, plus workspace-and-vcs.
- Commit subject in Conventional Commits form, 72 characters max, final line `cam`, no body
  unless it explains why.
- Never grow `MINT_CALLERS`, `CLOSED_SOURCES` or a baseline to pass. Never write an
  `approved_growth` row. Stop and report the keys.
- Name the defect class of each review finding, and stop if the same class comes back a third
  time.
- AE1b3 starts from `origin/feat/f31-ae1-render` (`35bf22559`) for `_render.py` and
  `test_render.py` only. Its registry, resolver and scope files are not carried.
