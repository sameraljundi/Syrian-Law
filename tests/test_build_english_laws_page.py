import csv
import tempfile
import unittest
from pathlib import Path

from utility.build_english_laws_page import (
    extract_registry_links,
    extract_english_law_links,
    render_html,
)


class EnglishLawPageTests(unittest.TestCase):
    def test_extracts_paired_direct_and_alternate_english_law_links(self):
        source = """
        <section class="entity">
          <h2>وزارة العدل</h2>
          <p class="source"><a href="https://moj.gov.sy">Official website</a></p>
          <ul>
            <li>
              <span class="tag">Law · File</span>
              <a href="https://moj.gov.sy/ar/law-12.pdf">القانون رقم 12 لعام 2024</a>
              <span class="language">Arabic</span>
              <a class="english-link" href="https://moj.gov.sy/en/law-12.pdf">English version</a>
              <details><ul>
                <li><a href="https://moj.gov.sy/en/law-12-copy.pdf">Law No. 12 of 2024</a>
                  <span class="language">en</span></li>
              </ul></details>
            </li>
            <li>
              <span class="tag">Decree · Page</span>
              <a href="https://moj.gov.sy/en/decree-7">Decree No. 7 of 2023</a>
              <span class="language">English</span>
            </li>
            <li>
              <span class="tag">Law · File</span>
              <a href="https://moj.gov.sy/ar/law-13.pdf">القانون رقم 13 لعام 2024</a>
              <span class="language">Arabic</span>
            </li>
            <li>
              <span class="tag">Decision · Page</span>
              <a href="https://moj.gov.sy/en/decision-5">Decision No. 5 of 2023</a>
              <span class="language">English</span>
            </li>
            <li>
              <span class="tag">Law · Page</span>
              <a href="https://moj.gov.sy/en/legislation">Legislation</a>
              <span class="language">English</span>
            </li>
            <li>
              <span class="tag">Law · Page</span>
              <a href="https://moj.gov.sy/en/faculty-of-law">Faculty of Law</a>
              <span class="language">English</span>
            </li>
          </ul>
        </section>
        """

        entries = extract_english_law_links(source)

        self.assertEqual(len(entries), 2)
        self.assertEqual(
            {
                url
                for entry in entries
                for url in [entry["url"], *entry["alternate_urls"]]
            },
            {
                "https://moj.gov.sy/en/law-12.pdf",
                "https://moj.gov.sy/en/law-12-copy.pdf",
                "https://moj.gov.sy/en/decree-7",
            },
        )
        paired = next(entry for entry in entries if entry["english_label"])
        self.assertEqual(paired["title"], "Law No. 12 of 2024")
        self.assertEqual(
            paired["alternate_urls"],
            ["https://moj.gov.sy/en/law-12-copy.pdf"],
        )
        self.assertEqual(paired["source_url"], "https://moj.gov.sy")

    def test_repairs_placeholder_and_mojibake_titles(self):
        source = """
        <section class="entity">
          <h2>Ministry of Energy</h2>
          <ul>
            <li><span class="tag">Decree · Page</span>
              <a href="https://energy.gov.sy/en/decree-189-of-2025">Decree 189 of 2025</a>
              <span class="language">English</span></li>
            <li><span class="tag">Decree · Page</span>
              <a href="https://energy.gov.sy/en/مرسوم-189-لعام-2025">English</a>
              <span class="language">English</span></li>
            <li><span class="tag">Decree · File</span>
              <a href="https://energy.gov.sy/en/decree-146.pdf">Ø§Ù„Ù…Ø±Ø³ÙˆÙ… 146</a>
              <span class="language">English</span></li>
          </ul>
        </section>
        """

        entries = extract_english_law_links(source)

        self.assertEqual(len(entries), 2)
        decree = next(entry for entry in entries if entry["title"].startswith("Decree 189"))
        self.assertEqual(decree["title"], "Decree 189 of 2025")
        self.assertEqual(
            decree["alternate_urls"],
            ["https://energy.gov.sy/en/مرسوم-189-لعام-2025"],
        )
        self.assertEqual(
            next(entry["title"] for entry in entries if entry is not decree),
            "decree 146",
        )

    def test_includes_registry_references_and_local_syria_law_pdfs(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
            root = Path(tmp)
            registry = root / "registry.csv"
            with registry.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=[
                    "Source_Name",
                    "Source_URL",
                    "Original_Authority",
                    "Original_Language",
                    "Domain_Secondary",
                ])
                writer.writeheader()
                writer.writerows([
                    {
                        "Source_Name": "SYRIA.LAW employment law",
                        "Source_URL": "https://www.syria.law/index.php/legislation/employment-law/",
                        "Original_Authority": "secondary legal guide",
                        "Original_Language": "English",
                        "Domain_Secondary": "Labor & Employment",
                    },
                    {
                        "Source_Name": "Ministry of Communications telecom law PDF",
                        "Source_URL": "https://moct.gov.sy/TelecomLawEnglish.pdf",
                        "Original_Authority": "official ministry PDF",
                        "Original_Language": "English",
                        "Domain_Secondary": "Telecommunications & IP",
                    },
                    {
                        "Source_Name": "Arabic-only law",
                        "Source_URL": "https://example.gov.sy/law",
                        "Original_Authority": "official ministry",
                        "Original_Language": "Arabic",
                        "Domain_Secondary": "Other",
                    },
                ])
            pdf_dir = root / "syria_law" / "legislation"
            pdf_dir.mkdir(parents=True)
            (pdf_dir / "Employment Law | SYRIA.LAW.pdf").touch()

            entries = extract_registry_links(registry, root / "syria_law")

        self.assertEqual(len(entries), 2)
        reference = next(entry for entry in entries if "syria.law" in entry["url"])
        self.assertEqual(reference["entity"], "Cross-government legal references")
        self.assertEqual(reference["category"], "Reference")
        self.assertEqual(reference["additional_links"][0]["label"], "Open downloaded SYRIA.LAW PDF")
        ministry = next(entry for entry in entries if "moct.gov.sy" in entry["url"])
        self.assertEqual(ministry["entity"], "Ministry of Communications")
        self.assertEqual(ministry["category"], "Law")

    def test_rendered_page_escapes_values_and_contains_search_controls(self):
        page = render_html([{
            "entity": "<script>bad</script>",
            "category": "Law",
            "title": "Law No. 1",
            "english_label": "",
            "url": "https://example.gov.sy/law?a=1&b=2",
            "alternate_urls": ["https://example.gov.sy/law-copy?a=1&b=2"],
            "source_url": "https://example.gov.sy",
        }], "government_laws.html")

        self.assertNotIn("<script>bad</script>", page)
        self.assertIn("Law No. 1", page)
        self.assertIn(
            '<section class="entity-group"><h2>&lt;script&gt;bad&lt;/script&gt;</h2>',
            page,
        )
        self.assertIn("type=\"search\"", page)
        self.assertIn('name="q"', page)
        self.assertIn('name="type"', page)
        self.assertIn('href="#main">Skip to content</a>', page)
        self.assertIn('<option value="Reference">References</option>', page)
        self.assertIn('id="no-results"', page)
        self.assertIn("https://example.gov.sy/law?a=1&amp;b=2", page)
        self.assertIn("Open alternate English source", page)
        self.assertIn("https://example.gov.sy/law-copy?a=1&amp;b=2", page)


if __name__ == "__main__":
    unittest.main()
