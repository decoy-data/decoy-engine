"""Convert the standard Parquet input to CSV (with header), in chunks. Not timed."""
import sys
from pathlib import Path

import pyarrow.csv as pc
import pyarrow.parquet as pq

src, dst = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
dst.mkdir(parents=True, exist_ok=True)
for f in sorted(src.glob("*.parquet")):
    pf = pq.ParquetFile(f)
    with pc.CSVWriter(dst / f"{f.stem}.csv", pf.schema_arrow) as w:
        for batch in pf.iter_batches(batch_size=500_000):
            w.write_batch(batch)
print("ok")
