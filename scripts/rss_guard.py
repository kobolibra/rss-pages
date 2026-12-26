"""Fail a scoped deployment if any unrelated byte, file path or referenced feed changes."""
import hashlib
import json
import sys
from pathlib import Path
from rss_reconcile import FEEDS

def inventory(site, feeds):
    if not feeds or not set(feeds)<=set(FEEDS):
        raise ValueError("invalid recovery scope")
    result={}
    for p in sorted(site.rglob("*")):
        if not p.is_file():continue
        rel=p.relative_to(site).as_posix()
        if rel=="source-health.json" or any(rel==f+".xml" or rel.startswith("item/"+f+"/") for f in feeds):
            continue
        with p.open("rb") as fh:
            result[rel]=hashlib.file_digest(fh,"sha256").hexdigest()
    if "index.html" not in result or not any(k.endswith(".xml") for k in result):
        raise ValueError("not a complete production baseline")
    return result

def assert_same(a,b):
    changed=[p for p in sorted(a.keys()|b.keys()) if a.get(p)!=b.get(p)]
    if changed:
        raise RuntimeError("unrelated files changed; refusing to deploy: "+", ".join(changed[:10]))
    print(f"Verified {len(a)} unrelated files byte-for-byte, including {sum(x.endswith('.xml') for x in a)} XML feeds.")

if __name__=="__main__":
    op,site,path,*feeds=sys.argv[1:];m=inventory(Path(site),feeds)
    if op=="snapshot":Path(path).write_text(json.dumps(m))
    elif op=="verify":assert_same(json.loads(Path(path).read_text()),m)
    else:raise ValueError(op)

