"""F22 output publication: the ``decoy-publication/v1`` descriptor and the publication types.

The descriptor codec (``_descriptor.py``), the request and receipt types and the typed errors
(``_types.py``), and the judge and bind under the destination lock (``_publish.py``:
``publish_unit``, ``publish_tables``). Vault ordering and the sink state table arrive in later
slices of the same package. Contract: ``docs/publication.md``.
"""

from decoy_engine.publication._current import (
    CurrentPointer,
    LocalPointerStore,
    PointerResult,
    PointerState,
    PointerStore,
    PointerUnreadable,
    read_value,
)
from decoy_engine.publication._descriptor import (
    ARTIFACT_FIELDS,
    DESCRIPTOR_NAME,
    MAX_DESCRIPTOR_BYTES,
    SCHEMA,
    Artifact,
    Descriptor,
    DescriptorVault,
    build_descriptor,
    compute_result_id,
    decode_descriptor,
    descriptor_digest,
    encode_descriptor,
)
from decoy_engine.publication._members import Member, measure_checkpoint
from decoy_engine.publication._publish import (
    check_request,
    failed_receipt,
    publish_tables,
    publish_unit,
)
from decoy_engine.publication._sink_state import (
    Act,
    Exit,
    SinkState,
    SinkStateMachine,
    recover,
)
from decoy_engine.publication._stage import DeliveryStage, StagedMember
from decoy_engine.publication._stage_outcome import DeliveryReceipt, StageDecision
from decoy_engine.publication._types import (
    MAX_COUNT,
    OPERATION_ID_PATTERN,
    UNIT_IMMUTABLE_DIRECTORY,
    ArtifactSummary,
    CommitReceipt,
    Outcome,
    PublicationFailed,
    PublicationRefused,
    PublicationRequest,
    VaultBinding,
    is_hex64,
    is_operation_id,
    raise_for_outcome,
)

__all__ = [
    "ARTIFACT_FIELDS",
    "DESCRIPTOR_NAME",
    "MAX_COUNT",
    "MAX_DESCRIPTOR_BYTES",
    "OPERATION_ID_PATTERN",
    "SCHEMA",
    "UNIT_IMMUTABLE_DIRECTORY",
    "Act",
    "Artifact",
    "ArtifactSummary",
    "CommitReceipt",
    "CurrentPointer",
    "DeliveryReceipt",
    "DeliveryStage",
    "Descriptor",
    "DescriptorVault",
    "Exit",
    "LocalPointerStore",
    "Member",
    "Outcome",
    "PointerResult",
    "PointerState",
    "PointerStore",
    "PointerUnreadable",
    "PublicationFailed",
    "PublicationRefused",
    "PublicationRequest",
    "SinkState",
    "SinkStateMachine",
    "StageDecision",
    "StagedMember",
    "VaultBinding",
    "build_descriptor",
    "check_request",
    "compute_result_id",
    "decode_descriptor",
    "descriptor_digest",
    "encode_descriptor",
    "failed_receipt",
    "is_hex64",
    "is_operation_id",
    "measure_checkpoint",
    "publish_tables",
    "publish_unit",
    "raise_for_outcome",
    "read_value",
    "recover",
]
