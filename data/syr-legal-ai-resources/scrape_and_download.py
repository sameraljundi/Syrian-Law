#!/usr/bin/env python3
"""Discover and download law documents from the v2 source registry.

Downloads are limited to law-related files served by primary government or
intergovernmental sources. Secondary sources are crawled for discovery only.
"""

import argparse
import csv
import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup


HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "Syria_Comprehensive_Sources_Registry_v2.csv"
OUTPUT = HERE / "downloaded_laws"
USER_AGENT = "SyrianLawRegistryCollector/1.0"
REQUEST_TIMEOUT = 25
MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
DOCUMENT_EXTENSIONS = {".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt"}
LEGAL_TERMS = (
    "law", "laws", "legislation", "decree", "decrees", "decision",
    "decisions", "circular", "regulation", "regulations", "statute",
    "statutes", "code", "act no", "treaty", "procurement",
    "قانون", "قوانين", "تشريع", "تشريعات", "مرسوم", "مراسيم",
    "قرار", "قرارات", "تعميم", "تعاميم", "نظام", "أنظمة",
    "لائحة", "لوائح", "مدونة", "قانونية",
)
PRIMARY_AUTHORITY_TERMS = (
    "official ministry", "official agency", "official authority",
    "official regulator", "official/mirror", "official un",
    "official un agency", "official international database",
    "international legal database", "international body",
    "international database", "international institution",
    "official/agency pdf",
)
SPECIFIC_DOCUMENT_TERMS = (
    "law", "laws", "legislation", "decree", "decrees", "decision",
    "decisions", "circular", "statute", "statutes", "act no",
    "treaty", "administrative order", "administrative orders",
)
OFFICIAL_HOST_SUFFIXES = (
    ".gov.sy", ".gov", ".un.org", ".wipo.int", ".ilo.org",
    ".unhcr.org", ".ohchr.org", ".unhabitat.org", ".worldbank.org",
)
SKIP_PATH_PARTS = (
    "/login", "/register", "/contact", "/privacy", "/terms",
    "/search?", "/faq", "/news/", "/article/",
)


@dataclass
class Source:
    document_id: str
    name: str
    url: str
    registered_url: str
    tier: int
    authority: str
    language: str
    domain: str


@dataclass
class SourceResult:
    source: Source
    status: str = "pending"
    pages_visited: int = 0
    documents_discovered: int = 0
    documents_downloaded: int = 0
    notes: list[str] = field(default_factory=list)


class RegistryScraper:
    def __init__(self, *, max_pages: int, delay: float):
        self.max_pages = max_pages
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
            "Accept-Language": "ar,en;q=0.8",
        })
        self.robots: dict[str, RobotFileParser | None] = {}
        self.downloaded_by_hash: dict[str, str] = {}
        self.documents: list[dict] = []

    @staticmethod
    def _legal_text(value: str) -> bool:
        text = unquote(value or "").casefold()
        return any(term in text for term in LEGAL_TERMS)

    @staticmethod
    def _host_allowed(url: str, seed_url: str) -> bool:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        seed_host = (urlparse(seed_url).hostname or "").lower().removeprefix("www.")
        if not host or not seed_host:
            return False
        return (
            RegistryScraper._same_site(url, seed_url)
            or any(host.endswith(suffix) for suffix in OFFICIAL_HOST_SUFFIXES)
        )

    @staticmethod
    def _same_site(url: str, seed_url: str) -> bool:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        seed_host = (urlparse(seed_url).hostname or "").lower().removeprefix("www.")
        return bool(
            host
            and seed_host
            and (host == seed_host or host.endswith("." + seed_host))
        )

    @staticmethod
    def _is_primary(source: Source) -> bool:
        authority = source.authority.casefold()
        return source.tier <= 2 and any(term in authority for term in PRIMARY_AUTHORITY_TERMS)

    @classmethod
    def _is_law_seed(cls, source: Source) -> bool:
        return cls._legal_text(f"{source.name} {source.url}")

    @staticmethod
    def _numbered_legal_page(value: str) -> bool:
        return bool(re.search(
            r"(?:\b(?:19|20)\d{2}\b|[٠-٩۰-۹]{4}|(?:رقم|no\.?)\s*[\[(]?\s*[\d٠-٩۰-۹]+)",
            value,
            re.IGNORECASE,
        ))

    @classmethod
    def _is_law_document_link(cls, value: str) -> bool:
        text = unquote(value or "").casefold()
        if re.search(r"\b(?:" + "|".join(SPECIFIC_DOCUMENT_TERMS) + r")\b", text):
            return True
        if any(term in text for term in (
            "قانون", "تشريع", "مرسوم", "قرار", "تعميم", "نظام",
            "لائحة", "مدونة", "صك", "أمر إداري", "أوامر إدارية",
        )):
            return True
        return (
            cls._numbered_legal_page(text)
            and any(term in text for term in (
                "regulation", "regulations", "code", "لائحة", "نظام",
            ))
        )

    @staticmethod
    def _safe_filename(value: str, fallback: str) -> str:
        value = unquote(value or "").replace("\\", "/").split("/")[-1]
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", value).strip(" .-")
        value = re.sub(r"\s+", " ", value)
        encoded = (value or fallback).encode("utf-8")[:180]
        return encoded.decode("utf-8", errors="ignore").rstrip(" .-") or fallback

    def _robot_parser(self, url: str, notes: list[str]) -> RobotFileParser | None:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self.robots:
            return self.robots[origin]
        parser = RobotFileParser(f"{origin}/robots.txt")
        try:
            response = self.session.get(parser.url, timeout=10)
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
                self.robots[origin] = parser
            elif response.status_code in {404, 410}:
                parser.parse([])
                self.robots[origin] = parser
            elif response.status_code in {401, 403, 429}:
                notes.append(f"robots.txt disallows automated access (HTTP {response.status_code})")
                self.robots[origin] = None
            else:
                notes.append(f"robots.txt returned HTTP {response.status_code}; proceeded cautiously")
                parser.parse([])
                self.robots[origin] = parser
        except requests.RequestException as error:
            notes.append(f"robots.txt unavailable: {error}")
            parser.parse([])
            self.robots[origin] = parser
        return self.robots[origin]

    def _can_fetch(self, url: str, source_url: str, notes: list[str]) -> bool:
        parser = self._robot_parser(source_url, notes)
        return parser is not None and parser.can_fetch(USER_AGENT, url)

    @staticmethod
    def _file_name(response: requests.Response, url: str, source_id: str) -> str:
        disposition = response.headers.get("Content-Disposition", "")
        if disposition:
            message = Message()
            message["content-disposition"] = disposition
            name = message.get_filename()
            if name:
                return RegistryScraper._safe_filename(name, source_id)
        name = unquote(Path(urlparse(url).path).name)
        return RegistryScraper._safe_filename(name, f"{source_id}.bin")

    def _download(self, source: Source, url: str, title: str, result: SourceResult) -> dict:
        target_host = (urlparse(url).hostname or "").lower()
        official_target = any(target_host.endswith(suffix) for suffix in OFFICIAL_HOST_SUFFIXES)
        same_primary_source = self._is_primary(source) and self._host_allowed(url, source.url)
        if not (official_target or same_primary_source):
            return {
                "source_id": source.document_id, "title": title, "url": url,
                "status": "not_downloaded_nonprimary_source",
                "reason": "download host is not a primary government or intergovernmental source",
            }
        if not self._host_allowed(url, source.url):
            return {
                "source_id": source.document_id, "title": title, "url": url,
                "status": "not_downloaded_external_host",
                "reason": f"document host is not trusted for {source.url}",
            }

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT, stream=True)
            response.raise_for_status()
            final_url = response.url
            if not self._host_allowed(final_url, source.url):
                response.close()
                raise ValueError(f"redirected to untrusted host: {final_url}")
            final_robots = self._robot_parser(final_url, result.notes)
            if final_robots is None or not final_robots.can_fetch(USER_AGENT, final_url):
                response.close()
                return {
                    "source_id": source.document_id, "title": title, "url": url,
                    "status": "robots_disallowed",
                    "reason": "document host robots.txt disallows access",
                }
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            if content_type in {"text/html", "application/xhtml+xml"}:
                response.close()
                return {
                    "source_id": source.document_id, "title": title, "url": url,
                    "status": "html_page_not_file",
                    "reason": "linked page will be crawled for its legal document",
                }

            name = self._file_name(response, final_url, source.document_id)
            suffix = Path(name).suffix.lower()
            if suffix not in DOCUMENT_EXTENSIONS:
                response.close()
                return {
                    "source_id": source.document_id, "title": title, "url": url,
                    "status": "skipped_unsupported_file",
                    "reason": f"unsupported extension: {suffix or '(none)'}",
                }
            if content_type and not (
                content_type == "application/pdf"
                or "word" in content_type
                or "officedocument" in content_type
                or content_type.startswith("text/")
                or content_type == "application/octet-stream"
            ):
                response.close()
                return {
                    "source_id": source.document_id, "title": title, "url": url,
                    "status": "skipped_non_document_content",
                    "reason": f"unexpected content type: {content_type}",
                }

            chunks: list[bytes] = []
            size = 0
            digest = hashlib.sha256()
            for chunk in response.iter_content(chunk_size=65536):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    response.close()
                    raise ValueError(f"file exceeds {MAX_FILE_BYTES} bytes")
                digest.update(chunk)
                chunks.append(chunk)
            response.close()
            if not size:
                raise ValueError("empty response body")

            sha256 = digest.hexdigest()
            if sha256 in self.downloaded_by_hash:
                relative_path = self.downloaded_by_hash[sha256]
                status = "duplicate_content"
            else:
                destination = OUTPUT / "files" / source.document_id / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(b"".join(chunks))
                relative_path = destination.relative_to(HERE).as_posix()
                self.downloaded_by_hash[sha256] = relative_path
                status = "downloaded"
                result.documents_downloaded += 1
            record = {
                "source_id": source.document_id,
                "source_name": source.name,
                "title": title or name,
                "url": url,
                "final_url": final_url,
                "content_type": content_type,
                "size_bytes": size,
                "sha256": sha256,
                "path": relative_path,
                "status": status,
            }
            self.documents.append(record)
            return record
        except (requests.RequestException, OSError, ValueError) as error:
            return {
                "source_id": source.document_id, "title": title, "url": url,
                "status": "download_failed", "reason": str(error),
            }

    def _fetch_page(self, url: str) -> tuple[str, str, requests.Response]:
        response = self.session.get(url, timeout=REQUEST_TIMEOUT, stream=True)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if "html" not in content_type and "xml" not in content_type:
            return "", response.url, response
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > MAX_HTML_BYTES:
                response.close()
                raise ValueError(f"HTML page exceeds {MAX_HTML_BYTES} bytes")
            chunks.append(chunk)
        encoding = response.encoding or "utf-8"
        body = b"".join(chunks).decode(encoding, errors="replace")
        return body, response.url, response

    def crawl_source(self, source: Source, max_pages: int) -> SourceResult:
        result = SourceResult(source=source)
        seed = urldefrag(source.url)[0]
        queue = [(0, seed)]
        queued = {seed}
        visited: set[str] = set()
        found: dict[str, dict] = {}
        seed_robots = self._robot_parser(seed, result.notes)
        if seed_robots is None or not seed_robots.can_fetch(USER_AGENT, seed):
            result.status = "robots_disallowed"
            return result

        while queue and len(visited) < max_pages:
            _, page_url = queue.pop(0)
            page_robots = self._robot_parser(page_url, result.notes)
            if (
                page_url in visited
                or page_robots is None
                or not page_robots.can_fetch(USER_AGENT, page_url)
            ):
                continue
            visited.add(page_url)
            try:
                markup, final_url, response = self._fetch_page(page_url)
                if not markup:
                    response.close()
                    final_robots = self._robot_parser(final_url, result.notes)
                    if final_robots is None or not final_robots.can_fetch(USER_AGENT, final_url):
                        result.notes.append(f"robots.txt disallows access to {final_url}")
                        continue
                    extension = Path(urlparse(final_url).path).suffix.lower()
                    if extension in DOCUMENT_EXTENSIONS and self._is_law_seed(source):
                        record = self._download(source, final_url, source.name, result)
                        found.setdefault(final_url, record)
                    continue
                response.close()
                if not self._same_site(final_url, seed):
                    result.notes.append(f"redirected outside source host: {page_url} -> {final_url}")
                    continue
                final_robots = self._robot_parser(final_url, result.notes)
                if final_robots is None or not final_robots.can_fetch(USER_AGENT, final_url):
                    result.notes.append(f"robots.txt disallows access to {final_url}")
                    continue
                result.pages_visited += 1
            except (requests.RequestException, ValueError) as error:
                result.notes.append(f"{page_url}: {error}")
                continue

            soup = BeautifulSoup(markup, "html.parser")
            for node in soup(["script", "style", "noscript", "svg"]):
                node.decompose()
            page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
            headings = " ".join(
                node.get_text(" ", strip=True)
                for node in soup.find_all(["h1", "h2", "h3"], limit=15)
            )
            legal_context = self._legal_text(
                f"{source.name} {final_url} {page_title} {headings}"
            )

            if (
                self._is_primary(source)
                and legal_context
                and self._legal_text(f"{page_title} {final_url}")
                and self._numbered_legal_page(f"{page_title} {final_url}")
            ):
                body_text = soup.body.get_text("\n", strip=True) if soup.body else soup.get_text("\n", strip=True)
                body_text = re.sub(r"\n{3,}", "\n\n", body_text).strip()
                if len(body_text) >= 300:
                    text_name = self._safe_filename(page_title or Path(urlparse(final_url).path).name, source.document_id)
                    text_name = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", text_name) + ".txt"
                    text_bytes = (f"Title: {page_title}\nSource: {final_url}\n\n{body_text}\n").encode("utf-8")
                    digest = hashlib.sha256(text_bytes).hexdigest()
                    if digest in self.downloaded_by_hash:
                        relative_path = self.downloaded_by_hash[digest]
                        status = "duplicate_content"
                    else:
                        destination = OUTPUT / "files" / source.document_id / text_name
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        destination.write_bytes(text_bytes)
                        relative_path = destination.relative_to(HERE).as_posix()
                        self.downloaded_by_hash[digest] = relative_path
                        status = "downloaded"
                        result.documents_downloaded += 1
                    if final_url not in found:
                        record = {
                            "source_id": source.document_id, "source_name": source.name,
                            "title": page_title, "url": final_url, "final_url": final_url,
                            "content_type": "text/html-extracted", "size_bytes": len(text_bytes),
                            "sha256": digest, "path": relative_path, "status": status,
                        }
                        found[final_url] = record
                        self.documents.append(record)

            for anchor in soup.find_all("a", href=True):
                href = urldefrag(urljoin(final_url, anchor["href"].strip()))[0]
                if urlparse(href).scheme not in {"http", "https"}:
                    continue
                title = (
                    anchor.get_text(" ", strip=True)
                    or anchor.get("title", "").strip()
                    or anchor.get("aria-label", "").strip()
                )
                context = anchor.parent.get_text(" ", strip=True) if anchor.parent else ""
                context = re.sub(r"\s+", " ", context)[:300]
                extension = Path(urlparse(href).path).suffix.lower()
                is_document = extension in DOCUMENT_EXTENSIONS
                document_context = f"{title} {href} {context}"
                if is_document and self._is_law_document_link(document_context):
                    document_robots = self._robot_parser(href, result.notes)
                    if document_robots is None or not document_robots.can_fetch(USER_AGENT, href):
                        record = {
                            "source_id": source.document_id,
                            "title": title or context,
                            "url": href,
                            "status": "robots_disallowed",
                            "reason": "document host robots.txt disallows access",
                        }
                    else:
                        record = self._download(source, href, title or context, result)
                    found.setdefault(href, record)

                if is_document or not self._same_site(href, seed):
                    continue
                path_lower = urlparse(href).path.lower()
                if any(part in path_lower for part in SKIP_PATH_PARTS):
                    continue
                if href in queued:
                    continue
                queued.add(href)
                priority = 0 if self._legal_text(f"{title} {href}") else 10
                queue.append((priority, href))
            queue.sort(key=lambda item: item[0])
            if self.delay:
                time.sleep(self.delay)

        result.documents_discovered = len(found)
        if result.documents_downloaded:
            result.status = "downloaded"
        elif found:
            result.status = "law_links_found_no_primary_download"
        elif result.pages_visited:
            result.status = "no_law_documents_found"
        elif result.notes:
            result.status = "source_fetch_failed"
        else:
            result.status = "no_pages_crawled"
        return result


def load_sources(path: Path = REGISTRY) -> list[Source]:
    # Current official URLs replace retired registry hosts while the original
    # value remains in the run report for traceability.
    url_overrides = {
        "SYR-DOC-0003": "https://moad.gov.sy/legislation",
        "SYR-DOC-0004": "https://moad.gov.sy/en/legislation",
        "SYR-DOC-0057": "https://mei.gov.sy/",
        "SYR-DOC-0059": "https://moenergy.gov.sy/ar",
    }
    sources = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            url = (row.get("Source_URL") or "").strip()
            if not url:
                continue
            try:
                tier = int(row.get("Authority_Tier") or 3)
            except ValueError:
                tier = 3
            document_id = (row.get("Document_ID") or "").strip()
            registered_url = url
            sources.append(Source(
                document_id=document_id,
                name=(row.get("Source_Name") or "").strip(),
                url=url_overrides.get(document_id, url),
                registered_url=registered_url,
                tier=tier,
                authority=(row.get("Original_Authority") or "").strip(),
                language=(row.get("Original_Language") or "").strip(),
                domain=(row.get("Domain_Primary") or "").strip(),
            ))
    return sources


def write_reports(results: list[SourceResult], documents: list[dict]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "registry": REGISTRY.name,
        "source_count": len(results),
        "document_records": len(documents),
        "sources": [
            {
                **asdict(result.source),
                "status": result.status,
                "pages_visited": result.pages_visited,
                "documents_discovered": result.documents_discovered,
                "documents_downloaded": result.documents_downloaded,
                "notes": result.notes,
            }
            for result in results
        ],
        "documents": documents,
    }
    (OUTPUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (OUTPUT / "source_status.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = [
            "Document_ID", "Source_Name", "Source_URL", "Effective_URL", "Authority_Tier",
            "Scrape_Status", "Pages_Visited", "Documents_Discovered",
            "Documents_Downloaded", "Notes",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for result in results:
            writer.writerow({
                "Document_ID": result.source.document_id,
                "Source_Name": result.source.name,
                "Source_URL": result.source.registered_url,
                "Effective_URL": result.source.url,
                "Authority_Tier": result.source.tier,
                "Scrape_Status": result.status,
                "Pages_Visited": result.pages_visited,
                "Documents_Discovered": result.documents_discovered,
                "Documents_Downloaded": result.documents_downloaded,
                "Notes": " | ".join(result.notes),
            })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-pages-per-source", type=int, default=8)
    parser.add_argument("--max-sources", type=int)
    parser.add_argument("--delay", type=float, default=0.4)
    args = parser.parse_args()
    if args.max_pages_per_source < 1:
        parser.error("--max-pages-per-source must be at least one")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    sources = load_sources()
    if args.max_sources is not None:
        sources = sources[:args.max_sources]
    scraper = RegistryScraper(max_pages=args.max_pages_per_source, delay=args.delay)
    results = []
    for index, source in enumerate(sources, 1):
        print(f"[{index}/{len(sources)}] {source.document_id} {source.name}: {source.url}", flush=True)
        result = scraper.crawl_source(source, args.max_pages_per_source)
        results.append(result)
        write_reports(results, scraper.documents)
        print(
            f"  status={result.status} pages={result.pages_visited} "
            f"links={result.documents_discovered} downloaded={result.documents_downloaded}",
            flush=True,
        )
    downloaded = sum(result.documents_downloaded for result in results)
    print(f"Finished {len(results)} registry entries; downloaded {downloaded} unique files to {OUTPUT}", flush=True)


if __name__ == "__main__":
    main()
