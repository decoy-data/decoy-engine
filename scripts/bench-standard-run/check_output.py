"""Correctness check for one standard-run output. Returns a list of problems (empty = pass).

Checks, none of them timed:
  1. Output row counts equal input row counts, table by table, and row order is kept.
  2. Foreign keys still join: every masked orders.customer_id is a masked customers.customer_id
     and equals the mask of the same original key; the same for order_items.order_id.
  3. No original email appears in any output email or notes column (all 1M, not a sample).
     Names: a masked (first, last) pair equals the original pair in under 0.1% of rows
     (random fake names can coincide with real ones; a masking failure would be near 100%).
  4. Free text is redacted, phones and addresses changed, dates shifted, status codes and
     amounts passed through unchanged.
"""

from __future__ import annotations

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

NAME_COINCIDENCE_MAX = 0.001


def _col(path, name: str, table: str) -> pa.ChunkedArray:
    return pq.read_table(path / f"{table}.parquet", columns=[name]).column(0)


def _changed_fraction(a: pa.ChunkedArray, b: pa.ChunkedArray) -> float:
    return 1.0 - pc.sum(pc.equal(a, b).cast(pa.int64())).as_py() / len(a)


def check(inp, out, manifest) -> list[str]:
    problems: list[str] = []
    for table, rows in manifest["rows"].items():
        n_out = pq.ParquetFile(out / f"{table}.parquet").metadata.num_rows
        if n_out != rows:
            problems.append(f"{table}: rows {n_out} != input {rows}")
    if problems:
        return problems

    def pair(table: str, name: str) -> tuple[pa.ChunkedArray, pa.ChunkedArray]:
        return _col(inp, name, table), _col(out, name, table)

    # row order kept: passthrough status columns line up row by row
    for table, name in (("customers", "status"), ("orders", "status"), ("order_items", "item_status")):
        a, b = pair(table, name)
        if not a.equals(b):
            problems.append(f"{table}.{name}: passthrough column changed or reordered")
    for table, name in (("orders", "total_amount"), ("order_items", "line_total")):
        a, b = pair(table, name)
        if not a.equals(b):
            problems.append(f"{table}.{name}: amount changed")

    # FKs: masked child key == masked parent key of the same original key
    c_in, c_out = pair("customers", "customer_id")
    o_in_fk, o_out_fk = pair("orders", "customer_id")
    o_in, o_out = pair("orders", "order_id")
    i_in_fk, i_out_fk = pair("order_items", "order_id")
    if pc.count_distinct(c_out).as_py() != len(c_out):
        problems.append("customers.customer_id: masked keys not unique")
    idx = pc.subtract(o_in_fk, 1)  # customers are numbered 1..N in order
    if not pc.take(c_out, idx).equals(o_out_fk):
        problems.append("orders.customer_id does not match the masked customers key")
    if not pc.all(pc.is_in(o_out_fk, value_set=c_out.combine_chunks())).as_py():
        problems.append("orders.customer_id has keys with no masked parent")
    idx = pc.subtract(i_in_fk, 1)
    if not pc.take(o_out, idx).equals(i_out_fk):
        problems.append("order_items.order_id does not match the masked orders key")
    if str(c_out.type) == str(c_in.type) and c_in.equals(c_out):
        problems.append("customers.customer_id not masked")

    # no original email anywhere in output email or notes
    e_in, e_out = pair("customers", "email")
    originals = e_in.combine_chunks()
    if pc.any(pc.is_in(e_out, value_set=originals)).as_py():
        problems.append("customers.email: an original email appears in the output")
    n_in, n_out = pair("customers", "notes")
    if pc.any(pc.match_substring(n_out, "@")).as_py() or pc.any(pc.is_in(n_out, value_set=n_in.combine_chunks())).as_py():
        problems.append("customers.notes: free text not redacted")
    for table in ("orders", "order_items"):
        a, b = pair(table, "notes")
        if _changed_fraction(a, b) < 0.999:
            problems.append(f"{table}.notes: free text not redacted")

    # names, phones, addresses
    f_in, f_out = pair("customers", "first_name")
    l_in, l_out = pair("customers", "last_name")
    same = pc.and_(pc.equal(f_in, f_out), pc.equal(l_in, l_out))
    frac = pc.sum(same.cast(pa.int64())).as_py() / len(f_in)
    if frac > NAME_COINCIDENCE_MAX:
        problems.append(f"customers names: {frac:.4%} of rows keep the original first and last name")
    for table, name in (("customers", "phone"), ("customers", "street_address"), ("orders", "shipping_street")):
        a, b = pair(table, name)
        if _changed_fraction(a, b) < 0.99:
            problems.append(f"{table}.{name}: too few values changed")
    for table, name in (("customers", "birth_date"), ("orders", "order_date"), ("order_items", "shipped_date")):
        a, b = pair(table, name)
        if _changed_fraction(a, b) < 0.9:
            problems.append(f"{table}.{name}: dates not shifted")
    return problems
