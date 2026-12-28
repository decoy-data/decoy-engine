Status: current

# File access policy

The engine reads and writes files named by a config or a caller: sources, snapshots, reference
tables, corpora, secrets, vaults, quarantine sidecars, target directories. This page is the
contract for an integrator (the platform, a service, a test harness) that must decide which of
those files an engine call may touch. Plan and build record:
[plan](https://github.com/decoy-data/decoy-engine/blob/main/docs/plans/2026-10-02-file-access-authz-engine-platform.md),
E1 build record (`docs/records/2026-10-07-file-access-e1-build.md`).

## The guarantee

With a policy passed in, every file the engine opens, stats, lists, creates, links, renames or
deletes on behalf of a caller or a config value goes through that one object, or through a
narrower capability the policy issued. There is no field list to keep complete: a field the
engine adds tomorrow still has to open its file through the policy, and the sentries
(`tests/sentry/test_file_access_boundary.py`) fail CI if it does not.

With no policy argument and no `forbid_ambient()`, behavior is unchanged from before the policy
existed: paths are relative to the CWD, symlinks are followed, error text and output names are the
same.

## Using it

```python
from decoy_engine import fileaccess, run_pipeline

fileaccess.forbid_ambient()          # once, at process startup, in every engine-importing process
result = run_pipeline(config, sources, engine_version=v, file_access=policy)
```

Every callable in `fileaccess.ENTRY_POINTS` takes a keyword-only `file_access=`. The call installs
that policy for its duration and keeps it on any iterator or object it returns, so a lazy chunk
iterator, a `LazySource`, a `ParquetTransactionalSink` or a `VaultWriter` is judged by the policy it
was created under, whatever is installed when it is used later. A nested engine call never downgrades
the installed policy, even by naming one: under an installed policy an explicit `file_access=` (or
`scope`/`capture` argument) is used only if it is that same object or the installed one is the ambient
CLI policy; any other raises `FileAccessUnavailable`. After `forbid_ambient()`, a call with no policy
raises `FileAccessUnavailable` instead of falling back to ambient access. Every such refusal is raised
with no cause or context. `forbid_ambient()` is one way for the process. So is the
first use of any non-ambient policy: from then on a context with no policy installed (a raw thread, a
callback) raises `FileAccessUnavailable` rather than reading through the ambient CLI policy. Work a
thread pool does for a call must be submitted with `fileaccess.run_in_context` or `map_in_context`.
`fileaccess.at_position("tables.orders.columns.zip")` names the config position that the reads in a
block belong to; the engine sets it where it walks a config, and a host that validates one column at
a time can wrap its call so a denial names the field.

## Requests and capabilities

A policy decides `FileRequest(role, access, locator, field_key)`:

- `role` says what the file is for (`SOURCE`, `REFERENCE`, `CORPUS`, `SNAPSHOT`, `LOOKUP`, `SECRET`, `VAULT`,
  `CONFIG`, `QUARANTINE_OUTPUT`, `TARGET_OUTPUT`, and the directory roles `CUSTOM_PROVIDER_ROOT`,
  `MODEL_PACK_ROOT` and `DISGUISE_ROOT`).
- `locator` is the bare string from the config, scheme already stripped (`customer:` and `file:`).
- `field_key` is the config position, for example `sources.orders.path`. It is the only thing a
  denial names.

The policy answers with a capability, never a path: a `FileHandle` (an open, authorized regular
file), a `DirHandle` (an open directory; children open only beneath its own descriptor), or an
`OutputDir` whose `begin()` returns an `OutputTxn`, an opaque stage that publishes once or aborts.
Libraries receive a capability's descriptor path or descriptor, and only inside the adapter modules
under `decoy_engine/fileaccess/adapters/`.

Shipped policies:

| Policy | Use |
|---|---|
| `LocalFileAccess` | Today's ambient CLI behavior. Never installed after `forbid_ambient()`. |
| `RootedFileAccess` | Deny by default. Each root is a directory descriptor opened once; a request is served only if its role and access match a root, and it is opened with `openat2(RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS | RESOLVE_NO_MAGICLINKS)`, so there is no check-then-open window and no symlink option. Linux 5.6 or later; elsewhere it refuses to construct. |
| `PreopenedFileAccess` | Serves only descriptors opened in advance, for a child process. |

A caller can implement the `FileAccess` protocol itself (the platform does, with ownership and role
rules) and reuse `RootedFileAccess.open_beneath` for the kernel part.

## Denials

One exception type, `FileAccessDenied`, with one message, `file access denied: <field key>`. It is
raised `from None`, carries no locator, path, basename, resolved value or file content, and the field
key is escaped and bounded to 256 characters. A missing file, a foreign file, an escape, a symlink, a
non-regular file and a refused role all produce the same message. A policy that says yes does not
turn a library failure into a denial: corrupt Parquet, malformed YAML or an undecodable text file on
an authorized strict handle raises `FileAccessReadError` (`file could not be read: <field key>`),
raised `from None` with no library text, so no third-party message names a path or a value. Memory
failures and `ENOSPC`/`EDQUOT`/`ENOMEM` keep their own class (an `OSError` is rebuilt without its
filename), so OOM classification and disk-quota handling still see them.
`fileaccess.scrub(exc)` turns any exception chain that holds a denial into a fresh one with nothing
attached, for use at a process or API boundary.

## What an error may and may not contain

Never: a file locator (the config value, an absolute path, a basename), the descriptor path a
library was handed (`/proc/self/fd/<n>`), the content of a file the policy denied, or secret
material. Allowed: text derived from the content of a file the principal was allowed to read (a
parse error quoting a cell, say). Cell values in logs are a separate program.

- Engine messages name a file by `display`, the encoded config position, wherever a strict policy
  is installed (`fileaccess.shown`). Under the ambient CLI policy `shown` returns the locator with
  its credentials replaced by `<redacted>` (`safe_output.scan_locator`, the one recognizer: userinfo,
  non-empty query and fragment, and an authority that is not a host). A secret that sits in the
  path of a configured locator, such as a capability URL (`https://files.example/s/<token>`), is
  not detectable as one and stays visible; the third-party form (`LocatorScan.published`) cuts
  such a value to its origin. Third-party text that names the file it was handed goes
  through `fileaccess.redact_locators`.
- A `file:` mask secret is a `FileRole.SECRET` read at `global_settings.mask_secret_ref` through
  `fileaccess.read_checked`: the owner-only check (`secret_file_permissions_unsafe`) runs on `fstat`
  of the policy-issued descriptor and the bytes come from that descriptor. The F13 admission boundary
  rebuilds every failure from a fixed code and raises it with cause and context cleared, so a decode
  error holding the file never rides along, even when the caller was already handling one. Under a
  strict policy exactly `FileAccessDenied`, `FileAccessUnavailable`, `MemoryError` and
  `ENOMEM`/`ENOSPC`/`EDQUOT` from that read keep their class, as fresh value-free instances; nothing
  else does, and no other secret provider can pass them. `env:` and `file:` secrets are never cached,
  so a secret admitted under one policy is never served to a run under another.
- Translating, typed, stored-error and fallback handlers re-raise what callers classify by
  type (`fileaccess.keeps_class`): the policy errors, memory failures and `ENOSPC`/`EDQUOT`.
- Scratch paths built from a table, column or edge name use opaque per-run ids. A shipped name
  (corpus, reference table) resolves only through its registry, before any file-system call.

### Traceback frame locals: what is covered now

The claim is exactly the secret-material census, and no broader. `scripts/secret_material_census.py`
derives it from the AST of `src/decoy_engine` (no hand-picked list); the committed result is
`tests/sentry/secret_material_census.json`, and `tests/sentry/test_secret_material_census.py`
re-derives it and fails on a binding the census lacks, a stale entry, or a verdict the code does
not bear out. The census lists, in any `decoy_engine` function (`def`, `async def`, nested
`def`, lambda closures):

- parameters whose name matches `key|secret|master|signing|password|token|seed|ikm|prk|okm|`
  `material|root` and whose annotation is `bytes`, `bytearray` or `memoryview` (or which are
  unannotated);
- locals with such a name bound to an environment read, a `FileRole.SECRET` read, the contents of
  an `OpaqueBox`, a package function annotated to return bytes, a bytes operation, a bytes class
  attribute, or a slice, sum or alias of tracked material;
- closure cells over those names; every environment read of a name holding KEY, SECRET or TOKEN
  (or a computed name); every call passing `FileRole.SECRET`; every `OpaqueBox` holding tracked
  material; and every class attribute with such a name and a bytes annotation.

Each entry has a verdict. Re-checked from the AST: `wiped` (the body is a `try` whose
`except BaseException:` deletes the name and re-raises; a closure cell is wiped by its enclosing
function and the nested function never escapes it), `boxed` (`decoy_engine._opaque.OpaqueBox`,
unboxed only in the consuming call), `unbound` (consumed inside an expression), `hidden` (a
`repr=False` field or a class `__repr__`, and no raising `__post_init__`: a dataclass that
validates a secret field uses `_opaque.validate_after_init`) and `contained` (run only under
the admission boundary `_call_closed`). Reviewed, with the reason in the census: `no-raise` and
`not-secret`. Runtime cells: `tests/fileaccess/test_secret_census_frames.py` calls every census
function that takes material with a canary key and bad inputs and walks every `decoy_engine`
frame on every chain link; `tests/fileaccess/test_secret_census_dedicated.py` covers the entries
a bad argument alone cannot make raise.

Not covered, and not claimed:

- paths, refs and configs held in entry frames (deferred to F31 by a maintainer decision);
- material under a name outside the pattern or without a bytes annotation (`Any`, a `str` that
  is not an environment read), including generic helpers that receive it under another name
  (`fileaccess.read_checked` clears its read buffer on failure by review, not by the census);
- frames outside `decoy_engine` (the standard library, `cryptography`, the native companion);
- values derived from material that are not bytes (an `int` seed from `int.from_bytes`);
- value-bearing data that is not key material (source cells, decrypted vault entries).

Until F31 revision 3 owns the general construction, leave locals capture off (see
`error-reporting-and-data-exposure.md`).

## What changes for the CLI

Exactly two behavior changes, both listed in the CHANGELOG:

1. A bare `joint_mask.reference` name must be one of the shipped tables. `customer:<path>` is the only
   path form. A bare name that is not shipped raises the same `FileNotFoundError` as before and never
   touches the file system.
2. Discovery SQL (`run_discovery_sql`) runs on a locked in-memory DuckDB connection with external
   access off, accepts exactly one `SELECT`, and reads only the tables it was given.

Everything else is preserved: output file names, accepted and rejected table names, publish and
failure semantics of the table sink, error text. The one exception is the engine log: with no `file`
in the logging config, no log file is written any more (project-layout E2).

## Routes a strict policy does not serve

- `run_pipeline_isolated` spawns a child interpreter, which inherits no policy, and which files the
  child's config-named reads open cannot be listed in advance. Under any policy but the ambient one it
  raises `FileAccessUnavailable` before any I/O if it would spawn a child or is given a `staging_dir`
  or `output_dir`; `isolate=False` without those runs in process under the policy.
- `run_fk_out_of_core(temp_dir=...)` with a caller-named scratch directory needs the ambient policy for
  the same reason. Without `temp_dir` the engine uses its own scratch space. The F06 typed staging copy
  of a declared source lives in that same engine-made root, under engine-generated names (`s0000`),
  and is read back only through a reader issued over that root.
- `LocalProtectedQuarantineSink(root)` (F06) opens files beneath a caller-named root directly, so it
  serves only the ambient policy: under any other its `capability` is unqualified
  (`arena_needs_ambient_policy`) and the run refuses with `protected_quarantine_unavailable` before
  reading a source. A strict-policy deployment supplies its own `ProtectedQuarantineSink`.
- `load_vault(path)`, `VaultWriter.write(path)` and `unmask_pipeline(vault_path=)` accept a path string
  only under the ambient policy; under any other, pass a `FileHandle` or `OutputDir`.
- The log file setting is ignored unless the ambient policy is installed.
- The Vault KV secret provider's TLS material (`VAULT_CACERT`, `VAULT_CLIENT_CERT`,
  `VAULT_CLIENT_KEY`) is a path the HTTP library opens from operator-set environment, outside the
  policy. It is a documented exception (`operator_environment` in
  `tests/sentry/file_access_modules.toml`, kept current by the boundary sentry), never a job-config
  value; it goes away when the adapter takes TLS material through policy handles.
- The probe-recovery step of routing (`resolve_probe_recovery`) runs the job in a child process; under
  a strict policy it answers "inconclusive" and routing falls back to the static estimate. The
  isolated and governor routes themselves fail closed with `FileAccessUnavailable`.

## Reading a stage: `open_subdir` and `entries`

A `StageDir` lists and descends without following a link. `entries()` returns the names in the
stage with each kind read from the entry itself (`is_file`, `is_dir`, `is_symlink`; the
`follow_symlinks` argument is ignored). `open_subdir(component)` opens one folder with
`O_DIRECTORY | O_NOFOLLOW` relative to the held descriptor and returns a read-only stage over it
(a link gives `ELOOP`, a file `ENOTDIR`, `..` a denial). That view reads and descends only:
`create_file`, `create_dir`, `remove`, `rename` and `local_stage_path` raise
`FileAccessUnavailable`. It owns its descriptor, and the owning stage closes it on publish, abort
or reclaim; after that every call on the stage or the view raises `FileAccessUnavailable`. All
three implementors (the strict and ambient output stages and `ScratchArena`) share one view and
one listing (`_durable._ReadOnlyStageDir`, `_durable.entries_at`); both helpers are registered
capability creators in `tests/sentry/file_access_modules.toml`.

## Reclaiming dead stages (F26)

`reclaim_stages(directory, *, apply, min_age_s=3600) -> ReclaimReport` judges the dead
`publication` stages directly in one directory. It serves the ambient policy only
(`FileAccessUnavailable` under any other) and returns an empty report on win32. This release
builds the preview, `apply=False`; `apply=True` raises `NotImplementedError` until the removal
arm lands.

Only an exact litter name is judged: `re.fullmatch` on `._decoy_publication_pending_<12 hex>` or
`._decoy_publication_reclaim_<12 hex>`. Every other entry (a bound unit, a lock file, another
stage label, a user file, a near-miss name) is never opened. For each exact name, in order:

1. `fstatat` without following: another uid is `foreign` and is never opened; anything but an
   owned directory of mode exactly `0700` is `unproven`;
2. open `O_NOFOLLOW` and match the inode of step 1;
3. prove the `.decoy-publication-stage` marker through the one reader (`_fdtree._prove_marker`):
   a no-follow `0600` regular file of the effective user, exact magic and token. A pending stage
   must carry its own name's token;
4. for a pending name, the age: now minus the newest `max(mtime, ctime)` over the whole tree,
   walked by descriptor (a subdirectory that cannot be opened counts with its own times). Under
   the grace it is `young`, whatever its marker says, since it may be a writer that has not
   locked yet or an engine that writes no marker. A reclaim name has no grace;
5. `flock(LOCK_EX|LOCK_NB)`: `BlockingIOError` is `live`, any other `OSError` is
   `lock_unavailable`;
6. after the lock, steps 1 to 4 again and the name still the locked inode, else `unproven`.

A fully proved entry is `eligible`. A pending stage with a missing or foreign marker is `kept`.
A reclaim name without a valid marker is `eligible` only when empty and `kept` otherwise: the
reclaim name authorizes nothing by itself. The preview creates, renames, removes and chmods
nothing, and the lock is released before the next entry.

`ReclaimReport` holds one count per `ReclaimOutcome` (`removed`, `eligible`, `live`, `young`,
`foreign`, `unproven`, `kept`, `lock_unavailable`, `failed`) and `scope_unavailable`, set when
the directory cannot be opened (its last component a link included) or listed. It holds no path,
name, token, errno or message, and no exception escapes the scope open.

### Sweeping scratch arenas (F26)

`sweep_scratch(*, apply) -> ReclaimReport` judges the scratch arenas directly in `scratch_root()`,
under the ambient policy only; on win32 the report is empty. The root is opened the way an arena's
base is opened, so a linked temp directory is followed. A root that cannot be opened or listed is
`scope_unavailable`; `ScratchRootUnusable` is not caught. Only an exact arena name (final or
reclaim) is judged, by the same steps as a stage: `fstatat` without following, open `O_NOFOLLOW`,
then `_judge_arena`. A valid marker and a free lock is `eligible`. A name with no valid marker is
`eligible` only when empty and `kept` otherwise. `young` is never reported: arenas have no grace.
`apply=False` changes nothing. `apply=True` removes each arena judged dead through the one apply
arm of `_scratch` (the owner's reclaim runs the same arm): prove the marker, clear the tree but
the marker, rename to the reclaim name, unlink the marker, `rmdir`, all under the judge's
exclusive lock. It is `removed`, or `failed` when any step raises; a kill at any step leaves
residue the next sweep finishes. An empty arena name with a free lock is removed by plain `rmdir`.
Every other verdict (`live`, `lock_unavailable`, `unproven`, `kept`) is counted and left as it was.

## Scratch at rest

Scratch is the engine's own temporary data: spill files, staged copies and key tables that live
only while a run or a stage lasts. The file-access policy does not issue it. A strict policy that
names only the output directory still lets the engine make scratch, and does not see it.

### The one scratch root

`fileaccess.scratch_root()` is the one directory under which every engine scratch root is made.
The out-of-core disk cap measures the same directory, so the cap and the spill cannot disagree.

- The first non-empty variable in the order `TMPDIR`, `TEMP`, `TMP` is the choice. Lower ones are
  ignored, even when the first is the one that fails.
- The engine makes and removes a private probe directory there. If that fails, the run stops with
  `FileAccessUnavailable` and the reason `runtime.scratch_root_unusable`. The message names the
  variable and nothing else. The engine does not move to another temp directory.
- With none of the three set, the root is `tempfile.gettempdir()`.
- The disk cap is 0.9 of the free bytes at the root, read when an out-of-core run starts and again
  when a table's hold-back first spills. If the free space cannot be read, no cap is set. A hold-back spill that passes the cap stops with
  `runtime.hold_back_spill_unavailable`, which names `TMPDIR`. The hold-back counts the Arrow size
  of each chunk, so the files on disk can differ from the cap by the encoding.
- A caller-named directory moves only the scratch that the call hands to it. It needs the
  ambient policy (see "Routes a strict policy does not serve"). Per call:
  - `temp_dir` of the out-of-core route and of the declared-source copy: the stage arena is made
    under it, so the spill, the typed copy and the DuckDB blocks go there.
  - `staging_dir` of the isolated route: only the job directory (payload, staged sources and, with
    no `output_dir`, the staged output) goes there. The child's Parquet hold-back arena is opened
    without a parent, so it goes under the one scratch root (`TMPDIR`), whatever `staging_dir`
    says.
  - `spill_dir` of the profiling scan: its DuckDB spill directory goes there.
  - Every other producer in the table has no such argument and uses the one scratch root.
  A caller who needs all scratch on one disk must also put the chosen scratch root (`TMPDIR`,
  `TEMP`, `TMP` or the system default) on that disk.

A stage opens one arena under the root with `fileaccess.stage_scratch()` and hands private child
directories to its producers. A killed run leaves one arena, and `sweep_scratch` can prove and
remove it (see the limits below). The hold-back spill of a Parquet sink is such a child: it is engine scratch under the
root, not a stage that the policy issued beside the output. `_decoy_stage_` is not scratch. It is
the publication stage that holds the fixed-width output while it is written. Its reclaim stays
with roadmap row 74b.

### What protects scratch at rest

- POSIX: every scratch directory is 0700. The files the engine writes itself are 0600, created
  with that mode, not narrowed after the fact. A file that DuckDB writes (its `duckdb_temp_*`
  blocks) takes DuckDB's mode, and the 0700 directory around it is the control.
- Windows: the arena is not available. The post-scan check, the post-mask checks and the subset
  stage ask for an owner-only protected directory (owner-only DACL, which also lets the system
  account in). It carries the work that needs no arena, such as frame-only checks and an
  all-resident subset. Any step there that needs an arena operation refuses with
  `FileAccessUnavailable`. The out-of-core route, the declared-source copy and the hold-back spill
  call `stage_scratch` without that stand-in and refuse at the start. The profiling scan and the
  isolated route use a protected directory directly. The profiling scan still needs the
  out-of-core DuckDB helper, which uses the arena, and the isolated route refuses when it needs a
  memory cap, because the resource limit is missing on Windows. An isolated job with no cap also
  cannot return a completed result there, because the worker's peak memory read fails.
- Scratch is not encrypted. Anyone who can read the disk below the file system, or the same
  user, can read it while it exists. Full-disk encryption is the user's control.
- Scratch is removed when its stage ends. Removal can fail with an `OSError`, and then the arena
  stays on disk with the disposition `RETAINED`, for the next sweep. After a kill, `sweep_scratch` removes a dead arena that
  sits directly under the scratch root, on POSIX. It does not see the job directories of the
  profiling scan and the isolated route (`decoy-scan-integrity-*`, `decoy-isolated-run-*`), an
  arena under a caller-named parent, or anything on Windows. Those stay on disk until someone
  removes them, under the protections above.
- The same user and root are not defended against. V1 covers accidental leaks to another user,
  not a hostile process running as the same user.

### Scratch by producer

Every module other than the two defining modules (`fileaccess/_scratch.py` and
`fileaccess/_protected_dir.py`, which implement the arena itself) that opens or names a scratch
arena through `stage_scratch`, `lazy_stage_scratch`, `ScratchArena`, `protected_scratch_dir` or
`allocate_protected_dir` has one row.
`tests/sentry/scratch/test_scratch_at_rest_doc.py` fails when such a module has no row here.
A module that only receives an arena as an argument, and never names these, writes under that
arena's protection and is not listed. The Arrow adapter (`fileaccess/adapters/arrow.py`), which
writes a file into the arena that `execution/out_of_core/_stage.py` hands it, is such a case.

| Module | Made by | What it holds | File protection |
|---|---|---|---|
| `execution/out_of_core/_runner.py` | `stage_scratch(under=temp_dir)` | The out-of-core route: relation and join files, the masked key copy, DuckDB spill. | 0600 for engine-written files, DuckDB's mode for its own blocks, in 0700 directories. |
| `declared_casting/_stream.py` | `stage_scratch(under=temp_dir)` | The typed copy of each declared source. It hands the arena on to the out-of-core route. | 0600 files in 0700 directories. |
| `execution/pipeline/_subset_stage.py` | `stage_scratch(win32_stand_in=True)` | The typed copy of the source tables the subset stage reads again. | 0600 files in 0700 directories. Owner-only DACL on Windows. |
| `execution/pipeline/post_scan/_gate.py` | `stage_scratch(win32_stand_in=True)` | The key and cast columns of each declared key table, as the route read them (source values, before masking), and a private directory per producer. | 0600 files in 0700 directories. Owner-only DACL on Windows. |
| `verification/postmask/runner.py` | `stage_scratch(win32_stand_in=True)` | The post-mask column check and its key tables. DuckDB spill only. | DuckDB's mode, in 0700 directories. Owner-only DACL on Windows. |
| `verification/postmask/fk_preservation.py` | `stage_scratch(win32_stand_in=True)` | The key tables of the foreign-key check. DuckDB spill only. | DuckDB's mode, in 0700 directories. Owner-only DACL on Windows. |
| `execution/_transactional_sink.py` | `lazy_stage_scratch` | The schema hold-back of a Parquet sink, as Arrow IPC files in `hold-<id>` children, on the first spill only. The isolated child's staging sink reuses this writer. | 0600 files in 0700 directories. |
| `execution/_pipeline_auto_chunk.py` | `lazy_stage_scratch` | The same hold-back for the no-sink collector, on the first spill only. | 0600 files in 0700 directories. |
| `profiling/_scan_integrity.py` | `protected_scratch_dir` (4c slice S2a-1c-iii moves it to a stage) | DuckDB spill of the declared-relationship scan. It goes under `spill_dir` when the caller names one. | DuckDB's mode, in a 0700 directory. Owner-only DACL on Windows. |
| `execution/_isolated_run.py` | `allocate_protected_dir` (4c slice S3a moves it) | The isolated route's job directory: the payload and the staged sources, and the staged output when the call has no `output_dir`. With an `output_dir` the child writes to the publication stage beside it, which is not scratch. The job directory goes under `staging_dir` when the caller names one. | The payload is 0600, in a 0700 directory. Owner-only DACL on Windows. |
| `execution/_chunked_output_sink.py` | takes the sink's arena (`open_spill_scratch`) | The hold-back spill: one `hold-<id>` child per spill, removed when the spill closes. Makes no arena. | 0600 Arrow IPC files in a 0700 child. |
| `execution/out_of_core/_scratch.py` | adopts a path as a non-owning `ScratchArena` | The helpers the out-of-core route uses under its arena: private files, private directories and the adopted arena a DuckDB connection spills into. Owns and removes nothing. | 0600 for files made here, 0700 for directories. |
| `execution/out_of_core/_duckdb.py` | takes an arena child | The DuckDB connection of the out-of-core route spills into it. | DuckDB's mode, in the 0700 child. |
| `execution/out_of_core/_stage.py` | takes an arena child | The masked key copy (`masked_keys.parquet`) of one table. | 0600 file in a 0700 child. |
| `execution/out_of_core/_emit.py` | takes an arena | The key copy and the relation files of a table with outgoing edges. Makes no arena. | 0600 files in 0700 children. |
| `execution/out_of_core/_rewrite_pass.py` | takes arena children | The joiners' edge directories and the relation files of one table. Makes no arena. | 0600 files and DuckDB's mode, in 0700 children. |

Scratch that is not yet under the one root, and that this page makes no at-rest claim for:

- The Postgres snapshot spill (`connectors/postgres_snapshot.py`, made in
  `connectors/_postgres_session.py`): a `spill-<id>` directory under the caller's
  `temp_directory`. The directory is a protected directory (0700 on POSIX). DuckDB's spill files
  in it take DuckDB's mode. The sentry does not scan it. 4c slice S3b moves it.
- The DuckDB `.tmp` default of a connection that names no `temp_directory`. 4c slice S3b.

## Operator requirements

`RootedFileAccess` needs `openat2` and a mounted `/proc` (a handle's library path is
`/proc/self/fd/<n>`). A process that builds a rooted policy should check both at startup and refuse to
start otherwise; there is no weaker fallback. The master key file, its directory and the database
file belong in the policy's deny set. Roots come from deploy configuration read at startup, never from
an API or a config.

## How the boundary is enforced

- `tests/sentry/test_file_access_boundary.py` scans every engine module with alias, re-export,
  `functools.partial`, `getattr`, `importlib` and `Path`-variable resolution. A sink call passes only
  as an adapter handing a library a capability's descriptor, a capability module using raw
  descriptor-relative primitives on a held descriptor, or one reviewed entry in
  `tests/sentry/file_access_registry.toml` that names the call site, how its path is built, an owner
  and a reason. Being inside `decoy_engine/fileaccess/` grants nothing.
- `tests/sentry/test_file_access_entry_points.py` fails on a public callable that can reach the policy
  without being in `ENTRY_POINTS`.
- `tests/fileaccess/` runs the current-main route corpus under `LocalFileAccess` and under a real
  `RootedFileAccess` and compares both to a golden record, and traces child interpreters with
  `strace -f` to show a denial makes no syscall naming the target.

## Notes kept from closed plans

- Any non-empty query or fragment in a configured locator is redacted and refused at plan time, including harmless ones such as `s3://b/k.parquet?versionId=3` (decided 2026-11-25). The recognizer cannot tell a version id from a token; pass the version through config instead. A userinfo without `:` is kept for `abfs`, `abfss`, `wasb`, `wasbs` (container name) and `sftp` (account name); every other scheme redacts the whole userinfo.
