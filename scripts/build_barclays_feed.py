"""Compatibility entry point: restore the real feed, then reconcile with the publisher."""
import sys
from pathlib import Path
from rss_base import hydrate
from rss_reconcile import BARCLAYS, run_one

if __name__=="__main__":
    site,base=Path(sys.argv[1]),sys.argv[2].rstrip("/")
    site.mkdir(parents=True,exist_ok=True)
    hydrate(site,base,BARCLAYS)
    print(run_one(site,base,BARCLAYS))
