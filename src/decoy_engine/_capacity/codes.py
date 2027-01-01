"""Which registered reason codes a capacity check reports as INSUFFICIENT, and which it does not."""

from __future__ import annotations

import types
from collections.abc import Mapping
from typing import Final

from decoy_engine import reasons

# The refusals a capacity check reports as an INSUFFICIENT verdict. One list so a caller does not
# keep its own copy that drifts when an engine route adds a refusal.
CAPACITY_REASON_CODES: frozenset[str] = frozenset(
    {
        reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED,
        reasons.runtime.GENERATION_BUDGET_EXCEEDED,
        reasons.runtime.NONFK_FULL_FRAME_CAPACITY_EXCEEDED,
        reasons.runtime.OUT_OF_CORE_INSUFFICIENT_MEMORY,
        reasons.runtime.OUT_OF_CORE_FANIN_EXCEEDS_BUDGET,
        reasons.runtime.OUT_OF_CORE_FAKER_POOL_BUDGET_EXCEEDED,
        reasons.runtime.OUT_OF_CORE_REORDER_BUDGET_TOO_SMALL,
        reasons.runtime.POOL_EXCEEDS_CACHE_BUDGET,
        reasons.decoy.ISOLATED_READBACK_CAPACITY_EXCEEDED,
        reasons.decoy.ISOLATED_WORKER_OUT_OF_MEMORY,
        reasons.decoy.PROCESS_OUT_OF_MEMORY,
    }
)

# The memory verdict of a linked job on the sequential route, defined once: the refusal code, the
# unverified-fit notice code, and the registered count keys both records carry, in display order.
# Producers (`execution`), the route table and the typed output renderer all read these.
SEQUENTIAL_FIT_REFUSED: Final = reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED
SEQUENTIAL_FIT_UNVERIFIED: Final = reasons.route.FK_SEQUENTIAL_FIT_UNVERIFIED
MEMORY_FIT_COUNT_KEYS: Final = ("lower_bound_bytes", "budget_bytes", "host_limit_bytes")

# The run's memory notice and its three counts, in display order.
MEMORY_NOTICE: Final = reasons.route.MEMORY_MAY_NOT_FIT
MEMORY_NOTICE_COUNT_KEYS: Final = ("need_bytes", "limit_bytes", "limit_is_container")

# Every other registered code whose name says memory, budget, capacity or OOM, with the reason it
# is not a capacity verdict. A test walks the registry so a new such code must land in one set.
_ROUTING = (
    "a routing refusal decided before any row is read; the fix is the job's shape, not memory"
)
_SETTING = "a rejected budget setting; the value is invalid, the machine is not too small"
_NOT_MEMORY = "a different resource or limit; more memory does not clear it"
_NOT_SET = "a required budget or location was not set; the machine is not too small"
_MALFORMED = "a malformed budget declaration; the setting is wrong, not the machine"
_SHADOW = "a shadow-run comparison finding, not a refusal that stops a job"
_DISK = "disk or quota, not memory"
_POOL_SHORT = "a uniqueness shortfall in the value pool, not memory"
_UNKNOWN = "the check could not read its input; no capacity verdict was reached"
_VALIDATOR_RUN = (
    "a validator's own run-time state ceiling, raised by the validation run; "
    "no capacity check produces it"
)
_KEY_CHECK_RUN = (
    "the key check's own memory cap, reached by the post-scan run; no capacity check produces it"
)
CAPACITY_EXCLUSIONS: Final[Mapping[str, str]] = types.MappingProxyType(
    {
        reasons.warning.MEMORY_NOT_MEASURED: "a notice beside a run; it refuses nothing",
        reasons.route.MEMORY_MAY_NOT_FIT: "a notice beside a run; it refuses nothing",
        reasons.runtime.ISOLATED_MEMORY_CAP_UNSUPPORTED: _NOT_MEMORY,
        reasons.runtime.FK_INPUT_EXCEEDS_MEMORY: _ROUTING,
        reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED: _ROUTING,
        reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED: _ROUTING,
        reasons.runtime.OUT_OF_CORE_BUDGET_INVALID: _SETTING,
        reasons.runtime.OUT_OF_CORE_FAKER_POOL_BUDGET_INVALID: _SETTING,
        reasons.runtime.OUT_OF_CORE_REORDER_DISK_BUDGET_INVALID: _SETTING,
        reasons.runtime.OUT_OF_CORE_REORDER_UNBUDGETED: _NOT_SET,
        reasons.runtime.OUT_OF_CORE_MEMORY_DETECTION_FAILED: _UNKNOWN,
        reasons.runtime.CAPACITY_SOURCE_UNPROFILABLE: _UNKNOWN,
        reasons.runtime.POOL_CAPACITY_UNVERIFIABLE_NO_PROFILE: _UNKNOWN,
        reasons.plan.POOL_CAPACITY_PRE_FLIGHT_UNIQUE: _POOL_SHORT,
        reasons.decoy.STORAGE_CAPACITY_EXHAUSTED: _DISK,
        reasons.runtime.SPOOL_DISK_FULL: _DISK,
        reasons.plan.DP_BUDGET_EXCEEDED: _NOT_MEMORY,
        reasons.plan.DP_BUDGET_DECLARATION_MALFORMED: _MALFORMED,
        reasons.plan.DP_SNAPSHOT_BUDGET_MALFORMED: _MALFORMED,
        reasons.quality.DP_BUDGET_INFEASIBLE: _NOT_MEMORY,
        reasons.quality.DP_BUDGET_CATEGORICAL_PAIR_UNSCHEDULED: _NOT_MEMORY,
        reasons.subset.SUBSET_BUDGET_EXCEEDED: _NOT_MEMORY,
        reasons.runtime.OUT_OF_CORE_TEMP_DISK_EXCEEDED: _DISK,
        reasons.runtime.OUT_OF_CORE_REORDER_DISK_BUDGET_TOO_SMALL: _DISK,
        reasons.runtime.OUT_OF_CORE_PREDICTED_SPILL_BYTES_INVALID: _SETTING,
        reasons.runtime.HOLD_BACK_SPILL_UNAVAILABLE: _NOT_SET,
        reasons.verification.CANARY_RESOURCE_LIMIT: _NOT_MEMORY,
        reasons.physical.RESOURCE_LIMIT_BREACH: _SHADOW,
        reasons.runtime.VALIDATOR_KEY_STATE_OVER_BUDGET: _VALIDATOR_RUN,
        reasons.post_scan.CHECK_OUT_OF_MEMORY: _KEY_CHECK_RUN,
    }
)
