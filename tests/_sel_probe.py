import importlib
import inspect

WANT = {"config", "relationship_graph", "edge"}
found = set()
for modname in (
    "decoy_engine.execution",
    "decoy_engine.execution.out_of_core",
    "decoy_engine.execution.native",
):
    m = importlib.import_module(modname)
    for name in m.__all__:
        obj = getattr(m, name, None)
        if inspect.isfunction(obj):
            try:
                ps = set(inspect.signature(obj).parameters)
            except Exception:
                continue
            if ps & WANT:
                found.add(f"{modname.split('decoy_engine.')[1]}.{name}")
        elif inspect.isclass(obj):
            for mn, fn in inspect.getmembers(obj, inspect.isfunction):
                if mn.startswith("_") and mn != "__init__":
                    continue
                try:
                    ps = set(inspect.signature(fn).parameters)
                except Exception:
                    continue
                if ps & WANT:
                    found.add(f"{modname.split('decoy_engine.')[1]}.{name}.{mn}")
print("SEL", sorted(found))
