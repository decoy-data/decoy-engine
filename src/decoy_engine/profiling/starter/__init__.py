"""decoy_engine.profiling.starter - rule modules of the starter config.

`profiling/` holds its direct-module cap, so new rules that decide a starter column live here.
`_starter_config` calls them and builds the suggestion; nothing outside `profiling` reaches into
a rule module. `_keys` decides shared keys, `_fit` says what a rule changes about a column's
schema, `_notes` words every note.
"""

from decoy_engine.profiling.starter._fit import Fit, column_fit
from decoy_engine.profiling.starter._keys import (
    KeyRules,
    Own,
    SharedKey,
    formats_allowed,
    join_claim,
    key_rules,
    reserved_renames,
)
from decoy_engine.profiling.starter._notes import (
    CLOUD_LEAD,
    DATE_NO_FORMAT_LEAD,
    KEY_LEAD,
    NOTE_LEGEND,
    ColumnNote,
    NoteFacts,
    NoteKind,
    NotePart,
    cloud_note,
    column_note,
    long_note,
    note_legend,
    one_line,
    rejected,
    with_join_claim,
)

__all__ = [
    "CLOUD_LEAD",
    "DATE_NO_FORMAT_LEAD",
    "KEY_LEAD",
    "NOTE_LEGEND",
    "ColumnNote",
    "Fit",
    "KeyRules",
    "NoteFacts",
    "NoteKind",
    "NotePart",
    "Own",
    "SharedKey",
    "cloud_note",
    "column_fit",
    "column_note",
    "formats_allowed",
    "join_claim",
    "key_rules",
    "long_note",
    "note_legend",
    "one_line",
    "rejected",
    "reserved_renames",
    "with_join_claim",
]
