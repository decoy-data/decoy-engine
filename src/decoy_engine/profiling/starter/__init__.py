"""decoy_engine.profiling.starter - rule modules of the starter config.

`profiling/` holds its direct-module cap, so new rules that decide a starter column live here.
`_starter_config` calls them and builds the suggestion; nothing outside `profiling` reaches into
a rule module. `_keys` decides shared keys, `_fit` says what a rule changes about a column's
schema, `_text_reads` which source columns are read as text, `_notes` words every note.
"""

from decoy_engine.profiling.starter._fit import Fit, column_fit
from decoy_engine.profiling.starter._keys import (
    KeyRules,
    SharedKey,
    declared_key_namespaces,
    formats_allowed,
    join_claim,
    key_rules,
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
from decoy_engine.profiling.starter._text_reads import (
    TextRead,
    stored_numbers,
    text_read,
    whole_number_columns,
    write_text_reads,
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
    "SharedKey",
    "TextRead",
    "cloud_note",
    "column_fit",
    "column_note",
    "declared_key_namespaces",
    "formats_allowed",
    "join_claim",
    "key_rules",
    "long_note",
    "note_legend",
    "one_line",
    "rejected",
    "stored_numbers",
    "text_read",
    "whole_number_columns",
    "with_join_claim",
    "write_text_reads",
]
