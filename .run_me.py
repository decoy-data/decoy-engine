import pathlib, shutil, subprocess, sys
R=pathlib.Path("/tmp/w98mut")
E="expressions/_expression_types.py"; D="expressions/_when_dates.py"; V="contracts/value_kind.py"
M=[
("functions count",E,'called = {id(n.func) for n in nodes if isinstance(n, ast.Call)}','called = set()'),
("called columns dropped",E,'and id(n) not in called]','and n.id not in {c.func.id for c in nodes if isinstance(c, ast.Call)}]'),
("unknown form read",E,'if not isinstance(node, _READABLE):','if False:'),
("bytes read",E,'isinstance(node.value, bytes)','False'),
("inf is a column","plan/column_access/_declarations.py",'(EVALUATOR_NAMES - frame)','frozenset()'),
("dropped inf column","plan/column_access/_declarations.py",'(EVALUATOR_NAMES - frame)','EVALUATOR_NAMES'),
("not normalized","plan/column_access/_declarations.py",'{_nfkc(name) for name in names}','set(names)'),
]
def go(name):
    p=subprocess.run([sys.executable,"-m","pytest","tests/acceptance/when_types/test_transform_names.py","tests/native/test_chunked_entry_rev9_read.py","tests/native/test_chunked_entry_rev9_nfkc.py","tests/unit/execution/test_created_derive_chain.py","-q","-p","no:cacheprovider","-n","3","--tb=no","-o",f"pythonpath={R}/src scripts"],capture_output=True,text=True)
    print("KILLED " if p.returncode==1 else f"SURVIVED({p.returncode})",name,"|",[l for l in p.stdout.splitlines() if "passed" in l or "failed" in l or "error" in l][-1:],flush=True)
    return p.stdout
shutil.rmtree(R,ignore_errors=True); shutil.copytree("src",R/"src")
import collections,re
for name,f,a,b in M:
    t=(pathlib.Path("src/decoy_engine")/f).read_text()
    if t.count(a)<1: print("NOT APPLIED",name,flush=True); continue
    shutil.rmtree(R,ignore_errors=True); shutil.copytree("src",R/"src"); (R/"src/decoy_engine"/f).write_text(t.replace(a,b,1))
    go(name)
shutil.rmtree(R,ignore_errors=True)
