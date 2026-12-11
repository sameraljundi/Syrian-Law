#!/usr/bin/env python3
"""Build an HTML index of legal pages and documents on official Syrian websites."""

import argparse
import html
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag, unquote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup


DIRECTORY_URL = "https://syrian.zone/syofficial"
DEFAULT_OUTPUT = Path("government_laws.html")
USER_AGENT = "SyrianGovernmentLawLinkCollector/1.0"
REQUEST_TIMEOUT = 25
MAX_PAGE_BYTES = 4 * 1024 * 1024
SOCIAL_HOSTS = {
    "x.com", "twitter.com", "facebook.com", "instagram.com", "youtube.com",
    "youtu.be", "t.me", "telegram.me", "whatsapp.com", "linkedin.com",
}
DOCUMENT_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".zip"
}
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

LEGAL_TERMS = {
    "law": ("قانون", "قوانين", "law", "laws", "legislation"),
    "decree": ("مرسوم", "مراسيم", "decree", "decrees"),
    "decision": ("قرار", "قرارات", "decision", "decisions"),
    "circular": ("تعميم", "تعاميم", "circular", "circulars"),
    "order": ("أمر", "أوامر", "أمر إداري", "administrative order", "orders"),
    "regulation": ("نظام", "أنظمة", "لائحة", "لوائح", "regulation", "regulations"),
    "instruction": ("تعليمات", "instruction", "instructions"),
    "directive": ("بلاغ", "توجيه", "توجيهات", "directive", "directives"),
    "legislation": ("تشريع", "تشريعات", "legislation"),
}
ENGLISH_HINTS = (
    "law", "decree", "decision", "circular", "order", "regulation",
    "instruction", "legislation", "english",
)


@dataclass
class Entity:
    name: str
    website: str
    profile: str = ""


@dataclass
class CrawlResult:
    entity: Entity
    pages_visited: list[str] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def has_legal_term(value: str) -> bool:
    lowered = (value or "").casefold()
    for terms in LEGAL_TERMS.values():
        for term in terms:
            if re.fullmatch(r"[a-z ]+", term):
                if re.search(rf"\b{re.escape(term)}\b", lowered):
                    return True
            elif term in lowered:
                return True
    return False


def document_extension(url: str) -> str:
    path = urlparse(url).path.lower()
    return Path(path).suffix


def is_document_url(url: str) -> bool:
    return document_extension(url) in DOCUMENT_EXTENSIONS


def _host_is_related(host: str, seed_host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    seed_host = (seed_host or "").lower().rstrip(".")
    return bool(host and seed_host and (
        host == seed_host
        or host.endswith("." + seed_host)
        or seed_host.endswith("." + host)
    ))


def _safe_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not parsed.username


def _is_official_site_label(anchor) -> bool:
    label = " ".join(
        str(anchor.get(attr, "")) for attr in ("title", "aria-label", "rel")
    ).casefold()
    return "الموقع الرسمي" in label or "official website" in label or "official site" in label


def parse_official_sites(markup: str) -> list[Entity]:
    soup = BeautifulSoup(markup, "html.parser")
    found: dict[str, Entity] = {}

    def add_entity(name: str, website: str, profile: str = "") -> None:
        if not _safe_http_url(website):
            return
        parsed = urlparse(website)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        key = host
        if not host or any(host == social or host.endswith("." + social) for social in SOCIAL_HOSTS):
            return
        found.setdefault(
            key,
            Entity(name=name or host, website=website, profile=profile),
        )

    for anchor in soup.find_all("a", href=True):
        if not _is_official_site_label(anchor):
            continue
        website = urljoin(DIRECTORY_URL, anchor["href"].strip())
        heading = anchor.find_previous(["h2", "h3", "h4"])
        name = heading.get_text(" ", strip=True) if heading else ""
        if not name:
            name = anchor.get("aria-label", "").replace("الموقع الرسمي — ", "").strip()
        profile = ""
        if heading:
            profile_anchor = heading.find("a", href=True)
            if profile_anchor:
                profile = urljoin(DIRECTORY_URL, profile_anchor["href"])
        add_entity(name, website, profile)

    index_heading = soup.find(id="all-syofficial-index-heading")
    if index_heading is None:
        index_heading = next(
            (
                heading for heading in soup.find_all(["h2", "h3"])
                if "فهرس الجهات والحسابات الرسمية" in heading.get_text(" ", strip=True)
            ),
            None,
        )
    index = index_heading.parent.find_next_sibling("ul") if index_heading else None
    if index:
        for anchor in index.find_all("a", href=True):
            website = urljoin(DIRECTORY_URL, anchor["href"].strip())
            host = urlparse(website).hostname or ""
            if _host_is_related(host, urlparse(DIRECTORY_URL).hostname or ""):
                continue
            add_entity(anchor.get_text(" ", strip=True), website)
    return list(found.values())


def classify_link(title: str, url: str, context: str) -> str:
    text = " ".join((title, unquote(url), context))
    for category, terms in LEGAL_TERMS.items():
        if any(term in text.casefold() for term in terms):
            return category
    return "document"


def _language(title: str, url: str, context: str) -> str:
    path_parts = {part.casefold() for part in urlparse(url).path.split("/") if part}
    if path_parts.intersection({"en", "eng", "english", "en-us", "en-gb"}):
        return "en"
    if path_parts.intersection({"ar", "ara", "arabic", "ar-sa"}):
        return "ar"
    path_title = unquote(Path(urlparse(url).path).name)
    evidence = " ".join((title, path_title))
    if re.search(r"[\u0600-\u06ff]", evidence):
        return "ar"
    if any(hint in evidence.casefold() for hint in ENGLISH_HINTS):
        return "en"
    if re.search(r"[\u0600-\u06ff]", context):
        return "ar"
    return "unknown"


def _reference_key(title: str, url: str, category: str) -> str | None:
    text = f"{title} {unquote(url)}".translate(ARABIC_DIGITS)
    years = re.findall(r"\b(?:19|20)\d{2}\b", text)
    if not years:
        return None
    year = years[-1]
    number_match = re.search(
        r"(?:رقم|no\.?|number|#)\s*[:#/-]?\s*([0-9]+)"
        r"|(?:قانون|مرسوم|قرار|تعميم|law|decree|decision|circular)"
        r"[\s:_/#-]*(?:رقم|no\.?|number)?[\s:_/#-]*([0-9]+)",
        text,
        re.IGNORECASE,
    )
    if not number_match:
        return None
    number = next((value for value in number_match.groups() if value), None)
    return f"{category}:{number}:{year}" if number else None


def group_language_links(links: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    unkeyed: list[dict] = []
    for link in links:
        key = link.get("reference")
        if key:
            groups[key].append(link)
        else:
            unkeyed.append(link)

    grouped = []
    for key, items in groups.items():
        arabic = [item for item in items if item["language"] == "ar"]
        english = [item for item in items if item["language"] == "en"]
        if arabic and english:
            primary = arabic[0]
            grouped.append({
                **primary,
                "arabic_url": primary["url"],
                "english_url": english[0]["url"],
                "alternates": items,
            })
        else:
            grouped.extend(items)
    return sorted(
        grouped + unkeyed,
        key=lambda item: (item.get("category", ""), item.get("title", "").casefold()),
    )


class SiteCrawler:
    def __init__(self, *, max_pages: int, delay: float):
        self.max_pages = max_pages
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ar,en;q=0.8",
        })

    def _robots_parser(self, site_url: str, errors: list[str]) -> RobotFileParser:
        parsed = urlparse(site_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        parser = RobotFileParser(robots_url)
        try:
            response = self.session.get(robots_url, timeout=REQUEST_TIMEOUT)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            else:
                parser.parse([])
        except requests.RequestException as error:
            errors.append(f"Could not read robots.txt ({robots_url}): {error}")
            parser.parse([])
        return parser

    def _fetch_html(self, url: str) -> tuple[str, str] | None:
        response = self.session.get(
            url, timeout=REQUEST_TIMEOUT, allow_redirects=True, stream=True
        )
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and "html" not in content_type and "xml" not in content_type:
            response.close()
            return None
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > MAX_PAGE_BYTES:
                response.close()
                raise ValueError(f"Page exceeded {MAX_PAGE_BYTES} bytes")
            chunks.append(chunk)
        encoding = response.encoding or "utf-8"
        return b"".join(chunks).decode(encoding, errors="replace"), response.url

    def crawl(self, entity: Entity) -> CrawlResult:
        result = CrawlResult(entity=entity)
        seed_host = urlparse(entity.website).hostname or ""
        robots = self._robots_parser(entity.website, result.errors)
        queue: list[tuple[int, str]] = [(0, entity.website)]
        queued = {urldefrag(entity.website)[0]}
        visited: set[str] = set()
        collected: dict[str, dict] = {}

        while queue and len(visited) < self.max_pages:
            _, page_url = queue.pop(0)
            page_url = urldefrag(page_url)[0]
            if page_url in visited or not robots.can_fetch(USER_AGENT, page_url):
                continue
            visited.add(page_url)
            try:
                fetched = self._fetch_html(page_url)
                if fetched is None:
                    continue
                markup, final_url = fetched
                final_host = urlparse(final_url).hostname or ""
                if not _host_is_related(final_host, seed_host):
                    result.errors.append(f"Skipped cross-site redirect: {page_url} -> {final_url}")
                    continue
                result.pages_visited.append(final_url)
            except (requests.RequestException, ValueError) as error:
                result.errors.append(f"{page_url}: {error}")
                continue

            soup = BeautifulSoup(markup, "html.parser")
            page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
            page_context = " ".join(
                node.get_text(" ", strip=True)
                for node in soup.find_all(["h1", "h2", "h3"], limit=12)
            )
            legal_page = has_legal_term(f"{final_url} {page_title} {page_context}")
            if legal_page:
                collected.setdefault(final_url, {
                    "title": page_title or final_url,
                    "url": final_url,
                    "category": classify_link(page_title, final_url, page_context),
                    "language": _language(page_title, final_url, page_context),
                    "kind": "page",
                    "source_page": final_url,
                    "reference": _reference_key(page_title, final_url, "page"),
                })

            for anchor in soup.find_all("a", href=True):
                href = urljoin(final_url, anchor["href"].strip())
                href = urldefrag(href)[0]
                if not _safe_http_url(href):
                    continue
                title = (
                    anchor.get_text(" ", strip=True)
                    or anchor.get("title", "").strip()
                    or anchor.get("aria-label", "").strip()
                )
                context = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
                context = re.sub(r"\s+", " ", context)[:500]
                document = is_document_url(href)
                legal_link = has_legal_term(f"{title} {unquote(href)}")

                if legal_link or (document and legal_page):
                    category = classify_link(
                        title, href, context if document and legal_page else ""
                    )
                    if category == "document" and legal_page:
                        category = classify_link(page_title, final_url, page_context)
                    display_title = unquote(title) or context or unquote(
                        Path(urlparse(href).path).name
                    ) or href
                    collected.setdefault(href, {
                        "title": display_title,
                        "url": href,
                        "category": category,
                        "language": _language(display_title, href, context),
                        "kind": "document" if document else "page",
                        "source_page": final_url,
                        "reference": _reference_key(display_title, href, category),
                    })

                if document or not _host_is_related(urlparse(href).hostname or "", seed_host):
                    continue
                if href in queued:
                    continue
                queued.add(href)
                priority = 0 if has_legal_term(f"{title} {href}") else 10
                queue.append((priority, href))
            queue.sort(key=lambda item: item[0])
            if self.delay:
                time.sleep(self.delay)

        result.links = group_language_links(list(collected.values()))
        return result


def scrape_directory(session: requests.Session) -> list[Entity]:
    response = session.get(DIRECTORY_URL, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    entities = parse_official_sites(response.text)
    if not entities:
        raise RuntimeError(f"No official website links found at {DIRECTORY_URL}")
    return entities


def _render_link(link: dict) -> str:
    title = html.escape(link.get("title") or link["url"])
    category = html.escape(link.get("category", "document").title())
    kind = "Page" if link.get("kind") == "page" else "File"
    url = html.escape(link["url"], quote=True)
    language = {"ar": "Arabic", "en": "English"}.get(link.get("language"), "Language unclear")
    output = (
        f'<li><span class="tag">{html.escape(category)} · {kind}</span> '
        f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title}</a>'
        f'<span class="language">{language}</span>'
    )
    english_url = link.get("english_url")
    if english_url:
        output += (
            f' <a class="english-link" href="{html.escape(english_url, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">English version</a>'
        )
    alternates = [
        item for item in link.get("alternates", [])
        if item.get("url") not in {link.get("url"), english_url}
    ]
    if alternates:
        alternate_items = "".join(
            f'<li><a href="{html.escape(item["url"], quote=True)}" target="_blank" '
            f'rel="noopener noreferrer">{html.escape(item.get("title") or item["url"])}</a>'
            f' <span class="language">{html.escape(item.get("language", "unknown"))}</span></li>'
            for item in alternates
        )
        output += (
            f'<details class="alternates"><summary>Other matching links ({len(alternates)})'
            f"</summary><ul>{alternate_items}</ul></details>"
        )
    return output + "</li>"


def render_html(results: list[CrawlResult]) -> str:
    count_entities = len(results)
    count_links = sum(
        len(link.get("alternates", [])) or 1
        for result in results
        for link in result.links
    )
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sections = []
    for index, result in enumerate(results):
        entity = result.entity
        site = html.escape(entity.website, quote=True)
        profile = (
            f' · <a href="{html.escape(entity.profile, quote=True)}" target="_blank" '
            'rel="noopener noreferrer">Syrian Zone profile</a>'
            if entity.profile else ""
        )
        if result.links:
            items = "\n".join(_render_link(link) for link in result.links)
            listing = f"<ul>{items}</ul>"
        else:
            listing = '<p class="empty">No legal pages or documents found in the pages visited.</p>'
        errors = ""
        if result.errors:
            error_items = "".join(f"<li>{html.escape(error)}</li>" for error in result.errors)
            errors = f'<details class="errors"><summary>Fetch notes ({len(result.errors)})</summary><ul>{error_items}</ul></details>'
        section_search = html.escape(
            f"{entity.name} {entity.website} " + " ".join(link["title"] for link in result.links),
            quote=True,
        ).casefold()
        sections.append(
            f'<section class="entity" data-search="{section_search}" id="entity-{index}">'
            f'<h2>{html.escape(entity.name)}</h2>'
            f'<p class="source"><a href="{site}" target="_blank" rel="noopener noreferrer">'
            "Official website</a> · "
            f'<a href="{site}" target="_blank" rel="noopener noreferrer">{html.escape(entity.website)}</a>'
            f"{profile}</p>"
            f'<p class="summary">{len(result.links)} matching links · {len(result.pages_visited)} pages checked</p>'
            f"{listing}{errors}</section>"
        )
    body = "\n".join(sections)
    return f"""<!doctype html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Syrian Government Laws &amp; Official Documents</title>
<style>
:root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #17212b; background: #f3f6f8; }}
body {{ margin: 0; }} header {{ background: #132d46; color: white; padding: 2rem max(1rem, calc((100% - 1100px)/2)); }}
main {{ max-width: 1100px; margin: 1.5rem auto; padding: 0 1rem; }}
h1 {{ margin: 0 0 .4rem; }} .note {{ max-width: 900px; line-height: 1.6; }}
.controls {{ display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; margin: 1rem 0; }}
input {{ min-width: min(100%, 22rem); padding: .7rem; border: 1px solid #aebbc6; border-radius: .4rem; }}
.entity {{ background: white; border: 1px solid #dce3e8; border-radius: .6rem; padding: 1.1rem 1.3rem; margin: 1rem 0; }}
.entity h2 {{ margin: 0 0 .25rem; }} .source, .summary, .language {{ color: #536575; font-size: .9rem; }}
ul {{ padding-inline-start: 1.5rem; }} li {{ padding: .4rem 0; line-height: 1.5; }}
a {{ color: #075e9b; overflow-wrap: anywhere; }} .tag {{ background: #e8f0f5; border-radius: .25rem; padding: .1rem .35rem; font-size: .78rem; }}
.language {{ margin-inline-start: .45rem; }} .english-link {{ margin-inline-start: .45rem; font-weight: 600; }}
.empty {{ color: #6a737c; }} .errors {{ margin-top: .6rem; color: #6b4c00; font-size: .86rem; }}
footer {{ color: #536575; font-size: .88rem; padding: 1rem 0 2rem; }}
@media (max-width: 600px) {{ header {{ padding: 1.2rem; }} .entity {{ padding: .9rem; }} }}
</style>
</head>
<body>
<header>
<h1>Syrian Government Laws &amp; Official Documents</h1>
<p class="note">A link index of laws, decrees, decisions, circulars, administrative orders, regulations, and related materials discovered on official websites listed by Syrian Zone. Links open at their source. Coverage depends on public site navigation and the crawl limit.</p>
<p>{count_entities} official websites · {count_links} matching links · Generated {built_at}</p>
</header>
<main>
<div class="controls"><label for="filter">Filter entities or documents</label>
<input id="filter" type="search" placeholder="Search Arabic or English names and titles" autocomplete="off"></div>
{body}
<footer>Source directory: <a href="{DIRECTORY_URL}">{DIRECTORY_URL}</a>. The index does not reproduce or verify legal texts. A missing result does not mean an entity has no laws; some websites may block automated access or publish documents through unlinked portals.</footer>
</main>
<script>
const filter = document.querySelector("#filter");
filter.addEventListener("input", () => {{
  const query = filter.value.trim().toLocaleLowerCase();
  document.querySelectorAll(".entity").forEach(section => {{
    section.hidden = !section.dataset.search.toLocaleLowerCase().includes(query);
  }});
}});
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--max-entities", type=int, default=None, help="Limit websites (for a quick test)")
    parser.add_argument("--max-pages-per-entity", type=int, default=12)
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds between page requests")
    args = parser.parse_args()
    if args.max_pages_per_entity < 1:
        parser.error("--max-pages-per-entity must be at least 1")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    directory_session = requests.Session()
    directory_session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "ar,en;q=0.8"})
    entities = scrape_directory(directory_session)
    if args.max_entities is not None:
        entities = entities[:args.max_entities]
    print(f"Found {len(entities)} official websites from {DIRECTORY_URL}")

    crawler = SiteCrawler(max_pages=args.max_pages_per_entity, delay=args.delay)
    results = []
    for index, entity in enumerate(entities, start=1):
        print(f"[{index}/{len(entities)}] {entity.name}: {entity.website}")
        result = crawler.crawl(entity)
        results.append(result)
        print(f"  checked {len(result.pages_visited)} pages; found {len(result.links)} links; notes {len(result.errors)}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_html(results), encoding="utf-8")
    print(f"Wrote {args.output.resolve()}")


if __name__ == "__main__":
    main()
