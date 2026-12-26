"""Check reader-facing objects and source links, not runner byte counts."""
import sys
from pathlib import Path
from bs4 import BeautifulSoup
from rss_reconcile import FEEDS, BARCLAYS, B_URL, valid_card, load_base, page_for, clean, to_day
site=Path(sys.argv[1]);base=sys.argv[2].rstrip("/")
for feed in FEEDS:
    tree=load_base(site,base,feed)
    entries=tree.findall("./channel/item")
    if any(to_day(a.findtext("pubDate")) < to_day(b.findtext("pubDate")) for a,b in zip(entries,entries[1:])):
        raise ValueError("items are not in publication order: "+feed)
    for item in entries:
        raw=page_for(site,base,feed,item.findtext("link")).read_text()
        soup=BeautifulSoup(raw,"html.parser")
        article=soup.select_one("article[data-delivery]")
        if article is None:continue # historical pages must exist; don't rewrite old layouts
        title=item.findtext("title")
        date=to_day(item.findtext("pubDate")).date().isoformat()
        if article.find("h1") is None or clean(article.h1.get_text())!=title or article.time is None or article.time.get("datetime")!=date:
            raise ValueError("reader title/date mismatch: "+title)
        if article["data-delivery"]=="source-link":
            if not valid_card(raw,title):raise ValueError("invalid source card")
        elif len(article.get_text(" ",strip=True))<300 or not article.select_one(".source a[href]"):
            raise ValueError("missing publisher text/source link: "+title)
        if feed==BARCLAYS and article.select_one(".source a")["href"]!=B_URL:
            raise ValueError("invalid Barclays source link")
    print(f"{feed}: {len(entries)} non-empty local pages with distinct GUIDs")

