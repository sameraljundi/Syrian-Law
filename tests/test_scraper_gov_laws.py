import unittest

from utility.scraper_gov_laws import (
    Entity,
    CrawlResult,
    group_language_links,
    has_legal_term,
    _language,
    _reference_key,
    parse_official_sites,
    render_html,
)


class GovernmentLawIndexTests(unittest.TestCase):
    def test_directory_extraction_uses_only_official_site_links(self):
        markup = """
        <h3><a href="/ministries/justice">وزارة العدل</a></h3>
        <a title="الموقع الرسمي" href="https://moj.gov.sy">website</a>
        <a title="تويتر" href="https://x.com/example">social account</a>
        <section>
          <div><h2 id="all-syofficial-index-heading">فهرس الجهات والحسابات الرسمية</h2></div>
          <ul>
            <li><a href="https://cofc.gov.sy">الجهاز المركزي للرقابة المالية</a></li>
            <li><a href="https://x.com/example">حساب اجتماعي</a></li>
            <li><a href="/ministries/presidency">رئاسة الجمهورية</a></li>
          </ul>
        </section>
        """

        entities = parse_official_sites(markup)

        self.assertEqual(len(entities), 2)
        self.assertEqual(entities[0].name, "وزارة العدل")
        self.assertEqual(entities[0].website, "https://moj.gov.sy")
        self.assertEqual(entities[0].profile, "https://syrian.zone/ministries/justice")
        self.assertEqual(entities[1].name, "الجهاز المركزي للرقابة المالية")
        self.assertEqual(entities[1].website, "https://cofc.gov.sy")

    def test_legal_terms_match_arabic_and_english(self):
        self.assertTrue(has_legal_term("قانون الاستثمار"))
        self.assertTrue(has_legal_term("Decree No. 12"))
        self.assertFalse(has_legal_term("Latest news"))

    def test_language_and_reference_detection_support_translated_titles(self):
        self.assertEqual(_language("English", "https://example.gov.sy/en/laws", "قوانين"), "en")
        self.assertEqual(
            _reference_key("المرسوم رقم ١٢ لعام ٢٠٢٥", "https://example.gov.sy/ar/12.pdf", "decree"),
            "decree:12:2025",
        )
        self.assertEqual(
            _reference_key("Decree No. 12 of 2025", "https://example.gov.sy/en/12.pdf", "decree"),
            "decree:12:2025",
        )
        self.assertEqual(
            _language("", "https://example.gov.sy/ar/%D8%A7%D9%84%D9%85%D8%B1%D8%B3%D9%88%D9%85-12", ""),
            "ar",
        )
        self.assertEqual(
            _language("12", "https://example.gov.sy/ar/decisions/12", ""),
            "ar",
        )
        self.assertEqual(
            _reference_key(
                "",
                "https://example.gov.sy/ar/%D8%A7%D9%84%D9%85%D8%B1%D8%B3%D9%88%D9%85-12-%D9%84%D8%B9%D8%A7%D9%85-2025",
                "decree",
            ),
            "decree:12:2025",
        )

    def test_matching_arabic_and_english_documents_share_one_entry(self):
        links = [
            {
                "title": "المرسوم رقم 12 لعام 2025",
                "url": "https://example.gov.sy/ar/12.pdf",
                "language": "ar",
                "reference": "decree:12:2025",
                "category": "decree",
                "kind": "document",
            },
            {
                "title": "Decree No. 12 of 2025",
                "url": "https://example.gov.sy/en/12.pdf",
                "language": "en",
                "reference": "decree:12:2025",
                "category": "decree",
                "kind": "document",
            },
            {
                "title": "المرسوم رقم 12 لعام 2025 - نسخة أخرى",
                "url": "https://archive.example.gov.sy/12.pdf",
                "language": "ar",
                "reference": "decree:12:2025",
                "category": "decree",
                "kind": "document",
            },
        ]

        grouped = group_language_links(links)

        self.assertEqual(len(grouped), 1)
        self.assertEqual(grouped[0]["arabic_url"], links[0]["url"])
        self.assertEqual(grouped[0]["english_url"], links[1]["url"])
        page = render_html([CrawlResult(
            entity=Entity(name="Ministry", website="https://example.gov.sy"),
            links=grouped,
        )])
        self.assertIn(links[2]["url"], page)

    def test_html_escapes_entity_names_and_preserves_link(self):
        result = CrawlResult(
            entity=Entity(name="<script>alert(1)</script>", website="https://example.gov.sy"),
            links=[{
                "title": "Law No. 1",
                "url": "https://example.gov.sy/law.pdf",
                "language": "en",
                "category": "law",
                "kind": "document",
            }],
        )

        page = render_html([result])

        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("https://example.gov.sy/law.pdf", page)


if __name__ == "__main__":
    unittest.main()
