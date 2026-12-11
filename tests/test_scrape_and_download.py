import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "syr-legal-ai-resources"
    / "scrape_and_download.py"
)
SPEC = importlib.util.spec_from_file_location("scrape_and_download", MODULE_PATH)
scraper_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = scraper_module
SPEC.loader.exec_module(scraper_module)


class FakeResponse:
    headers = {
        "Content-Type": "application/pdf",
        "Content-Disposition": 'attachment; filename="law.pdf"',
    }

    def __init__(self, url):
        self.url = url

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b"%PDF-1.7\nlaw"

    def close(self):
        pass


class FakeSession:
    def get(self, url, **kwargs):
        return FakeResponse(url)


class AllowRobots:
    @staticmethod
    def can_fetch(user_agent, url):
        return True


class ScrapeAndDownloadTests(unittest.TestCase):
    def test_registered_urls_keep_current_official_overrides(self):
        sources = scraper_module.load_sources()
        by_id = {source.document_id: source for source in sources}

        self.assertEqual(len(sources), 68)
        self.assertEqual(
            by_id["SYR-DOC-0003"].registered_url,
            "https://dev.moad.gov.sy/legislation",
        )
        self.assertEqual(by_id["SYR-DOC-0003"].url, "https://moad.gov.sy/legislation")
        self.assertEqual(by_id["SYR-DOC-0059"].url, "https://moenergy.gov.sy/ar")

    def test_site_crawling_does_not_spider_unrelated_official_domains(self):
        self.assertTrue(scraper_module.RegistryScraper._same_site(
            "https://docs.example.gov.sy/laws", "https://example.gov.sy"
        ))
        self.assertFalse(scraper_module.RegistryScraper._same_site(
            "https://other.gov.sy/laws", "https://example.gov.sy"
        ))
        self.assertTrue(scraper_module.RegistryScraper._host_allowed(
            "https://other.gov.sy/law.pdf", "https://example.gov.sy"
        ))

    def test_filename_truncation_respects_utf8_byte_limit(self):
        filename = scraper_module.RegistryScraper._safe_filename("قانون" * 100, "fallback")

        self.assertLessEqual(len(filename.encode("utf-8")), 180)

    def test_numbered_legal_page_recognizes_arabic_indic_digits(self):
        self.assertTrue(scraper_module.RegistryScraper._numbered_legal_page(
            "القانون رقم (٢٨) لعام ٢٠١٨"
        ))

    def test_document_filter_skips_unrelated_regulatory_and_user_guide_files(self):
        self.assertTrue(scraper_module.RegistryScraper._is_law_document_link(
            "قانون الحراج رقم 18.pdf"
        ))
        self.assertFalse(scraper_module.RegistryScraper._is_law_document_link(
            "WIPO financial regulations.pdf"
        ))
        self.assertFalse(scraper_module.RegistryScraper._is_law_document_link(
            "barcode printer guide.pdf"
        ))
        self.assertFalse(scraper_module.RegistryScraper._is_law_document_link(
            "UN Supplier Code of Conduct.pdf"
        ))
        self.assertTrue(scraper_module.RegistryScraper._is_law_document_link(
            "Syrian Penal Code No. 148 of 1949.pdf"
        ))

    def test_secondary_source_can_download_official_target_but_not_its_own_file(self):
        scraper = scraper_module.RegistryScraper(max_pages=1, delay=0)
        scraper.session = FakeSession()
        source = scraper_module.Source(
            document_id="TEST-1",
            name="Secondary legal index",
            url="https://example.com",
            registered_url="https://example.com",
            tier=3,
            authority="Secondary source",
            language="English",
            domain="example.com",
        )
        result = scraper_module.SourceResult(source=source)

        with tempfile.TemporaryDirectory() as output:
            with patch.object(scraper_module, "HERE", Path(output)), patch.object(
                scraper_module, "OUTPUT", Path(output) / "downloaded_laws"
            ), patch.object(scraper, "_robot_parser", return_value=AllowRobots()):
                official = scraper._download(
                    source, "https://agency.gov.sy/law.pdf", "Law", result
                )
                secondary = scraper._download(
                    source, "https://example.com/law.pdf", "Law", result
                )

        self.assertEqual(official["status"], "downloaded")
        self.assertEqual(secondary["status"], "not_downloaded_nonprimary_source")
        self.assertEqual(result.documents_downloaded, 1)


if __name__ == "__main__":
    unittest.main()
