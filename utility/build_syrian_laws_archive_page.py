#!/usr/bin/env python3
"""Build a searchable index of laws and decrees from the local Syrian archives."""

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OLDER_ARCHIVE = ROOT / "data/raw/syrian_law_1920-2024_ar"
DEFAULT_MEMORY_ARCHIVE = ROOT / "data/raw/syrian_memory_marsoum"
DEFAULT_ADMIN_ARCHIVE = ROOT / "data/raw/syrian_memory_admin"
DEFAULT_OUTPUT = ROOT / "syrian_laws_archive.html"
KIND_LABELS = {
    "law": "قانون",
    "decree": "مرسوم",
    "mixed": "قانون / مرسوم",
    "admin": "قرار / تعميم إداري",
}
ARABIC_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"
)
YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
CONTEXT_YEAR_RE = re.compile(
    r"(?:لعام|للعام|عام|سنة|بتاريخ)\s*((?:19|20)\d{2})(?!\d)"
)
ID_RE = re.compile(r"^ID\s*:\s*([a-f0-9]{24})\s*$", re.IGNORECASE | re.MULTILINE)
DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
ENTITY_TEXT_FIELD_RE = re.compile(
    r"^(?P<field>الوزارة|الوزير|issuer|entity)\s*[:：]\s*(?P<value>.+)$",
    re.IGNORECASE,
)
PRESIDENTIAL_TITLE_RE = re.compile(
    r"مرسوم.*(?:الانتخابات التشريعية|الانتخابات التشريعي|الانتخاب التشريعي|انتخابات تشريعي|"
    r"تعيين.*محافظ|إنهاء تعيين.*محافظ|تعيين.*وزير|"
    r"تسمية.*وزير[ة]?|إنهاء تسمية.*وزير[ة]?|"
    r"إعفاء.*رئيس مجلس الوزراء|تعديل الحكومة|تشكيل الحكومة|"
    r"تكليف.*تشكيل الوزارة)"
)
LEGISLATION_REFERENCE_RE = re.compile(
    r"(?:المرسوم التشريعي|مرسوم تشريعي|القانون|قانون|المرسوم|مرسوم)"
    r"\s*(?:رقم\s*)?[_/(\s]*([0-9]+)[_)\s]*"
    r"(?:لعام|للعام|لسنة|سنة|عام|تاريخ)\s*"
    r"(?:(?:\d{1,2})[_/\s-]+){0,2}[_/\s-]*((?:19|20)\d{2})(?!\d)"
)

EXPLICIT_ENTITY_RULES = [
    ("المؤسسة العامة للإسكان", r"المؤسسة العامة للإسكان"),
    ("المؤسسة العامة للتأمينات الاجتماعية", r"المؤسسة العامة للتأمينات الاجتماعية"),
    ("المؤسسة العامة للمناطق الحرة", r"المؤسسة العامة للمناطق الحرة|المناطق الحرة بعدرا"),
    ("المصرف الزراعي التعاوني", r"المصرف الزراعي"),
    ("المؤسسة العامة للموانئ", r"المديرية العامة للموانئ|المؤسسة العامة للموانئ"),
    ("مؤسسة ضمان مخاطر القروض", r"مؤسسة ضمان مخاطر القروض"),
    ("اتحاد المصدرين السوري", r"اتحاد المصدرين السوري"),
    ("الاتحاد النسائي", r"الاتحاد النسائي"),
    ("هيئة المصالحة الوطنية", r"هيئة المصالحة الوطنية"),
    ("هيئة التميز والإبداع", r"هيئة التميز والإبداع"),
    ("مجمع اللغة العربية", r"مجمع اللغة العربية"),
    ("وزارة التنمية الإدارية", r"وزارة التنمية الإدارية"),
    ("وزارة الاقتصاد والصناعة", r"وزارة الاقتصاد والصناعة"),
    ("رئاسة مجلس الوزراء", r"النظام الداخلي لرئاسة مجلس الوزراء|المجلس الاستشاري لمجلس الوزراء|أمينا عاما لرئاسة مجلس الوزراء"),
    ("وزارة المالية", r"وزارة المالي[ةه]|وزارة الخزانة|وزير المالية"),
    ("المصرف المركزي", r"مصرف سورية المركزي|مصرف سوريا المركزي|مجلس النقد والتسليف"),
    ("الهيئة العامة للطب الشرعي", r"الهيئة العامة للطب الشرعي"),
    ("وزارة العدل", r"وزارة العدل|مجلس القضاء الأعلى|وزير العدل"),
    ("مجلس الدولة", r"مجلس الدولة"),
    ("وزارة الداخلية", r"وزارة الداخلي[ةه]|قوى الأمن الداخلي|وزير الداخلية"),
    ("وزارة الدفاع", r"وزارة الدفاع|القيادة العامة للجيش|وزير الدفاع"),
    ("وزارة التعليم العالي والبحث العلمي", r"وزارة التعليم العالي|وزارة التعليم والبحث العلمي|وزير التعليم العالي"),
    ("وزارة التربية والتعليم", r"وزارة التربية|وزارة التربية والتعليم|وزير التربية"),
    ("وزارة الشؤون الاجتماعية والعمل", r"وزارة الشؤون الاجتماعية والعمل|وزارة العمل|وزير الشؤون الاجتماعية|وزير العمل"),
    ("وزارة الزراعة والإصلاح الزراعي", r"وزارة الزراعة|وزارة الإصلاح الزراعي|وزير الزراعة"),
    ("وزارة الاقتصاد والتجارة", r"وزارة الاقتصاد|وزارة التموين|وزارة التجارة|وزير الاقتصاد|وزير التجارة"),
    ("وزارة الصناعة", r"وزارة الصناعة"),
    ("وزارة الصحة", r"وزارة الصحة|وزير الصحة"),
    ("وزارة الإدارة المحلية والبيئة", r"وزارة الإدارة المحلية|وزارة الإدارة المحلية والبيئة|وزير الإدارة المحلية"),
    ("وزارة الأشغال العامة والإسكان", r"وزارة الأشغال العامة|وزارة الإسكان|وزير الأشغال العامة|وزير الإسكان"),
    ("وزارة النقل", r"وزارة النقل|وزير النقل"),
    ("وزارة الاتصالات", r"وزارة الاتصالات|وزارة البريد|وزير الاتصالات"),
    ("وزارة الخارجية والمغتربين", r"وزارة الخارجية|وزارة المغتربين|وزير الخارجية"),
    ("وزارة الطاقة", r"وزارة الطاقة|وزارة النفط والثروة المعدنية|وزارة الكهرباء|وزير الكهرباء|وزير الطاقة"),
    ("وزارة السياحة", r"وزارة السياحة|وزير السياحة"),
    ("وزارة الثقافة", r"وزارة الثقافة|وزير الثقافة"),
    ("وزارة الإعلام", r"وزارة الإعلام|وزير الإعلام"),
    ("وزارة الأوقاف", r"وزارة الأوقاف|وزير الأوقاف"),
    ("مجلس الشعب", r"مجلس الشعب|مجلس النواب"),
    ("رئاسة الجمهورية", r"رئاسة الجمهورية|رئيس الجمهورية|الرئيس.*الأسد|رئيس الدولة"),
    ("الهيئة العامة للمنافذ والجمارك", r"الهيئة العامة للمنافذ|الهيئة العامة للجمارك"),
    ("المؤسسة السورية للحبوب", r"المؤسسة السورية للحبوب|مؤسسة الحبوب"),
    ("الهيئة المركزية للرقابة والتفتيش", r"الهيئة المركزية للرقابة والتفتيش"),
]

SUBJECT_ENTITY_RULES = [
    ("وزارة التربية والتعليم", r"امتحان|امتحانية|الشهادات العامة|مكافأة الطلاب|الطلاب الثلاثة|معادلة الشهادات|دورة امتحانية|الشهادة الثانوية|طلاب|الجامعية|الماجستير|الموفد"),
    ("وزارة الصحة", r"الطب الشرعي|أطباء الأسنان|الأطباء|الطبيب البشري|الصيدلة|المستشفيات|المهن الطبية"),
    ("وزارة العدل", r"محاكم|محكمة|قضاء|قضاة|المحاكمات|استئناف|عقوبات|الجنسية|الأحوال الشخصية|المحاماة|النيابة العامة|عفو عام|الجرائم المرتكبة|تجريم|الإرث والوصية|التعويض القضائي|تصديق العقود|القضايا البحرية|الحقوق العينية العقارية|الدوائر العقارية"),
    ("وزارة المالية", r"ضرائب|ضريبة|جمرك|جمارك|الدخل|الموازنة|الخزانة|اعتمادات مالية|اعتمادات الموازنة|القروض الممنوحة|القروض العامة|طابع مالي|الرسوم الجمركية|الإعفاء من الرسوم|المساهمة الوطنية لإعادة الإعمار|الضريبي|جبر أجزاء العشر ليرات|المصارف العامة"),
    ("وزارة الداخلية", r"شرطة|الضابطة|الأمن الداخلي|الأحزاب|السجون|جوازات السفر|جواز السفر|الأحوال المدنية|الهجرة والجوازات|الأسلحة والذخائر|رسوم مغادرة القطر|بطاقات الإقامة"),
    ("وزارة الدفاع", r"عسكري|الجيش|خدمة العلم|الدفاع الوطني|التجنيد|الاحتياط"),
    ("وزارة التربية والتعليم", r"جامعة|جامعات|مدرسة|مدارس|التعليم|الطلاب|المعلمين|الامتحانات|الشهادات"),
    ("وزارة التنمية الإدارية", r"نظام العاملين الأساسي|سجل العاملين في الدولة|معاون الوزير|العاملين المؤقتين|تعيين ومهام معاون الوزير"),
    ("وزارة الشؤون الاجتماعية والعمل", r"قانون العمل|العمال|التأمينات الاجتماعية|المعاشات التقاعدية|التقاعد|الرعاية الاجتماعية|تعويض طبيعة العمل|العاملين في الدولة|الأجور والرواتب|بطاقة جريح وطن|عقود سنوية"),
    ("وزارة الزراعة والإصلاح الزراعي", r"الزراعة|فلاحين|الحراج|الحبوب|المحاصيل|الثروة الحيوانية|الري الزراعي|البذار|البذور|القطن|القمح|الهندسة الزراعية|الحجر الصحي النباتي|الإنتاج الزراعي"),
    ("وزارة الاقتصاد والتجارة", r"التجارة|التموين|الصناعة|الاستيراد|التصدير|الأسعار|الشركات التجارية|الاستثمار|اتحاد المصدرين|التشاركية بين القطاعين العام والخاص|المشروعات الصغيرة والمتوسطة|خط التسهيل الائتماني"),
    ("وزارة الإدارة المحلية والبيئة", r"المحافظات|المحافظة|البلديات|الوحدات الإدارية|مجالس المدن|مجلس مدينة|المجالس المحلية|مجلس بلدة|مجلس بلدية|الإطفاء|تغيير المناخ|البيئة"),
    ("وزارة الأشغال العامة والإسكان", r"الإسكان|العقارات|البناء|التوسع العمراني|السجل العقاري|المناطق التنظيمية|أنقاض الأبنية"),
    ("وزارة النقل", r"النقل|الطرق|الموانئ|الطيران|السفن|المركبات|إجازات السوق"),
    ("وزارة الاتصالات", r"البريد|الاتصالات|اللاسلكية|الهاتف|الإنترنت"),
    ("وزارة الطاقة", r"النفط|الكهرباء|المياه|الطاقة|المناجم|الغاز الطبيعي|الثروة المعدنية|نبع الفيجة"),
    ("وزارة الخارجية والمغتربين", r"البعثات|القنصلية|السفراء|اتفاقية التعاون|التعاون الدولي"),
    ("وزارة الأوقاف", r"الأوقاف|الزكاة|المساجد|الأحوال الشخصية الشرعية"),
    ("وزارة الثقافة", r"الآثار|التراث|المتاحف|السينما|الفنون"),
    ("وزارة السياحة", r"السياحة|المنشآت السياحية|الفنادق"),
    ("وزارة الإعلام", r"الإعلام|الصحافة|المطبوعات|الإذاعة والتلفزيون"),
]

ENTITY_ALIASES = {
    "وزارة الأشغال العامة والإسكان": (
        "وزارة الأشغال العامة",
        "وزارة الأشغال العامة والإسكان",
        "وزارة الأشغال العامة واإلسكان",
        "وزارة األشغال العامة",
        "وزارة األشغال العامة واإلسكان",
        "وزارة الإسكان",
        "وزارة الإسكان والتعمير",
        "وزارة السكان والتعمير",
    ),
    "وزارة الإدارة المحلية والبيئة": (
        "وزارة الإدارة المحلية",
        "وزارة الإدارة المحلية والبيئة",
        "وزارة الادارة المحلية والبيئة",
        "وزارة اإلدارة المحلية والبيئة",
        "وزارة اإدارة المحلية والبيئة",
        "وزارة الدارة المحلية",
    ),
    "وزارة الاقتصاد والتجارة": (
        "وزارة الاقتصاد والتجارة",
        "وزارة الاقتصاد والتجارة الخارجية",
        "وزارة القتصاد والتجارة",
        "وزارة القتصاد والتجارة الخارجية",
    ),
    "وزارة الاتصالات وتقانة المعلومات": (
        "وزارة الاتصالات",
        "وزارة الاتصالات والتقانة",
        "وزارة الاتصالات وتقانة المعلومات",
        "وزارة الاتصالات وتقنية المعلومات",
        "وزارة التصاالت والتقانة",
    ),
    "وزارة الشؤون الاجتماعية والعمل": (
        "وزارة الشؤون الاجتماعية",
        "وزارة الشؤون الاجتماعية والعمل",
        "وزارة الشؤون االجتماعية",
        "وزارة الشؤون الجتماعية والعمل",
    ),
    "وزارة الزراعة والإصلاح الزراعي": (
        "وزارة الزراعة",
        "وزارة الزراعة والإصلاح الزراعي",
    ),
    "المصرف المركزي": (
        "المصرف المركزي",
        "مصرف سورية المركزي",
        "مصرف سوريا المركزي",
        "مجلس النقد والتسليف",
    ),
    "وزارة الإعلام": (
        "وزارة الإعلام",
        "وزارة العالم",
    ),
}


def _normalize_arabic_spelling(value: str) -> str:
    value = value.replace("االأشغال", "الأشغال").replace("األشغال", "الأشغال")
    return value.translate(str.maketrans("أإآٱى", "ااااي"))


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFC", value.translate(ARABIC_DIGITS))
    value = BIDI_RE.sub("", value)
    value = _normalize_arabic_spelling(value)
    value = re.sub(r"(?<!\S)اا(?=\w)", "ا", value)
    return DIACRITICS_RE.sub("", value).casefold()


def _entity_key(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = BIDI_RE.sub("", value)
    value = DIACRITICS_RE.sub("", value)
    value = _normalize_arabic_spelling(value)
    value = re.sub(r"(?<!\S)اا(?=\w)", "ا", value)
    value = re.sub(r"\s+", " ", value).strip(" .·،؛:")
    return value.casefold()


def _canonical_entity_name(entity: str) -> str:
    key = _entity_key(entity)
    for canonical, aliases in ENTITY_ALIASES.items():
        if key == _entity_key(canonical) or any(
            key == _entity_key(alias) for alias in aliases
        ):
            return canonical
    if key.startswith("حكومة الجمهورية العربية السورية برئاسة"):
        return "الحكومة السورية"
    return re.sub(r"\s+", " ", entity).strip(" .·،؛:")


def _filename_title(path: Path) -> str:
    return re.sub(r"^\d+_", "", path.stem).strip()


def _classify_kind(title: str, source_type: str = "") -> str | None:
    normalized = _normalize(title)
    normalized = re.sub(r"(?<!\S)اا(?=لقانون|لمرسوم)", "ا", normalized)
    if re.search(r"قرار\s*ب(?:ال)?قانون", normalized):
        return "law"

    instrument = re.search(
        r"(?:^|[\s:،])(?:ال)?(مرسوم|مراسيم|مروم|قانون|قوانين|قانو)",
        normalized,
    )
    if instrument:
        return "decree" if instrument.group(1).startswith(("مرسوم", "مراسيم", "مروم")) else "law"

    if re.search(r"عفو(?:ا)?\s+عام", normalized) and (
        "رئيس" in normalized or "الجمهورية" in normalized
    ):
        return "decree"
    if "مرسوم / قانون" in source_type:
        return "mixed"
    return None


def _year(title: str, source_date: str = "", path: Path | None = None) -> str:
    normalized = _normalize(title)
    context_years = CONTEXT_YEAR_RE.findall(normalized)
    for candidate in context_years + YEAR_RE.findall(normalized):
        year = int(candidate)
        if 1920 <= year <= 2026:
            return candidate

    date_year = source_date[:4]
    if date_year.isdigit() and 1920 <= int(date_year) <= 2026:
        return date_year

    if path:
        folder_year = path.parent.name
        decade_folders = {"1920", "1930", "1940", "1950", "1960", "1970", "1980"}
        if folder_year.isdigit() and folder_year not in decade_folders:
            if 1920 <= int(folder_year) <= 2026:
                return folder_year
    return "غير محدد"


def _explicit_entity(value: str) -> str | None:
    normalized = _normalize(value)
    alias = _canonical_entity_name(value)
    if alias != re.sub(r"\s+", " ", value).strip(" .·،؛:"):
        return alias
    for canonical, aliases in ENTITY_ALIASES.items():
        if any(_normalize(alias) in normalized for alias in aliases):
            return canonical
    for entity, pattern in EXPLICIT_ENTITY_RULES:
        if re.search(_normalize(pattern), normalized):
            return _canonical_entity_name(entity)
    return None


def _entity_from_document_text(text: str) -> tuple[str, str] | None:
    for line in text.splitlines():
        normalized_line = _normalize(line).strip()
        match = ENTITY_TEXT_FIELD_RE.match(normalized_line)
        if not match:
            continue

        field = match.group("field").casefold()
        value = match.group("value").strip(" .،؛:")
        if field == "الوزير":
            value = re.sub(r"^وزير(?:ة)?\s+", "وزارة ", value)
        entity = _explicit_entity(value)
        if entity:
            return _canonical_entity_name(entity), "مذكورة في النص"
        if field in {"issuer", "entity"} and value:
            return _canonical_entity_name(value), "بيانات الجهة في النص"
        if field == "الوزارة" and value.startswith("وزارة "):
            return _canonical_entity_name(value), "مذكورة في النص"
    return None


def _extract_pdf_front_matter(pdf_path: Path, pdftotext: str) -> str | None:
    try:
        result = subprocess.run(
            [pdftotext, "-f", "1", "-l", "4", "-layout", str(pdf_path), "-"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def _entity_from_title(title: str, text: str = "") -> tuple[str, str]:
    if re.search(_normalize(PRESIDENTIAL_TITLE_RE.pattern), _normalize(title)):
        return "رئاسة الجمهورية", "مستنتجة من موضوع العنوان"

    explicit = _explicit_entity(title)
    if explicit:
        return explicit, "مذكورة في العنوان"

    text_entity = _entity_from_document_text(text) if text else None
    if text_entity:
        return text_entity

    normalized = _normalize(title)
    for entity, pattern in SUBJECT_ENTITY_RULES:
        if re.search(_normalize(pattern), normalized):
            return _canonical_entity_name(entity), "مستنتجة من موضوع العنوان"
    return "الجهة غير محددة", "غير محددة في المصدر"


def _memory_issuer(issuer: str, title: str, text: str = "") -> tuple[str, str]:
    issuer = issuer.split("|", 1)[0].strip()
    issuer = re.sub(r"\s*-\s*الدولة الجديدة\s*$", "", issuer).strip()
    if issuer.startswith("وزارة "):
        issuer = re.sub(r"\s+السورية?$", "", issuer).strip()
    normalized = _normalize(issuer)
    if "رئاسة الجمهورية" in normalized or "رئيس الجمهورية" in normalized:
        return "رئاسة الجمهورية", "بيانات الجهة المصدرة"
    if issuer:
        return _canonical_entity_name(issuer), "بيانات الجهة المصدرة"
    return _entity_from_title(title, text)


def _record_number(title: str) -> str:
    normalized = _normalize(title)
    match = re.search(
        r"(?:مرسوم|مراسيم|مروم|قانون|قوانين|قانو|قرار)\s*"
        r"(?:التشريعي\s*)?(?:رقم\s*)?[_/(\s]*([0-9]+)",
        normalized,
    )
    return match.group(1) if match else ""


def _referenced_legislation(title: str) -> set[tuple[str, str, str]]:
    references = set()
    for match in LEGISLATION_REFERENCE_RE.finditer(_normalize(title)):
        instrument = match.group(0)
        kind = "decree" if "مرسوم" in instrument else "law"
        references.add((kind, match.group(1), match.group(2)))
    return references


def _local_url(path: Path) -> str:
    return quote(path.relative_to(ROOT).as_posix(), safe="/")


def _output_url(url: str, output_path: Path) -> str:
    target = (ROOT / unquote(url)).resolve()
    relative = os.path.relpath(target, output_path.resolve().parent)
    return quote(Path(relative).as_posix(), safe="/")


def _write_utf8_text_view(text_url: str, output_path: Path) -> str:
    source_path = (ROOT / unquote(text_url)).resolve()
    text = source_path.read_text(encoding="utf-8")
    viewer_dir = output_path.resolve().parent / f"{output_path.stem}_text"
    viewer_name = hashlib.sha256(text_url.encode("utf-8")).hexdigest()[:20] + ".html"
    viewer_path = viewer_dir / viewer_name
    raw_url = quote(
        Path(os.path.relpath(source_path, viewer_dir)).as_posix(),
        safe="/",
    )
    viewer = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(source_path.stem)}</title>
<style>
body {{ margin: 0; padding: 1.5rem; color: #17212b; background: #f3f6f8; font: 1rem/1.8 system-ui, sans-serif; }}
main {{ max-width: 900px; margin: 0 auto; }}
h1 {{ font-size: 1.1rem; overflow-wrap: anywhere; }}
a {{ color: #075e9b; }}
a:focus-visible {{ outline: 3px solid #f0ad00; outline-offset: 3px; }}
pre {{ margin-top: 1rem; padding: 1.25rem; overflow-wrap: anywhere; white-space: pre-wrap; unicode-bidi: plaintext; background: white; border: 1px solid #dce3e8; border-radius: .6rem; font: inherit; }}
</style>
</head>
<body>
<main>
<h1 dir="auto">{html.escape(source_path.stem)}</h1>
<a href="{html.escape(raw_url, quote=True)}">فتح الملف النصي الأصلي</a>
<pre dir="auto">{html.escape(text)}</pre>
</main>
</body>
</html>
"""
    viewer_dir.mkdir(parents=True, exist_ok=True)
    viewer_path.write_text(viewer, encoding="utf-8")
    relative_url = os.path.relpath(viewer_path, output_path.resolve().parent)
    return quote(Path(relative_url).as_posix(), safe="/")


def collect_memory_records(memory_dir: Path) -> list[dict]:
    metadata_by_id = {}
    for filename in ("results.json", "results-2026.json"):
        metadata_path = memory_dir / filename
        if not metadata_path.is_file():
            continue
        for item in json.loads(metadata_path.read_text(encoding="utf-8")):
            if "مرسوم / قانون" not in item.get("type", ""):
                continue
            if _classify_kind(item.get("title", ""), item.get("type", "")) is None:
                continue
            current = metadata_by_id.get(item["id"])
            if current is None or item.get("date", "") > current.get("date", ""):
                metadata_by_id[item["id"]] = item

    local_text_by_id = {}
    for text_path in memory_dir.glob("20??/**/*.txt"):
        text = text_path.read_text(encoding="utf-8", errors="replace")
        match = ID_RE.search(text)
        if match:
            local_text_by_id[match.group(1)] = text_path

    local_pdfs_by_key = {}
    for pdf_path in memory_dir.glob("20??/**/*.pdf"):
        title = _filename_title(pdf_path)
        kind = _classify_kind(title)
        year = _year(title, path=pdf_path)
        number = _record_number(title)
        if kind and year != "غير محدد" and number:
            local_pdfs_by_key.setdefault((kind, number, year), []).append(pdf_path)

    image_pdfs_by_id = {}
    for pdf_path in (memory_dir / "images").glob("*.pdf"):
        document_id = pdf_path.name.split("_", 1)[0]
        if re.fullmatch(r"[a-f0-9]{24}", document_id, re.IGNORECASE):
            image_pdfs_by_id.setdefault(document_id, []).append(pdf_path)

    records = []
    for document_id, item in metadata_by_id.items():
        title = item.get("title", "").strip()
        kind = _classify_kind(title, item.get("type", "")) or "mixed"
        year = _year(title, item.get("date", ""))
        entity, entity_basis = _memory_issuer(
            item.get("issuer", ""),
            title,
            item.get("text", ""),
        )
        links = [{
            "url": item.get("url", ""),
            "label": "فتح سجل الذاكرة السورية",
            "external": True,
        }] if item.get("url") else []

        text_path = local_text_by_id.get(document_id)
        if text_path:
            links.append({
                "url": _local_url(text_path),
                "label": "فتح النص المحلي",
                "external": False,
                "utf8_view": True,
            })

        pdf_key = (kind, _record_number(title), year)
        for pdf_path in local_pdfs_by_key.get(pdf_key, []):
            links.append({
                "url": _local_url(pdf_path),
                "label": "فتح ملف PDF المحلي",
                "external": False,
            })
        for pdf_path in image_pdfs_by_id.get(document_id, []):
            links.append({
                "url": _local_url(pdf_path),
                "label": "فتح نسخة PDF المرفقة",
                "external": False,
            })

        records.append({
            "title": title,
            "kind": kind,
            "year": year,
            "entity": entity,
            "entity_basis": entity_basis,
            "source": "الذاكرة السورية",
            "links": links,
        })
    return records


def collect_older_archive_records(archive_dir: Path) -> list[dict]:
    records = []
    pdftotext = shutil.which("pdftotext")
    extraction_failures = 0
    extraction_attempts = 0
    pdf_paths = list(archive_dir.rglob("*.pdf"))
    for pdf_path in pdf_paths:
        title = _filename_title(pdf_path)
        kind = _classify_kind(title)
        if not kind:
            continue
        text = ""
        if pdftotext and not _explicit_entity(title):
            extraction_attempts += 1
            extracted = _extract_pdf_front_matter(pdf_path, pdftotext)
            if extracted is None:
                extraction_failures += 1
            else:
                text = extracted
        entity, entity_basis = _entity_from_title(title, text)
        records.append({
            "title": title,
            "kind": kind,
            "year": _year(title, path=pdf_path),
            "entity": entity,
            "entity_basis": entity_basis,
            "source": "مجموعة التشريعات السورية",
            "links": [{
                "url": _local_url(pdf_path),
                "label": "فتح ملف PDF",
                "external": False,
            }],
        })
    known_entities: dict[tuple[str, str, str], set[str]] = {}
    for record in records:
        number = _record_number(record["title"])
        if number and record["year"].isdigit() and record["entity"] != "الجهة غير محددة":
            key = (record["kind"], number, record["year"])
            known_entities.setdefault(key, set()).add(record["entity"])

    for record in records:
        if record["entity"] != "الجهة غير محددة":
            continue
        own_key = (record["kind"], _record_number(record["title"]), record["year"])
        referenced_keys = _referenced_legislation(record["title"]) - {own_key}
        referenced_entities = {
            entity
            for key in referenced_keys
            for entity in known_entities.get(key, set())
        }
        if len(referenced_entities) == 1:
            record["entity"] = referenced_entities.pop()
            record["entity_basis"] = "مستنتجة من التشريع المشار إليه"

    if extraction_failures:
        print(
            f"Warning: could not extract first-page text from "
            f"{extraction_failures} of {extraction_attempts} historical PDFs "
            "that required text-based classification; "
            "those records use title-only classification.",
            file=sys.stderr,
        )
    return records


def collect_admin_records(admin_dir: Path) -> list[dict]:
    metadata_path = admin_dir / "results.json"
    if not metadata_path.is_file():
        return []

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    records_by_id = {
        record["id"]: record
        for record in metadata
        if record.get("id")
        and record.get("type", "").startswith("قرار / تعميم إداري")
        and str(record.get("date", ""))[:4] in {"2025", "2026"}
    }

    local_files_by_id = {}
    for year in ("2025", "2026"):
        for text_path in admin_dir.glob(f"*/{year}/**/*.txt"):
            text = text_path.read_text(encoding="utf-8", errors="replace")
            match = ID_RE.search(text)
            if match and match.group(1) in records_by_id:
                local_files_by_id[match.group(1)] = text_path

    records = []
    for document_id, item in records_by_id.items():
        title = item.get("title", "").strip()
        year = str(item.get("date", ""))[:4]
        text_path = local_files_by_id.get(document_id)
        local_text = (
            text_path.read_text(encoding="utf-8", errors="replace")
            if text_path
            else ""
        )
        entity, entity_basis = _memory_issuer(
            item.get("issuer", ""),
            title,
            local_text,
        )
        links = [{
            "url": item.get("url", ""),
            "label": "فتح سجل الذاكرة السورية",
            "external": True,
        }] if item.get("url") else []

        if text_path:
            links.append({
                "url": _local_url(text_path),
                "label": "فتح النص المحلي",
                "external": False,
                "utf8_view": True,
            })
            for attachment in sorted(
                [
                    *text_path.parent.glob(f"{text_path.stem}*.jpg"),
                    *text_path.parent.glob(f"{text_path.stem}*.pdf"),
                ]
            ):
                links.append({
                    "url": _local_url(attachment),
                    "label": "فتح النسخة المرفقة",
                    "external": False,
                })

        records.append({
            "title": title,
            "kind": "admin",
            "year": year,
            "entity": entity,
            "entity_basis": entity_basis,
            "source": "الذاكرة السورية - القرارات والتعاميم الإدارية",
            "links": links,
        })
    return records


def collect_records(
    older_archive: Path,
    memory_archive: Path,
    admin_archive: Path = DEFAULT_ADMIN_ARCHIVE,
) -> list[dict]:
    records = collect_older_archive_records(older_archive)
    records.extend(collect_memory_records(memory_archive))
    records.extend(collect_admin_records(admin_archive))
    return sorted(
        records,
        key=lambda record: (
            record["entity"].casefold(),
            -(int(record["year"]) if record["year"].isdigit() else 0),
            record["title"].casefold(),
        ),
    )


def render_html(records: list[dict], output_path: Path = DEFAULT_OUTPUT) -> str:
    entities = sorted({record["entity"] for record in records}, key=str.casefold)
    entity_options = "".join(
        f'<option value="{html.escape(entity, quote=True)}">{html.escape(entity)}</option>'
        for entity in entities
    )
    total_links = sum(len(record["links"]) for record in records)
    groups: dict[str, list[str]] = {}
    for index, record in enumerate(records):
        title = html.escape(record["title"])
        kind_label = KIND_LABELS[record["kind"]]
        group = html.escape(record["entity"])
        year = html.escape(record["year"])
        basis = html.escape(record["entity_basis"])
        source = html.escape(record["source"])
        search_text = html.escape(
            _normalize(
                f"{record['title']} {record['entity']} {record['year']} "
                f"{kind_label} {record['source']} {record['entity_basis']}"
            ),
            quote=True,
        ).casefold()
        links = "".join(
            f'<a class="open-link" href="{html.escape(link["url"] if link["external"] else (_write_utf8_text_view(link["url"], output_path) if link.get("utf8_view") else _output_url(link["url"], output_path)), quote=True)}"'
            f'{" target=\"_blank\" rel=\"noopener noreferrer\"" if link["external"] else ""}>'
            f'{html.escape(link["label"])}</a>'
            for link in record["links"]
        )
        article = (
            f'<article class="entry" data-entity="{group}" data-year="{year}" '
            f'data-kind="{record["kind"]}" data-search="{search_text}" id="item-{index}">'
            f'<div class="meta"><span class="tag">{kind_label}</span>'
            f'<span class="year">{year}</span><span class="source">{source}</span></div>'
            f'<h3 dir="auto">{title}</h3>'
            f'<p class="entity-basis" dir="auto"><span>التصنيف: {basis}</span>'
            f'<span class="category">الفئة: {html.escape(kind_label)}</span></p>'
            f'<div class="links">{links}</div></article>'
        )
        groups.setdefault(record["entity"], []).append(article)

    entity_sections = "".join(
        f'<section class="entity-group"><h2 dir="auto">{html.escape(entity)}</h2>'
        f'{"".join(groups[entity])}</section>'
        for entity in entities
    )
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Search and group Syrian laws and decrees by government entity, year, or both.">
<title>أرشيف القوانين والمراسيم السورية</title>
<style>
:root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #17212b; background: #f3f6f8; }}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{ margin: 0; touch-action: manipulation; -webkit-tap-highlight-color: rgba(7, 94, 155, .18); }}
header {{ background: #132d46; color: white; padding: 2rem max(1rem, calc((100% - 1120px)/2)); }}
h1 {{ margin: 0 0 .45rem; line-height: 1.2; text-wrap: balance; }}
.skip-link {{ position: absolute; top: -4rem; right: 1rem; z-index: 2; padding: .6rem .8rem; color: #132d46; background: white; border-radius: .3rem; }}
.skip-link:focus {{ top: .7rem; }}
.intro {{ max-width: 860px; line-height: 1.7; color: #e2ebf1; }}
main {{ max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; }}
.toolbar {{ display: flex; flex-wrap: wrap; align-items: end; gap: .8rem; margin-bottom: 1rem; }}
label {{ display: grid; gap: .3rem; font-weight: 650; }}
input, select {{ min-height: 2.8rem; padding: .6rem .75rem; border: 1px solid #aebbc6; border-radius: .4rem; background-color: white; color: #17212b; font: inherit; }}
input {{ width: min(100%, 30rem); }}
.count {{ color: #536575; margin: .5rem 0 1rem; font-variant-numeric: tabular-nums; }}
.entity-group {{ margin: 1.5rem 0 2rem; }}
.entity-group > h2 {{ margin: 0 0 .5rem; line-height: 1.4; text-wrap: pretty; }}
.entry {{ background: white; border: 1px solid #dce3e8; border-radius: .6rem; padding: 1rem 1.2rem; margin: .7rem 0; content-visibility: auto; contain-intrinsic-size: auto 8rem; }}
.entry h3 {{ margin: .55rem 0; font-size: 1.05rem; line-height: 1.55; text-wrap: pretty; overflow-wrap: anywhere; }}
.meta {{ display: flex; flex-wrap: wrap; gap: .55rem; align-items: center; color: #536575; font-size: .88rem; }}
.tag {{ color: #163d57; background: #e8f0f5; border-radius: .25rem; padding: .12rem .45rem; font-weight: 700; }}
.year {{ font-variant-numeric: tabular-nums; }}
.entity-basis {{ display: flex; flex-wrap: wrap; align-items: center; gap: .35rem .8rem; margin: .35rem 0 .65rem; color: #536575; font-size: .85rem; }}
.category {{ display: inline-flex; border-radius: .25rem; padding: .08rem .4rem; color: #163d57; background: #e8f0f5; font-weight: 650; }}
.links {{ display: flex; flex-wrap: wrap; gap: .6rem 1rem; }}
.open-link {{ display: inline-block; color: #075e9b; font-weight: 650; overflow-wrap: anywhere; }}
.open-link:hover {{ color: #003f69; text-decoration-thickness: 2px; }}
a:focus-visible, input:focus-visible, select:focus-visible {{ outline: 3px solid #f0ad00; outline-offset: 3px; }}
.empty {{ padding: 1rem; color: #536575; background: white; border-radius: .5rem; }}
footer {{ max-width: 1120px; margin: 2rem auto; padding: 0 1rem 2rem; color: #536575; font-size: .88rem; line-height: 1.7; }}
@media (max-width: 600px) {{ header {{ padding: 1.25rem 1rem; }} .entry {{ padding: .9rem; }} }}
@media (prefers-reduced-motion: reduce) {{ html {{ scroll-behavior: auto; }} }}
</style>
</head>
<body>
<a class="skip-link" href="#main">انتقل إلى المحتوى</a>
<header>
<h1>أرشيف القوانين والمراسيم السورية</h1>
<p class="intro">يجمع هذا الفهرس ملفات التشريعات السورية من أرشيف 1920–2024 وسجلات الذاكرة السورية، بما فيها القرارات والتعاميم الإدارية لعامي 2025 و2026. غيّر طريقة التجميع بين الجهة والسنة أو كليهما، وابحث بالعربية أو الإنجليزية. جهة الإصدار مأخوذة من بيانات الذاكرة السورية؛ أما الأرشيف الأقدم فيستفيد من الجهات المذكورة في العنوان أو حقول الوزارة والوزير في نص PDF عند توفرها، ويعرض «الجهة غير محددة» عند غياب دليل واضح.</p>
</header>
<main id="main">
<div class="toolbar">
<label for="search">بحث بالعنوان أو الجهة
<input id="search" name="q" type="search" autocomplete="off" placeholder="مثال: 1980 أو وزارة المالية…"></label>
<label for="kind">نوع التشريع
<select id="kind" name="kind"><option value="">كل أنواع السجلات</option><option value="law">قوانين</option><option value="decree">مراسيم</option><option value="mixed">قانون / مرسوم</option><option value="admin">قرارات وتعاميم إدارية</option></select></label>
<label for="entity-filter">تصفية حسب الجهة
<select id="entity-filter" name="entity"><option value="">كل الجهات</option>{entity_options}</select></label>
<label for="grouping">طريقة التجميع
<select id="grouping" name="group"><option value="entity">حسب الجهة</option><option value="year">حسب السنة</option><option value="entity-year">الجهة ثم السنة</option></select></label>
</div>
<p class="count" id="count" aria-live="polite"></p>
<div id="groups">{entity_sections}</div>
<p class="empty" id="no-results" hidden>لا توجد نتائج مطابقة. جرّب تغيير البحث أو نوع التشريع.</p>
</main>
<footer>{len(records)} مدخلاً و{total_links} رابطاً محلياً أو إلى سجل المصدر · بُني {built_at}. تشمل القرارات والتعاميم الإدارية سجلات عامي 2025 و2026 فقط؛ لم تُدرج ملفات مجلد pre-new-state. تصنيف الجهة في الأرشيف الأقدم آلي وتقريبي، والسنة التي لا تظهر في اسم الملف معروضة كغير محددة.</footer>
<script>
const search = document.getElementById("search");
const kind = document.getElementById("kind");
const entityFilter = document.getElementById("entity-filter");
const grouping = document.getElementById("grouping");
const groups = document.getElementById("groups");
const count = document.getElementById("count");
const noResults = document.getElementById("no-results");
const entries = [...document.querySelectorAll(".entry")];
const collator = new Intl.Collator("ar", {{ numeric: true, sensitivity: "base" }});

function update() {{
  const query = search.value.trim().normalize("NFC").replace(/[\\u064b-\\u065f\\u0670\\u0640]/g, "").toLocaleLowerCase();
  const selectedKind = kind.value;
  const selectedEntity = entityFilter.value;
  const mode = grouping.value;
  const buckets = new Map();
  let visible = 0;

  for (const entry of entries) {{
    const show = (!query || entry.dataset.search.includes(query)) &&
      (!selectedKind || entry.dataset.kind === selectedKind) &&
      (!selectedEntity || entry.dataset.entity === selectedEntity);
    if (!show) continue;

    visible += 1;
    let key;
    if (mode === "year") key = entry.dataset.year;
    else if (mode === "entity-year") key = `${{entry.dataset.entity}}\\u0000${{entry.dataset.year}}`;
    else key = entry.dataset.entity;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(entry);
  }}

  const keys = [...buckets.keys()].sort((left, right) => {{
    if (mode === "year") {{
      if (left === "غير محدد") return 1;
      if (right === "غير محدد") return -1;
      return Number(right) - Number(left);
    }}
    const leftEntity = mode === "entity-year" ? left.split("\\u0000")[0] : left;
    const rightEntity = mode === "entity-year" ? right.split("\\u0000")[0] : right;
    const entityOrder = collator.compare(leftEntity, rightEntity);
    if (entityOrder || mode !== "entity-year") return entityOrder;
    const leftYear = left.split("\\u0000")[1];
    const rightYear = right.split("\\u0000")[1];
    if (leftYear === "غير محدد") return 1;
    if (rightYear === "غير محدد") return -1;
    return Number(rightYear) - Number(leftYear);
  }});

  const fragment = document.createDocumentFragment();
  for (const key of keys) {{
    const section = document.createElement("section");
    section.className = "entity-group";
    const heading = document.createElement("h2");
    heading.dir = "auto";
    heading.textContent = mode === "entity-year"
      ? `${{key.split("\\u0000")[0]}} · ${{key.split("\\u0000")[1]}}`
      : key;
    section.append(heading);
    for (const entry of buckets.get(key)) section.append(entry);
    fragment.append(section);
  }}
  groups.replaceChildren(fragment);
  count.textContent = `${{visible.toLocaleString("ar")}} تشريعاً ضمن ${{keys.length.toLocaleString("ar")}} مجموعة`;
  noResults.hidden = visible > 0;
}}

search.addEventListener("input", update);
kind.addEventListener("change", update);
entityFilter.addEventListener("change", update);
grouping.addEventListener("change", update);
update();
</script>
</body>
</html>
"""


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--older-archive", type=Path, default=DEFAULT_OLDER_ARCHIVE)
    cli.add_argument("--memory-archive", type=Path, default=DEFAULT_MEMORY_ARCHIVE)
    cli.add_argument("--admin-archive", type=Path, default=DEFAULT_ADMIN_ARCHIVE)
    cli.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = cli.parse_args()

    if not args.older_archive.is_dir():
        cli.error(f"Older law archive not found: {args.older_archive}")
    if not args.memory_archive.is_dir():
        cli.error(f"Syrian Memory archive not found: {args.memory_archive}")
    if not args.admin_archive.is_dir():
        cli.error(f"Syrian Memory admin archive not found: {args.admin_archive}")

    records = collect_records(args.older_archive, args.memory_archive, args.admin_archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_html(records, args.output), encoding="utf-8")
    print(
        f"Wrote {len(records)} archive entries from "
        f"{len({record['entity'] for record in records})} entity groups "
        f"to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
