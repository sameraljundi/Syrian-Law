#!/usr/bin/env python3
"""
Syrian Memory Archive Scraper — Administrative decisions / circulars (قرار / تعميم إداري).
Uses the live /api/proxy JSON endpoints.
Step 1: Paginate search for documentsTypes=93f735f3-46d3-479d-9fb1-abb41039e7dc
Step 2: For each ID → fetch document → save into
        syrian_memory_admin_output/{entity}/{YYYY}/{MM}/{title}.*
where entity is the government / semi-government destination label.
"""

import argparse
import json
import re
import time
from pathlib import Path

import requests

# ─── CONFIG ──────────────────────────────────────────────────────────────────
BASE_URL     = "https://syrianmemory.org"
SEARCH_API   = f"{BASE_URL}/api/proxy/archive/documents/search"
DOCUMENT_API = f"{BASE_URL}/api/proxy/archive/documents"

DOC_TYPES = [
    "93f735f3-46d3-479d-9fb1-abb41039e7dc",  # قرار / تعميم إداري
]
PAGE_SIZE       = 100
REQUEST_TIMEOUT = 45
MAX_RETRIES     = 3
DELAY           = 1.0  # seconds between requests
CHECKPOINT_STEP = 25   # save results.json every N newly scraped docs
NAME_MAX_BYTES  = 255  # macOS APFS / Linux filename byte limit

# Optional date window. Leave empty to match the website (all docs of this type,
# no publishDate filter — currently ~5009 items).
# Example: [("2024-01-01T00:00:00.000Z", "2026-12-31T23:59:59.999Z")]
SEARCH_DATE_RANGES: list[tuple[str, str]] = []

OUTPUT_DIR = Path("syrian_memory_admin_output")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar,en;q=0.9",
    "Accept": "application/json, text/plain, */*",
}

OUTPUT_DIR.mkdir(exist_ok=True)
session = requests.Session()
session.headers.update(HEADERS)


# ─── HELPERS ─────────────────────────────────────────────────────────────────
def request_with_retry(method: str, url: str, **kwargs) -> requests.Response:
    """Execute an HTTP request with retries on transient errors and timeouts."""
    kwargs.setdefault("timeout", REQUEST_TIMEOUT)
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.request(method, url, **kwargs)
            resp.raise_for_status()
            return resp
        except requests.HTTPError as e:
            last_err = e
            status = e.response.status_code if e.response is not None else 0
            if 400 <= status < 500 and status != 429:
                raise
            if attempt < MAX_RETRIES:
                wait = 2 ** attempt
                print(f"  [retry {attempt}/{MAX_RETRIES - 1}] {e} — waiting {wait}s...")
                time.sleep(wait)
        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES:
                wait = 2 ** attempt
                print(f"  [retry {attempt}/{MAX_RETRIES - 1}] {e} — waiting {wait}s...")
                time.sleep(wait)
    raise last_err


def sanitize_title(title: str, fallback: str = "untitled") -> str:
    """Sanitize a document title for safe cross-platform filenames while preserving Arabic text."""
    text = (title or "").strip()
    text = text.replace("\u200f", "").replace("\u200e", "")  # strip RTL/LTR marks
    text = re.sub(r"\s*:\s*", " - ", text)                  # Finder displays ':' as '/'
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", text)
    text = re.sub(r"\s+", " ", text).strip(" .-")
    return text or fallback


def truncate_utf8(text: str, max_bytes: int) -> str:
    """Truncate text to at most max_bytes in UTF-8 without splitting characters or words."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    trimmed = encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip(" .-")
    if " " in trimmed:
        head = trimmed.rsplit(" ", 1)[0].rstrip(" .-")
        if len(head.encode("utf-8")) >= max_bytes // 2:
            return head
    return trimmed


def sanitize_entity(label: str, fallback: str = "unknown") -> str:
    """Sanitize a government/semi-government entity name for use as a folder name."""
    return sanitize_title(label, fallback=fallback) or fallback


def extract_entity_label(doc: dict) -> str:
    """Primary destination entity label from the document record."""
    dest = doc.get("destination") or []
    if isinstance(dest, dict):
        return dest.get("label") or dest.get("name") or ""
    if isinstance(dest, list):
        for item in dest:
            if isinstance(item, dict):
                label = item.get("label") or item.get("name") or ""
                if label:
                    return label
    return ""


def get_entity_month_dir(entity_label: str, pub_date: str) -> Path:
    """Return OUTPUT_DIR/{entity}/{YYYY}/{MM} based on destination + publishDate."""
    entity = sanitize_entity(entity_label)
    m = re.match(r"^(\d{4})-(\d{2})", pub_date or "")
    if m:
        target = OUTPUT_DIR / entity / m.group(1) / m.group(2)
    else:
        target = OUTPUT_DIR / entity / "unknown"
    target.mkdir(parents=True, exist_ok=True)
    return target


def build_doc_path(
    month_dir: Path,
    base_title: str,
    suffix: str,
    doc_id: str,
    claimed: dict[tuple[Path, str], str],
) -> Path:
    """Build a collision-free path under month_dir fitting within NAME_MAX_BYTES."""
    ext_bytes = len(suffix.encode("utf-8"))
    stem = truncate_utf8(base_title, NAME_MAX_BYTES - ext_bytes)
    filename = f"{stem}{suffix}"

    owner = claimed.get((month_dir, filename))
    if owner is not None and owner != doc_id:
        tag = f"_{doc_id[:6]}"
        stem = truncate_utf8(base_title, NAME_MAX_BYTES - ext_bytes - len(tag.encode("utf-8")))
        filename = f"{stem}{tag}{suffix}"

    claimed[(month_dir, filename)] = doc_id
    return month_dir / filename


# ─── STEP 1: Fetch search results and extract document IDs ───────────────────
def fetch_doc_ids_page(
    page: int = 0,
    doc_types: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> tuple[list[str], int]:
    """Fetch one page of document IDs from the search API. Returns (ids, total)."""
    filters: dict = {"documentsTypes": doc_types or DOC_TYPES}
    if date_from or date_to:
        filters["publishDate"] = {
            "from": date_from or "",
            "to": date_to or "",
        }

    payload = {
        "text": "",
        "filters": filters,
        "sort": {"field": "publishDate", "dir": "asc"},
        "page": page,
        "pageSize": PAGE_SIZE,
    }
    resp = request_with_retry("POST", SEARCH_API, json=payload)
    data = resp.json()
    if not data.get("success", True) and data.get("error"):
        raise RuntimeError(f"Search API error: {data['error']}")

    body  = data.get("body") or {}
    items = body.get("items") or []
    total = body.get("total", len(items))
    doc_ids = [
        item.get("id") or item.get("_id")
        for item in items
        if isinstance(item, dict) and (item.get("id") or item.get("_id"))
    ]
    print(f"    page {page}: {len(doc_ids)} documents (total: {total})")
    return doc_ids, total


def fetch_doc_ids_paginated(
    doc_types: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[str]:
    """Fetch all document IDs for the given filters, paginating until exhausted."""
    range_ids = []
    page = 0
    while True:
        ids, total = fetch_doc_ids_page(
            page=page,
            doc_types=doc_types,
            date_from=date_from,
            date_to=date_to,
        )
        if not ids:
            break
        range_ids.extend(ids)
        if len(ids) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= total:
            break
        page += 1
        time.sleep(DELAY)
    return range_ids


def fetch_all_doc_ids(
    doc_types: list[str] | None = None,
    date_ranges: list[tuple[str, str]] | None = None,
) -> list[str]:
    """
    Fetch all document IDs.

    With no date_ranges (default), matches the website search with only
    documentsTypes set — e.g. all الجريدة الرسمية with no publishDate filter.
    """
    print("[1] Fetching search pages via API...")
    all_doc_ids = []
    seen = set()
    ranges = date_ranges if date_ranges is not None else SEARCH_DATE_RANGES

    if not ranges:
        print("  Filter: documentsTypes only (no publishDate — matches website)")
        ids = fetch_doc_ids_paginated(doc_types=doc_types)
        for id_ in ids:
            if id_ not in seen:
                seen.add(id_)
                all_doc_ids.append(id_)
        print(f"  → {len(ids)} found, {len(all_doc_ids)} unique")
    else:
        for date_from, date_to in ranges:
            print(f"  Date range: {date_from[:10]} → {date_to[:10]}")
            ids = fetch_doc_ids_paginated(
                doc_types=doc_types,
                date_from=date_from,
                date_to=date_to,
            )
            new = 0
            for id_ in ids:
                if id_ not in seen:
                    seen.add(id_)
                    all_doc_ids.append(id_)
                    new += 1
            print(f"  → {len(ids)} found, {new} new (total {len(all_doc_ids)})")
            time.sleep(DELAY)

    print(f"\nTotal unique documents found across all searches: {len(all_doc_ids)}\n")
    return all_doc_ids


def file_entry(file_obj: dict, local_path: str | None = None) -> dict:
    """Normalize an attached file from the Syrian Memory API."""
    return {
        "type":        "file",
        "id":          file_obj.get("id") or file_obj.get("_id", ""),
        "fileName":    file_obj.get("FileName", ""),
        "contentType": file_obj.get("ContentType", ""),
        "size":        file_obj.get("Size"),
        "fileUrl":     file_obj.get("FileUrl"),
        "localPath":   local_path,
    }


def build_files(text: str, attached: list[tuple[dict, str | None]]) -> list[dict]:
    """Build the files array: attached files when present, else inline text."""
    if attached:
        return [file_entry(obj, path) for obj, path in attached]
    return [{"type": "text", "content": text}]


# ─── STEP 2: Scrape individual document ──────────────────────────────────────
def scrape_doc(
    doc_id: str,
    index: int,
    total: int,
    claimed: dict[tuple[Path, str], str] | None = None,
) -> dict:
    if claimed is None:
        claimed = {}

    page_url = f"{BASE_URL}/archive/documents/{doc_id}"
    api_url  = f"{DOCUMENT_API}/{doc_id}"
    print(f"\n[{index}/{total}] {page_url}")

    try:
        resp = request_with_retry("GET", api_url)
        payload = resp.json()
        if not payload.get("success", True) and payload.get("error"):
            raise RuntimeError(f"Document API error: {payload['error']}")
        doc = payload.get("body") or {}
    except Exception as e:
        print(f"  [✗] Fetch failed: {e}")
        return {
            "id":     doc_id,
            "url":    page_url,
            "error":  str(e),
            "files":  [],
            "images": [],
        }

    title    = doc.get("title", "") or ""
    pub_date = (doc.get("publishDate") or "")[:10]  # YYYY-MM-DD
    text     = doc.get("text", "") or doc.get("description", "") or doc.get("content", "") or ""
    doc_file = doc.get("documentFile") or {}

    def extract_labels(field: str) -> str:
        items = doc.get(field) or []
        if isinstance(items, list):
            return " | ".join(
                item.get("label", "")
                for item in items
                if isinstance(item, dict) and item.get("label")
            )
        return ""

    doc_type    = extract_labels("documentsTypes") or extract_labels("documentsType")
    language    = extract_labels("languages")
    destination = extract_labels("destination")
    entity      = extract_entity_label(doc) or destination or "unknown"

    save_dir   = get_entity_month_dir(entity, pub_date)
    base_title = sanitize_title(title, fallback=doc_id)

    print(f"  Title   : {title[:80]}")
    print(f"  Entity  : {entity}")
    print(f"  Date    : {pub_date}  → {save_dir}/")
    print(f"  Text    : {len(text)} chars")

    # Save document text file named by title in {entity}/{YYYY}/{MM}/
    txt_dest = build_doc_path(save_dir, base_title, ".txt", doc_id, claimed)
    txt_content = "\n".join([
        f"Title : {title}",
        f"Date  : {pub_date}",
        f"Type  : {doc_type}",
        f"Lang  : {language}",
        f"Entity: {entity}",
        f"Issuer: {destination}",
        f"URL   : {page_url}",
        f"ID    : {doc_id}",
        "=" * 70,
        "",
        text,
        "",
    ])
    txt_dest.write_text(txt_content, encoding="utf-8")

    # ── Collect document attachments ─────────────────────────────────────────
    doc_attachments: list[dict] = []
    if isinstance(doc_file, list):
        doc_attachments.extend(f for f in doc_file if isinstance(f, dict))
    elif isinstance(doc_file, dict) and (doc_file.get("FileToken") or doc_file.get("id") or doc_file.get("_id")):
        doc_attachments.append(doc_file)
    for f in doc.get("documentFiles", []) or []:
        if isinstance(f, dict):
            doc_attachments.append(f)

    # ── Download attachments into {YYYY}/{MM}/{title}.ext ────────────────────
    images_saved = []
    attached_files: list[tuple[dict, str | None]] = []

    def try_download(file_obj: dict, suffix_tag: str = ""):
        """Download one file object {FileToken, id, ContentType, FileName, ...}"""
        if not isinstance(file_obj, dict):
            return
        fid   = file_obj.get("FileToken") or file_obj.get("id") or file_obj.get("_id", "")
        ctype = file_obj.get("ContentType", "image/jpeg") or "image/jpeg"
        fname = file_obj.get("FileName", "")
        if not fid:
            return
        ext  = ctype.split("/")[-1].replace("jpeg", "jpg")
        dest = build_doc_path(save_dir, base_title, f"{suffix_tag}.{ext}", doc_id, claimed)
        local_path = None
        if dest.exists():
            print(f"  [skip] {dest}")
            local_path = str(dest)
            images_saved.append(local_path)
        else:
            img_url = f"{BASE_URL}/api/file/blob169/{fid}?&type={ctype}"
            try:
                r = request_with_retry("GET", img_url)
                dest.write_bytes(r.content)
                print(f"  [✓] {dest}  ({len(r.content):,} bytes)  ← {fname}")
                local_path = str(dest)
                images_saved.append(local_path)
            except Exception as e:
                print(f"  [✗] File download failed: {img_url} — {e}")
            time.sleep(0.3)
        attached_files.append((file_obj, local_path))

    multi = len(doc_attachments) > 1
    for i, f in enumerate(doc_attachments, 1):
        try_download(f, f"_{i}" if multi else "")

    # Linked figure avatars (saved with _fig suffix so main document keeps clean title)
    for i, fig in enumerate(doc.get("linkedFigures", []) or []):
        avatar = fig.get("avatar") or {}
        if avatar:
            try_download(avatar, f"_fig{i}")

    print(f"  Files saved: {len(images_saved)} (+ {txt_dest.name})")

    files = build_files(text, attached_files)

    return {
        "id":       doc_id,
        "url":      page_url,
        "title":    title,
        "date":     pub_date,
        "type":     doc_type,
        "language": language,
        "entity":   entity,
        "issuer":   destination,
        "text":     text,
        "textPath": str(txt_dest),
        "files":    files,
        "images":   images_saved,
    }


# ─── STEP 3: Save & load results ─────────────────────────────────────────────
def _is_entity_year_month_layout(record: dict) -> bool:
    """Return True if a cached record was saved under {entity}/{YYYY}/{MM}/."""
    text_path = record.get("textPath")
    if not text_path or not Path(text_path).exists():
        return False
    if not record.get("entity"):
        return False
    for img in record.get("images") or []:
        if "/images/" in img or not Path(img).exists():
            return False
    return True


def load_existing_results() -> tuple[dict[str, dict], dict[tuple[Path, str], str]]:
    """Load previously scraped valid records in the {YYYY}/{MM}/ layout for resume."""
    json_path = OUTPUT_DIR / "results.json"
    if not json_path.exists():
        return {}, {}
    try:
        rows = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[!] Could not load existing results.json: {e}")
        return {}, {}

    existing: dict[str, dict] = {}
    claimed: dict[tuple[Path, str], str] = {}
    for r in rows:
        if (
            isinstance(r, dict)
            and r.get("id")
            and "error" not in r
            and isinstance(r.get("files"), list)
            and _is_entity_year_month_layout(r)
        ):
            doc_id = r["id"]
            existing[doc_id] = r
            for p_str in [r.get("textPath"), *(r.get("images") or [])]:
                if p_str:
                    p = Path(p_str)
                    claimed[(p.parent, p.name)] = doc_id
    return existing, claimed


def save_results(results: list[dict], *, write_report: bool = True):
    # JSON
    json_path = OUTPUT_DIR / "results.json"
    json_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n[✓] results.json  → {json_path.resolve()} ({len(results)} docs)")

    if not write_report:
        return

    # Readable text report
    txt_path = OUTPUT_DIR / "report.txt"
    lines = []
    for r in results:
        lines.append("=" * 70)
        lines.append(f"ID    : {r['id']}")
        lines.append(f"URL   : {r['url']}")
        lines.append(f"Title : {r.get('title','')}")
        lines.append(f"Date  : {r.get('date','')}")
        lines.append(f"Type  : {r.get('type','')}")
        lines.append(f"Lang  : {r.get('language','')}")
        lines.append(f"Entity: {r.get('entity','')}")
        lines.append(f"Issuer: {r.get('issuer','')}")
        lines.append(f"Files : {len(r.get('files',[]))}")
        lines.append(f"Images: {len(r.get('images',[]))}")
        lines.append("")
        lines.append(r.get("text", "[no text]"))
        lines.append("")
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[✓] report.txt     → {txt_path.resolve()}")


# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main(
    max_docs: int | None = None,
    fresh: bool = False,
    doc_types: list[str] | None = None,
):
    doc_ids = fetch_all_doc_ids(doc_types=doc_types)
    if not doc_ids:
        print("No document IDs found. Exiting.")
        return

    if max_docs:
        doc_ids = doc_ids[:max_docs]

    existing, claimed = ({}, {}) if fresh else load_existing_results()
    if existing:
        reusable = sum(1 for did in doc_ids if did in existing)
        print(f"[resume] Reusing {reusable} cached docs in entity/YYYY/MM layout; {len(doc_ids) - reusable} to fetch.")

    total   = len(doc_ids)
    by_id   = dict(existing)
    fetched = 0

    for i, doc_id in enumerate(doc_ids, 1):
        if doc_id in by_id:
            continue
        by_id[doc_id] = scrape_doc(doc_id, i, total, claimed=claimed)
        fetched += 1
        if fetched % CHECKPOINT_STEP == 0:
            checkpoint = [by_id[did] for did in doc_ids if did in by_id]
            save_results(checkpoint, write_report=False)
        time.sleep(DELAY)

    results = [by_id[did] for did in doc_ids if did in by_id]
    save_results(results, write_report=True)

    ok     = sum(1 for r in results if "error" not in r)
    images = sum(len(r.get("images", [])) for r in results)
    print(f"\n{'='*50}")
    print(f"Scraped  : {ok}/{total} documents ({fetched} newly fetched)")
    print(f"Images   : {images} total references")
    print(f"Output   : {OUTPUT_DIR.resolve()}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Syrian Memory Admin Circulars Scraper")
    parser.add_argument("--max-docs", type=int, default=None, help="Limit number of documents to scrape")
    parser.add_argument("--fresh", action="store_true", help="Re-scrape all documents instead of resuming")
    parser.add_argument(
        "--doc-types",
        nargs="+",
        default=None,
        help="Override document type UUIDs (default: قرار / تعميم إداري)",
    )
    args = parser.parse_args()
    main(max_docs=args.max_docs, fresh=args.fresh, doc_types=args.doc_types)
