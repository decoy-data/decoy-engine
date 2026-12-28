import pathlib, shutil, subprocess, sys
R=pathlib.Path("/tmp/w98mut")
E="expressions/_expression_types.py"; D="expressions/_when_dates.py"; V="contracts/value_kind.py"
M=[
("mask not aligned","execution/_transforms.py",'if not mask.index.equals(df.index):','if False:'),
("part not aligned","execution/_transforms.py",'return answer.reindex(index)','return answer'),
("missing row not refused","execution/_transforms.py",'if not bool(index.isin(answer.index).all()):','if False:'),
("list on the left",E,'if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(left, _LISTS):','if False:'),
]
def go(name):
    p=subprocess.run([sys.executable,"-m","pytest","tests/acceptance/when_types","-q","-p","no:cacheprovider","-n","3","--tb=no","-o",f"pythonpath={R}/src scripts"],capture_output=True,text=True)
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
