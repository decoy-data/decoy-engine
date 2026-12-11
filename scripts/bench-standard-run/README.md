# Standard run benchmark

Status: current

One fixed benchmark, so a published speed number always means the same thing. Rerun it with
the same spec after speed work and compare the results files.

## The spec

- 3 tables linked by foreign keys, 10,000,000 rows in total:
  `customers` 1,000,000, `orders` 3,000,000, `order_items` 6,000,000.
- 12 columns in each table (36 in all). Types: integer ids, names, emails, phones, street
  addresses, cities, states, zip codes, dates, decimal amounts, status codes, free-text notes.
- Foreign keys: `orders.customer_id` to `customers.customer_id`, and `order_items.order_id` to
  `orders.order_id`. Every child row has a parent.
- Input is Parquet. It keeps real types (dates, decimals), it is how most pipelines store
  tables, and it keeps CSV parsing out of the number. Output is Parquet too.
- Fixed seed (20261211). The input is made once, cached on the node and not timed.
- Masking is written in the product's own language: `standard_run.decoy`. Nothing in it needed
  YAML. The run uses plain `decoy run`, so the engine picks its own route.
- Hardware: the Dell 5820 WSL2 node, capped to 8 cores (`taskset -c 0-7`) and 32 GB RAM
  (`systemd-run --user --scope -p MemoryMax=32G -p MemorySwapMax=0`). The results file holds a
  probe that ran inside the same cap and printed `nproc` and `memory.max`.
- Method: 1 discarded warmup, then 5 measured runs. Each run is a new process.
- Per run: wall time of the whole process, rows per second (10M input rows divided by wall),
  peak RSS, and the route the engine reports. The summary gives the median and the maximum.

## What the masking does

| Data | Rule |
|---|---|
| `customer_id`, `order_id`, `item_id` | keyed hash, one namespace per key |
| Foreign keys | `<- parent.key`, so a child gets the same masked value as its parent (`orphans fail`) |
| First name, last name, email, phone | `faker` providers, deterministic |
| Street, city, state, zip | `faker` address providers, deterministic |
| Dates | `date_shift`, plus or minus 30 days |
| Amounts, quantities | kept as they are |
| Free-text notes | `redact` |
| Status, currency, SKU, warehouse codes | kept as they are |

## The correctness check

A run counts only if its output passes `check_output.py`. The check is not timed.

1. Output row counts equal input row counts for every table, and row order is kept.
2. Foreign keys still join. Each masked child key equals the masked parent key of the same
   original key, for all rows, and every child key has a masked parent.
3. No original email appears in any output email, and customer notes carry no `@`. This is a
   full comparison of 1M emails, not a sample.
4. A masked first and last name pair equals the original pair in under 0.1% of rows. Random fake
   names can match real ones by chance, so the limit is not zero. A masking failure would show
   near 100%.
5. Phones and street addresses changed, dates shifted, notes redacted, status codes and amounts
   unchanged.

## Files

| File | Job |
|---|---|
| `gen_input.py` | Makes the three Parquet files (about 10 seconds for 10M rows) |
| `standard_run.decoy` | The masking pipeline |
| `run_standard.py` | Driver: cap, lock-friendly, warmup, runs, RSS sampling, results JSON |
| `check_output.py` | The correctness check |
| `results/` | One JSON file per run set, named `<date>-<node>.json` |

## How to run

On the node, with the engine and CLI installed in one virtual environment:

```
python gen_input.py --out ~/decoy/bench-std/input-10m
flock ~/.cache/pytest-one.lock python run_standard.py \
    --input ~/decoy/bench-std/input-10m --out results/<date>-dell-8c32g.json \
    --engine-sha <engine git sha> --cli-sha <cli git sha>
```

The caller takes the box-wide test lock with `flock`. The driver exits 1 if any run fails the
check.

## Reading the numbers

- Peak RSS is the largest sum of resident memory over all processes in the run's cgroup,
  sampled every 50 ms. A short spike between samples can be missed.
- The node is shared with other jobs. The results file records the load average before and
  after each run. Cores 0 to 7 are not reserved, so other work can still run on them.
