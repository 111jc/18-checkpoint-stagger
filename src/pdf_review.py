"""Render each final page and check geometry, text extraction and embedded fonts."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

try:
    import pymupdf
except ImportError:
    local=Path(os.environ.get("LOCALAPPDATA","."))/"codex-math-tools"/"typesetting"
    sys.path.append(str(local))
    import pymupdf
from PIL import Image, ImageStat

ROOT=Path(__file__).resolve().parents[1]


def inspect():
    scratch=ROOT/".scratch"/"pdf-review"
    scratch.mkdir(exist_ok=True,parents=True)
    result={}
    for lang in ("en","zh"):
        pdf=ROOT/"paper"/f"{lang}.pdf"
        dest=scratch/lang
        dest.mkdir(exist_ok=True)
        p=subprocess.run(["pdftoppm","-r","115","-png",str(pdf),str(dest/"page")],
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if p.returncode:
            raise RuntimeError(p.stderr.decode(errors="replace"))
        with pymupdf.open(pdf) as doc:
            title=("Checkpoint Staggering for Concurrent Training Jobs under a Bounded Recovery Age" if lang=="en"
                   else "有界恢复年龄下的多作业检查点错峰保存")
            assert doc.metadata["author"]=="Jiacong Liang" and doc.metadata["title"]==title,doc.metadata
            pages,fonts=[],{}
            for n,page in enumerate(doc,1):
                txt=page.get_text()
                assert len(txt)>200 and not any(k in txt for k in ("\ufffd","\x00","??"))
                assert (page.rect.width,page.rect.height)==(612,792)
                words=page.get_text("words")
                box=[min(w[0] for w in words),min(w[1] for w in words),
                     max(w[2] for w in words),max(w[3] for w in words)]
                assert box[0]>27 and box[1]>20 and box[2]<585 and box[3]<764,box
                for f in page.get_fonts(full=True):
                    if f[0]>0:
                        _,ext,_,data=doc.extract_font(f[0])
                        assert data,f[3]
                        fonts[f[3].split("+")[-1]]=ext
                raster=dest/f"page-{n}.png"
                with Image.open(raster) as im:
                    gray=im.convert("L")
                    assert ImageStat.Stat(gray).stddev[0]>15
                    ink=round(sum(gray.histogram()[:180])/(im.width*im.height),4)
                pages.append(dict(page=n,text_chars=len(txt),word_bounds_pt=[round(x,1) for x in box],
                                  ink_fraction=ink,raster_sha256=hashlib.sha256(raster.read_bytes()).hexdigest()))
            all_text="".join(page.get_text().replace(" ","").replace("\n","") for page in doc)
            for s in (["Introduction","References","3.603","2.820"] if lang=="en" else
                      ["有界恢复年龄下的多作业检查点错峰保存","恢复正确性","参考文献","3.603","2.820"]):
                assert s.lower() in all_text.lower(),s
            result[lang]=dict(pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),pages=pages,
                              author=doc.metadata["author"],title=doc.metadata["title"],
                              embedded_fonts=fonts,render_dpi=115)
            thumbs=[]
            for n in range(1,len(doc)+1):
                with Image.open(dest/f"page-{n}.png") as pageim:
                    thumbs.append(pageim.convert("RGB").resize((618,800),Image.Resampling.LANCZOS))
            sheet=Image.new("RGB",(1256,815*((len(thumbs)+1)//2)),(205,209,213))
            for i,thumb in enumerate(thumbs):
                sheet.paste(thumb,((i%2)*628,(i//2)*815))
            sheet.save(scratch/f"{lang}-contact.png")
    (ROOT/"validation/pdf-layout.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print("Verified and rendered", {k:len(v["pages"]) for k,v in result.items()})


if __name__=="__main__":
    inspect()
