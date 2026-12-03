"""Build pinned Lean and compare its evaluation with the real byte-level cases."""
from pathlib import Path
import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import time

PROJECT = Path(__file__).resolve().parents[1]


def verify(out, proof=PROJECT/"proof"):
    env = os.environ.copy()
    local = Path(env.get("LOCALAPPDATA",".")) / "codex-math-tools" / "lean-4.19.0-windows" / "bin"
    if not shutil.which("lake") and (local/"lake.exe").exists():
        env["PATH"] = str(local) + os.pathsep + env.get("PATH","")
    env["NO_COLOR"] = "1"
    def run(args, log):
        start=time.perf_counter()
        program=shutil.which(args[0],path=env["PATH"])
        if not program:
            raise FileNotFoundError("Install the toolchain specified in proof/lean-toolchain")
        p=subprocess.run([program,*args[1:]],cwd=proof,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        s=p.stdout.decode("utf8",errors="replace").replace("\r\n","\n")
        (out/log).write_text(s,encoding="utf8")
        if p.returncode:
            raise RuntimeError(s)
        return s,time.perf_counter()-start
    version,_=run(["lake","env","lean","--version"],"lean-version.log")
    assert "version 4.19.0" in version
    source=(proof/"Recovery.lean").read_text(encoding="utf8")
    assert not re.search(r"\b(?:sorry|admit|axiom)\b",source)
    _,build=run(["lake","build"],"lake-build.log")
    output,check=run(["lake","env","lean","Recovery.lean"],"axioms.log")
    truth=ast.literal_eval(re.search(r"^\[[01, ]+\]$",output,re.M)[0])
    concrete=[r["selected"] for r in json.loads((out/"recovery.json").read_text(encoding="utf8"))["truth"]]
    assert len(truth)==32 and truth==concrete
    axioms=dict(re.findall(r"'Snapshot\.(\w+)' depends on axioms: \[([^\]]*)\]",output))
    assert set(axioms)=={"restore_sound","skip_invalid_prefix"}
    assert all(set(x.split(", ")) <= {"propext","Quot.sound","Classical.choice"} for x in axioms.values())
    report=dict(toolchain=version.strip(),truth=truth,matches=len(concrete),axioms=axioms,
                build_s=build,direct_check_s=check)
    (out/"lean-differential.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    print(f"lake build passed; {len(truth)} concrete outcomes match Lean; {axioms}")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=PROJECT/"validation")
    verify(p.parse_args().out)
