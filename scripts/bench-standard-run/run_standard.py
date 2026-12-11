"""Driver for the standard run: 1 discarded warmup, then N measured `decoy run` processes.

Run it on the node under the box-wide test lock, one run at a time:

    flock ~/.cache/pytest-one.lock python run_standard.py \\
        --input ~/decoy/bench-std/input-10m --out results/<date>-dell-8c32g.json

Each trial is a fresh `decoy run` process wrapped in `systemd-run --user --scope -p MemoryMax=32G`
and `taskset -c 0-7`. The wall clock covers the whole process (start, validate, read, mask,
write). Input generation, the cap probe and the correctness check are not timed.

Peak RSS is the largest sum of resident set sizes over every process in the run's cgroup,
sampled every 50 ms. A trial whose
correctness check fails does not count and the driver exits 1.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import check_output

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "standard_run.decoy"
MASK_SECRET = "a" * 64  # benchmark-only secret; the value does not affect speed
PAGE = os.sysconf("SC_PAGE_SIZE")


def wrap(cpus: str, mem: str, cmd: list[str]) -> list[str]:
    return [
        "systemd-run", "--user", "--scope", "--quiet",
        "-p", f"MemoryMax={mem}", "-p", "MemorySwapMax=0",
        "taskset", "-c", cpus, *cmd,
    ]  # fmt: skip


def cgroup_dir(pid: int) -> Path | None:
    try:
        line = Path(f"/proc/{pid}/cgroup").read_text().strip().splitlines()[-1]
    except OSError:
        return None
    return Path("/sys/fs/cgroup") / line.split("::", 1)[1].lstrip("/")


def rss_sum(cg: Path) -> int:
    total = 0
    try:
        pids = (cg / "cgroup.procs").read_text().split()
    except OSError:
        return 0
    for pid in pids:
        try:
            total += int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * PAGE
        except (OSError, IndexError, ValueError):
            continue
    return total


class Sampler(threading.Thread):
    def __init__(self, pid: int) -> None:
        super().__init__(daemon=True)
        self.pid, self.peak, self.cg, self.stop = pid, 0, None, threading.Event()
        self.mem_max = None

    def run(self) -> None:
        while not self.stop.is_set():
            if self.cg is None:
                cg = cgroup_dir(self.pid)
                # systemd-run moves itself into its own run-*.scope before it execs the command;
                # until then the pid is still in the caller's cgroup, which must not be sampled.
                self.cg = cg if cg is not None and cg.name.startswith("run-") else None
                if self.cg is not None and self.mem_max is None:
                    try:
                        self.mem_max = (self.cg / "memory.max").read_text().strip()
                    except OSError:
                        pass
            if self.cg is not None:
                self.peak = max(self.peak, rss_sum(self.cg))
            time.sleep(0.05)


def probe(cpus: str, mem: str, py: str) -> dict:
    code = (
        "import os,subprocess,json;"
        "cg=open('/proc/self/cgroup').read().strip().split('::')[1];"
        "mm=open('/sys/fs/cgroup'+cg+'/memory.max').read().strip();"
        "print(json.dumps({'nproc':subprocess.check_output(['nproc']).decode().strip(),"
        "'sched_getaffinity':len(os.sched_getaffinity(0)),'cpu_count':os.cpu_count(),"
        "'cgroup':cg,'memory.max':mm}))"
    )
    out = subprocess.run(wrap(cpus, mem, [py, "-c", code]), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def one_run(run_dir: Path, cmd: list[str], env: dict) -> dict:
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, cwd=run_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603
    sampler = Sampler(proc.pid)
    sampler.start()
    out, err = proc.communicate()
    status = proc.returncode
    wall = time.perf_counter() - t0
    sampler.stop.set()
    sampler.join()
    return {
        "exit_code": status,
        "wall_s": wall,
        "peak_rss_bytes": sampler.peak,
        "memory_max_seen": sampler.mem_max,
        "stdout": out.decode(errors="replace"),
        "stderr_tail": err.decode(errors="replace")[-600:],
    }


def route_of(result: dict) -> dict:
    res = result["result"]
    return {
        "route": res["route"],
        "native_route": result.get("native_route"),
        "resources": result.get("resources"),
        "per_table": [
            {"name": t["name"], "kind": t["kind"], "outcome": t["outcome"], "rows_out": t["rows_out"],
             "elapsed_s": t["elapsed_s"]} for t in res["tables"]
        ],
        "phases": res["timings"]["phases"],
        "cli_elapsed_s": result["elapsed_s"],
    }  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--work", type=Path, default=Path.home() / "decoy/bench-std/work")
    ap.add_argument("--decoy", default=str(Path(sys.executable).with_name("decoy")))
    ap.add_argument("--cpus", default="0-7")
    ap.add_argument("--mem", default="32G")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--engine-sha", default="unknown")
    ap.add_argument("--cli-sha", default="unknown")
    args = ap.parse_args()

    manifest = json.loads((args.input / "manifest.json").read_text())
    total_rows = sum(manifest["rows"].values())
    cap = probe(args.cpus, args.mem, sys.executable)
    print("cap probe:", cap, flush=True)
    if cap["sched_getaffinity"] != len(range(int(args.cpus.split("-")[0]), int(args.cpus.split("-")[1]) + 1)):
        print("cap not applied", file=sys.stderr)
        return 1
    tmp = args.work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DECOY_MASK_SECRET": MASK_SECRET, "TMPDIR": str(tmp)}
    cmd = wrap(args.cpus, args.mem, [args.decoy, "run", "standard_run.decoy", "--json"])
    runs: list[dict] = []
    for i in range(args.warmup + args.runs):
        label = "warmup" if i < args.warmup else f"run{i - args.warmup + 1}"
        run_dir = args.work / label
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        shutil.copy(CONFIG, run_dir / CONFIG.name)
        (run_dir / "in").symlink_to(args.input)
        load_before = Path("/proc/loadavg").read_text().split()[:3]
        r = one_run(run_dir, cmd, env)
        r["label"], r["loadavg_before"] = label, load_before
        r["loadavg_after"] = Path("/proc/loadavg").read_text().split()[:3]
        stdout = r.pop("stdout")
        ok, problems = r["exit_code"] == 0, []
        if ok:
            result = json.loads(stdout)
            r.update(route_of(result))
            problems = check_output.check(args.input, Path(result["output_dir"]) / "out", manifest)
            ok = not problems
        else:
            problems = [f"exit code {r['exit_code']}"]
        r["correct"], r["problems"] = ok, problems
        r["rows_per_s"] = total_rows / r["wall_s"] if ok else None
        print(label, "ok" if ok else f"FAILED {problems}", f"wall={r['wall_s']:.2f}s",
              f"rss={r['peak_rss_bytes'] / 2**30:.2f}GiB", flush=True)  # fmt: skip
        shutil.rmtree(run_dir / "out", ignore_errors=True)
        if not ok:
            runs.append(r)
            break
        runs.append(r)

    measured = [r for r in runs if r["label"] != "warmup"]
    good = [r for r in measured if r["correct"]]
    summary = None
    if len(good) == args.runs:
        walls = [r["wall_s"] for r in good]
        rss = [r["peak_rss_bytes"] for r in good]
        summary = {
            "wall_s_median": statistics.median(walls), "wall_s_max": max(walls), "wall_s_min": min(walls),
            "rows_per_s_median": total_rows / statistics.median(walls),
            "rows_per_s_at_max_wall": total_rows / max(walls),
            "peak_rss_bytes_median": statistics.median(rss), "peak_rss_bytes_max": max(rss),
        }  # fmt: skip
    ct = datetime.now(ZoneInfo("America/Chicago"))
    uname = platform.uname()
    doc = {
        "spec": {
            "tables": manifest["rows"], "total_rows": total_rows, "columns_per_table": 12,
            "input_format": "parquet", "output_format": "parquet", "config": CONFIG.name,
            "runs_measured": args.runs, "runs_warmup": args.warmup,
        },  # fmt: skip
        "date_cst": ct.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "engine": {"git_sha": args.engine_sha, "cli_git_sha": args.cli_sha,
                   "versions": _versions()},  # fmt: skip
        "hardware": {"cpu_model": _cpu_model(), "os": _os(), "kernel": uname.release,
                     "host_threads": os.cpu_count(), "host_mem_gib": _mem_gib()},  # fmt: skip
        "cap": {"requested": {"cpus": args.cpus, "memory_max": args.mem, "swap_max": "0"},
                "applied_probe": cap,
                "method": "systemd-run --user --scope -p MemoryMax -p MemorySwapMax=0 + taskset -c"},  # fmt: skip
        "lock": "flock ~/.cache/pytest-one.lock held by the caller",
        "all_correct": bool(good) and len(good) == args.runs and all(r["correct"] for r in runs),
        "summary": summary,
        "runs": runs,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2, default=str))
    print(json.dumps(summary, indent=2))
    return 0 if doc["all_correct"] else 1


def _versions() -> dict:
    from importlib.metadata import version

    out = {}
    for pkg in ("decoy-engine", "decoy-engine-native", "decoy", "pyarrow", "pandas"):
        try:
            out[pkg] = version(pkg)
        except Exception:  # noqa: BLE001 package may be absent
            out[pkg] = None
    out["python"] = platform.python_version()
    return out


def _cpu_model() -> str:
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def _os() -> str:
    for line in Path("/etc/os-release").read_text().splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip('"') + " (WSL2)" if "microsoft" in platform.release().lower() else line.split("=", 1)[1].strip('"')
    return platform.platform()


def _mem_gib() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal"):
            return round(int(line.split()[1]) / 2**20, 1)
    return 0.0


if __name__ == "__main__":
    raise SystemExit(main())
