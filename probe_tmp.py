import copy, json, pathlib, tempfile
import pyarrow as pa
from decoy_engine import run_pipeline
from tests.unit.generation.relational import test_routes as r
from tests.unit.generation.relational._support import digest
from tests.unit.generation.stream import test_route_digests as d, _main_digests as md
from tests.unit.execution._transform_testkit import ENGINE_VERSION

config, name = r._neighbor_configs()["same_table_date_and_scalar_aggregate"]
for route in ("resident", "pinned"):
    t = r.run_route(route, copy.deepcopy(config), pathlib.Path(tempfile.mkdtemp()))[name]
    joined = "".join(t.column("n").to_pylist())
    old = t.set_column(t.column_names.index("total"), "total", pa.array([joined] * t.num_rows, pa.string()))
    print("PROBE rel", route, "old", joined[:30], "new", t.column("total")[0].as_py(), t.schema.field("total").type,
          "oldmatches", digest(old) == r.EXPECTED_DIGESTS[route]["same_table_date_and_scalar_aggregate"], "NEW", digest(t))
real = d.ipc_bytes
for where in ("first", "middle", "last"):
    key = f"held_derived_aggregate_{where}"
    seen = {}
    def spy(t):
        joined = "".join(str(v) for v in t.column("id").to_pylist())
        old = t.set_column(t.column_names.index("h"), "h", pa.array([joined] * t.num_rows, pa.string()))
        seen.update(old=joined, new=t.column("h")[0].as_py(), type=str(t.schema.field("h").type),
                    olddigest=d.hashlib.sha256(real(old)).hexdigest())
        return real(t)
    d.ipc_bytes = spy
    got = d.observed(d.FIXTURES[key], pathlib.Path(tempfile.mkdtemp()), sink=False)
    print("PROBE", key, "old", seen["old"][:30], "new", seen["new"], seen["type"], "oldmatches", seen["olddigest"] == md.DIGESTS[key]["t"], "NEW", got["t"])
    d.ipc_bytes = real
from tests.unit.plan.checks.test_derived_aggregate_types import _over
for cats in ([1, "x"],):
    try:
        t = _over(pathlib.Path(tempfile.mkdtemp()), "max", {"type": "categorical", "categories": cats})
        print("PROBE mixed", t.schema, t.column("v").to_pylist(), t.column("total").to_pylist()[0])
    except Exception as e:
        print("PROBE mixed", type(e).__name__, " ".join(str(e).split())[:200])
