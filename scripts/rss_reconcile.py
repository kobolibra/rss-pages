"""Reconcile two feeds against publisher evidence without changing their public identities."""
from __future__ import annotations
import html
import json
import re
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

CITADEL = "citadel_market_insights"
BARCLAYS = "barclays_weekly_insights"
FEEDS = (CITADEL, BARCLAYS)
C_HOST = "www.citadelsecurities.com"
C_FEED = "https://www.citadelsecurities.com/news-and-insights/category/market-insights/feed/"
B_URL = "https://www.ib.barclays/research/weekly-global-economic-insights.html"
SERIES = r"(?:macro-thoughts|global-market-intelligence|global-macro-strategy)"
SOURCE = re.compile(r"https://www\.citadelsecurities\.com/news-and-insights/" + SERIES + r"/[a-z0-9-]+/?")
LEDGER = Path(__file__).resolve().parents[1] / "feeds/citadel_verified_publications.json"
EDITION = re.compile(r"(.+?)\s*[|｜]\s*(\d{1,2}\s+[A-Za-z]+\s+20\d{2})$")
TITLES = {CITADEL: "Citadel Securities Market Insights", BARCLAYS: "Barclays Weekly Insights"}
BLOCK = ("just a moment...", "performing security verification", "access denied", "verify you are human")
UTC = timezone.utc


def get(url):
    # HTTP denial is definitive. Do not relay the request through another host.
    r = requests.get(url, timeout=(20, 35), headers={"User-Agent": "RSS-Pages/1.0 (+https://github.com/kobolibra/rss-pages)"})
    r.raise_for_status()
    if r.headers.get("cf-mitigated") == "challenge" or r.content.lstrip()[:4000].lower().find(b"<title>just a moment") >= 0:
        raise ValueError("publisher verification page")
    if urlparse(r.url).hostname != urlparse(url).hostname:
        raise ValueError("unexpected publisher redirect")
    return r.content


def clean(s):
    return " ".join(s.split())


def to_day(value):
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def safe_blocks(elements):
    out, texts = [], []
    for tag in elements:
        name = tag.name
        if name in ("ol", "ul"):
            lis = [clean(n.get_text(" ", strip=True)) for n in tag.find_all("li", recursive=False)]
            if lis:
                out.append("<" + name + ">" + "".join("<li>" + html.escape(s) + "</li>" for s in lis) + "</" + name + ">")
                texts.extend(lis)
        elif name in ("p", "h2", "h3", "h4", "blockquote"):
            s = clean(tag.get_text(" ", strip=True))
            if s:
                out.append(f"<{name}>{html.escape(s)}</{name}>")
                texts.append(s)
    return "\n".join(out), texts


def parse_barclays(raw):
    soup = BeautifulSoup(raw, "html.parser")
    editions = []
    for heading in soup.find_all("h2"):
        label = clean(heading.get_text(" ", strip=True))
        match = EDITION.fullmatch(label)
        if not match:
            continue
        date = datetime.strptime(match[2], "%d %B %Y").replace(tzinfo=UTC)
        siblings = []
        for node in heading.find_next_siblings():
            if node.name in ("h1", "h2") or "get the latest report" in node.get_text(" ",strip=True).lower()[:36]:
                break
            if node.name in ("p","ul","ol","h3"):
                siblings.append(node)
        body, texts = safe_blocks(siblings)
        if len(" ".join(texts)) < 300 or not any(n.name in ("ul", "ol", "p") for n in siblings):
            raise ValueError("dated Barclays edition has no usable editorial body")
        title = match[1].strip()
        # Historical slugs were made from the complete publisher heading, date included when present.
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", label).strip("-").lower()
        editions.append(dict(title=title, slug=slug, date=date, source=B_URL, summary=texts[0], body=body, kind="full"))
    if not editions:
        raise ValueError("no dated Barclays edition")
    latest = max(editions, key=lambda x: x["date"])
    if len({e["slug"] for e in editions if e["date"] == latest["date"]}) != 1:
        raise ValueError("ambiguous Barclays edition")
    return latest


def card(url, title, date, summary):
    if not SOURCE.fullmatch(url) or not title.strip() or not summary.strip():
        raise ValueError("invalid Citadel publication record")
    return dict(title=title.strip(), slug=url.rstrip("/").split("/")[-1], date=to_day(date),
                source=url, summary=clean(summary), body="", kind="source-link")


def parse_citadel(raw):
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("publisher did not return an RSS channel")
    result = []
    for item in channel.findall("item"):
        url = (item.findtext("link") or "").strip()
        if not SOURCE.fullmatch(url):
            continue
        title, date = item.findtext("title") or "", item.findtext("pubDate") or ""
        desc = clean(BeautifulSoup(item.findtext("description") or "", "html.parser").get_text(" ", strip=True))
        rec = card(url, title, date, desc or f"Citadel Securities published this Market Insights article on {to_day(date):%B %d, %Y}. Follow the original article link for the publisher’s analysis.")
        encoded = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
        if encoded:
            region = BeautifulSoup(encoded, "html.parser")
            blocks = [b for b in region.find_all(["p","h2","h3","ol","ul","blockquote"]) if not b.find_parent(["p","ol","ul","blockquote"])]
            body, texts = safe_blocks(blocks)
            if len(" ".join(texts)) >= 400 and not any(b in " ".join(texts).lower()[:500] for b in BLOCK):
                rec.update(body=body, kind="full")
        result.append(rec)
    if not result:
        raise ValueError("no dated, in-scope records in publisher RSS")
    return result


def hydrate_citadel(rec):
    if rec["kind"] == "full":
        return rec
    soup = BeautifulSoup(get(rec["source"]), "html.parser")
    article = soup.find("article")
    heading = article.find("h1") if article else None
    if not heading or clean(heading.get_text(" ",strip=True)).casefold() != clean(rec["title"]).casefold():
        return rec
    for extra in article.select("aside, nav, footer, script, form, style"):
        extra.decompose()
    body, texts = safe_blocks([b for b in article.find_all(["p","ol","ul","blockquote","h2","h3"]) if not b.find_parent(["p","ol","ul","blockquote"])])
    if len(" ".join(texts)) >= 400 and not any(b in " ".join(texts).lower()[:500] for b in BLOCK):
        return dict(rec, body=body, kind="full")
    return rec


def render(record):
    e = html.escape
    t, u, date = e(record["title"]), e(record["source"], quote=True), record["date"].date().isoformat()
    body = record["body"] if record["kind"] == "full" else ("<p>"+e(record["summary"])+'</p><p>Source link only. The full article is not reproduced here.</p>')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{t}</title>
<link rel="canonical" href="{u}"><style>body{{max-width:48rem;margin:3rem auto;padding:0 1.25rem;font:1.1rem/1.65 Georgia,serif;color:#192532}}h1{{line-height:1.2}}a{{color:#145886}}li{{margin:.6rem 0}}</style></head><body>
<article data-delivery="{record["kind"]}"><h1>{t}</h1><time datetime="{date}">{date}</time>{body}<p class="source"><a href="{u}">Read the original article at the publisher</a></p></article></body></html>'''


def valid_card(markup, title):
    soup = BeautifulSoup(markup, "html.parser")
    tag = soup.select_one('article[data-delivery="source-link"]')
    if not tag:
        return False
    anchor, time, h1 = tag.select_one(".source a[href]"), tag.find("time"), tag.find("h1")
    if not(anchor and time and h1 and clean(h1.get_text()) == clean(title) and SOURCE.fullmatch(anchor["href"]) and "Source link only." in tag.get_text(" ", strip=True)):
        return False
    try:
        to_day(time["datetime"])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def page_for(site, base, feed, url):
    prefix = f"{base}/item/{feed}/"
    if not url.startswith(prefix) or not re.fullmatch(r"[a-zA-Z0-9_%.-]+/", url[len(prefix):]) or url[len(prefix):].strip("/") in (".",".."):
        raise ValueError("invalid local item permalink")
    return site / "item" / feed / url[len(prefix):] / "index.html"


def load_base(site, base, feed):
    path = site / (feed + ".xml")
    root = ET.parse(path) if path.exists() else None
    if root is None or not root.findall("./channel/item"):
        raise RuntimeError("missing previous production feed; refusing to replace with partial history")
    ids = set()
    for item in root.findall("./channel/item"):
        url, guid = item.findtext("link",""),item.findtext("guid","")
        p = page_for(site, base, feed, url)
        if guid in ids or not guid or not p.is_file() or not p.stat().st_size:
            raise RuntimeError(f"invalid production baseline: {feed}: {url}")
        ids.add(guid)
    return root


def apply_records(site, base, feed, tree, records):
    channel = tree.find("./channel")
    old = {item.findtext("link"):item for item in channel.findall("item")}
    changed = False
    if feed == CITADEL:
        summary = channel.find("description")
        label = "Citadel Securities Market Insights: reader pages with publisher text when available and clearly labelled original-source links otherwise."
        if summary is not None and summary.text != label:
            summary.text = label
            changed = True
    cutoff = max(to_day(i.findtext("pubDate")) for i in old.values())
    for r in records:
        if feed == BARCLAYS and r["date"].date() < cutoff.date():
            raise ValueError("publisher edition predates deployed Barclays issue")
        url = f'{base}/item/{feed}/{r["slug"]}/'
        # Reuse existing URL & GUID if an older generator omitted the issue date from its slug.
        if feed == BARCLAYS and url not in old:
            for prior, item in old.items():
                if clean(item.findtext("title", "")).casefold() in (r["title"].casefold(), f'{r["title"]} | {r["date"]:%d %B %Y}'.casefold()):
                    url = prior
                    break
        p = page_for(site, base, feed, url)
        if url in old and r["kind"] == "source-link" and not valid_card(p.read_text(),old[url].findtext("title")):
            continue  # never downgrade a published full-text page
        page = render(r).encode()
        if not p.exists() or p.read_bytes() != page:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(page)
            changed = True
        if url not in old:
            item = ET.Element("item")
            ET.SubElement(item,"guid",isPermaLink="true").text = url
            old[url] = item
            changed = True
        item = old[url]
        fields = {"title":r["title"],"link":url,"pubDate":format_datetime(r["date"],usegmt=True),"description":r["summary"]}
        for k,v in fields.items():
            element = item.find(k)
            if element is None:
                element = ET.SubElement(item,k)
            if element.text != v:
                element.text = v
                changed = True
    if not changed:
        return False
    for it in list(channel.findall("item")):
        channel.remove(it)
    for it in sorted(old.values(),key=lambda x:to_day(x.findtext("pubDate")), reverse=True)[:64]:
        channel.append(it)
    stamp = channel.find("lastBuildDate")
    if stamp is not None:
        stamp.text = format_datetime(datetime.now(UTC),usegmt=True)
    ET.indent(tree,space="  ")
    tree.write(site/(feed+".xml"),encoding="utf-8",xml_declaration=True)
    return True


def run_one(site, base, feed):
    # Start from the immutable deployed artifact; fail closed if it cannot be verified.
    tree = load_base(site,base,feed)
    note = ""
    if feed == CITADEL:
        curated = [card(**row) for row in json.loads(LEDGER.read_text())]
        records = {r["source"]:r for r in curated}
        try:
            verified = parse_citadel(get(C_FEED))
        except (requests.RequestException, ValueError, ET.ParseError) as exc:
            verified = []
            note = "publisher listing unavailable: " + str(exc)[:220]
        by_url = {r["source"]: r for r in verified}
        newest_deployed = max(to_day(it.findtext("pubDate")).date() for it in tree.findall("./channel/item"))
        if verified and max(r["date"].date() for r in verified) < max(newest_deployed, *(r["date"].date() for r in curated)):
            note = "publisher listing older than a known publication"
        records.update(by_url)
        blocked = not verified
        missing_text = 0
        for url, rec in records.items():
            if rec["kind"] == "full":
                continue
            p = site/"item"/feed/rec["slug"]/"index.html"
            if p.is_file() and not valid_card(p.read_text(),rec["title"]):
                continue  # an existing full-text page has higher evidence than a listing card
            if not blocked:
                try:
                    rec = hydrate_citadel(rec)
                except requests.HTTPError as exc:
                    if exc.response is not None and exc.response.status_code in (401, 403, 429):
                        blocked = True  # respect a denial; no proxy or probing all other articles
                    note = "publisher full text unavailable: " + str(exc)[:220]
                except (requests.RequestException,ValueError) as exc:
                    note = "publisher full text unavailable: " + str(exc)[:220]
                records[url] = rec
            missing_text += rec["kind"] == "source-link"
        if missing_text:
            note = note or f"{missing_text} known publications available as original-source links only"
        records = list(records.values())
    else:
        try:
            records = [parse_barclays(get(B_URL))]
        except (requests.RequestException,ValueError) as exc:
            records = []
            note = "publisher edition unavailable: " + str(exc)[:220]
    changed = apply_records(site,base,feed,tree,records)
    return {"state":"degraded" if note else ("updated" if changed else "verified_unchanged"),"changed":changed,"reason":note}


def main():
    import argparse, os
    p=argparse.ArgumentParser()
    p.add_argument("site",type=Path); p.add_argument("base"); p.add_argument("feeds",nargs="+",choices=FEEDS)
    a=p.parse_args(); site=a.site; base=a.base.rstrip("/")
    health_path=site/"source-health.json"
    health=json.loads(health_path.read_text()) if health_path.is_file() else {"schema":1,"sources":{}}
    changed=False
    for feed in a.feeds:
        result=run_one(site,base,feed)
        old_state=health["sources"].get(feed,{}).get("state")
        # Publish state transitions once, but never churn on unchanged repeated denials.
        changed |= bool(result["changed"] or old_state is None or (old_state=="degraded") != (result["state"]=="degraded"))
        health["sources"][feed]=result
        print(feed,result,flush=True)
        if result["state"]=="degraded":
            print(f"::warning::{feed}: {result['reason']}")
    health["run_id"]=os.environ.get("GITHUB_RUN_ID","local")
    health_path.write_text(json.dumps(health,indent=2)+"\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            print("changed="+str(bool(changed)).lower(),file=f)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
            for feed in a.feeds:
                res=health["sources"][feed];print(f"- {feed}: **{res['state']}**; public content changed: {res['changed']}. {res['reason']}",file=f)


if __name__ == "__main__":
    main()

