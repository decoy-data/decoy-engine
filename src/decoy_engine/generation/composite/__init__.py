"""engine-v2 S8 composite generators: shared-latent coherent multi-column output.

A composite draws multiple output columns from one shared latent so they stay
coherent ("Maria Chen" -> "maria.chen@..."; Chicago city -> an Illinois ZIP).

Public API (S8 spec API summary):

    from decoy_engine.generation.composite import (
        CompositeGenerator,
        CompositeAdapter,
        BundlePool,
        composite_name_email,
        composite_city_state_zip,
        CompositeError,
    )

Determinism is pool-routed (S5 machinery): composite_city_state_zip selects one
locality triple per row via derive_index; composite_name_email does ONE derive
per row, sub-byte-sliced into three coupled pool indices (S8 spec §4).

Spec: docs/v2/sprints/engine-v2/sprint-08-composite-generators.md in decoy-platform.
"""

from __future__ import annotations

from decoy_engine.generation.composite._address import (
    CompositeAddress,
    composite_address,
)
from decoy_engine.generation.composite._backend import COMPOSITE_BACKEND
from decoy_engine.generation.composite._bundle_pool import BundlePool
from decoy_engine.generation.composite._city_state_zip import (
    CompositeCityStateZip,
    composite_city_state_zip,
    load_locality_table,
)
from decoy_engine.generation.composite._custom import (
    CompositeCustom,
    composite_custom,
)
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.composite._factory import (
    COMPOSITES,
    OPTIONAL_FIELDS_KEY,
    CompositeDescriptor,
    CompositeFactory,
)
from decoy_engine.generation.composite._frames import frame_members
from decoy_engine.generation.composite._generator import (
    CompositeAdapter,
    CompositeGenerator,
    composite_capability,
)
from decoy_engine.generation.composite._kept import admitted_kept_roles
from decoy_engine.generation.composite._locality import (
    LOCALITY_FLOOR,
    Locality,
    build_locality,
    city_key,
    keep_declaration,
    keep_warning_counts,
    kept_roles,
    locality,
    state_aliases,
    state_code,
)
from decoy_engine.generation.composite._name_email import (
    CompositeNameEmail,
    composite_name_email,
)
from decoy_engine.generation.composite._person import (
    CompositePerson,
    composite_person,
)
from decoy_engine.generation.composite._provider import (
    CompositeProvider,
    composite_provider,
)
from decoy_engine.generation.composite._validate import (
    _COMPOSITE_OUTPUT_COLUMNS as COMPOSITE_OUTPUT_COLUMNS,
)
from decoy_engine.generation.composite._validate import composite_wiring_consistent

__all__ = [
    "COMPOSITES",
    "COMPOSITE_BACKEND",
    "COMPOSITE_OUTPUT_COLUMNS",
    "LOCALITY_FLOOR",
    "OPTIONAL_FIELDS_KEY",
    "BundlePool",
    "CompositeAdapter",
    "CompositeAddress",
    "CompositeCityStateZip",
    "CompositeCustom",
    "CompositeDescriptor",
    "CompositeError",
    "CompositeFactory",
    "CompositeGenerator",
    "CompositeNameEmail",
    "CompositePerson",
    "CompositeProvider",
    "Locality",
    "admitted_kept_roles",
    "build_locality",
    "city_key",
    "composite_address",
    "composite_capability",
    "composite_city_state_zip",
    "composite_custom",
    "composite_name_email",
    "composite_person",
    "composite_provider",
    "composite_wiring_consistent",
    "frame_members",
    "keep_declaration",
    "keep_warning_counts",
    "kept_roles",
    "load_locality_table",
    "locality",
    "state_aliases",
    "state_code",
]
