"""Generate the standard-run input: 3 FK-linked tables, 10M rows, 12 columns each.

customers 1M, orders 3M, order_items 6M, written once as Parquet. Output is a pure
function of the seed and the Faker pool, so the same engine environment gives the same
bytes. Generation is not timed by the benchmark.

    python gen_input.py --out /path/to/input [--scale 1.0] [--seed 20261211]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from faker import Faker

SEED = 20261211
ROWS = {"customers": 1_000_000, "orders": 3_000_000, "order_items": 6_000_000}
CHUNK = 500_000
EPOCH_2015 = 16436  # days since 1970-01-01 for 2015-01-01
DOMAINS = ["example.com", "mail.example.org", "corp.example.net", "post.example.com"]
TEMPLATES = [
    "Customer asked about delivery window, call back before noon.",
    "Billing address changed after move, confirm with the account holder.",
    "Gift order, do not include the invoice in the box.",
    "Second contact attempt failed, left a voicemail.",
    "Wants an invoice copy sent by email each month.",
    "Package arrived damaged, replacement approved by support.",
    "Prefers evening calls, works night shifts.",
    "Large account, ask for the manager on any dispute.",
    "Payment declined once, retry worked on the second card.",
    "Asked to be removed from marketing mail.",
]
STATUS = {
    "customers": (["ACTIVE", "INACTIVE", "SUSPENDED", "PENDING"], [0.7, 0.2, 0.05, 0.05]),
    "orders": (
        ["NEW", "PAID", "SHIPPED", "DELIVERED", "CANCELLED", "RETURNED"],
        [0.05, 0.1, 0.15, 0.6, 0.07, 0.03],
    ),
    "order_items": (["OK", "BACKORDER", "REFUNDED", "SUBSTITUTED"], [0.9, 0.04, 0.03, 0.03]),
}


def _pools(seed: int) -> dict[str, list[str]]:
    fk = Faker("en_US")
    Faker.seed(seed)
    fk.seed_instance(seed)
    return {
        "first": sorted({fk.first_name() for _ in range(6000)})[:2500],
        "last": sorted({fk.last_name() for _ in range(9000)})[:3000],
        "street": [fk.street_address() for _ in range(4000)],
        "city": [fk.city() for _ in range(1500)],
        "state": [fk.state_abbr() for _ in range(50)],
        "product": [fk.catch_phrase() for _ in range(1200)],
    }


def _pick(pool: list[str], idx: np.ndarray) -> pa.Array:
    return pa.array(pool, pa.string()).take(pa.array(idx))


def _digits(rng: np.random.Generator, n: int, lo: int, hi: int, width: int) -> pa.Array:
    vals = pa.array(rng.integers(lo, hi, n, dtype=np.int64))
    return pc.utf8_lpad(pc.cast(vals, pa.string()), width, "0")


def _join(*parts: pa.Array | str) -> pa.Array:
    return pc.binary_join_element_wise(*parts, "")


def _money(rng: np.random.Generator, n: int, lo: float, hi: float) -> np.ndarray:
    return np.round(rng.uniform(lo, hi, n), 2)


def _dec_scaled(values: np.ndarray) -> pa.Array:
    """Money as decimal128(12, 2), built from integer cents so no float error survives."""
    cents = np.round(values * 100).astype(np.int64)
    wide = np.empty((len(cents), 2), dtype=np.int64)
    wide[:, 0] = cents
    wide[:, 1] = cents >> 63  # sign extension into the high 64 bits
    return pa.Array.from_buffers(pa.decimal128(12, 2), len(cents), [None, pa.py_buffer(wide)])


def _pii_notes(rng: np.random.Generator, n: int, extra: pa.Array | None = None) -> pa.Array:
    base = _pick(TEMPLATES, rng.integers(0, len(TEMPLATES), n))
    return base if extra is None else _join(base, " Contact: ", extra)


def customers(rng: np.random.Generator, pools: dict, start: int, n: int) -> pa.Table:
    ids = np.arange(start, start + n, dtype=np.int64)
    first = _pick(pools["first"], rng.integers(0, len(pools["first"]), n))
    last = _pick(pools["last"], rng.integers(0, len(pools["last"]), n))
    idstr = pc.cast(pa.array(ids), pa.string())
    email = pc.utf8_lower(
        _join(first, ".", last, idstr, "@", _pick(DOMAINS, rng.integers(0, len(DOMAINS), n)))
    )
    phone = _join("(", _digits(rng, n, 200, 990, 3), ") ", _digits(rng, n, 200, 990, 3), "-", _digits(rng, n, 0, 10000, 4))
    status, weights = STATUS["customers"]
    return pa.table(
        {
            "customer_id": pa.array(ids),
            "first_name": first,
            "last_name": last,
            "email": email,
            "phone": phone,
            "street_address": _pick(pools["street"], rng.integers(0, len(pools["street"]), n)),
            "city": _pick(pools["city"], rng.integers(0, len(pools["city"]), n)),
            "state": _pick(pools["state"], rng.integers(0, len(pools["state"]), n)),
            "zip": _digits(rng, n, 1000, 99950, 5),
            "birth_date": pa.array(rng.integers(-18000, 9000, n).astype(np.int32), pa.date32()),
            "status": _pick(status, rng.choice(len(status), n, p=weights)),
            "notes": _pii_notes(rng, n, email),
        }
    )


def orders(rng: np.random.Generator, pools: dict, start: int, n: int, n_customers: int) -> pa.Table:
    ids = np.arange(start, start + n, dtype=np.int64)
    odate = rng.integers(EPOCH_2015, EPOCH_2015 + 3650, n).astype(np.int32)
    ship = odate + rng.integers(0, 15, n).astype(np.int32)
    total = _money(rng, n, 5.0, 2500.0)
    status, weights = STATUS["orders"]
    return pa.table(
        {
            "order_id": pa.array(ids),
            "customer_id": pa.array(rng.integers(1, n_customers + 1, n, dtype=np.int64)),
            "order_date": pa.array(odate, pa.date32()),
            "ship_date": pa.array(ship, pa.date32()),
            "status": _pick(status, rng.choice(len(status), n, p=weights)),
            "total_amount": _dec_scaled(total),
            "tax_amount": _dec_scaled(np.round(total * 0.0825, 2)),
            "currency": _pick(["USD", "CAD", "EUR"], rng.choice(3, n, p=[0.8, 0.1, 0.1])),
            "shipping_street": _pick(pools["street"], rng.integers(0, len(pools["street"]), n)),
            "shipping_city": _pick(pools["city"], rng.integers(0, len(pools["city"]), n)),
            "shipping_zip": _digits(rng, n, 1000, 99950, 5),
            "notes": _pii_notes(rng, n),
        }
    )


def order_items(rng: np.random.Generator, pools: dict, start: int, n: int, n_orders: int) -> pa.Table:
    ids = np.arange(start, start + n, dtype=np.int64)
    qty = rng.integers(1, 6, n).astype(np.int32)
    price = _money(rng, n, 1.0, 400.0)
    disc = np.round(price * qty * rng.choice([0.0, 0.05, 0.1], n, p=[0.8, 0.15, 0.05]), 2)
    status, weights = STATUS["order_items"]
    return pa.table(
        {
            "item_id": pa.array(ids),
            "order_id": pa.array(rng.integers(1, n_orders + 1, n, dtype=np.int64)),
            "product_sku": _join("SKU-", _digits(rng, n, 0, 90000, 5)),
            "product_name": _pick(pools["product"], rng.integers(0, len(pools["product"]), n)),
            "quantity": pa.array(qty),
            "unit_price": _dec_scaled(price),
            "discount": _dec_scaled(disc),
            "line_total": _dec_scaled(np.round(price * qty - disc, 2)),
            "item_status": _pick(status, rng.choice(len(status), n, p=weights)),
            "shipped_date": pa.array(
                rng.integers(EPOCH_2015, EPOCH_2015 + 3650, n).astype(np.int32), pa.date32()
            ),
            "warehouse_code": _join("WH-", _digits(rng, n, 1, 25, 2)),
            "notes": _pii_notes(rng, n),
        }
    )


def write_table(name: str, out: Path, build, seed: int) -> None:
    total = ROWS_SCALED[name]
    path = out / f"{name}.parquet"
    writer = None
    for ci, start in enumerate(range(0, total, CHUNK)):
        n = min(CHUNK, total - start)
        rng = np.random.default_rng([seed, hash_name(name), ci])
        tbl = build(rng, start + 1, n)
        if writer is None:
            writer = pq.ParquetWriter(path, tbl.schema, compression="snappy")
        writer.write_table(tbl, row_group_size=CHUNK)
    assert writer is not None
    writer.close()


def hash_name(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "big")


ROWS_SCALED = dict(ROWS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()
    for k, v in ROWS.items():
        ROWS_SCALED[k] = max(1, int(v * args.scale))
    args.out.mkdir(parents=True, exist_ok=True)
    pools = _pools(args.seed)
    nc, no = ROWS_SCALED["customers"], ROWS_SCALED["orders"]
    write_table("customers", args.out, lambda r, s, n: customers(r, pools, s, n), args.seed)
    write_table("orders", args.out, lambda r, s, n: orders(r, pools, s, n, nc), args.seed)
    write_table("order_items", args.out, lambda r, s, n: order_items(r, pools, s, n, no), args.seed)
    manifest = {"seed": args.seed, "rows": ROWS_SCALED, "files": {}}
    for name in ROWS:
        meta = pq.ParquetFile(args.out / f"{name}.parquet").metadata
        manifest["files"][name] = {"rows": meta.num_rows, "columns": meta.num_columns}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
