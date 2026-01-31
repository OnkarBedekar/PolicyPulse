import os
import tempfile
from pathlib import Path
from typing import Any, Optional

try:
    from reducto import Reducto
except ImportError:
    Reducto = None


def reducto_parse_pdf_from_url(pdf_url: str) -> Optional[Any]:
    if not Reducto:
        return None
    try:
        import requests
        resp = requests.get(pdf_url, timeout=60)
        resp.raise_for_status()
        pdf_bytes = resp.content
    except Exception:
        return None
    if not pdf_bytes or len(pdf_bytes) < 100:
        return None
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(pdf_bytes)
        tmp_path = Path(tmp.name)
    try:
        with open(tmp_path, "rb") as f:
            return reducto_parse_pdf(f)
    except Exception:
        return None
    finally:
        tmp_path.unlink(missing_ok=True)


def reducto_parse_pdf(file) -> Any:
    if not Reducto:
        raise RuntimeError("reductoai not installed")
    api_key = os.environ.get("REDUCTO_API_KEY")
    if not api_key:
        raise ValueError("REDUCTO_API_KEY not set")
    client = Reducto()
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(file.read())
        tmp_path = Path(tmp.name)
    try:
        upload = client.upload(file=tmp_path)
        parse_input = getattr(upload, "file_id", None) if not isinstance(upload, str) else upload
        if not parse_input:
            parse_input = str(upload)
        result = client.parse.run(input=parse_input, enhance={"summarize_figures": True})
        return result
    finally:
        tmp_path.unlink(missing_ok=True)
