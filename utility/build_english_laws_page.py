#!/usr/bin/env python3
"""Build an English law/decree link page from government_laws.html."""

import argparse
import csv
import html
import re
from html.parser import HTMLParser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "government_laws.html"
DEFAULT_OUTPUT = ROOT / "government_laws_english.html"
DEFAULT_REGISTRY = (
    ROOT / "data/syr-legal-ai-resources/Syria_Comprehensive_Sources_Registry_v2.csv"
)
DEFAULT_SYRIA_LAW_PDFS = ROOT / "data/raw/syria_law_unofficial_eng"
REFERENCE_ENTITY = "Cross-government legal references"
ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
ENGLISH_HINT_RE = re.compile(
    r"\b(?:law|laws|decree|decrees|legislation|regulation|english)\b",
    re.IGNORECASE,
)
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
INSTRUMENT_TERM_RE = re.compile(
    r"\b(?:law|decree|legislation|act|code)\b|قانون|مرسوم",
    re.IGNORECASE,
)
NUMBER_RE = re.compile(
    r"\b(?:19|20)\d{2}\b|"
    r"\b(?:no|number)\.?\s*[#/:()-]*\s*\d+|رقم\s*[#/:()-]*\s*\d+|"
    r"\b(?:law|decree)\b\D{0,10}\d+|(?:قانون|مرسوم)\D{0,10}\d+",
    re.IGNORECASE,
)
NUMBER_CAPTURE_RE = re.compile(
    r"\b(?:no|number)\.?\s*[#/:()-]*\s*(\d+)|"
    r"رقم\s*[#/:()-]*\s*(\d+)|"
    r"\b(?:law|decree)\b\D{0,10}(\d+)|"
    r"(?:قانون|مرسوم)\D{0,10}(\d+)",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
GARBLED_TITLE_RE = re.compile(r"[ØÙÃÐÞ]")
LEGAL_SOURCE_RE = re.compile(
    r"law|legal|legislation|gazette|decree|court|case|regulation|procurement|"
    r"customs|labou?r|employment|tax|arbitration|investment",
    re.IGNORECASE,
)
REFERENCE_HINT_RE = re.compile(
    r"guide|index|library|page|database|repository|faq|overview|record|source|chapter",
    re.IGNORECASE,
)
LAW_DOCUMENT_HINT_RE = re.compile(
    r"\b(?:law|act|decree|resolution|regulation)\b",
    re.IGNORECASE,
)
NON_INSTRUMENT_PATH_RE = re.compile(
    r"/(?:category|projects?|news|programs?|faculty-of-law|events-and-activities)/"
    r"|sharer\.php",
    re.IGNORECASE,
)


class Node:
    def __init__(self, tag: str, attributes: dict[str, str], parent=None):
        self.tag = tag
        self.attributes = attributes
        self.parent = parent
        self.children = []

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def text(self) -> str:
        parts = []
        for child in self.children:
            parts.append(child.text() if isinstance(child, Node) else child)
        return re.sub(r"\s+", " ", " ".join(parts)).strip()

    def has_class(self, name: str) -> bool:
        return name in self.attributes.get("class", "").split()


class DocumentParser(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in self.VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _descendants_before_nested_lists(node: Node):
    def walk_children(current: Node):
        for child in current.children:
            if not isinstance(child, Node) or child.tag == "li":
                continue
            yield child
            yield from walk_children(child)

    yield from walk_children(node)


def _label_for_list_item(item: Node) -> str | None:
    current = item
    while current is not None and current.tag != "section":
        if current.tag == "li":
            for node in _descendants_before_nested_lists(current):
                if node.tag == "span" and node.has_class("tag"):
                    return node.text()
        current = current.parent
    return None


def _english_language(label: str) -> bool:
    return label.strip().casefold() in {"en", "english"}


def _english_hint(title: str, url: str) -> bool:
    evidence = unquote(f"{title} {url}")
    return bool(not ARABIC_RE.search(evidence) and ENGLISH_HINT_RE.search(evidence))


def _is_specific_instrument(title: str, url: str, kind: str) -> bool:
    evidence = unquote(f"{title} {url}").translate(ARABIC_DIGITS)
    if NON_INSTRUMENT_PATH_RE.search(url):
        return False
    if not INSTRUMENT_TERM_RE.search(evidence):
        return False
    if NUMBER_RE.search(evidence):
        return True
    return kind.casefold() == "file" and Path(url.split("?", 1)[0]).suffix.lower() in {
        ".pdf", ".doc", ".docx", ".txt",
    }


def _instrument_key(entry: dict[str, str]) -> tuple[str, str, str] | None:
    evidence = unquote(f"{entry['title']} {entry['url']}").translate(ARABIC_DIGITS)
    number_match = NUMBER_CAPTURE_RE.search(evidence)
    if not number_match:
        return None
    number = next((value for value in number_match.groups() if value), "")
    years = YEAR_RE.findall(evidence)
    return entry["entity"], entry["category"], f"{number}:{years[-1] if years else ''}"


def _clean_title(title: str, url: str) -> str:
    title = unquote(title or "").strip()
    slug = Path(unquote(url.split("?", 1)[0])).stem
    if not title or title.casefold() == "english" or GARBLED_TITLE_RE.search(title):
        title = slug
    elif (
        ARABIC_RE.search(title)
        and re.match(r"(?:law|decree)[-_]\d+", slug, re.IGNORECASE)
        and YEAR_RE.search(slug)
    ):
        title = re.sub(r"-\d+$", "", slug)
    return re.sub(r"[-_]+", " ", title).strip() or url


def _title_score(title: str) -> int:
    if not title or title.casefold() == "english" or GARBLED_TITLE_RE.search(title):
        return 0
    if re.search(r"[A-Za-z]", title) and not ARABIC_RE.search(title):
        return 2
    return 1


def _registry_entity(source_name: str, authority: str, url: str) -> str:
    source_name_lower = source_name.casefold()
    hostname = urlsplit(url).hostname or ""
    hostname = re.sub(r"^www\.", "", hostname).casefold()
    if not (
        hostname.endswith(".gov.sy")
        or hostname.endswith(".sisc.sy")
        or "official ministry" in authority.casefold()
        or "official regulator" in authority.casefold()
        or "official agency" in authority.casefold()
    ):
        return REFERENCE_ENTITY
    if "central bank" in source_name_lower:
        return "Central Bank of Syria"
    if "investment agency" in source_name_lower or (
        "private banks establishment law" in source_name_lower
    ):
        return "Syrian Investment Agency"
    if "ministry of administrative development" in source_name_lower:
        return "Ministry of Administrative Development"
    if "ministry of communications" in source_name_lower:
        return "Ministry of Communications"
    return re.sub(
        r"\s+(?:legislation EN|legislation|legal page|legal listings|telecom law PDF)$",
        "",
        source_name,
        flags=re.IGNORECASE,
    )


def _registry_category(source_name: str, url: str) -> str:
    source_name_lower = source_name.casefold()
    if "syria.law" in url.casefold() or REFERENCE_HINT_RE.search(source_name):
        return "Reference"
    if (
        "wipo lex" in source_name_lower
        or (
            LAW_DOCUMENT_HINT_RE.search(source_name)
            and "legislation" not in source_name_lower
        )
        or re.search(
            r"\b(?:19|20)\d{2}\b|\bno\.?\s*\d+",
            f"{source_name} {url}",
            re.IGNORECASE,
        )
    ):
        return "Law"
    return "Reference"


def _topic_terms(value: str) -> set[str]:
    terms = re.findall(r"[a-z0-9]+", value.casefold())
    ignored = {
        "syria", "syrian", "law", "laws", "legal", "legislation", "english",
        "pdf", "the", "of", "and", "for", "page", "source", "guide", "index",
    }
    terms = [term for term in terms if term not in ignored]
    return {
        "company" if term == "companies" else "tax" if term == "taxation" else term
        for term in terms
    }


def extract_registry_links(
    registry_path: Path = DEFAULT_REGISTRY,
    pdf_directory: Path = DEFAULT_SYRIA_LAW_PDFS,
) -> list[dict]:
    entries = []
    with registry_path.open(encoding="utf-8-sig", newline="") as registry_file:
        for row in csv.DictReader(registry_file):
            source_name = row.get("Source_Name", "").strip()
            source_url = row.get("Source_URL", "").strip()
            authority = row.get("Original_Authority", "").strip()
            language = row.get("Original_Language", "").casefold()
            evidence = f"{source_name} {source_url}"
            if (
                not source_name
                or not source_url
                or "english" not in language
                or not LEGAL_SOURCE_RE.search(evidence)
            ):
                continue
            entries.append({
                "entity": _registry_entity(source_name, authority, source_url),
                "category": _registry_category(source_name, source_url),
                "title": source_name,
                "english_label": (
                    f"{authority} · {row.get('Domain_Secondary', '').strip()}"
                ).strip(" ·"),
                "url": source_url,
                "source_url": "",
                "alternate_urls": [],
                "additional_links": [],
                "domain": row.get("Domain_Secondary", "").strip(),
            })

    reference_entries = [
        entry for entry in entries if "syria.law" in entry["url"].casefold()
    ]
    for pdf_path in sorted(pdf_directory.rglob("*.pdf")):
        topic = pdf_path.stem.split("|", 1)[0].strip()
        if not topic:
            continue
        pdf_url = quote(pdf_path.relative_to(ROOT).as_posix(), safe="/")
        terms = _topic_terms(topic)
        matches = [
            entry for entry in reference_entries
            if terms.intersection(
                _topic_terms(f"{entry['title']} {entry['domain']}")
            )
        ]
        if matches:
            target = max(
                matches,
                key=lambda entry: len(
                    terms.intersection(
                        _topic_terms(f"{entry['title']} {entry['domain']}")
                    )
                ),
            )
            target["additional_links"].append({
                "url": pdf_url,
                "label": "Open downloaded SYRIA.LAW PDF",
            })
        else:
            entries.append({
                "entity": REFERENCE_ENTITY,
                "category": "Reference",
                "title": f"SYRIA.LAW · {topic}",
                "english_label": "Secondary legal reference · downloaded PDF",
                "url": pdf_url,
                "source_url": "",
                "alternate_urls": [],
                "additional_links": [],
                "domain": topic,
            })
    return entries


def extract_english_law_links(markup: str) -> list[dict[str, str]]:
    parser = DocumentParser()
    parser.feed(markup)
    entries = []
    seen = set()

    for section in parser.root.walk():
        if section.tag != "section" or not section.has_class("entity"):
            continue

        entity_heading = next(
            (node for node in section.walk() if node.tag == "h2"), None
        )
        entity_name = entity_heading.text() if entity_heading else "Unknown entity"
        source_block = next(
            (
                node for node in section.walk()
                if node.tag == "p" and node.has_class("source")
            ),
            None,
        )
        source_anchor = next(
            (
                node for node in source_block.walk()
                if node.tag == "a"
            ),
            None,
        ) if source_block else None
        source_url = source_anchor.attributes.get("href", "") if source_anchor else ""

        for item in section.walk():
            if item.tag != "li":
                continue
            label = _label_for_list_item(item)
            parts = label.split("·", 1) if label else []
            category = parts[0].strip().casefold() if parts else ""
            kind = parts[1].strip().casefold() if len(parts) > 1 else ""
            if category not in {"law", "decree"}:
                continue

            direct_nodes = list(_descendants_before_nested_lists(item))
            anchors = [node for node in direct_nodes if node.tag == "a"]
            language_labels = [
                node.text() for node in direct_nodes
                if node.tag == "span" and node.has_class("language")
            ]
            primary_anchor = next(
                (node for node in anchors if not node.has_class("english-link")),
                None,
            )
            primary_title = primary_anchor.text() if primary_anchor else ""

            for anchor in anchors:
                url = anchor.attributes.get("href", "").strip()
                if not url:
                    continue
                title = anchor.text()
                paired_english = anchor.has_class("english-link")
                explicit_language = any(
                    _english_language(label) for label in language_labels
                )
                if not (paired_english or explicit_language or _english_hint(title, url)):
                    continue

                display_title = (
                    primary_title if paired_english and primary_title else title
                )
                if not _is_specific_instrument(
                    display_title, url, kind
                ):
                    continue
                display_title = _clean_title(display_title, url)
                key = (entity_name, category, url)
                if key in seen:
                    continue
                seen.add(key)
                entries.append({
                    "entity": entity_name,
                    "category": category.title(),
                    "title": display_title or title or url,
                    "english_label": title if paired_english else "",
                    "url": url,
                    "source_url": source_url,
                })

    preferred_titles = {}
    for entry in entries:
        key = _instrument_key(entry)
        if key and (
            key not in preferred_titles
            or _title_score(entry["title"]) > _title_score(preferred_titles[key])
        ):
            preferred_titles[key] = entry["title"]
    for entry in entries:
        key = _instrument_key(entry)
        if (
            key
            and _title_score(entry["title"]) < _title_score(preferred_titles[key])
        ):
            entry["title"] = preferred_titles[key]

    grouped = []
    group_indexes = {}
    for entry in entries:
        key = _instrument_key(entry) or (
            entry["entity"], entry["category"], entry["url"]
        )
        if key not in group_indexes:
            entry["alternate_urls"] = []
            group_indexes[key] = len(grouped)
            grouped.append(entry)
        else:
            grouped[group_indexes[key]]["alternate_urls"].append(entry["url"])

    return grouped


def render_html(entries: list[dict], source_name: str) -> str:
    entities = sorted({entry["entity"] for entry in entries}, key=str.casefold)
    total_links = sum(
        1
        + len(entry.get("alternate_urls", []))
        + len(entry.get("additional_links", []))
        for entry in entries
    )
    grouped_cards: dict[str, list[str]] = {}
    for index, entry in enumerate(entries):
        title = html.escape(entry["title"])
        category = html.escape(entry["category"])
        url = html.escape(entry["url"], quote=True)
        source_url = html.escape(entry["source_url"], quote=True)
        english_label = html.escape(entry["english_label"])
        domain = html.escape(entry.get("domain", ""))
        search_text = html.escape(
            f"{entry['entity']} {entry['category']} {entry['title']} "
            f"{entry['url']} {' '.join(entry.get('alternate_urls', []))} "
            f"{' '.join(link['url'] for link in entry.get('additional_links', []))} "
            f"{domain} {entry['english_label']}",
            quote=True,
        ).casefold()
        source_link = (
            f'<a href="{source_url}" target="_blank" rel="noopener noreferrer">'
            "Official site</a>"
            if source_url else ""
        )
        english_text = f"<p class=\"english-label\">{english_label}</p>" if english_label else ""
        alternate_links = "".join(
            '<p class="alternate-link"><a class="open-link" '
            f'href="{html.escape(alternate_url, quote=True)}" target="_blank" '
            'rel="noopener noreferrer">Open alternate English source '
            '<span aria-hidden="true">↗</span></a></p>'
            for alternate_url in entry.get("alternate_urls", [])
        )
        additional_links = "".join(
            '<p class="additional-link"><a class="open-link" '
            f'href="{html.escape(link["url"], quote=True)}" target="_blank" '
            'rel="noopener noreferrer">'
            f'{html.escape(link["label"])} <span aria-hidden="true">↗</span></a></p>'
            for link in entry.get("additional_links", [])
        )
        domain_tag = f'<span class="domain">{domain}</span>' if domain else ""
        card = (
            f'<article class="entry" data-category="{category}" '
            f'data-search="{search_text}" id="law-{index}">'
            f'<div class="meta"><span class="tag">{category}</span>{domain_tag}</div>'
            f'<h3>{title}</h3>{english_text}'
            f'<a class="open-link" href="{url}" target="_blank" '
            'rel="noopener noreferrer">Open English source '
            '<span aria-hidden="true">↗</span></a>'
            f'{alternate_links}'
            f'{additional_links}'
            f'<p class="source">{source_link}</p></article>'
        )
        grouped_cards.setdefault(entry["entity"], []).append(card)

    entity_sections = "".join(
        f'<section class="entity-group"><h2>{html.escape(entity)}</h2>'
        f'{"".join(grouped_cards[entity])}</section>'
        for entity in entities
    )

    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    source_name = html.escape(source_name)
    return f"""<!doctype html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="A searchable index of English law and decree links from Syrian government websites.">
<title>English Syrian Laws &amp; Decrees</title>
<style>
:root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #17212b; background: #f3f6f8; }}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{ margin: 0; touch-action: manipulation; -webkit-tap-highlight-color: rgba(7, 94, 155, .18); }}
header {{ background: #132d46; color: white; padding: 2rem max(1rem, calc((100% - 1100px)/2)); }}
h1 {{ margin: 0 0 .45rem; line-height: 1.15; }}
.skip-link {{ position: absolute; top: -4rem; left: 1rem; z-index: 2; padding: .6rem .8rem; color: #132d46; background: white; border-radius: .3rem; }}
.skip-link:focus {{ top: .7rem; }}
.intro {{ max-width: 760px; line-height: 1.55; color: #e2ebf1; }}
main {{ max-width: 1100px; margin: 1.5rem auto; padding: 0 1rem; }}
.toolbar {{ display: flex; flex-wrap: wrap; align-items: end; gap: .8rem; margin-bottom: 1rem; }}
label {{ display: grid; gap: .3rem; font-weight: 600; }}
input, select {{ min-height: 2.8rem; padding: .6rem .75rem; border: 1px solid #aebbc6; border-radius: .4rem; background-color: white; color: #17212b; }}
input {{ width: min(100%, 30rem); }}
.count {{ color: #536575; margin: .5rem 0 1rem; }}
.entity-group {{ margin: 1.5rem 0 2rem; }}
.entity-group > h2 {{ margin: 0 0 .5rem; line-height: 1.3; text-wrap: pretty; }}
.entry {{ background: white; border: 1px solid #dce3e8; border-radius: .6rem; padding: 1rem 1.2rem; margin: .8rem 0; }}
.entry h3 {{ margin: .55rem 0; font-size: 1.12rem; line-height: 1.4; text-wrap: pretty; }}
.meta {{ display: flex; flex-wrap: wrap; gap: .55rem; align-items: center; color: #536575; font-size: .9rem; }}
.tag {{ color: #163d57; background: #e8f0f5; border-radius: .25rem; padding: .12rem .45rem; font-weight: 650; }}
.domain {{ color: #536575; }}
.english-label {{ color: #536575; font-size: .9rem; margin: .2rem 0 .6rem; }}
.open-link {{ display: inline-block; color: #075e9b; font-weight: 650; overflow-wrap: anywhere; }}
.open-link:hover, .source a:hover {{ color: #003f69; text-decoration-thickness: 2px; }}
a:focus-visible, input:focus-visible, select:focus-visible {{ outline: 3px solid #f0ad00; outline-offset: 3px; }}
.source {{ margin: .55rem 0 0; font-size: .85rem; }}
.source a {{ color: #536575; }}
.empty {{ padding: 1rem; color: #536575; background: white; border-radius: .5rem; }}
.back {{ color: #e2ebf1; }}
footer {{ max-width: 1100px; margin: 2rem auto; padding: 0 1rem 2rem; color: #536575; font-size: .88rem; line-height: 1.5; }}
@media (max-width: 600px) {{ header {{ padding: 1.25rem 1rem; }} .entry {{ padding: .9rem; }} }}
@media (prefers-reduced-motion: reduce) {{ html {{ scroll-behavior: auto; }} }}
</style>
</head>
<body>
<a class="skip-link" href="#main">Skip to content</a>
<header>
<h1>English Syrian Laws &amp; Decrees</h1>
<p class="intro">English-language laws, decrees, and related legal references from government entities and the source registry. Government-published links are grouped by entity; cross-government guides and databases are labeled as references, not official legal texts.</p>
<p><a class="back" href="government_laws.html">Browse the complete government law index</a></p>
</header>
<main id="main">
<div class="toolbar">
<label for="search">Search titles or government entities
<input id="search" name="q" type="search" autocomplete="off" placeholder="e.g., Decree 189 or وزارة…"></label>
<label for="category">Type
<select id="category" name="type"><option value="">All laws and references</option><option value="Law">Laws</option><option value="Decree">Decrees</option><option value="Reference">References</option></select></label>
</div>
<p class="count" id="count" aria-live="polite"></p>
{entity_sections if entries else '<p class="empty">No English legal links were present in the selected sources.</p>'}
<p class="empty" id="no-results" hidden>No links match your search. Clear the search or choose another type.</p>
</main>
<footer>Sources: <a href="{source_name}">{source_name}</a> and selected English-language law-related sources from the v2 registry. {len(entries)} entries with {total_links} links across {len(entities)} entity/source groups · Built {built_at}. Secondary references are identified; links remain hosted by their publishers or included as local PDFs.</footer>
<script>
const search = document.getElementById("search");
const category = document.getElementById("category");
const entries = [...document.querySelectorAll(".entry")];
const groups = [...document.querySelectorAll(".entity-group")];
const count = document.getElementById("count");
const noResults = document.getElementById("no-results");
function update() {{
  const query = search.value.trim().toLocaleLowerCase();
  const type = category.value;
  let visible = 0;
  let visibleLinks = 0;
  for (const entry of entries) {{
    const show = (!query || entry.dataset.search.includes(query)) &&
      (!type || entry.dataset.category === type);
    entry.hidden = !show;
    if (show) {{
      visible += 1;
      visibleLinks += 1
        + entry.querySelectorAll(".alternate-link").length
        + entry.querySelectorAll(".additional-link").length;
    }}
  }}
  for (const group of groups) {{
    group.hidden = !group.querySelector(".entry:not([hidden])");
  }}
  count.textContent = `${{visibleLinks}} English links across ${{visible}} instruments`;
  noResults.hidden = visible > 0;
}}
search.addEventListener("input", update);
category.addEventListener("change", update);
update();
</script>
</body>
</html>
"""


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    cli.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    cli.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    cli.add_argument("--syria-law-pdfs", type=Path, default=DEFAULT_SYRIA_LAW_PDFS)
    args = cli.parse_args()
    if not args.input.is_file():
        cli.error(f"Input index not found: {args.input}")
    if not args.registry.is_file():
        cli.error(f"Source registry not found: {args.registry}")

    entries = extract_english_law_links(args.input.read_text(encoding="utf-8"))
    known_urls = {
        url
        for entry in entries
        for url in [entry["url"], *entry.get("alternate_urls", [])]
    }
    for entry in extract_registry_links(args.registry, args.syria_law_pdfs):
        if entry["url"] in known_urls:
            continue
        known_urls.add(entry["url"])
        entries.append(entry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        render_html(entries, args.input.name), encoding="utf-8"
    )
    print(
        f"Wrote {len(entries)} English legal entries from "
        f"{len({entry['entity'] for entry in entries})} entity/source groups "
        f"to {args.output.resolve()}"
    )


if __name__ == "__main__":
    main()
