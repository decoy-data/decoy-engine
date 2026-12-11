"""Put every py-spy raw sample into one named bucket (first matching rule wins) and print
seconds and percent. Rules read the full stack text, so Python frames and native frames both match.

    python prof_buckets.py prof.raw --rate 50 [--other N]
"""
from __future__ import annotations

import argparse
import collections
import re

RULES = [
    ("post-mask key check: baseline (source) scan, duckdb", r"_Run\._baseline"),
    ("post-mask key check: output scan, duckdb", r"post_scan"),
    ("isolated worker process (separate Python)", r"_isolated_worker"),
    ("evidence manifest: hash the outputs", r"build_manifest"),
    ("publish: measure the staged outputs", r"publish_unit|measure_members|DeliveryStage"),
    ("Parquet write (final outputs)", r"write_outputs|ParquetWriter|FileWriterImpl::WriteTable"),
    ("FK remap: resolve_fk_node", r"_resolve_fk_node"),
    ("FK parent map build", r"_parent_map"),
    ("date_shift (native kernel call + Python glue)", r"DateShiftStrategyHandler|date_shift_column"),
    ("faker (pool build + native sample + glue)", r"FakerStrategyHandler|PoolBuilder|faker_column"),
    ("redact", r"RedactHandler"),
    ("hash (native kernel call + glue)", r"HashStrategyHandler|hash_column"),
    ("pandas to Arrow (table_from_pandas, convert_column)", r"table_from_pandas|dataframe_to_arrays|convert_column|NdarrayToArrow|ConvertPySequence"),
    ("Arrow to pandas (to_pandas, block creator)", r"to_pandas|ConsolidatedBlockCreator|PandasWriter|ObjectWriter|table_to_dataframe|table_to_blocks"),
    ("Parquet read", r"read_table|read_parquet|ParquetReader|parquet::arrow::FileReader|_read_parquet|read_rows|load_source|_load_source"),
    ("dispatch glue inside the mask phase (pandas assign, take, free)", r"_dispatch_mask_node|WorkOrderRun|run_sequential|PandasExecutionAdapter"),
    ("CLI after-run work (render, library record, other)", r"_flow\.py|_render|library|cli/run"),
    ("interpreter start, imports, config compile", r"_find_and_load|import_module|<module>"),
]
ap = argparse.ArgumentParser()
ap.add_argument("raw")
ap.add_argument("--rate", type=float, default=50)
ap.add_argument("--other", type=int, default=0, help="print the top N leaf frames of unmatched samples")
a = ap.parse_args()
cnt: collections.Counter = collections.Counter()
other: collections.Counter = collections.Counter()
total = 0
for line in open(a.raw):
    stack, _, n = line.rstrip("\n").rpartition(" ")
    n = int(n)
    total += n
    for name, pat in RULES:
        if re.search(pat, stack):
            cnt[name] += n
            break
    else:
        cnt["other (no rule matched)"] += n
        other[";".join(stack.split(";")[-3:])[:200]] += n
print(f"total {total / a.rate:.1f} thread-seconds ({total} samples at {a.rate:g} Hz)")
for name, n in cnt.most_common():
    print(f"{n / a.rate:7.1f}s {100 * n / total:5.1f}%  {name}")
for k, n in other.most_common(a.other):
    print(f"   other {n / a.rate:6.1f}s {k}")
