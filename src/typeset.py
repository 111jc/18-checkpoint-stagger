"""Compile IEEEtran/BibTeX with Tectonic and compare numbered bilingual cross-references."""
from pathlib import Path
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from xml.sax.saxutils import escape

ROOT=Path(__file__).resolve().parents[1]


def compile_papers(paper, validation, cached=False):
    validation.mkdir(exist_ok=True,parents=True)
    scratch=ROOT/".scratch"
    scratch.mkdir(exist_ok=True)
    env=os.environ.copy()
    if os.name=="nt" and "FONTCONFIG_FILE" not in env:
        cache=scratch/"font-cache"
        cache.mkdir(exist_ok=True)
        conf=scratch/"fonts.conf"
        fontdir=Path(os.environ["SystemRoot"])/"Fonts"
        conf.write_text("<fontconfig><dir>"+escape(fontdir.as_posix())+"</dir><cachedir>"+
                        escape(cache.as_posix())+"</cachedir></fontconfig>",encoding="utf8")
        env["FONTCONFIG_FILE"]=str(conf)
    parity={}
    for lang in ("en","zh"):
        with tempfile.TemporaryDirectory(dir=scratch) as temp:
            temp=Path(temp).resolve()
            args=["tectonic","--keep-intermediates","--keep-logs","--outdir",str(temp),f"{lang}.tex"]
            if cached:
                args.insert(1,"--only-cached")
            start=time.perf_counter()
            p=subprocess.run(args,cwd=paper,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            text=p.stdout.decode("utf8",errors="replace")
            (validation/f"{lang}-build.log").write_text(text,encoding="utf8")
            if p.returncode!=0:
                raise RuntimeError(text)
            aux=(temp/f"{lang}.aux").read_text(encoding="utf8")
            log=(temp/f"{lang}.log").read_text(encoding="utf8",errors="replace")
            bbl=(temp/f"{lang}.bbl").read_text(encoding="utf8")
            assert not re.search(r"(undefined references|Citation .+ undefined|Missing character:)",log)
            assert "IEEEtran" in log and "thebibliography" in bbl
            labels=dict(re.findall(r"\\newlabel\{([^}]+)\}\{\{([^}]+)\}",aux))
            refs=dict(re.findall(r"\\bibcite\{([^}]+)\}\{([^}]+)\}",aux))
            assert len(labels)==6 and len(refs)==8, (labels,refs)
            for ext in ("aux","log","bbl"):
                shutil.copyfile(temp/f"{lang}.{ext}",validation/f"{lang}.{ext}")
            shutil.copyfile(temp/f"{lang}.pdf",paper/f"{lang}.pdf")
            parity[lang]=dict(labels=labels,refs=refs,compiler_s=time.perf_counter()-start)
    assert parity["en"]["labels"]==parity["zh"]["labels"]
    assert parity["en"]["refs"]==parity["zh"]["refs"]
    assert (validation/"en.bbl").read_bytes()==(validation/"zh.bbl").read_bytes()
    fields=lambda s:sorted(re.findall(r"\\(?:V|CI)\{[^}]+\}(?:\{[^}]+\})*",s))
    assert fields((paper/"en.tex").read_text(encoding="utf8"))==fields((paper/"zh.tex").read_text(encoding="utf8"))
    (validation/"parity.json").write_text(json.dumps(parity,indent=2),encoding="utf8")
    print("Compiled both manuscripts; shared result fields, 6 labels and 8 references match.")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--paper",type=Path,default=ROOT/"paper")
    p.add_argument("--validation",type=Path,default=ROOT/"validation/tex")
    p.add_argument("--cached",action="store_true")
    a=p.parse_args()
    compile_papers(a.paper.resolve(),a.validation.resolve(),a.cached)
