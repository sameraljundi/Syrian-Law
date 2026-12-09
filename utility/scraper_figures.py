#!/usr/bin/env python3
"""
Syrian Memory Archive Scraper — Figures
Step 1: Paginate through figure search results to get all IDs.
Step 2: Scrape each figure page for metadata, text, and images.
"""

import re, json, time, requests
from pathlib import Path

# ─── CONFIG ──────────────────────────────────────────────────────────────────
BASE_URL   = "https://syrianmemory.org"

OUTPUT_DIR = Path("syrian_memory_figures_output")
IMAGES_DIR = OUTPUT_DIR / "images"
DELAY      = 1.0  # seconds between requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTPUT_DIR.mkdir(exist_ok=True)
IMAGES_DIR.mkdir(exist_ok=True)
session = requests.Session()
session.headers.update(HEADERS)


# ─── HELPERS ─────────────────────────────────────────────────────────────────
def get_next_data(html: str) -> dict:
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except Exception as e:
        print(f"  [!] __NEXT_DATA__ parse error: {e}")
        return {}

def extract_labels(items):
    """Helper to safely extract labels from list of dicts"""
    if not items: return ""
    if isinstance(items, list):
        return " | ".join([item.get("label", item.get("name", "")) for item in items if isinstance(item, dict)])
    return ""


# ─── STEP 1: Fetch all figure IDs via pagination ──────────────────────────────
def fetch_all_figure_ids() -> list[str]:
    print("[1] Fetching figure search pages...")
    all_ids = []
    seen = set()
    page = 0
    
    while True:
        url = f"{BASE_URL}/archive/figures/search?page={page}"
        print(f"    Page {page}...")
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        
        data = get_next_data(resp.text)
        page_props = data.get("props", {}).get("pageProps", {})
        
        def find_items(node):
            if not isinstance(node, dict): return []
            if node.get("items"): return node["items"]
            for k in ("result", "results", "figures"):
                v = node.get(k)
                if isinstance(v, list): return v
                if isinstance(v, dict):
                    if v.get("items"): return v["items"]
                    if isinstance(v.get("result"), dict) and v["result"].get("items"):
                        return v["result"]["items"]
            return []

        items = find_items(page_props)
        if not items:
            for k in ("data", "initialData"):
                items = find_items(page_props.get(k, {}))
                if items: break
                
        if not items:
            raw = json.dumps(data)
            ids = re.findall(r'"_?id"\s*:\s*"([0-9a-f]{24})"', raw)
            items = [{"_id": i} for i in ids]
            
        if not items:
            print(f"    No items found on page {page}. Stopping pagination.")
            break
            
        added = 0
        for item in items:
            eid = item.get("id") or item.get("_id")
            if eid and eid not in seen:
                seen.add(eid)
                all_ids.append(eid)
                added += 1
                
        if added == 0:
            print(f"    No new items found on page {page}. Stopping.")
            break
            
        page += 1
        time.sleep(DELAY)

    print(f"\nTotal unique figures found: {len(all_ids)}\n")
    return all_ids


# ─── STEP 2: Scrape individual figure page ───────────────────────────────────
def scrape_figure(figure_id: str, index: int, total: int) -> dict:
    url = f"{BASE_URL}/archive/figures/{figure_id}"
    print(f"\n[{index}/{total}] {url}")

    try:
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
    except Exception as e:
        print(f"  [✗] Fetch failed: {e}")
        return {"id": figure_id, "url": url, "error": str(e)}

    data = get_next_data(resp.text)
    page_props = data.get("props", {}).get("pageProps", {})
    
    fig = page_props.get("data", {}).get("figure", {}).get("result", {})
    if not fig:
        fig = page_props.get("figure", {}).get("result", {})
    if not fig:
        fig = page_props.get("result", {})

    name = fig.get("arabicName", "") or fig.get("name", "")
    about = fig.get("summary", "") or fig.get("about", "")
    
    # Extract metadata fields
    meta = {
        "nationality": extract_labels(fig.get("nationality")),
        "category": extract_labels(fig.get("figureCategory")),
        "rank": extract_labels(fig.get("rank")),
        "placeOfBirth": extract_labels(fig.get("placeOfBirthLocal")),
        "politicalBias": extract_labels(fig.get("politicalBias")),
        
        # Boolean flags
        "dissident": fig.get("dissident"),
        "detained": fig.get("detained"),
        "internationallySanctioned": fig.get("internationallySanctioned"),
        "civilianMartyr": fig.get("civilianMartyr"),
        "civilianDetainee": fig.get("civilianDetainee"),
        "killedByRegime": fig.get("killedByRegime"),
    }
    
    # Clean boolean flags that are None
    meta = {k: v for k, v in meta.items() if v is not None and v != ""}
    
    # Extract linked items
    linked_events = [e.get("title", "") for e in fig.get("linkedDailyEvents", [])]
    linked_entities = [e.get("name", "") for e in fig.get("currentlyLinkedEntities", []) + fig.get("prevEntities", [])]
    linked_media = [e.get("title", "") for e in fig.get("linkedMultimedia", [])]
    linked_figures = [e.get("arabicName", "") or e.get("name", "") for e in fig.get("linkedFiguresTwo", [])]
    linked_docs = [e.get("title", "") for e in fig.get("linkedDocuments", [])]

    print(f"  Name    : {name[:80]}")
    print(f"  About   : {len(about)} chars")

    # ── Images ───────────────────────────────────────────────────────────────
    images_saved = []

    def try_download(file_obj: dict, label: str):
        if not isinstance(file_obj, dict): return
        fid = file_obj.get("id") or file_obj.get("_id", "")
        ctype = file_obj.get("ContentType", "image/jpeg")
        fname = file_obj.get("FileName", "")
        if not fid:
            return
        ext = ctype.split("/")[-1].replace("jpeg", "jpg")
        dest = IMAGES_DIR / f"{figure_id}_{label}.{ext}"
        if dest.exists():
            print(f"  [skip] {dest.name}")
            images_saved.append(str(dest))
            return
        img_url = f"{BASE_URL}/api/file/blob169/{fid}?&type={ctype}"
        try:
            r = session.get(img_url, timeout=30)
            r.raise_for_status()
            dest.write_bytes(r.content)
            print(f"  [✓] {dest.name}  ({len(r.content):,} bytes)  ← {fname}")
            images_saved.append(str(dest))
        except Exception as e:
            print(f"  [✗] Image download failed: {img_url} — {e}")
        time.sleep(0.3)

    avatar = fig.get("avatar")
    if isinstance(avatar, dict):
        try_download(avatar, "avatar")

    print(f"  Images saved: {len(images_saved)}")

    return {
        "id": figure_id,
        "url": url,
        "name": name,
        "about": about,
        "metadata": meta,
        "linked_events": linked_events,
        "linked_entities": linked_entities,
        "linked_figures": linked_figures,
        "linked_docs": linked_docs,
        "linked_media": linked_media,
        "images": images_saved,
    }


# ─── STEP 3: Save results ────────────────────────────────────────────────────
def save_results(results: list[dict]):
    json_path = OUTPUT_DIR / "results.json"
    json_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n[✓] results.json  → {json_path.resolve()}")

    txt_path = OUTPUT_DIR / "report.txt"
    lines = []
    for r in results:
        if "error" in r: continue
        lines.append("=" * 70)
        lines.append(f"ID    : {r['id']}")
        lines.append(f"URL   : {r['url']}")
        lines.append(f"Name  : {r.get('name','')}")
        for k, v in r.get("metadata", {}).items():
            if v:
                lines.append(f"{k}: {v}")
        
        if r.get("linked_events"):
            lines.append(f"Linked Events: {len(r['linked_events'])}")
        if r.get("linked_entities"):
            lines.append(f"Linked Entities: {len(r['linked_entities'])}")
        if r.get("linked_figures"):
            lines.append(f"Linked Figures: {len(r['linked_figures'])}")
        if r.get("linked_docs"):
            lines.append(f"Linked Documents: {len(r['linked_docs'])}")
        if r.get("linked_media"):
            lines.append(f"Linked Media: {len(r['linked_media'])}")
            
        lines.append(f"Images: {len(r.get('images',[]))}")
        lines.append("")
        lines.append(r.get("about", "[no about text]"))
        lines.append("")
    txt_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[✓] report.txt     → {txt_path.resolve()}")


# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main(max_docs: int = None):
    ids = fetch_all_figure_ids()
    if not ids:
        print("No figure IDs found. Exiting.")
        return

    if max_docs:
        ids = ids[:max_docs]

    total = len(ids)
    results = []

    for i, eid in enumerate(ids, 1):
        result = scrape_figure(eid, i, total)
        results.append(result)
        time.sleep(DELAY)

    save_results(results)

    ok = sum(1 for r in results if "error" not in r)
    images = sum(len(r.get("images", [])) for r in results)
    print(f"\n{'='*50}")
    print(f"Scraped  : {ok}/{total} figures")
    print(f"Images   : {images} downloaded")
    print(f"Output   : {OUTPUT_DIR.resolve()}/")


if __name__ == "__main__":
    main(max_docs=None)
