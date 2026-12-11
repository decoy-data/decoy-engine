"""Make one big customers table (no foreign keys) as Parquet. Uses gen_input's builders.

    python gen_customers.py --out DIR --rows 5000000
"""
import argparse
import json
from pathlib import Path

import gen_input as g
import pyarrow.parquet as pq

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True, type=Path)
ap.add_argument("--rows", type=int, required=True)
a = ap.parse_args()
a.out.mkdir(parents=True, exist_ok=True)
g.ROWS_SCALED["customers"] = a.rows
pools = g._pools(g.SEED)
g.write_table("customers", a.out, lambda r, s, n: g.customers(r, pools, s, n), g.SEED)
(a.out / "manifest.json").write_text(json.dumps({"rows": {"customers": a.rows}}))
print(pq.ParquetFile(a.out / "customers.parquet").metadata.num_rows)
