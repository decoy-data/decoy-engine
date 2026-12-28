"""The shipped reference tables: the one registry a bare table name must be in.

A bare `joint_mask.reference` name is a lookup key, never a path. Before this registry the
loader joined any bare name onto the data directory, so `../../x` or an absolute path read an
arbitrary Parquet file (`reference: ../../x`). A name outside the registry is now refused
without touching the filesystem; `customer:<locator>` is the only path form and always goes
through the file-access policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from decoy_engine._safe_text import SafeText

# Directory holding the shipped Parquet files (package data).
DATA_DIR = Path(__file__).parent / "data"


@dataclass(frozen=True)
class ShippedTable:
    # `SafeText`, so a refusal can list the names.
    label: Any
    # Checked against the file's `decoy_table_version` metadata; a mismatch warns.
    version: str
    # SHA-256 of the shipped file. A changed file needs a deliberate pin change.
    sha256: str
    # Offered to `joint_mask` out of the box.
    joint_mask: bool = True

    @property
    def name(self) -> str:
        return str(self.label)


SHIPPED_TABLES: dict[str, ShippedTable] = {
    t.name: t
    for t in (
        ShippedTable(
            SafeText.const("us_zip5_city_state"),
            "2.0",
            "35685c64cea895fa00c27d4242b41f116a6c81591dba5a62a910aca48a01c505",
        ),
        ShippedTable(
            SafeText.const("vehicle_make_model_year"),
            "1.0",
            "97b0ffdb97e33d9a317f6727a0bde6bf26283493219eee7d6622b7538d45f4bf",
        ),
        # 2020 Census population per 3-digit ZIP prefix, for the geo_generalize ZIP cascade
        # (45 CFR 164.514(b)(2)(i)(B)); not a joint_mask reference. Source and method:
        # scripts/reference_tables/build_us_zip3.py.
        ShippedTable(
            SafeText.const("us_zip3_population"),
            "2.0",
            "6a5f4a0b826ae206a174fb62ced0fc3d04cabe9f415285a25a222a53de943779",
            joint_mask=False,
        ),
        # FDA NDC Database (public domain), abbreviated seed set; operators swap in a full
        # export through the `customer:` prefix.
        ShippedTable(
            SafeText.const("ndc_labeler_drug_strength"),
            "1.0",
            "2859635650d87bdafbef2a6b478248ca8723a4138c24960bcbff1ba822a5e79b",
        ),
        # ISO 18245 merchant category codes, abbreviated seed set.
        ShippedTable(
            SafeText.const("mcc_category_description"),
            "1.0",
            "24a110a59f971ed9cc2f9771b38e63c5298b81e68f35f51a45dda23ee010e6d0",
        ),
    )
}

# The tables of `joint_mask`, as text for a message, by name.
JOINT_MASK_TABLE_NAMES = tuple(
    table.label for _, table in sorted(SHIPPED_TABLES.items()) if table.joint_mask
)
JOINT_MASK_TABLES: frozenset[str] = frozenset(map(str, JOINT_MASK_TABLE_NAMES))


def shipped_path(name: str) -> Path:
    """The package-data file of a registered shipped table. `name` must be in the registry."""
    return DATA_DIR / f"{SHIPPED_TABLES[name].name}.parquet"
