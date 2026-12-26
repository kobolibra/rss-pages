"""Safely restore a complete deployed artifact for a narrow patch, or verified source baselines."""
import concurrent.futures
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tarfile
from urllib.parse import urljoin
from xml.etree import ElementTree as ET
from bs4 import BeautifulSoup
from rss_reconcile import FEEDS, get, page_for, load_base
from requests.exceptions import Timeout, ConnectionError, HTTPError

def restore_tar(tar, dest, full):
    extracted=0
    with tarfile.open(tar) as bundle:
        for m in bundle:
            pp=PurePosixPath(m.name)
            if pp.is_absolute() or ".." in pp.parts or not (m.isfile() or m.isdir()):
                raise ValueError("unsafe Pages archive member")
            if not m.isfile():continue
            name=pp.as_posix()
            if not full and name != "source-health.json" and not any(name == f+".xml" or name.startswith(("item/"+f+"/","assets/"+f+"/")) for f in FEEDS):continue
            path=dest/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with bundle.extractfile(m) as src, path.open("wb") as out:shutil.copyfileobj(src,out)
            extracted+=1
    if not extracted or full and not (dest/"index.html").is_file():
        raise RuntimeError("incomplete Pages artifact")

def published(url):
    for attempt in range(3):
        try:
            return get(url)
        except (Timeout, ConnectionError):
            if attempt==2:raise

def hydrate(site,base,feed):
    raw=published(base+"/"+feed+".xml")
    nodes=ET.fromstring(raw).findall("./channel/item")
    if not nodes:raise RuntimeError("empty production baseline")
    def restore(it):
        url=it.findtext("link",""); dest=page_for(site,base,feed,url); page=published(url)
        soup=BeautifulSoup(page,"html.parser")
        if not soup.select_one("article h1, h1"):raise RuntimeError("invalid production reader page")
        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(page)
        for img in soup.select("img[src]"):
            src=urljoin(url,img["src"])
            if not src.startswith(base+"/"): continue
            rel=src[len(base)+1:]
            if not re.fullmatch(r"[A-Za-z0-9_./%~-]+",rel) or ".." in PurePosixPath(rel).parts:
                raise ValueError("unsafe local image URL")
            out=site/rel; out.parent.mkdir(parents=True,exist_ok=True);
            try:
                data=published(src)
            except HTTPError as exc:
                if exc.response is None or exc.response.status_code not in (404,410):raise
                # Preserve a pre-existing absent illustration, not a fabricated replacement.
                # This is not a reason to drop an otherwise available historic article.
                print("::warning::Previously published illustration already unavailable:",src)
            else:
                out.write_bytes(data)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(restore,nodes))
    (site/(feed+".xml")).write_bytes(raw)

def main():
    site,base,mode=sys.argv[1:4];site=Path(site);site.mkdir(parents=True,exist_ok=True)
    if len(sys.argv)>4 and Path(sys.argv[4]).is_file():
        restore_tar(sys.argv[4],site,mode=="retry")
    elif mode=="full":
        for feed in FEEDS:hydrate(site,base,feed)
    else:raise RuntimeError("targeted deployment requires complete prior Pages artifact")
    for feed in FEEDS:load_base(site,base,feed)
if __name__=="__main__":main()

