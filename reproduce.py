"""One local entry point; published observations are always read-only inputs."""
from pathlib import Path
from datetime import datetime
import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
from formal import verify as verify_lean
from paper_data import generate
from typeset import compile_papers
from verify import validate


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def figure(tables, target):
    exe=sys.executable
    if importlib.util.find_spec("reportlab") is None:
        custom=os.environ.get("CHECKPOINT_PLOT_PYTHON")
        if custom:
            exe=custom
        else:
            tool=Path(shutil.which("pdftoppm") or ".")
            options=[p/"python"/"python.exe" for p in tool.parents if p.name=="dependencies"]
            exe=next((str(p) for p in options if p.exists()),None)
            if not exe:
                raise ImportError("Install reportlab from requirements.txt or set CHECKPOINT_PLOT_PYTHON.")
    subprocess.run([exe,str(ROOT/"src/plot_effects.py"),"--tables",str(tables),"--out",str(target)],check=True)


def audit_inputs():
    lock=json.loads((ROOT/"config/freeze.json").read_text(encoding="utf8"))
    for name,expected in lock["sha256"].items():
        if sha(ROOT/name)!=expected:
            raise ValueError(f"frozen source or protocol changed: {name}")
    for line in (ROOT/"validation/evidence.sha256").read_text(encoding="utf8").splitlines():
        expected,name=line.split("  ",1)
        if sha(ROOT/name)!=expected:
            raise ValueError(f"recorded evidence changed: {name}")


def main(audit, cached):
    from analyze import analyze
    audit_inputs()
    out=ROOT/"reproductions"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True)
    print(f"Output: {out}",flush=True)
    (out/"runtime.json").write_text(json.dumps(dict(platform=platform.platform(),python=sys.version),
                                               indent=2),encoding="utf8")
    validation=out/"validation"
    validate(validation)
    proof=out/"proof"
    shutil.copytree(ROOT/"proof",proof,ignore=shutil.ignore_patterns(".lake"))
    verify_lean(validation,proof)
    failures=[]
    for split,tab in [("dev","pilot"),("test","tables")]:
        cfg=ROOT/"config"/f"{split}.json"
        raw=ROOT/"results"/split if audit else out/"raw"/split
        if not audit:
            # Match the original worker entry point on Windows spawn. The benchmark
            # children should not import the analysis/plotting stack before recovery.
            result=subprocess.run([sys.executable,str(ROOT/"src/bench.py"),str(cfg),str(raw),"--split",split])
            if result.returncode:
                failures.append(f"{split} benchmark exit {result.returncode}")
        analyze(raw,out/tab,cfg,split)
        if audit:
            for f in sorted((out/tab).iterdir()):
                archived=ROOT/"results"/tab/f.name
                if f.suffix==".csv":
                    assert f.read_bytes()==archived.read_bytes(),f.name
                if f.suffix==".json":
                    assert json.loads(f.read_text(encoding="utf8"))==json.loads(archived.read_text(encoding="utf8")),f.name
    if failures:
        raise RuntimeError(f"Run logs and incomplete comparisons retained in {out}: {failures}")
    if audit:
        from independent_audit import audit as independent_audit
        observed=independent_audit()
        archived=json.loads((ROOT/"validation/review.json").read_text(encoding="utf8"))
        if observed!=archived:
            raise ValueError("Independent event ledger differs from the published review")
        (validation/"review.json").write_text(json.dumps(observed,indent=2,sort_keys=True)+"\n",encoding="utf8")
        print("Independent ledger matched all four batches, including incomplete runs.",flush=True)
    if not audit:
        figure(out/"tables",out/"measured-effects.pdf")
    # The manuscripts interpret the archived sample. Compile them only against those observations.
    paper=out/"paper"
    paper.mkdir()
    for name in ("en.tex","zh.tex","common.tex","references.bib"):
        shutil.copyfile(ROOT/"paper"/name,paper/name)
    tables=out/"tables" if audit else ROOT/"results/tables"
    generate(tables,ROOT/"validation",paper/"generated")
    figure(tables,paper/"generated/effects.pdf")
    for f in (paper/"generated").glob("*.tex"):
        assert f.read_text(encoding="utf8")==(ROOT/"paper/generated"/f.name).read_text(encoding="utf8"),f.name
    assert (paper/"generated/effects.csv").read_bytes()==(ROOT/"paper/generated/effects.csv").read_bytes(), "paired figure data"
    figure_hash=sha(paper/"generated/effects.pdf")
    (validation/"figure-identity.json").write_text(json.dumps(dict(regenerated_sha256=figure_hash,
        byte_identical_on_this_runtime=figure_hash==sha(ROOT/"paper/generated/effects.pdf")),indent=2),encoding="utf8")
    compile_papers(paper,validation/"tex",cached)
    print("Verified archival hashes and both manuscripts. New outputs:",out,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(__doc__)
    p.add_argument("--audit",action="store_true",help="rebuild tables from archived logs without timing a new benchmark")
    p.add_argument("--cached",action="store_true",help="use only already-cached Tectonic bundle files")
    a=p.parse_args()
    main(a.audit,a.cached)
