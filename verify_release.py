"""Validate each file of a clean checkout or an archived GitHub/Zenodo ZIP."""
import argparse
import hashlib
import re
import zipfile
from pathlib import Path, PurePosixPath


def sha(data):
    return hashlib.sha256(data).hexdigest()


def name_ok(name):
    p=PurePosixPath(name)
    return (not p.is_absolute() and p.as_posix()==name and ".." not in p.parts and
            bool(p.parts) and not any(c in name for c in ("\\",":","\x00")))


def manifest(data):
    expected={}
    for line in data.decode("utf8").splitlines():
        h,name=line.split("  ",1)
        if not re.fullmatch("[a-f0-9]{64}",h) or not name_ok(name) or name in expected or name=="SHA256SUMS":
            raise ValueError("Invalid manifest entry")
        expected[name]=h
    required={"paper/en.pdf","paper/zh.pdf","paper/en.tex","paper/zh.tex","paper/references.bib",
              "proof/Recovery.lean","AUDIT.md","CITATION.cff",".zenodo.json","reproduce.py","verify_release.py"}
    if not required.issubset(expected):
        raise ValueError("Release is missing required deliverables")
    return expected


def verify_zip(path, trusted):
    expected=manifest(trusted)
    with zipfile.ZipFile(path) as z:
        files=[f.filename for f in z.infolist() if not f.is_dir()]
        if len(files)!=len(set(files)) or not all(name_ok(f) for f in files):
            raise ValueError("Unsafe or duplicate archive path")
        manifests=[s for s in files if PurePosixPath(s).name=="SHA256SUMS"]
        if len(manifests)!=1 or z.read(manifests[0])!=trusted:
            raise ValueError("Archive manifest differs from the reviewed manifest")
        prefix=manifests[0][:-len("SHA256SUMS")]
        if set(files)!={prefix+n for n in [*expected,"SHA256SUMS"]}:
            raise ValueError("Missing or extra payload files")
        for name,h in expected.items():
            if sha(z.read(prefix+name))!=h:
                raise ValueError(name)
    return len(expected)+1


def verify_tree(root, trusted):
    expected=manifest(trusted)
    for name,h in expected.items():
        p=root/name
        if p.is_symlink() or sha(p.read_bytes())!=h:
            raise ValueError(name)
    return len(expected)+1


if __name__=="__main__":
    p=argparse.ArgumentParser(__doc__)
    p.add_argument("--zip",type=Path)
    p.add_argument("--manifest",type=Path,default=Path(__file__).resolve().with_name("SHA256SUMS"))
    a=p.parse_args()
    m=a.manifest.read_bytes()
    n=verify_zip(a.zip,m) if a.zip else verify_tree(a.manifest.parent,m)
    print(f"{n} files verified, including SHA256SUMS; manifest SHA-256 {sha(m)}")
