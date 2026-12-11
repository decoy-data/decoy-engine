"""Run one `decoy run` job under the 8-core / memory cap with the quality_metrics hook.

    flock ~/.cache/pytest-one.lock python run_job.py --name a_customers_5m \\
        --config shape_a_customers_5m.decoy --link in=~/decoy/bench-std/input-c5m \\
        --out results/shapes --args run JOB --json

`JOB` in --args is replaced by the config file name. The job runs in a fresh work directory.
Saved per job: <out>/<name>.json (wall, peak RSS, route, phases, tables, resources) and
<out>/<name>.qm.json (the hook dump), <name>.stdout, <name>.stderr (raw CLI output).
Peak RSS is the largest sum of RSS over the cgroup, sampled every 50 ms (same as run_standard.py).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import run_standard as rs

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--link", action="append", default=[], help="name=path symlinked in the work dir")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--work", type=Path, default=Path.home() / "decoy/bench-std/dw/work")
    ap.add_argument("--cpus", default="0-7")
    ap.add_argument("--mem", default="32G")
    ap.add_argument("--hook", action="store_true", default=True)
    ap.add_argument("--wrap", default="", help="command put before decoy, e.g. 'py-spy record ... --'")
    ap.add_argument("--timeout", type=int, default=1500)
    ap.add_argument("--keep-output", action="store_true")
    ap.add_argument("--args", nargs=argparse.REMAINDER, default=["run", "JOB", "--json"])
    a = ap.parse_args()

    a.out = a.out.expanduser().resolve()
    run_dir = a.work / a.name
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True)
    cfg = a.config.expanduser().resolve()
    shutil.copy(cfg, run_dir / cfg.name)
    for item in a.link:
        n, p = item.split("=", 1)
        (run_dir / n).symlink_to(Path(p).expanduser())
    tmp = a.work / "tmp"
    tmp.mkdir(exist_ok=True)
    qm_path = a.out / f"{a.name}.qm.json"
    a.out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DECOY_MASK_SECRET": os.environ.get("DECOY_MASK_SECRET") or "a" * 64,
           "TMPDIR": str(tmp), "DECOY_HOOK_DUMP": str(qm_path)}
    qm_path.unlink(missing_ok=True)
    argv = [cfg.name if x == "JOB" else x for x in a.args]
    inner = [*a.wrap.split(), sys.executable, str(HERE / "hook_run.py"), *argv]
    cmd = rs.wrap(a.cpus, a.mem, inner)
    cap = rs.probe(a.cpus, a.mem, sys.executable)
    load = Path("/proc/loadavg").read_text().split()[:3]
    r = rs.one_run(run_dir, cmd, env)
    stdout = r.pop("stdout")
    (a.out / f"{a.name}.stdout").write_text(stdout)
    r["name"], r["argv"], r["cap_probe"], r["loadavg_before"] = a.name, argv, cap, load
    r["wrap"] = a.wrap
    try:
        res = json.loads(stdout)
        r["route"] = res["result"]["route"]
        r["native_route"] = res.get("native_route")
        r["resources"] = res.get("resources")
        r["phases"] = res["result"]["timings"]["phases"]
        r["tables"] = [{k: t.get(k) for k in ("name", "kind", "outcome", "rows_out", "elapsed_s")}
                       for t in res["result"]["tables"]]
        r["cli_elapsed_s"] = res.get("elapsed_s")
        r["output_dir"] = res.get("output_dir")
    except (ValueError, KeyError, TypeError):
        r["json_parse"] = "failed"
    r["exit_ok"] = r["exit_code"] == 0
    if r["exit_ok"] and not a.keep_output:
        shutil.rmtree(run_dir / "out", ignore_errors=True)
    (a.out / f"{a.name}.json").write_text(json.dumps(r, indent=2, default=str))
    print(a.name, "exit", r["exit_code"], f"wall={r['wall_s']:.1f}s", f"rss={r['peak_rss_bytes']/2**30:.2f}GiB",
          r.get("route"), flush=True)
    return 0 if r["exit_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
