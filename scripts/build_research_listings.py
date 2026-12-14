"""Build source-linked RSS from official listing cards only."""
import hashlib
import html
import os
import re
import sys
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
import xml.etree.ElementTree as ET

import requests
import yaml
from public_markdown import versions

DATE = r'[A-Z][a-z]+ \d{1,2}, 20\d\d'


def date(s):
    try:
        return format_datetime(datetime.strptime(s, '%B %d, %Y').replace(tzinfo=timezone.utc), usegmt=True)
    except ValueError:
        return ''


def pitchbook(text):
    for card in re.split(r'Research\s*(?:<h3>|###\s+)', text)[1:]:
        match = re.match(
            rf'(.+?)(?:</h3>|\n)\s*(.+?)\n+\s*(?:[^\n|]+\|\s*)?({DATE})\s*Learn more'
            r'[^\]]*\]\((https://pitchbook\.com/news/reports/[\w-]+/?)\)', card, re.S)
        if match:
            title, desc, day, link = match.groups()
            if date(day) and len(desc) < 1200:
                yield link, title, desc, date(day)


def carlyle(text):
    for m in re.finditer(r'^##\s+\[([^\]]+)\]\((https://www\.carlyle\.com/[\w/-]+)\)', text, re.M):
        title, link = m.groups()
        body = text[m.end():].strip().split('[Read more')[0]
        desc = next((s.strip() for s in body.splitlines() if len(s) > 35 and not s.startswith(('![', '[', '#'))), '')
        yield link, title, desc, ''


def article_date(link):
    for page in versions(link):
        m = re.search(rf'^[ \t]*({DATE})[ \t]*, page, re.M)
        if m and date(m[1]):
            return date(m[1])
    return ''


def build(name):
    config = yaml.safe_load(Path(f'feeds/{name}.yaml').read_text())
    url = config['source']['url']
    parser = carlyle if name == 'carlyle_insights' else pitchbook
    rows = {}
    for page in versions(url):
        rows = {link: (title, desc, day) for link, title, desc, day in parser(page)}
        if len(rows) >= 5:
            break
        print(f'{name}: rejected incomplete listing ({len(rows)} cards)')
    else:
        raise ValueError(f'{name}: no usable listing')

    previous = {}
    if live := os.getenv('WEB_TO_RSS_LIVE_FEED_URL'):
        response = requests.get(live, timeout=30)
        if response.status_code != 404:
            response.raise_for_status()
            previous = {it.findtext('link'): it for it in ET.fromstring(response.content).findall('./channel/item')}
    items = []
    for link, (title, desc, day) in rows.items():
        old = previous.pop(link, None)
        guid = hashlib.md5((title + link).encode()).hexdigest()
        if old is not None:
            guid = old.findtext('guid') or guid
            day = old.findtext('pubDate') or day
            desc = desc or old.findtext('description')
        if not day and parser is carlyle:
            day = article_date(link)
        it = ET.Element('item')
        for key, value in [('title', html.unescape(title.strip())), ('link', link),
                           ('description', html.escape(html.unescape(desc or title))), ('pubDate', day)]:
            if value:
                ET.SubElement(it, key).text = value
        ET.SubElement(it, 'guid', isPermaLink='false').text = guid
        items.append(it)

    def published(item):
        return parsedate_to_datetime(item.findtext('pubDate')).timestamp() if item.findtext('pubDate') else 0

    print(f'{name}: {len(items)} verified cards, {sum(not published(i) for i in items)} undated')
    items.sort(key=published, reverse=True)
    items.extend(previous.values())
    root = ET.Element('rss', version='2.0')
    channel = ET.SubElement(root, 'channel')
    for k, v in config['output']['channel'].items():
        ET.SubElement(channel, k).text = v
    channel.extend(items[:config['settings']['max_items']])
    out = Path('feeds/output')
    out.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(out / f'{name}.xml', encoding='utf-8', xml_declaration=True)


if __name__ == '__main__':
    build(sys.argv[1])
, page, re.M)
        if m and date(m[1]):
            return date(m[1])
    return ''


def build(name):
    config = yaml.safe_load(Path(f'feeds/{name}.yaml').read_text())
    url = config['source']['url']
    parser = carlyle if name == 'carlyle_insights' else pitchbook
    rows = {}
    for page in versions(url):
        rows = {link: (title, desc, day) for link, title, desc, day in parser(page)}
        if len(rows) >= 5:
            break
        print(f'{name}: rejected incomplete listing ({len(rows)} cards)')
    else:
        raise ValueError(f'{name}: no usable listing')

    previous = {}
    if live := os.getenv('WEB_TO_RSS_LIVE_FEED_URL'):
        response = requests.get(live, timeout=30)
        if response.status_code != 404:
            response.raise_for_status()
            previous = {it.findtext('link'): it for it in ET.fromstring(response.content).findall('./channel/item')}
    items = []
    for link, (title, desc, day) in rows.items():
        old = previous.pop(link, None)
        guid = hashlib.md5((title + link).encode()).hexdigest()
        if old is not None:
            guid = old.findtext('guid') or guid
            day = old.findtext('pubDate') or day
            desc = desc or old.findtext('description')
        if not day and parser is carlyle:
            day = article_date(link)
        it = ET.Element('item')
        for key, value in [('title', html.unescape(title.strip())), ('link', link),
                           ('description', html.escape(html.unescape(desc or title))), ('pubDate', day)]:
            if value:
                ET.SubElement(it, key).text = value
        ET.SubElement(it, 'guid', isPermaLink='false').text = guid
        items.append(it)

    def published(item):
        return parsedate_to_datetime(item.findtext('pubDate')).timestamp() if item.findtext('pubDate') else 0

    print(f'{name}: {len(items)} verified cards, {sum(not published(i) for i in items)} undated')
    items.extend(previous.values())
    items.sort(key=published, reverse=True)
    root = ET.Element('rss', version='2.0')
    channel = ET.SubElement(root, 'channel')
    for k, v in config['output']['channel'].items():
        ET.SubElement(channel, k).text = v
    channel.extend(items[:config['settings']['max_items']])
    out = Path('feeds/output')
    out.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(out / f'{name}.xml', encoding='utf-8', xml_declaration=True)


if __name__ == '__main__':
    build(sys.argv[1])
