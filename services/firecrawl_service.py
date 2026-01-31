import os
from typing import Any, List, Optional

try:
    from firecrawl import Firecrawl
except ImportError:
    Firecrawl = None


def _scrape_one(client: Any, url: str) -> Optional[dict[str, Any]]:
    try:
        result = client.scrape(url, formats=["markdown", "links"])
    except Exception:
        return None
    if not result:
        return None
    data = result.get("data", result) if isinstance(result, dict) else result
    if hasattr(data, "get"):
        markdown = data.get("markdown")
        metadata = data.get("metadata") or {}
    else:
        markdown = getattr(data, "markdown", None) or getattr(data, "markdown", "")
        metadata = getattr(data, "metadata", None) or {}
    title = (metadata.get("title") if isinstance(metadata, dict) else getattr(metadata, "title", None)) or url
    content = (markdown or "").strip()
    return {"raw_content": content, "title": title, "metadata": metadata} if content else None


def firecrawl_scrape(url: str, max_age: int = 0) -> Optional[dict[str, Any]]:
    if not Firecrawl:
        raise RuntimeError("firecrawl-py not installed")
    api_key = os.environ.get("FIRECRAWL_API_KEY")
    if not api_key:
        raise ValueError("FIRECRAWL_API_KEY not set")
    client = Firecrawl(api_key=api_key)
    result = client.scrape(url, formats=["markdown", "links"])
    if not result:
        return None
    data = result.get("data", result) if isinstance(result, dict) else result
    if hasattr(data, "get"):
        markdown = data.get("markdown")
        metadata = data.get("metadata") or {}
        links = data.get("links") or []
    else:
        markdown = getattr(data, "markdown", None) or getattr(data, "markdown", "")
        metadata = getattr(data, "metadata", None) or {}
        links = getattr(data, "links", None) or []
    title = (metadata.get("title") if isinstance(metadata, dict) else getattr(metadata, "title", None)) or url
    return {
        "raw_content": markdown or "",
        "title": title,
        "metadata": metadata if isinstance(metadata, dict) else {},
        "links": links if isinstance(links, list) else [],
    }


def firecrawl_scrape_with_sublinks(
    main_data: dict[str, Any],
    main_url: str,
    max_sublinks: int = 10,
) -> dict[str, Any]:
    from app.utils import filter_sublinks

    links = main_data.get("links") or []
    parts = [main_data.get("raw_content") or ""]
    suburls = filter_sublinks(links, main_url, max_n=max_sublinks)
    if suburls:
        api_key = os.environ.get("FIRECRAWL_API_KEY")
        if api_key:
            client = Firecrawl(api_key=api_key)
            for suburl in suburls:
                if suburl == main_url:
                    continue
                one = _scrape_one(client, suburl)
                if one and one.get("raw_content"):
                    parts.append(f"\n\n---\n\n## From: {suburl}\n\n{one['raw_content']}")
    return {
        "raw_content": "\n\n".join(parts),
        "title": main_data.get("title", main_url),
        "metadata": main_data.get("metadata", {}),
        "links": links,
    }
