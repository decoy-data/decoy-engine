"""Measurement for the F31 AE1c2 plan. Read only: it writes nothing under the repo.

Run from the repo root on a test node: `$PY docs/plans/evidence/2026-12-07-f31-ae1c2/measure.py`.
It loads the merged codemod by path, re-walks the same sites with `ast`, and (section 4) imports
the engine to read the reason family of each class. Output rows carry paths, lines, class names
and fixed words only, never a literal.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path.cwd()
SRC = ROOT / "src" / "decoy_engine"
spec = importlib.util.spec_from_file_location(
    "safe_text_const", ROOT / "scripts/dev/codemods/safe_text_const.py"
)
tool = importlib.util.module_from_spec(spec)
sys.modules["safe_text_const"] = tool
spec.loader.exec_module(tool)

table = tool.class_table(SRC)
rows, counts = tool.classify(SRC, None)
print("== 1 summary")
print("summary " + " ".join(f"{k}={counts[k]}" for k in tool.COUNT_KEYS))

# Where each class is defined, its own marks, and the class on its chain that carries a mark.
defs: dict[str, list[tuple[str, int, ast.ClassDef]]] = defaultdict(list)
for path in sorted(SRC.rglob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            defs[node.name].append((path.relative_to(ROOT).as_posix(), node.lineno, node))


def own_marks(node: ast.ClassDef) -> list[str]:
    out = ["decorator"] if node.decorator_list else []
    for stmt in node.body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef) and stmt.name in tool.MARKS:
            out.append(stmt.name)
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [getattr(stmt, "target", None)]
        out += [t.id for t in targets if isinstance(t, ast.Name) and t.id in tool.MARKS]
    return out


def mark_sources(name: str, seen: frozenset[str] = frozenset()) -> list[str]:
    """`Class:mark` for every mark on the chain, and `?Base` for a base the tool rejects."""
    out: list[str] = []
    for _path, _line, node in defs.get(name, []):
        if name != tool.ROOT_CLASS:
            out += [f"{name}:{m}" for m in own_marks(node)]
        for base in (tool._base_name(b) for b in node.bases):
            if base == tool.ROOT_CLASS or base in seen:
                continue
            if base in defs:
                out += mark_sources(base, seen | {name})
            elif base not in tool.BUILTIN_BASES:
                out.append(f"?{base}")
    return sorted(set(out))


def init_params(name: str) -> str:
    for _p, _l, node in defs.get(name, []):
        for stmt in node.body:
            if isinstance(stmt, ast.FunctionDef) and stmt.name == "__init__":
                a = stmt.args
                pos = [x.arg for x in a.posonlyargs + a.args][1:]
                kw = [x.arg for x in a.kwonlyargs]
                star = ["*" + a.vararg.arg] if a.vararg else []
                return ",".join(pos + star + (["|"] + kw if kw else []))
    return "-"


# Re-walk the sites to add what the rows do not say.
def arg_kind(node: ast.AST | None) -> str:
    if node is None:
        return "no_arg"
    if tool._is_str(node):
        return "literal"
    if tool._is_wrap(node):
        return "wrapped"
    if isinstance(node, ast.JoinedStr):
        return "fstring"
    if isinstance(node, ast.Name):
        return "name"
    if isinstance(node, ast.Call):
        return "call"
    if isinstance(node, ast.BinOp):
        return "binop"
    return "other"


site_rows: list[tuple[str, int, str, str, str, str, int, bool]] = []
for path in sorted(SRC.rglob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    aliases, outside = tool._imports(tree)
    rel = path.relative_to(ROOT).as_posix()
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        func = call.func
        if isinstance(func, ast.Name):
            local, cls = func.id, aliases.get(func.id, func.id)
        elif isinstance(func, ast.Attribute):
            local = cls = func.attr
        else:
            continue
        kind = tool._kind(cls, table)
        if kind == "none" or {local, cls} & outside:
            continue
        first = call.args[0] if call.args else None
        msg_kw = next((k.value for k in call.keywords if k.arg == "message"), None)
        where = "positional" if first is not None else ("message_kw" if msg_kw is not None else "none")
        shape = arg_kind(first if first is not None else msg_kw)
        has_code = any(k.arg in ("code", "reason", "identity") for k in call.keywords)
        span = 0
        target = first if first is not None else msg_kw
        if target is not None:
            span = (target.end_lineno or target.lineno) - target.lineno + 1
        site_rows.append((rel, call.lineno, cls, kind, where, shape, span, has_code))

print("== 2 all sites by class kind and first-argument shape")
c = Counter((k, w, s) for _r, _l, _c, k, w, s, _sp, _hc in site_rows)
for key, n in sorted(c.items()):
    print(f"{n:5d} {' '.join(key)}")
print(f"{len(site_rows):5d} total sites")

print("== 3 literal sites per class: kind, positional, message_kw, with code keyword, multi-line")
per: dict[str, Counter] = defaultdict(Counter)
kinds: dict[str, str] = {}
for _r, _l, cls, kind, where, shape, span, has_code in site_rows:
    kinds[cls] = kind
    per[cls]["all"] += 1
    if shape == "literal":
        per[cls]["lit_" + where] += 1
        per[cls]["lit_code"] += has_code
        per[cls]["lit_multiline"] += span > 1
    else:
        per[cls][shape] += 1

# 4 reason family per class, read from the running engine.
family: dict[str, str] = {}
try:
    from decoy_engine import reason_adapter, reasons

    coded, fixed = reason_adapter._families()
    identified = set()
    for module, name in reason_adapter._IDENTIFIED:
        identified.add(getattr(importlib.import_module(module), name))
    generic = {
        (r.namespace, str(r))
        for r in (
            reasons.decoy.UNEXPECTED_ERROR,
            reasons.decoy.UNREGISTERED_REASON,
            reasons.config.UNTAGGED,
        )
    }
    for cls in sorted(per):
        entries = defs.get(cls, [])
        if len(entries) != 1:
            family[cls] = "ambiguous"
            continue
        rel = entries[0][0]
        module = rel[len("src/") : -len(".py")].replace("/", ".")
        if module.endswith(".__init__"):
            module = module[: -len(".__init__")]
        try:
            obj = getattr(importlib.import_module(module), cls)
        except Exception as exc:  # a nested class or a missing extra
            family[cls] = f"unresolved:{type(exc).__name__}"
            continue
        out = "none"
        for k in obj.__mro__:
            if k in identified:
                out = "identified"
                break
            if k in coded:
                out = f"coded:{coded[k]}"
                break
            if k in fixed:
                r = fixed[k]
                g = "generic" if (r.namespace, str(r)) in generic else "specific"
                out = f"fixed:{g}"
                break
        family[cls] = out
except Exception as exc:
    print(f"family probe failed: {type(exc).__name__}")

print("class\tkind\tfamily\tall\tlit_pos\tlit_kw\tlit_code\tlit_multiline\tfstring\tname\tcall\tno_arg\tother\tinit\tmarks")
for cls in sorted(per, key=lambda x: (-(per[x]["lit_positional"] + per[x]["lit_message_kw"]), x)):
    p = per[cls]
    other = p["binop"] + p["other"] + p["wrapped"]
    print(
        "\t".join(
            str(v)
            for v in (
                cls, kinds[cls], family.get(cls, "?"), p["all"], p["lit_positional"],
                p["lit_message_kw"], p["lit_code"], p["lit_multiline"], p["fstring"], p["name"],
                p["call"], p["no_arg"], other, init_params(cls), ";".join(mark_sources(cls)) or "-",
            )
        )
    )

print("== 5 hand rows by the class that carries the constructor (first mark source)")
fam = Counter()
for row in rows:
    parts = row.split(" ")
    if parts[0] == "hand":
        src = [m for m in mark_sources(parts[2]) if m.endswith(":__init__")] or mark_sources(parts[2])
        fam[src[0] if src else "-"] += 1
for key, n in fam.most_common():
    print(f"{n:5d} {key}")

print("== 6 engine error classes that define or inherit a pickle hook")
hooks = ("__reduce__", "__reduce_ex__", "__getstate__", "__setstate__")
for cls in sorted(defs):
    if tool._kind(cls, table) == "none":
        continue
    got = sorted({m for m in mark_sources(cls) if m.split(":")[-1] in hooks})
    if got:
        lit = per[cls]["lit_positional"] + per[cls]["lit_message_kw"] if cls in per else 0
        print(f"{cls}\t{kinds.get(cls, tool._kind(cls, table))}\tliteral_sites={lit}\t{';'.join(got)}")

print("== 7 hand rows, where the literal sits")
hand = Counter()
for rel, line, cls, kind, where, shape, _sp, _hc in site_rows:
    if shape == "literal" and kind in ("shaped", "ambiguous"):
        hand[where] += 1
print(dict(hand))

print("== 8 convert rows per package, and files that get the import")
pk = Counter()
for row in rows:
    parts = row.split(" ")
    if parts[0] == "convert":
        seg = parts[1].split("/")
        pk[seg[2] if len(seg) > 3 else seg[2].split(":")[0]] += 1
for key, n in pk.most_common():
    print(f"{n:5d} {key}")
print(f"import_rows={sum(r.startswith('import ') for r in rows)}")

print("== 9 ConfigRuleError sites")
for rel, line, cls, kind, where, shape, span, _hc in site_rows:
    if cls == "ConfigRuleError":
        print(f"{rel}:{line} {where} {shape}")
