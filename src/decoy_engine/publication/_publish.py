"""``publish_unit``: judge and bind one ``immutable_directory/v1`` unit under the destination lock.

Pattern: Delta Lake idempotent transaction identifiers under an exclusive destination lock (Delta Lake protocol; PostgreSQL SyncDataDirectory). See: https://github.com/delta-io/delta/blob/master/PROTOCOL.md#transaction-identifiers.

One exclusive lock on the destination is held from reading what is there to binding (never an
``exists()`` check and then a write): the bound descriptor is read, this attempt's staged tables
are measured, the two are judged, and only a bind verdict writes the descriptor and renames the
stage. A retry is recognized by its measured ``result_id`` (Delta Lake records a transaction
identifier and treats a repeat as already committed; here equality of content decides and an
``operation_id`` alone never does). State found on disk is fsynced along its whole chain before
it is reported, as PostgreSQL's ``SyncDataDirectory`` does at startup (F22 rule D, D2).

Rule V (F22 5.5), write-ahead ordering as in PostgreSQL's WAL (the log record is durable before
the page it describes): a unit with a vault is bound only after its vault is durable, written by
``VaultWriter.publish`` or adopted by ``adopt_vault``, in this call, under the destination lock.
The bind takes the ``VaultCommit`` the vault module issues only after the vault's chain fsync, so
the order is structural. A republish needs the descriptor's vault digest on disk and this
writer's rows (D3); nothing is written then.

Once its arguments are accepted, every exit is a ``CommitReceipt`` (plan 4.1), except a
``MemoryError`` (Arrow's included), which is raised and never turned into a receipt because the
target may already exist, and two exits raised after the stage is aborted with nothing bound: a
``VaultError`` (``vault_commit_failed`` and the other codes of the vault module's vocabulary),
and a file-access error (``FileAccessDenied``) from the vault's ``OutputDir`` before anything is
linked; an argument error raises. Only a bind can
leave anything new at the destination, and every other exit aborts the stage. Receipts hold
closed tokens, digests, counts and errno names; an exception text is never read. Contract:
``docs/publication.md``.
"""

from __future__ import annotations

import errno
import functools
import hashlib
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine.fileaccess import (
    DIRECTORY_PUBLISH_LABELS,
    RESERVED_MEMBER_NAMES,
    CommitUncertain,
    Deferred,
    FileAccessDenied,
    LeafTooLarge,
    LockTimeout,
    LockUnavailable,
)
from decoy_engine.publication._descriptor import (
    DESCRIPTOR_NAME,
    MAX_DESCRIPTOR_BYTES,
    Descriptor,
    DescriptorVault,
    build_descriptor,
    decode_descriptor,
    descriptor_digest,
    encode_descriptor,
    meets_pipeline,
)
from decoy_engine.publication._members import (
    Member,
    check_member_paths,
    measure_members,
    stage_is_closed,
)
from decoy_engine.publication._types import (
    CommitReceipt,
    Outcome,
    PublicationRequest,
    lock_reason,
)
from decoy_engine.publication._vault_order import (
    FsyncFailed,
    VaultConflict,
    adopt_vault,
    read_vault_leaf,
    same_rows,
)
from decoy_engine.vault import VaultCommit, VaultError, VaultWriter

if TYPE_CHECKING:
    from decoy_engine.fileaccess import OutputDir, OutputTxn
    from decoy_engine.reasons import ReasonCode

__all__ = ["publish_tables", "publish_unit"]

_OCCUPIED = reasons.decoy.PUBLICATION_TARGET_OCCUPIED
_MISMATCH = reasons.decoy.PUBLICATION_VAULT_MISMATCH
_UNCERTAIN = reasons.decoy.PUBLICATION_COMMIT_UNCERTAIN


def _after_judge() -> None:
    """Test hook: runs under the lock after a bind verdict, before any bind I/O (plan 7.1)."""


@dataclass(frozen=True)
class _Stored:
    """What the destination holds: a valid descriptor, nothing, or something else."""

    state: Literal["empty", "descriptor", "occupied"]
    descriptor: Descriptor | None = None
    digest: str | None = None
    os_error: str | None = None


@dataclass(frozen=True)
class _Measured:
    descriptor: Descriptor
    data: bytes


def _errno_name(exc: OSError) -> str:
    return errno.errorcode.get(exc.errno or errno.EIO, "EIO")


def _receipt(
    request: PublicationRequest,
    outcome: Outcome,
    code: ReasonCode | None,
    *,
    descriptor: Descriptor | None = None,
    digest: str | None = None,
    visible: bool = False,
    durable: bool = False,
    os_error: str | None = None,
) -> CommitReceipt:
    vault = descriptor.vault if descriptor is not None else None
    return CommitReceipt(
        outcome=outcome,
        operation_id=request.operation_id,
        reason_code=None if code is None else str(code),
        result_id=descriptor.result_id if descriptor is not None else None,
        descriptor_digest=digest,
        vault_digest=vault.sha256 if vault is not None else None,
        artifacts=tuple(a.summary() for a in descriptor.artifacts) if descriptor else (),
        visible=visible,
        durable=durable,
        os_error=os_error,
    )


def failed_receipt(request: PublicationRequest, *, os_errno: int | None = None) -> CommitReceipt:
    """A `failed` receipt for a refusal before `publish_unit`: nothing was measured or bound."""
    name = None if os_errno is None else errno.errorcode.get(os_errno, "EIO")
    return _receipt(request, "failed", reasons.decoy.PUBLICATION_FAILED, os_error=name)


def _read_stored(out: OutputDir) -> _Stored:
    """The destination's state; anything unreadable or malformed is occupied, never adopted."""
    code: str | None = None
    data: bytes | None = None
    try:
        data = out.read_member(DESCRIPTOR_NAME, limit=MAX_DESCRIPTOR_BYTES)
        if data is None:
            return _Stored("empty" if out.is_empty_or_absent() else "occupied")
    except LeafTooLarge:
        return _Stored("occupied", os_error="EFBIG")
    except OSError as exc:  # a file at the leaf, a symlink, an unreadable member
        code = _errno_name(exc)
    except FileAccessDenied:  # the strict policies refuse an unopenable leaf this way
        return _Stored("occupied")
    if data is None:
        return _Stored("occupied", os_error=code)
    refused = False
    try:
        stored = decode_descriptor(data)
    except ValueError:  # descriptor_refused:<check>: a malformed record never drives a judge
        refused = True
    if refused:
        return _Stored("occupied")
    return _Stored("descriptor", stored, descriptor_digest(data))


def _measure(txn: OutputTxn, members: Sequence[Member], request: PublicationRequest) -> _Measured:
    artifacts = measure_members(txn, members)
    descriptor = build_descriptor(
        operation_id=request.operation_id,
        artifacts=artifacts,
        vault=None,
        pipeline_sha256=request.pipeline_sha256,
    )
    return _Measured(descriptor, encode_descriptor(descriptor))


_RESERVED_FOLDED = frozenset(n.casefold() for n in RESERVED_MEMBER_NAMES)


def check_request(request: PublicationRequest, tables: Sequence[str] = ()) -> list[str]:
    """Refuse a request or table list `publish_unit` and `publish_tables` would not take, before
    any I/O; return the table list."""
    if type(request) is not PublicationRequest:
        raise TypeError("request must be a PublicationRequest")
    if request.vault is not None and not isinstance(request.vault.writer, VaultWriter):
        raise TypeError("request.vault.writer must be a VaultWriter")
    names = list(tables)
    check_member_paths(names, "invalid tables")
    return names


def _require_parquet(names: Sequence[str]) -> None:
    """`tables` and `publish_tables` bind Parquet files, and a Parquet table records its footer
    row count, which the descriptor ties to the `.parquet` name (`has_row_count`)."""
    if not all(n.endswith(".parquet") for n in names):
        raise ValueError("invalid tables")


def _unit_members(
    request: PublicationRequest, tables: Sequence[str], members: Sequence[Member]
) -> list[Member]:
    """The one member list of a unit, from `tables` or from `members` (never both), checked as a
    whole before any lock or stage read."""
    listed_members = list(members)
    names = check_request(request, tables)
    _require_parquet(names)
    if names and listed_members:
        raise ValueError("pass tables or members, not both")
    if any(type(m) is not Member for m in listed_members):
        raise ValueError("invalid members")
    unit = listed_members or [Member(name, "table") for name in names]
    check_member_paths([m.path for m in unit], "invalid members")
    return unit


def _check_stage(out: OutputDir, txn: OutputTxn) -> None:
    """Refuse a stage that is not a publication directory of ``out``: any other label is
    published without the directory fsync chain, and another destination's stage would be bound
    outside the lock held here."""
    if txn.label not in DIRECTORY_PUBLISH_LABELS:
        raise ValueError("txn is not a publication directory stage")
    if txn.owner is not out:
        raise ValueError("txn belongs to another OutputDir")


def publish_unit(
    out: OutputDir,
    txn: OutputTxn,
    request: PublicationRequest,
    *,
    tables: Sequence[str] = (),
    members: Sequence[Member] = (),
) -> CommitReceipt:
    """Bind the staged unit in ``txn`` (a ``publication`` directory stage of ``out``) whose
    files are exactly ``members`` (or ``tables``, each a ``table`` member), or judge it against
    what the destination already holds. The stage is aborted on every exit but a bind."""
    try:
        _check_stage(out, txn)
        unit = _unit_members(request, tables, members)
        return _locked(out, txn, request, unit)
    finally:
        txn.abort()  # a no-op after publish


def _locked(
    out: OutputDir, txn: OutputTxn, request: PublicationRequest, members: list[Member]
) -> CommitReceipt:
    try:
        with out.lock(request.lock_timeout_s):
            return _judge_and_bind(out, txn, request, members)
    except LockTimeout as exc:
        return _receipt(request, "refused", lock_reason(exc), os_error=exc.errno_name)
    except LockUnavailable as exc:
        return _receipt(request, "refused", lock_reason(exc), os_error=exc.errno_name)


def _judge_and_bind(
    out: OutputDir, txn: OutputTxn, request: PublicationRequest, members: list[Member]
) -> CommitReceipt:
    stored = _read_stored(out)
    failure: str | None = None
    try:
        # A stage with any entry no member names is refused before the vault or the bind.
        new = (
            _measure(txn, members, request)
            if stage_is_closed(txn, [m.path for m in members])
            else None
        )
    except MemoryError:
        raise  # never a failed receipt: the target may already exist (memory_boundary decides)
    except (OSError, pa.ArrowException) as exc:  # unreadable or not a Parquet table
        failure = _errno_name(exc) if isinstance(exc, OSError) else None
    else:
        if new is not None:
            return _judge(out, txn, request, stored, new)
    return _receipt(request, "failed", reasons.decoy.PUBLICATION_FAILED, os_error=failure)


def _judge(
    out: OutputDir,
    txn: OutputTxn,
    request: PublicationRequest,
    stored: _Stored,
    new: _Measured,
) -> CommitReceipt:
    mine = new.descriptor
    if stored.state == "occupied":
        return _receipt(request, "refused", _OCCUPIED, descriptor=mine, os_error=stored.os_error)
    bound = stored.descriptor
    if bound is not None:
        if bound.result_id == mine.result_id:
            if not meets_pipeline(bound, request.pipeline_sha256):
                return _receipt(
                    request,
                    "operation_conflict",
                    reasons.decoy.PUBLICATION_OPERATION_CONFLICT,
                    descriptor=mine,
                )
            return _already(out, request, bound, stored.digest)
        if bound.operation_id == request.operation_id:
            return _receipt(
                request,
                "operation_conflict",
                reasons.decoy.PUBLICATION_OPERATION_CONFLICT,
                descriptor=mine,
            )
        return _receipt(request, "refused", _OCCUPIED, descriptor=mine)
    _after_judge()
    vault = _commit_vault(request, mine)
    if isinstance(vault, CommitReceipt):
        return vault
    return _bind(txn, request, new, vault)


def _commit_vault(
    request: PublicationRequest, mine: Descriptor
) -> VaultCommit | CommitReceipt | None:
    """Rule V steps 1 to 3 (5.5): this request's vault durable before anything is bound.

    Written, or on ``vault_exists`` adopted only when it holds this writer's rows (D1); other
    rows are a ``publication_vault_conflict`` refusal. Any other ``VaultError`` is raised as the
    vault module raised it: nothing is bound and a linked vault is kept for the retry to adopt."""
    binding = request.vault
    if binding is None:
        return None
    try:
        return binding.writer.publish(binding.out)
    except VaultError as exc:
        if exc.code != reasons.runtime.VAULT_EXISTS:
            raise
    adopted = adopt_vault(binding.out, binding.writer)
    if isinstance(adopted, VaultConflict):
        return _receipt(
            request, "refused", reasons.decoy.PUBLICATION_VAULT_CONFLICT, descriptor=mine
        )
    return adopted


def _already(
    out: OutputDir, request: PublicationRequest, bound: Descriptor, digest: str | None
) -> CommitReceipt:
    verdict = _check_vault(request, bound)  # D3, before D2: nothing is written either way
    if verdict == _MISMATCH:
        return _receipt(request, "refused", _MISMATCH, descriptor=bound)
    code = verdict
    if code is None:
        try:
            out.sync_chain()  # D2: the unit tree and its chain to the anchor, before the report
        except OSError as exc:
            code = _errno_name(exc)
    if code is not None:
        return _receipt(
            request,
            "commit_uncertain",
            _UNCERTAIN,
            descriptor=bound,
            digest=digest,
            visible=True,
            os_error=code,
        )
    return _receipt(
        request,
        "already_committed",
        None,
        descriptor=bound,
        digest=digest,
        visible=True,
        durable=True,
    )


def _check_vault(request: PublicationRequest, bound: Descriptor) -> str | None:
    """D3 (5.5): ``None`` when the bound unit's vault is this request's, ``_MISMATCH`` when it is
    not, or the errno name of a failed fsync (``commit_uncertain``).

    Presence must match both ways. The leaf is read by ``adopt_file``, which fsyncs it and
    its chain first; its size and SHA-256 must be the descriptor's, and its rows this writer's,
    since equal output can carry a different reverse map (V1-3). ``writer.publish`` is never
    called, so a retry makes no second vault."""
    binding, stored = request.vault, bound.vault
    if binding is None or stored is None:
        return None if binding is None and stored is None else _MISMATCH
    read = read_vault_leaf(binding.out, stored.size)
    if isinstance(read, FsyncFailed):
        return read.errno_name
    if not isinstance(read, bytes) or len(read) != stored.size:
        return _MISMATCH  # absent, over the bound size, or not an adoptable file
    if hashlib.sha256(read).hexdigest() != stored.sha256 or not same_rows(read, binding.writer):
        return _MISMATCH
    return None


def _bind(
    txn: OutputTxn, request: PublicationRequest, new: _Measured, vault: VaultCommit | None
) -> CommitReceipt:
    if (vault is None) != (request.vault is None):  # rule V: no vault request binds without one
        raise ValueError("a vault-bound unit needs its VaultCommit")
    if vault is not None:
        mine = build_descriptor(
            operation_id=request.operation_id,
            artifacts=new.descriptor.artifacts,
            vault=DescriptorVault(vault.sha256, vault.size, vault.entry_count),
            pipeline_sha256=request.pipeline_sha256,
        )
        new = _Measured(mine, encode_descriptor(mine))
    mine, digest = new.descriptor, descriptor_digest(new.data)
    code: str | None = None
    uncertain = False
    try:
        fd = txn.create_file(DESCRIPTOR_NAME)
        with os.fdopen(fd, "wb") as fh:
            fh.write(new.data)
        txn.publish()  # 5.1: stage fsync walk, rename, then the chain to the anchor
    except CommitUncertain as exc:
        code, uncertain = exc.errno_name, True
    except OSError as exc:
        code = _errno_name(exc)
    if uncertain:
        return _receipt(
            request,
            "commit_uncertain",
            reasons.decoy.PUBLICATION_COMMIT_UNCERTAIN,
            descriptor=mine,
            digest=digest,
            visible=True,
            os_error=code,
        )
    if code is not None:
        return _receipt(
            request, "failed", reasons.decoy.PUBLICATION_FAILED, descriptor=mine, os_error=code
        )
    return _receipt(
        request, "published", None, descriptor=mine, digest=digest, visible=True, durable=True
    )


def publish_tables(
    out: OutputDir,
    tables: Mapping[str, pa.Table],
    request: PublicationRequest,
    *,
    suffix: str = "",
    on_stage: Callable[[str], None] | None = None,
    slot: Deferred | None = None,
) -> CommitReceipt:
    """The resident entry: stage each table as Parquet into a ``publication`` stage of ``out``
    under its name plus ``suffix``, then ``publish_unit``. A staging failure aborts the stage.

    ``on_stage`` is called with the stage's local path once it exists. ``slot`` is the caller's
    reserved cleanup entry: it is bound to the stage once it exists and attempted again after the
    transaction exits without a bind, so the stage's owner confirms its removal (F29)."""
    from decoy_engine.fileaccess.adapters import arrow as arrow_adapter

    names = check_request(request, list(tables))
    # The caller's suffix can complete a reserved name from a harmless key, so the derived
    # components pass the same check, before any I/O. A table is staged flat.
    components = [f"{name}{suffix}" for name in names]
    check_request(request, components)
    _require_parquet(components)
    check_member_paths(components, "invalid tables", flat=True)
    failure: str | None = None
    try:
        txn = out.begin("dir", "exclusive", label="publication")
    except OSError as exc:
        failure = _errno_name(exc)
    else:
        try:
            with txn:  # aborts on every exit but a bind, also a fault before the first write
                if slot is not None:  # captured inside the scope: a fault here still aborts
                    stage = fileaccess.capture_publication_stage(txn)
                    slot.confirm = functools.partial(
                        fileaccess.discard_publication_stage, txn, stage, slot
                    )
                if on_stage is not None:
                    on_stage(txn.local_stage_path())
                try:
                    for name, component in zip(names, components, strict=True):
                        arrow_adapter.write_output_table(tables[name], txn, component)
                except OSError as exc:
                    failure = _errno_name(exc)
                else:
                    return publish_unit(out, txn, request, tables=components)
        finally:
            if slot is not None and slot.attempt() != fileaccess.OBSERVED_REMOVED:
                slot.attempt()  # one more try with the saved path; the ledger retries at close
    return _receipt(request, "failed", reasons.decoy.PUBLICATION_FAILED, os_error=failure)
