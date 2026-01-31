from urllib.parse import urljoin, urlparse

INDUSTRIES = [
    "Technology & Software (AI Specialists)",
    "Financial Services - Banking",
    "Financial Services - Insurance",
    "Healthcare - Hospitals",
    "E-Commerce & Marketplace",
    "Telecommunications",
    "Energy & Utilities",
    "Manufacturing",
    "Retail",
    "Transportation & Logistics",
    "Media & Entertainment",
    "Government & Public Sector",
]


def _get_chunk_content(chunk) -> str:
    if isinstance(chunk, dict):
        return (chunk.get("content") or chunk.get("embed") or "").strip()
    return (getattr(chunk, "content", None) or getattr(chunk, "embed", None) or "").strip()


def build_full_text_from_reducto_chunks(result) -> str:
    if not result:
        return ""
    res = getattr(result, "result", None) or (result.get("result") if isinstance(result, dict) else None)
    if not res:
        return ""
    res_type = getattr(res, "type", None) or (res.get("type") if isinstance(res, dict) else None)
    chunks = getattr(res, "chunks", None) or (res.get("chunks", []) if isinstance(res, dict) else None)
    if res_type == "url":
        url = getattr(res, "url", None) or (res.get("url") if isinstance(res, dict) else None)
        if url:
            try:
                import requests
                resp = requests.get(url, timeout=60)
                resp.raise_for_status()
                data = resp.json()
                chunks = data.get("chunks", []) if isinstance(data, dict) else []
            except Exception:
                return ""
    if not chunks:
        return ""
    parts = [_get_chunk_content(c) for c in chunks if _get_chunk_content(c)]
    return "\n\n".join(parts)


def extract_tables_from_reducto_result(result) -> list:
    if not result:
        return []
    res = getattr(result, "result", None) or (result.get("result") if isinstance(result, dict) else None)
    if not res:
        return []
    chunks = getattr(res, "chunks", None) or (res.get("chunks", []) if isinstance(res, dict) else None)
    res_type = getattr(res, "type", None) or (res.get("type") if isinstance(res, dict) else None)
    if res_type == "url":
        url = getattr(res, "url", None) or (res.get("url") if isinstance(res, dict) else None)
        if url:
            try:
                import requests
                resp = requests.get(url, timeout=60)
                resp.raise_for_status()
                data = resp.json()
                chunks = data.get("chunks", []) if isinstance(data, dict) else []
            except Exception:
                return []
    if not chunks:
        return []
    tables = []
    for chunk in chunks:
        blocks = getattr(chunk, "blocks", None) or (chunk.get("blocks", []) if isinstance(chunk, dict) else [])
        for block in blocks:
            b = block if isinstance(block, dict) else {}
            block_type = b.get("type") if isinstance(block, dict) else getattr(block, "type", None)
            if (block_type or "").lower() != "table":
                continue
            content = b.get("content") if isinstance(block, dict) else getattr(block, "content", None)
            if not content or not (content := (content or "").strip()):
                continue
            bbox = b.get("bbox") if isinstance(block, dict) else getattr(block, "bbox", None)
            page = None
            if bbox:
                page = bbox.get("page") or bbox.get("original_page") if isinstance(bbox, dict) else getattr(bbox, "page", None) or getattr(bbox, "original_page", None)
            tables.append({"content": content, "page": page})
    return tables


MAX_SUBLINKS = 10
MAX_PDF_LINKS = 5


def _normalize_link(link: str, base_url: str) -> str:
    if not link or not link.strip():
        return ""
    link = link.strip().split("#")[0].strip()
    if not link:
        return ""
    return urljoin(base_url, link)


def _get_domain(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower()
    except Exception:
        return ""


def filter_sublinks(links: list, main_url: str, max_n: int = MAX_SUBLINKS) -> list:
    base_domain = _get_domain(main_url)
    seen = set()
    out = []
    for item in links:
        href = item.get("url", item.get("href", item)) if isinstance(item, dict) else str(item)
        url = _normalize_link(href, main_url)
        if not url or url in seen:
            continue
        if _get_domain(url) != base_domain:
            continue
        if url.lower().endswith(".pdf"):
            continue
        if href.startswith("mailto:") or href.startswith("javascript:"):
            continue
        seen.add(url)
        out.append(url)
        if len(out) >= max_n:
            break
    return out


def _looks_like_pdf(url: str) -> bool:
    path = url.split("?")[0].lower()
    return path.endswith(".pdf") or "/pdf" in path or ".pdf" in path


def filter_pdf_links(links: list, main_url: str, max_n: int = MAX_PDF_LINKS) -> list:
    seen = set()
    out = []
    for item in links:
        href = item.get("url", item.get("href", item)) if isinstance(item, dict) else str(item)
        url = _normalize_link(href, main_url)
        if not url or url in seen:
            continue
        if not _looks_like_pdf(url):
            continue
        seen.add(url)
        out.append(url)
        if len(out) >= max_n:
            break
    return out
