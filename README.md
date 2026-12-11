# Syrian legal archives and tools

[اقرأ هذا الدليل بالعربية](README.ar.md).

This repository collects Syrian legal-source links, locally archived laws, and tools for building searchable HTML indexes. It also includes scrapers for the [Syrian Memory Archive](https://syrianmemory.org).

## Browse the generated indexes

- [Syrian laws archive](syrian_laws_archive.html): historical laws from 1920–2024 and Syrian Memory laws, decrees, and selected administrative records. Filter by entity, year, and document type.
- [Government legal sources](government_laws.html): direct legal-page and document links collected from official government websites and entity sites listed in the Syrian Zone directory.
- [English laws and legal references](government_laws_english.html): English-language government links and other legal references, including SYRIA.LAW.

## Rebuild the indexes

Run these commands from the repository root:

```bash
python3 utility/scraper_gov_laws.py
python3 utility/build_english_laws_page.py
python3 utility/build_syrian_laws_archive_page.py
```

The official-site crawler builds a link index; it does not archive every legal text. The archive page reads the local files under `data/raw/`. Its administrative records are limited to 2025 and 2026, and it excludes the `pre-new-state/` directory.

Historical entity attribution is best-effort: the builder uses explicit title or text evidence where available, then conservative inference. Clear spelling and official-name variants are grouped under canonical entity names, while distinct institutions remain separate. Records without enough evidence stay unidentified.

## Hosted preview

The current [Vercel deployment](https://syrian-law-vercel-gy1yqjqj-hadw1gw47-smartfusion.vercel.app) is access-protected and may require a Vercel sign-in. It is a static snapshot, not an automatic deployment from this repository. Large source files are not included in the hosted package; links from the hosted indexes point to their GitHub raw copies.

## Syrian Memory scraper reference

The document scrapers call Syrian Memory’s live JSON API (`/api/proxy`) and save files by date and, for entity-aware collections, by issuing entity. There is no API server in this repository; these are client-side collection tools.

## Target repo layout

Put all scrapers under `utility/`. Keep scraped data at the repo root (or move `OUTPUT_DIR` if you prefer a `data/` prefix).

```text
<target-repo>/
  README.md
  requirements.txt
  utility/
    scraper.py                 # مرسوم / قانون (+ قرار by default)
    scraper_admin.py           # administrative decisions / circulars
    scraper_gazette.py         # الجريدة الرسمية
    scraper_mou.py             # مذكرة تفاهم
    scraper_entities.py        # archive entities (legacy)
    scraper_figures.py         # archive figures (legacy)
  syrian_memory_output/        # decrees — created when you run scraper.py
  syrian_memory_gazette_output/
  syrian_memory_mou_output/
  syrian_memory_entities_output/
  syrian_memory_figures_output/
```

Output paths in each script are **relative to the current working directory**. Run commands from the **repo root** so folders like `syrian_memory_output/` appear next to `utility/`, not inside it.

## Setup

```bash
cd <target-repo>
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Use `python3` or `./venv/bin/python` if `python` is not on PATH.

```bash
./venv/bin/python utility/scraper.py --help
```

## Scrapers

| Script | Document type | Type UUID | Output folder | Layout |
|--------|---------------|-----------|---------------|--------|
| `utility/scraper.py` | مرسوم / قانون (+ قرار by default) | `b2be90be-…8038`, `0763a460-…8b25` | `syrian_memory_output/` | `{YYYY}/{MM}/{title}.*` |
| `utility/scraper_admin.py` | Administrative decisions / circulars (full type catalog) | `93f735f3-…9e7dc` | `syrian_memory_admin_output/` | `{entity}/{YYYY}/{MM}/{title}.*` |
| `utility/scraper_gazette.py` | الجريدة الرسمية | `935905f8-…0a84` | `syrian_memory_gazette_output/` | `{YYYY}/{MM}/{title}.*` |
| `utility/scraper_mou.py` | مذكرة تفاهم | `f83282bb-…de5e9` | `syrian_memory_mou_output/` | `{entity}/{YYYY}/{MM}/{title}.*` |
| `utility/scraper_entities.py` | Archive entities | — | `syrian_memory_entities_output/` | flat `images/` + `results.json` |
| `utility/scraper_figures.py` | Archive figures | — | `syrian_memory_figures_output/` | flat `images/` + `results.json` |

The admin scraper collects the full document-type catalog. The combined legal archive index applies the narrower 2025–2026 date scope to the local admin archive and excludes `pre-new-state/`.

### Official government laws and documents

`utility/scraper_gov_laws.py` reads official website links and external entity
sites listed in the Syrian Zone directory, follows public links on those sites,
and creates a single searchable
HTML index of legal pages and linked files (laws, decrees, decisions, circulars,
administrative orders, regulations, and related materials). Arabic/English
versions are paired when the page titles or URLs expose the same document
number and year.

```bash
python3 utility/scraper_gov_laws.py
```

By default, the index is written to `government_laws.html`. The crawler
honors available `robots.txt` rules, stays on each official site's domain, and
checks at most 12 pages per site. Use `--max-pages-per-entity` to raise that
limit, `--max-entities` for a small test run, or `--output` to choose another
HTML path. This is a link index, not a legal-text archive; pages inaccessible
to the crawler or not linked from visited pages will not appear.

To create a separate English-language law and legal-reference page, run:

```bash
python3 utility/build_english_laws_page.py
```

This writes `government_laws_english.html`. Government links are grouped by
entity. It also includes English law-related links from the v2 source registry,
secondary legal-reference sites such as SYRIA.LAW, and local SYRIA.LAW PDFs
when available. Cross-government references are kept separate from government
issuers and labeled by publisher/authority. Use `--input`, `--registry`,
`--syria-law-pdfs`, or `--output` to select different sources or output paths.

To build a combined archive index for the historical Syrian law PDFs and the
Syrian Memory law/decree records and 2025–2026 administrative decisions and
circulars, run:

```bash
python3 utility/build_syrian_laws_archive_page.py
```

This writes `syrian_laws_archive.html`, with search, an entity-name filter, and
grouping by government entity, year, or entity and year, plus a type filter for
laws, decrees, and administrative records. Historical PDF links are local;
Syrian Memory records link to their archive page and any matching local text,
image, or PDF files.
Local text links open generated HTML reading views with an explicit UTF-8
charset; the original `.txt` files remain unchanged and accessible from each
view.
The Syrian Memory issuer is taken from its metadata. Historical entity
attribution uses explicit names from titles, ministry/minister fields found in
historical PDF text when `pdftotext` is available, and conservative subject
inference. Amendments may inherit the entity only when a cited law or decree
uniquely matches a categorized record. Each record is labeled as explicit,
text-derived, title-inferred, reference-inferred, or unidentified. Years not
present in the record title or
reliable date metadata remain unknown. Only admin records dated 2025 or 2026
are included; the admin `pre-new-state/` archive is excluded. Use
`--older-archive`, `--memory-archive`, `--admin-archive`, or `--output` to
select different input directories or output path. Clear Arabic spelling and
official-name variants are grouped under a canonical label; related but
distinct entities, such as the economy/trade and economy/industry ministries,
remain separate.

### Registry-based legal document downloads

`data/syr-legal-ai-resources/scrape_and_download.py` crawls the v2 source
registry and saves discovered laws and related legal documents from primary
government and intergovernmental hosts. Secondary sources are crawled for
discovery but their hosted files are not downloaded. The collector respects
available `robots.txt` rules, stays within each source site when crawling, and
limits requests to 8 pages per source by default.

Install `requests` and `beautifulsoup4`, then run from the repository root:

```bash
python3 data/syr-legal-ai-resources/scrape_and_download.py
```

Downloads, a JSON manifest, and a per-source CSV status report are written to
`data/syr-legal-ai-resources/downloaded_laws/`. The report retains each
registered URL and records any current official replacement URL used by the
collector. Use `--max-sources N` and `--max-pages-per-source N` for smaller
runs; discovered documents are not automatically translated.

Search URLs (no date filter = full catalog for that type):

- Decrees/laws: https://syrianmemory.org/archive/documents/search?documentsTypes=b2be90be-58ac-47e0-8b9f-581f0c8f8038&sort=updatedAt_desc&pageSize=100
- Gazette: https://syrianmemory.org/archive/documents/search?documentsTypes=935905f8-561a-4431-af4b-963d3d110a84&sort=updatedAt_desc&pageSize=100
- MoU: https://syrianmemory.org/archive/documents/search?documentsTypes=f83282bb-06f4-44c2-a9b8-c458105de5e9&sort=updatedAt_desc&pageSize=20

### Run examples

From the **repo root**:

```bash
# Decrees / laws only (~218 on the site)
./venv/bin/python utility/scraper.py --fresh --doc-types b2be90be-58ac-47e0-8b9f-581f0c8f8038

# Decrees/laws + قرارات (default DOC_TYPES in scraper.py)
./venv/bin/python utility/scraper.py --fresh

# Official gazette (~210)
./venv/bin/python utility/scraper_gazette.py --fresh

# Memoranda of understanding (~215)
./venv/bin/python utility/scraper_mou.py --fresh

# Smoke test
./venv/bin/python utility/scraper_mou.py --max-docs 5
```

### Common CLI flags

| Flag | Meaning |
|------|---------|
| `--fresh` | Ignore cached `results.json` and re-scrape everything |
| `--max-docs N` | Only process the first N document IDs |
| `--doc-types UUID …` | Override the default document-type filter(s) |

Without `--fresh`, runs **resume**: documents already saved in the expected folder layout are skipped. Progress is checkpointed into `results.json` every 25 newly fetched docs.

## How document scrapers work

1. **Search** — `POST /api/proxy/archive/documents/search` with `documentsTypes` (and optional `publishDate` ranges). Paginate until all IDs are collected.
2. **Fetch** — `GET /api/proxy/archive/documents/{id}` for metadata, text, and attachment metadata.
3. **Download** — Attachments via `/api/file/blob169/{FileToken}` (falls back to `_id`).
4. **Save** — Title-named files under year/month (and entity for MoU), plus a companion `.txt` and a catalog `results.json`.

Optional date windows are controlled by `SEARCH_DATE_RANGES` in each script. Leave it empty (`[]`) to match the website (no `publishDate` filter).

## API reference

Base host: `https://syrianmemory.org`

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/proxy/archive/documents/search` | `POST` | Paginated search (`filters.documentsTypes`, optional `publishDate`, `page`, `pageSize`) |
| `/api/proxy/archive/documents/{id}` | `GET` | Full document body |
| `/api/file/blob169/{FileToken}` | `GET` | Binary attachment download |

Defined in each document scraper as:

```python
BASE_URL     = "https://syrianmemory.org"
SEARCH_API   = f"{BASE_URL}/api/proxy/archive/documents/search"
DOCUMENT_API = f"{BASE_URL}/api/proxy/archive/documents"
```

The public HTML search UI is App Router–based and no longer embeds `__NEXT_DATA__`; always use `/api/proxy` for scraping.

## Data layout

### Decrees / gazette (`YYYY/MM`)

```text
syrian_memory_output/
  2026/
    11/
      المرسوم 203 لعام 2026 - تعيين ....txt
      المرسوم 203 لعام 2026 - تعيين ....jpg
  results.json
  report.txt

syrian_memory_gazette_output/
  2026/
    08/
      الجريدة الرسمية - 2026 - العدد 32 - الجزء الأول.pdf
      الجريدة الرسمية - 2026 - العدد 32 - الجزء الأول.txt
  results.json
  report.txt
```

### MoU (`entity/YYYY/MM`)

`entity` is the primary `destination` label (gov / org party). Missing dates go under `{entity}/unknown/`.

```text
syrian_memory_mou_output/
  مركز توثيق الانتهاكات في سوريا/
    2011/
      07/
        بيان التعاون بين ....pdf
        بيان التعاون بين ....txt
  results.json
  report.txt
```

### Filenames

- Taken from the document **title** (same string shown on the site).
- Unsafe path characters (`:`, `/`, `\`, …) are sanitized; `:` becomes ` - `.
- Names are truncated to stay within the 255-byte filesystem limit.
- Duplicate titles in the same folder get a short `_{doc_id[:6]}` suffix.
- Multi-attachment docs use `_1`, `_2`, … before the extension.

### `results.json` (document scrapers)

Each record is roughly:

```json
{
  "id": "6afdd150c86a19f7a55b7923",
  "url": "https://syrianmemory.org/archive/documents/...",
  "title": "المرسوم 203 لعام 2026: …",
  "date": "2026-11-05",
  "type": "مرسوم / قانون",
  "language": "العربية",
  "issuer": "…",
  "entity": "…",
  "text": "…",
  "textPath": "syrian_memory_…/2026/11/….txt",
  "files": [
    {
      "type": "file",
      "id": "…",
      "fileName": "….jpg",
      "contentType": "image/jpeg",
      "size": 88912,
      "fileUrl": "https://…",
      "localPath": "syrian_memory_…/2026/11/….jpg"
    }
  ],
  "images": ["syrian_memory_…/2026/11/….jpg"]
}
```

Notes:

- `entity` is present on MoU (and any entity-aware scrapers); decrees/gazette may omit it.
- If there are no attachments, `files` is `[{"type": "text", "content": "…"}]`.
- `images` lists local attachment paths (PDF/image); name is historical.
- Failed fetches include `"error"` and empty `files` / `images`.

### Entities & figures (legacy scrapers)

| Output | Approx. size | Contents |
|--------|--------------|----------|
| `syrian_memory_entities_output/` | ~10k entities | `results.json`, `report.txt`, `images/` |
| `syrian_memory_figures_output/` | ~5.7k figures | `results.json`, `report.txt`, `images/` |

These still use the older page/`__NEXT_DATA__` style and a flat `images/` folder. Prefer the document scrapers above for new archival dumps.

## Files to copy into the target repo

**Code (into `utility/`):**

```text
scraper.py
scraper_gazette.py
scraper_mou.py
scraper_entities.py
scraper_figures.py
```

**Root:**

```text
README.md
requirements.txt
```

**Optional data** (large; gazette alone is multi‑GB — use Git LFS or a separate release):

```text
syrian_memory_output/
syrian_memory_gazette_output/
syrian_memory_mou_output/
syrian_memory_entities_output/
syrian_memory_figures_output/
```

## Tips

- Be polite: default delay is ~1s between document requests.
- Large catalogs can take hours; use resume (omit `--fresh`) after interrupts.
- If `venv/bin/python` breaks after a Homebrew Python upgrade, recreate the venv:

```bash
rm -rf venv
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```
Update: https://syrian-legal-ai.onrender.com/dashboard/ar/#/overview
