import unittest
from build_research_listings import pitchbook, carlyle
from build_citadel_market_insights_feed import CATEGORY_CARD_RE


class PublicCards(unittest.TestCase):
    def test_pitchbook(self):
        page = """- [ Research<h3>Q4 note</h3>

  A short summary.

  Q4 2026|December 11, 2026Learn more ](https://pitchbook.com/news/reports/q4-note)
- [<h3>Technology</h3>Topic overview](https://pitchbook.com/news/reports/technology)"""
        rows = list(pitchbook(page))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1:], ('Q4 note', 'A short summary.', 'Fri, 11 Dec 2026 00:00:00 GMT'))
        self.assertFalse(list(pitchbook(page.replace('pitchbook.com', 'example.org'))))

    def test_carlyle(self):
        page = '## [Credit outlook](https://www.carlyle.com/global-insights/credit-outlook)\n\nA summary of conditions in private credit markets.\n\n[Read more](url)'
        self.assertEqual(list(carlyle(page))[0][2], 'A summary of conditions in private credit markets.')
        self.assertFalse(list(carlyle('Title: Just a moment...')))

    def test_citadel(self):
        root = 'https://www.citadelsecurities.com/news-and-insights/'
        card = f'[]({root}macro-thoughts/note/)\n\n![Chart](https://example.org/chart)\n\n### New note\n\nSeries:\n\n[Macro Thoughts]({root}macro-thoughts/)'
        self.assertEqual(CATEGORY_CARD_RE.search(card)[2], 'New note')
        self.assertIsNone(CATEGORY_CARD_RE.search(card.replace('www.citadelsecurities.com', 'example.org')))


if __name__ == '__main__':
    unittest.main()
