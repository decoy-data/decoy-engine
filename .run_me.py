import pathlib, shutil, subprocess, sys
R=pathlib.Path("/tmp/w98mut")
E="expressions/_expression_types.py"; D="expressions/_when_dates.py"; V="contracts/value_kind.py"
M=[
("known not used",E,'known.get(n) or compared','compared'),
("known not carried","execution/_transforms.py",'        known = families_after(op, known)\n',''),
("known not given","execution/_transforms_table.py",', known=known)',')'),
("unlisted not read","plan/checks/_literal_types.py",'{*columns, *_unlisted(table)}','columns'),
("index is text","plan/checks/_literal_types.py",' - EVALUATOR_NAMES',''),
("drop not followed","plan/checks/_literal_types.py",'after.pop(column, None)','pass'),
("computed not judged",E,'if values is not None:','if values is not None and isinstance(operand, ast.Name):'),
("arithmetic is no number",E,'_ANY_NUMBER if _is_arithmetic(item) else _literal','_literal'),
("any arithmetic",E,'and (not isinstance(n, ast.Constant) or _constant_family(n.value) == NUMBER)',''),
("date refused in a derive",E,'and not self._dates',''),
("date taken in a filter",E,'if held == DATE and not self._dates:','if False:'),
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
