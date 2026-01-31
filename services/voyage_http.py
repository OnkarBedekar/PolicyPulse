import os
from pathlib import Path
from typing import Any, List, Optional

try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(_env_path)
    load_dotenv()
except Exception:
    pass

import requests

ATLAS_VOYAGE_BASE = "https://ai.mongodb.com/v1"
VOYAGE_DIRECT_BASE = "https://api.voyageai.com/v1"


def get_api_key() -> Optional[str]:
    key = (os.environ.get("VOYAGE_API_KEY") or "").strip()
    if not key:
        try:
            from dotenv import load_dotenv
            load_dotenv(Path(__file__).resolve().parent.parent / ".env")
            key = (os.environ.get("VOYAGE_API_KEY") or "").strip()
        except Exception:
            pass
    return key or None


def _get_base_url() -> str:
    key = get_api_key()
    if key and key.startswith("al-"):
        return ATLAS_VOYAGE_BASE
    return VOYAGE_DIRECT_BASE


def voyage_embed(
    texts: List[str],
    model: str = "voyage-4-large",
    input_type: Optional[str] = None,
) -> Optional[List[List[float]]]:
    api_key = get_api_key()
    if not api_key:
        return None
    base_url = _get_base_url()
    payload: dict = {"input": texts if len(texts) > 1 else texts[0], "model": model}
    if input_type:
        payload["input_type"] = input_type
    try:
        r = requests.post(
            f"{base_url}/embeddings",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
        embeds = data.get("data") or data.get("embeddings", [])
        if isinstance(embeds, list) and embeds:
            out = []
            for e in embeds:
                vec = e.get("embedding") if isinstance(e, dict) else e
                if vec is not None:
                    out.append(vec)
            return out if out else None
        return None
    except Exception:
        return None


def voyage_rerank(
    query: str,
    documents: List[str],
    model: str = "rerank-2.5",
    top_k: int = 5,
) -> Optional[List[Any]]:
    api_key = get_api_key()
    if not api_key:
        return None
    base_url = _get_base_url()
    try:
        r = requests.post(
            f"{base_url}/rerank",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"query": query, "documents": documents, "model": model, "top_k": top_k},
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
        results = data.get("data", [])
        if isinstance(results, list):
            return results
        return None
    except Exception:
        return None
