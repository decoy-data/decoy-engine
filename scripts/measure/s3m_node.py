"""S3-M node driver (throwaway). Runs on one node from a vm-run checkout.

  python3 s3m_node.py --node mac --cores 10 --rows 10000000

Expects wheels in ~/decoy/s3m/wheels/{base,cand}/*cp312*.whl. Builds one uv venv per wheel, checks
the companion status, runs the KAT verification on a small input, then times HMAC (base venv) vs
CMAC (cand venv, DECOY_S3M_CMAC=1) at knee 4 and at the node's cores, one warm-up and five runs
each, interleaved. Writes everything to ~/decoy/s3m/results-<node>.json.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
S3M = HOME / "decoy" / "s3m"
BENCH = Path(__file__).resolve().parent / "s3m_bench.py"
ROOT = Path(__file__).resolve().parents[2]


def sh(cmd: list[str], env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
    full = {**os.environ, **(env or {})}
    full = {k: v for k, v in full.items() if v != ""}
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, env=full, check=check, text=True, capture_output=False)


def venv_py(tag: str) -> str:
    return str(S3M / f"venv-{tag}" / "bin" / "python")


def make_venv(tag: str) -> dict:
    wheels = sorted(glob.glob(str(S3M / "wheels" / tag / "*cp312*.whl")))
    if len(wheels) != 1:
        raise SystemExit(f"want one cp312 wheel in wheels/{tag}, found {wheels}")
    sha = hashlib.sha256(Path(wheels[0]).read_bytes()).hexdigest()
    env = {"UV_PROJECT_ENVIRONMENT": str(S3M / f"venv-{tag}")}
    sh(["uv", "sync", "--frozen", "--python", "3.12", "--project", str(ROOT)], env)
    sh(["uv", "pip", "install", "--python", venv_py(tag), "--reinstall", "--no-deps", wheels[0]])
    return {"wheel": os.path.basename(wheels[0]), "sha256": sha}


def capture(tag: str, code: str, env: dict[str, str] | None = None) -> str:
    out = subprocess.run(
        [venv_py(tag), "-I", "-c", code], env={**os.environ, **(env or {})},
        capture_output=True, text=True, check=True, cwd=str(S3M),
    )
    return out.stdout.strip()


STATUS = (
    "import json;from decoy_engine.execution.native._companion_status import native_companion_status as s;"
    "x=s();print(json.dumps({'ok':x.ok,'reason':x.reason,'version':x.version,'abi':x.abi_actual}))"
)

KERNEL = """
import json, time, pyarrow as pa, numpy as np
from decoy_engine_native import _kernel as k
n=5_000_000
a=pa.array([f"n{v:09d}" for v in np.random.default_rng(1).integers(0,10**9,n).tolist()], pa.string())
out={}
for name in ("derive_index_batch","derive_row_index_batch"):
    f=getattr(k,name,None)
    if f is None: continue
    ts=[]
    for _ in range(4):
        t=time.perf_counter(); f(a, mask_key=bytes(32), namespace="ns", pool_size=10000, native_threads=1); ts.append(time.perf_counter()-t)
    out[name]=min(ts[1:])/n*1e9
print(json.dumps(out))
"""


def worker(tag: str, rows: int, source: str, threads: int, env: dict[str, str], keep: str | None = None,
           record: bool = False) -> dict:
    work = S3M / "work" / f"{tag}-{time.time_ns()}"
    outj = str(work) + ".json"
    work.parent.mkdir(parents=True, exist_ok=True)
    cmd = [venv_py(tag), "-I", str(BENCH), "run", "--rows", str(rows), "--source", source,
           "--threads", str(threads), "--workdir", str(work), "--out", outj]
    if keep:
        cmd += ["--keep", keep]
    if record:
        cmd += ["--record-calls"]
    load0 = os.getloadavg()[0]
    # -I drops PYTHONPATH, so the engine comes from the venv install of this checkout.
    sh(cmd, env)
    rec = json.loads(Path(outj).read_text())
    rec["calls_file"] = outj + ".calls"
    rec["load_before"] = load0
    rec["load_after"] = os.getloadavg()[0]
    sh(["rm", "-rf", str(work)])
    return rec


def summarize(runs: list[dict]) -> dict:
    w = [r["wall_s"] for r in runs]
    return {"median": statistics.median(w), "min": min(w), "max": max(w), "spread": max(w) / min(w),
            "runs": w, "fallbacks": sum(r["fallbacks"] for r in runs),
            "bad_runs": [i for i, r in enumerate(runs) if r["fallbacks"] or not r["companion"]["ok"]
                         or r["out_rows"] != r["rows"]],
            "peak_rss_bytes": max(r["peak_rss_bytes"] for r in runs),
            "load_max": max(max(r["load_before"], r["load_after"]) for r in runs)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", required=True)
    ap.add_argument("--cores", type=int, required=True)
    ap.add_argument("--rows", type=int, default=10_000_000)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    res: dict = {"node": args.node, "cores": args.cores, "rows": args.rows,
                 "engine_head": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                 "uname": subprocess.run(["uname", "-a"], capture_output=True, text=True).stdout.strip(),
                 "load_start": os.getloadavg()}
    res["wheels"] = {t: make_venv(t) for t in ("base", "cand")}
    res["status"] = {t: json.loads(capture(t, STATUS)) for t in ("base", "cand")}
    print(res["status"], flush=True)
    if not all(s["ok"] and s["reason"] == "present-ok" for s in res["status"].values()):
        res["void"] = "companion status not present-ok"
        (S3M / f"results-{args.node}.json").write_text(json.dumps(res, indent=1))
        return 3
    res["kernel_ns_per_row_1thread"] = json.loads(capture("cand", KERNEL))

    src = str(S3M / f"src-{args.rows}.parquet")
    if not os.path.exists(src):
        sh([venv_py("cand"), "-I", str(BENCH), "prepare", "--rows", str(args.rows), "--path", src])
    small = str(S3M / "src-300000.parquet")
    if not os.path.exists(small):
        sh([venv_py("cand"), "-I", str(BENCH), "prepare", "--rows", "300000", "--path", small])

    # Correctness guard on a small input: candidate must match CMAC recomputed in Python.
    kb, kc = str(S3M / "v-base.parquet"), str(S3M / "v-cand.parquet")
    base_env = {"DECOY_S3M_CMAC": ""}
    cand_env = {"DECOY_S3M_CMAC": "1"}
    rb = worker("base", 300_000, small, 1, base_env, keep=kb, record=True)
    rc = worker("cand", 300_000, small, 1, cand_env, keep=kc, record=True)
    calls_path = rc["calls_file"]
    v = subprocess.run([venv_py("cand"), "-I", str(BENCH), "verify", "--source", small, "--base", kb,
                        "--cand", kc, "--calls", calls_path, "--out", str(S3M / "verify.json")],
                       capture_output=True, text=True)
    print(v.stdout, v.stderr, flush=True)
    res["verify"] = json.loads((S3M / "verify.json").read_text()) if (S3M / "verify.json").exists() else {"pass": False}
    res["verify_runs"] = {"base": rb, "cand": rc}
    if not res["verify"].get("pass"):
        res["void"] = "KAT spot check failed"
        (S3M / f"results-{args.node}.json").write_text(json.dumps(res, indent=1))
        return 4

    settings = {
        "1thread": (1, ""),
        "knee4": (args.cores, ""),
        f"knee{args.cores}": (args.cores, str(args.cores)),
    }
    res["settings"] = {}
    for name, (threads, knee) in settings.items():
        if args.only and name != args.only:
            continue
        env = {"DECOY_NATIVE_MASK_THREAD_KNEE": knee}
        base_e = {**env, "DECOY_S3M_CMAC": ""}
        cand_e = {**env, "DECOY_S3M_CMAC": "1"}
        hm: list[dict] = []
        cm: list[dict] = []
        worker("base", args.rows, src, threads, base_e)  # warm-up
        worker("cand", args.rows, src, threads, cand_e)
        for rnd in range(3):
            for _ in range(5):
                hm.append(worker("base", args.rows, src, threads, base_e))
                cm.append(worker("cand", args.rows, src, threads, cand_e))
            sh_, sc_ = summarize(hm), summarize(cm)
            if sh_["spread"] <= 1.10 and sc_["spread"] <= 1.10:
                break
        entry = {"threads_requested": threads, "knee_env": knee or None,
                 "hmac": sh_, "cmac": sc_, "gain": sh_["median"] / sc_["median"],
                 "effective_threads_note": "min(requested, host, knee)",
                 "backends_cmac": cm[-1]["backends"], "backends_hmac": hm[-1]["backends"]}
        res["settings"][name] = entry
        (S3M / f"results-{args.node}.json").write_text(json.dumps(res, indent=1))
        print("SETTING", name, json.dumps({k: entry[k] for k in ("gain",)}), flush=True)
    res["load_end"] = os.getloadavg()
    (S3M / f"results-{args.node}.json").write_text(json.dumps(res, indent=1))
    print("RESULTS_JSON " + json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
