import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote
from unittest.mock import patch

from utility.build_syrian_laws_archive_page import (
    ROOT,
    _classify_kind,
    _entity_from_title,
    _memory_issuer,
    _referenced_legislation,
    _year,
    collect_admin_records,
    collect_memory_records,
    collect_older_archive_records,
    render_html,
)


class SyrianLawsArchivePageTests(unittest.TestCase):
    def test_classifies_instruments_without_confusing_decree_for_financial_fees(self):
        self.assertEqual(_classify_kind("المرسوم التشريعي 23 لعام 2013"), "decree")
        self.assertEqual(_classify_kind("االقانون رقم 25 لعام 2012"), "law")
        self.assertEqual(
            _classify_kind("الرئيس الأسد يمنح عفواً عاماً عن الجرائم"),
            "decree",
        )
        self.assertEqual(
            _entity_from_title("المرسوم التشريعي 23 لعام 2013 منح عفو عام"),
            ("وزارة العدل", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("قانون ضريبة دخل الأرباح"),
            ("وزارة المالية", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("قانون رسوم امتحان الشهادات العامة"),
            ("وزارة التربية والتعليم", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("مرسوم يحدد قواعد العمل بهذا المرسوم"),
            ("الجهة غير محددة", "غير محددة في المصدر"),
        )
        self.assertEqual(
            _entity_from_title(
                "قانون بشأن جهة غير واضحة",
                "‫الوزارة :‬ وزارة الصحة‪.",
            ),
            ("وزارة الصحة", "مذكورة في النص"),
        )
        self.assertEqual(
            _entity_from_title("قانون الهيئة العامة للطب الشرعي"),
            ("الهيئة العامة للطب الشرعي", "مذكورة في العنوان"),
        )
        self.assertEqual(
            _entity_from_title("قانون مجلس النقد والتسليف"),
            ("المصرف المركزي", "مذكورة في العنوان"),
        )
        self.assertEqual(
            _entity_from_title("مرسوم بتعيين محافظاً لمحافظة القنيطرة"),
            ("رئاسة الجمهورية", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("مرسوم يسمح بدورة امتحانية استثنائية للطلاب"),
            ("وزارة التربية والتعليم", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("القانون القاضي بإحداث منطقة تنظيمية ضمن الوحدات الإدارية"),
            ("وزارة الإدارة المحلية والبيئة", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("القانون المتعلق بحماية مكامن الثروة المعدنية"),
            ("وزارة الطاقة", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("القانون القاضي بإحداث محاكم بداية واستئناف"),
            ("وزارة العدل", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("القانون المتضمن تفويض وزير المالية بمنح سلف"),
            ("وزارة المالية", "مذكورة في العنوان"),
        )
        self.assertEqual(
            _entity_from_title("المرسوم المتضمن تسمية وزيرة للشؤون الاجتماعية"),
            ("رئاسة الجمهورية", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("المرسوم المتضمن تحديد موعد الانتخابات التشريعي"),
            ("رئاسة الجمهورية", "مستنتجة من موضوع العنوان"),
        )
        self.assertEqual(
            _entity_from_title("القانون المتعلق بالمؤسسة العامة للتأمينات الاجتماعية"),
            ("المؤسسة العامة للتأمينات الاجتماعية", "مذكورة في العنوان"),
        )
        self.assertEqual(
            _memory_issuer("نقابة المحامين في الجمهورية العربية السورية", ""),
            ("نقابة المحامين في الجمهورية العربية السورية", "بيانات الجهة المصدرة"),
        )

    def test_uses_contextual_year_and_does_not_infer_exact_year_from_decade_folder(self):
        self.assertEqual(_year("مرسوم رقم 2020 لعام 2024"), "2024")
        self.assertEqual(_year("قانون قديم", path=Path("/archive/1940/law.pdf")), "غير محدد")
        self.assertEqual(_year("قانون قديم", path=Path("/archive/2024/law.pdf")), "2024")

    def test_canonicalizes_arabic_name_variants_without_merging_distinct_ministries(self):
        self.assertEqual(
            _entity_from_title("قانون وزارة األشغال العامة"),
            ("وزارة الأشغال العامة والإسكان", "مذكورة في العنوان"),
        )
        for title, entity in (
            ("قانون وزارة الدارة المحلية", "وزارة الإدارة المحلية والبيئة"),
            ("قانون وزارة التصاالت والتقانة", "وزارة الاتصالات وتقانة المعلومات"),
            ("قانون وزارة الشؤون الجتماعية والعمل", "وزارة الشؤون الاجتماعية والعمل"),
            ("قانون وزارة العالم", "وزارة الإعلام"),
            ("قانون وزارة السكان والتعمير", "وزارة الأشغال العامة والإسكان"),
            ("قانون وزارة القتصاد والتجارة الخارجية", "وزارة الاقتصاد والتجارة"),
        ):
            with self.subTest(title=title):
                self.assertEqual(_entity_from_title(title)[0], entity)
        self.assertEqual(
            _memory_issuer("وزارة األشغال العامة واإلسكان السورية", ""),
            ("وزارة الأشغال العامة والإسكان", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("وزارة اإلدارة المحلية والبيئة السورية", ""),
            ("وزارة الإدارة المحلية والبيئة", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("وزارة الاتصالات والتقانة السورية", ""),
            ("وزارة الاتصالات وتقانة المعلومات", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("وزارة الشؤون االجتماعية السورية", ""),
            ("وزارة الشؤون الاجتماعية والعمل", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("وزارة الاقتصاد والتجارة الخارجية", ""),
            ("وزارة الاقتصاد والتجارة", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("مصرف سورية المركزي", ""),
            ("المصرف المركزي", "بيانات الجهة المصدرة"),
        )
        self.assertEqual(
            _memory_issuer("وزارة الاقتصاد والصناعة السورية", ""),
            ("وزارة الاقتصاد والصناعة", "بيانات الجهة المصدرة"),
        )

    def test_collects_only_laws_and_decrees_from_the_older_archive(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            archive = Path(temp_dir) / "older"
            year_dir = archive / "2024"
            year_dir.mkdir(parents=True)
            (year_dir / "1_وزارة العدل القانون رقم 4 لعام 2024.pdf").touch()
            (year_dir / "2_قرار رقم 5 لعام 2024.pdf").touch()

            records = collect_older_archive_records(archive)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["kind"], "law")
        self.assertEqual(records[0]["year"], "2024")

    def test_inherits_entity_from_a_cited_law_when_title_has_no_topic(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            archive = Path(temp_dir) / "older"
            for year in ("2020", "2021"):
                (archive / year).mkdir(parents=True)
            (archive / "2020" / "1_القانون رقم 4 لعام 2020 ضريبة دخل الأرباح.pdf").touch()
            (archive / "2021" / "2_القانون رقم 1 لعام 2021 تمديد العمل بأحكام القانون رقم 4 لعام 2020.pdf").touch()

            with patch(
                "utility.build_syrian_laws_archive_page.shutil.which",
                return_value=None,
            ):
                records = collect_older_archive_records(archive)

        extension = next(record for record in records if record["year"] == "2021")
        self.assertEqual(extension["entity"], "وزارة المالية")
        self.assertEqual(extension["entity_basis"], "مستنتجة من التشريع المشار إليه")
        self.assertIn(
            ("law", "20", "2015"),
            _referenced_legislation(
                "القانون رقم 42 لعام 2017 تمديد المهلة الواردة في القانون رقم _20_ تاريخ 11 _11_ 2015"
            ),
        )

    def test_deduplicates_memory_records_and_links_stable_local_files(self):
        document_id = "0123456789abcdef01234567"
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            archive = Path(temp_dir) / "memory"
            archive.mkdir()
            for name, url, date in (
                ("results.json", "https://syrianmemory.org/archive/documents/old", "2025-03-01"),
                ("results-2026.json", "https://syrianmemory.org/archive/documents/new", "2025-03-02"),
            ):
                (archive / name).write_text(
                    json.dumps([{
                        "id": document_id,
                        "url": url,
                        "title": "المرسوم رقم 8 لعام 2025 بشأن التعليم",
                        "date": date,
                        "type": "مرسوم / قانون",
                        "issuer": "رئاسة الجمهورية العربية السورية | جهة أخرى",
                    }], ensure_ascii=False),
                    encoding="utf-8",
                )
            (archive / "2025/03").mkdir(parents=True)
            (archive / "2025/03/document.txt").write_text(
                f"Title: مرسوم رقم 8 لعام 2025\nID: {document_id}\n",
                encoding="utf-8",
            )
            (archive / "images").mkdir()
            (archive / "images" / f"{document_id}_attachment.pdf").touch()

            records = collect_memory_records(archive)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["entity"], "رئاسة الجمهورية")
        self.assertEqual(records[0]["entity_basis"], "بيانات الجهة المصدرة")
        self.assertEqual(
            records[0]["links"][0]["url"],
            "https://syrianmemory.org/archive/documents/new",
        )
        self.assertEqual(len(records[0]["links"]), 3)
        self.assertEqual(records[0]["year"], "2025")

    def test_includes_only_2025_2026_admin_records_and_skips_pre_new_state_files(self):
        admin_ids = [
            "1123456789abcdef01234567",
            "2123456789abcdef01234567",
            "3123456789abcdef01234567",
        ]
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            archive = Path(temp_dir) / "admin"
            archive.mkdir()
            items = [
                {
                    "id": admin_ids[0],
                    "title": "تعميم إداري لعام 2025",
                    "date": "2025-03-01",
                    "type": "قرار / تعميم إداري",
                    "issuer": "وزارة العدل السورية - الدولة الجديدة",
                    "url": "https://syrianmemory.org/archive/documents/2025",
                },
                {
                    "id": admin_ids[1],
                    "title": "قرار إداري لعام 2026",
                    "date": "2026-02-01",
                    "type": "قرار / تعميم إداري | أمر إداري",
                    "issuer": "محافظة حلب - الدولة الجديدة",
                    "url": "https://syrianmemory.org/archive/documents/2026",
                },
                {
                    "id": admin_ids[2],
                    "title": "قرار إداري قديم",
                    "date": "2018-02-01",
                    "type": "قرار / تعميم إداري",
                    "issuer": "جهة قديمة",
                },
            ]
            (archive / "results.json").write_text(
                json.dumps(items, ensure_ascii=False),
                encoding="utf-8",
            )
            text_dir = archive / "وزارة العدل السورية" / "2025" / "03"
            text_dir.mkdir(parents=True)
            text_path = text_dir / "تعميم إداري.txt"
            text_path.write_text(f"ID    : {admin_ids[0]}\n", encoding="utf-8")
            (text_dir / "تعميم إداري.jpg").touch()
            old_state_dir = archive / "pre-new-state" / "جهة قديمة" / "2026" / "02"
            old_state_dir.mkdir(parents=True)
            (old_state_dir / "قديم.txt").write_text(
                f"ID    : {admin_ids[1]}\n",
                encoding="utf-8",
            )

            records = collect_admin_records(archive)

        self.assertEqual(len(records), 2)
        self.assertEqual({record["year"] for record in records}, {"2025", "2026"})
        self.assertTrue(all(record["kind"] == "admin" for record in records))
        year_2025 = next(record for record in records if record["year"] == "2025")
        self.assertEqual(len(year_2025["links"]), 3)
        year_2026 = next(record for record in records if record["year"] == "2026")
        self.assertEqual(len(year_2026["links"]), 1)

    def test_rendered_page_has_grouping_controls_and_relative_local_links(self):
        page = render_html([{
            "entity": "الإدارة العامة للصناعة - وزارة الاقتصاد والصناعة السورية",
            "entity_basis": "مذكورة في العنوان",
            "kind": "law",
            "year": "2024",
            "source": "مجموعة التشريعات السورية",
            "title": "القانون رقم 1",
            "links": [{
                "url": "data/raw/example.pdf",
                "label": "فتح ملف PDF",
                "external": False,
            }],
        }], ROOT / "reports" / "laws.html")

        self.assertIn('for="search"', page)
        self.assertIn('id="grouping"', page)
        self.assertIn('id="entity-filter"', page)
        self.assertIn(
            '<option value="الإدارة العامة للصناعة - وزارة الاقتصاد والصناعة السورية">'
            'الإدارة العامة للصناعة - وزارة الاقتصاد والصناعة السورية</option>',
            page,
        )
        self.assertIn('value="entity-year"', page)
        self.assertIn('option value="admin">قرارات وتعاميم إدارية</option>', page)
        self.assertIn('entityFilter.addEventListener("change", update)', page)
        self.assertIn('href="../data/raw/example.pdf"', page)
        self.assertIn('href="#main">انتقل إلى المحتوى</a>', page)
        self.assertIn('data-year="2024"', page)
        self.assertIn("مذكورة في العنوان", page)
        self.assertIn(
            '<span>التصنيف: مذكورة في العنوان</span>'
            '<span>الجهة : الإدارة العامة للصناعة - وزارة الاقتصاد والصناعة السورية</span>',
            page,
        )

    def test_local_text_link_uses_explicit_utf8_view_without_changing_original(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            temp_path = Path(temp_dir)
            source = temp_path / "local_text.txt"
            original_text = "وزارة العدل\nتعميم بشأن الحقوق"
            source.write_text(original_text, encoding="utf-8")
            original_bytes = source.read_bytes()
            output = temp_path / "archive.html"
            page = render_html([{
                "entity": "وزارة العدل",
                "entity_basis": "بيانات الجهة المصدرة",
                "kind": "admin",
                "year": "2025",
                "source": "الذاكرة السورية",
                "title": "تعميم إداري",
                "links": [{
                    "url": source.relative_to(ROOT).as_posix(),
                    "label": "فتح النص المحلي",
                    "external": False,
                    "utf8_view": True,
                }],
            }], output)

            viewer_link = page.split('class="open-link" href="', 1)[1].split('"', 1)[0]
            viewer = (output.parent / unquote(viewer_link)).read_text(encoding="utf-8")
            source_unchanged = source.read_bytes() == original_bytes

        self.assertIn('<span>الجهة : وزارة العدل</span>', page)
        self.assertIn('charset="utf-8"', viewer)
        self.assertIn(original_text, viewer)
        self.assertIn("فتح الملف النصي الأصلي", viewer)
        self.assertTrue(source_unchanged)


if __name__ == "__main__":
    unittest.main()
