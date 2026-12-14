"""Public Markdown representations of the institutions' public pages."""
import requests


def versions(url):
    for reader in ('https://markdown.new/', 'https://r.jina.ai/'):
        try:
            response = requests.get(reader + url, timeout=(8, 35))
            response.raise_for_status()
            response.encoding = 'utf-8'
            text = response.text.replace('\r', '')
            if len(text) < 700 or any(x in text[:900] for x in (
                'Just a moment', 'Performing security verification',
                'Attention Required!', 'Target URL returned error 403')):
                raise ValueError('verification page or incomplete response')
            print(f'[source] {reader}{url} {len(text)} chars')
            yield text
        except (requests.RequestException, ValueError) as exc:
            print(f'[source] {reader}{url}: {exc}')
