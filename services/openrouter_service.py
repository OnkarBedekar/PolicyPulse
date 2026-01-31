import json
import os
import re
import time
from typing import Any, Optional, Tuple

import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-sonnet-4"
FREE_MODEL = "meta-llama/llama-3.2-3b-instruct:free"
_RETRY_DELAYS = [2, 5, 12]

from prompts.extract_requirements import EXTRACT_REQUIREMENTS_SYSTEM, EXTRACT_REQUIREMENTS_USER
from prompts.score_industry import SCORE_INDUSTRY_SYSTEM, SCORE_INDUSTRY_USER
from prompts.action_plan import ACTION_PLAN_SYSTEM, ACTION_PLAN_USER


def _get_llm_config() -> Tuple[str, str, dict]:
    local_url = (os.environ.get("LOCAL_LLM_URL") or "").strip()
    if local_url:
        base = local_url.rstrip("/")
        if base.endswith("/chat/completions"):
            url = base
        else:
            url = f"{base}/chat/completions"
        model = (os.environ.get("LOCAL_LLM_MODEL") or "local").strip() or "local"
        headers = {"Content-Type": "application/json"}
        api_key = os.environ.get("LOCAL_LLM_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return url, model, headers
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise ValueError(
            "OPENROUTER_API_KEY not set. Use Open Router or set LOCAL_LLM_URL for LM Studio (e.g. http://localhost:1234/v1)."
        )
    model = os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    return OPENROUTER_URL, model, headers


def _is_local_llm() -> bool:
    return bool((os.environ.get("LOCAL_LLM_URL") or "").strip())


LOCAL_LLM_MAX_CHARS = 10000


def _messages_for_lm_studio(messages: list) -> list:
    system_parts = [
        m.get("content") or ""
        for m in messages
        if (m.get("role") or "").lower() == "system"
    ]
    out = [m for m in messages if (m.get("role") or "").lower() in ("user", "assistant")]
    if not out and system_parts:
        out = [{"role": "user", "content": "\n\n".join(system_parts)}]
    elif out and system_parts:
        first = out[0]
        first = {"role": first.get("role", "user"), "content": (first.get("content") or "")}
        first["content"] = "\n\n".join(system_parts) + "\n\n" + first["content"]
        out[0] = first
    return out if out else messages


def _chat(messages: list, response_format: Optional[dict] = None, max_tokens: int = 4096) -> Optional[str]:
    url, model, headers = _get_llm_config()
    if _is_local_llm():
        messages = _messages_for_lm_studio(messages)
        max_tokens = min(max_tokens, 1024)
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if response_format and not _is_local_llm():
        payload["response_format"] = response_format
    last_error = None
    for attempt in range(1 + len(_RETRY_DELAYS)):
        resp = requests.post(url, json=payload, headers=headers, timeout=120)
        if not _is_local_llm():
            if resp.status_code == 402:
                raise ValueError(
                    "OpenRouter: insufficient credits. Add credits at https://openrouter.ai/credits "
                    "or set OPENROUTER_MODEL to a free model (e.g. meta-llama/llama-3.2-3b-instruct:free)"
                )
        if resp.status_code == 400 and _is_local_llm():
            try:
                err_body = resp.json()
                err = err_body.get("error") if isinstance(err_body.get("error"), dict) else {}
                detail = (err.get("message") or err_body.get("message") or str(err_body))[:300]
            except Exception:
                detail = (resp.text or "Bad Request")[:300]
            raise ValueError(
                f"LM Studio returned 400 Bad Request. {detail} "
                "Check LOCAL_LLM_MODEL matches the model id from: curl http://localhost:1234/v1/models"
            )
        if resp.status_code == 429:
            last_error = resp
            if attempt < len(_RETRY_DELAYS):
                time.sleep(_RETRY_DELAYS[attempt])
                continue
            raise ValueError(
                "Rate limit (429). Wait a minute and try again."
                + ("" if _is_local_llm() else " Or add credits at https://openrouter.ai/credits")
            )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        content = (choices[0].get("message") or {}).get("content")
        return content
    if last_error:
        last_error.raise_for_status()
    return None


def _parse_json(text: Optional[str]) -> Optional[dict]:
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def extract_requirements(document_text: str) -> Optional[dict]:
    max_chars = LOCAL_LLM_MAX_CHARS if _is_local_llm() else 120000
    truncated = document_text[:max_chars]
    user = EXTRACT_REQUIREMENTS_USER.format(document_text=truncated)
    content = _chat(
        [{"role": "system", "content": EXTRACT_REQUIREMENTS_SYSTEM}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        max_tokens=4096,
    )
    return _parse_json(content)


def score_industry(requirements_summary: str, industry_name: str) -> Optional[dict]:
    cap = 2000 if _is_local_llm() else 8000
    user = SCORE_INDUSTRY_USER.format(
        requirements_summary=requirements_summary[:cap],
        industry_name=industry_name,
    )
    content = _chat(
        [{"role": "system", "content": SCORE_INDUSTRY_SYSTEM}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        max_tokens=256,
    )
    return _parse_json(content)


def chat_completion(messages: list, max_tokens: int = 2048) -> Optional[str]:
    return _chat(messages, response_format=None, max_tokens=max_tokens)


def chat_completion_stream(messages: list, max_tokens: int = 2048):
    url, model, headers = _get_llm_config()
    if _is_local_llm():
        messages = _messages_for_lm_studio(messages)
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "stream": True}
    last_resp = None
    for attempt in range(1 + len(_RETRY_DELAYS)):
        resp = requests.post(url, json=payload, headers=headers, timeout=120, stream=True)
        if not _is_local_llm() and resp.status_code == 402:
            raise ValueError(
                "OpenRouter: insufficient credits. Add credits at https://openrouter.ai/credits "
                "or set OPENROUTER_MODEL to a free model (e.g. meta-llama/llama-3.2-3b-instruct:free)"
            )
        if resp.status_code == 400 and _is_local_llm():
            try:
                err_body = resp.json()
                err = err_body.get("error") if isinstance(err_body.get("error"), dict) else {}
                detail = (err.get("message") or err_body.get("message") or str(err_body))[:300]
            except Exception:
                detail = (resp.text or "Bad Request")[:300]
            raise ValueError(f"LM Studio returned 400. {detail}")
        if resp.status_code == 429:
            last_resp = resp
            if attempt < len(_RETRY_DELAYS):
                time.sleep(_RETRY_DELAYS[attempt])
                continue
            raise ValueError(
                "Rate limit (429). Wait a minute and try again."
                + ("" if _is_local_llm() else " Or add credits at https://openrouter.ai/credits")
            )
        resp.raise_for_status()
        last_resp = None
        for line in resp.iter_lines(decode_unicode=True):
            if not line or not line.strip().startswith("data:"):
                continue
            line = line.strip()
            if line == "data: [DONE]" or line == "data:[DONE]":
                break
            try:
                data = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            choices = data.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content")
            if delta:
                yield delta
        return


def generate_action_plan(
    requirements_summary: str,
    industry_name: str,
    document_excerpt: str,
    impact_score: Optional[float] = None,
    applicability_score: Optional[float] = None,
    burden_score: Optional[float] = None,
) -> Optional[dict]:
    cap = 2000 if _is_local_llm() else 6000
    industry_context = ""
    if impact_score is not None or applicability_score is not None or burden_score is not None:
        parts = []
        if impact_score is not None:
            parts.append(f"impact {impact_score:.0f}/100")
        if applicability_score is not None:
            parts.append(f"applicability {applicability_score:.0f}/100")
        if burden_score is not None:
            parts.append(f"burden {burden_score:.0f}/100")
        industry_context = f"This industry scores: {', '.join(parts)}. Scale the budget to reflect this impact level—higher scores mean more compliance effort and cost."
    user = ACTION_PLAN_USER.format(
        requirements_summary=requirements_summary[:cap],
        industry_name=industry_name,
        document_excerpt=(document_excerpt or "")[:cap],
        industry_context=industry_context,
    )
    content = _chat(
        [{"role": "system", "content": ACTION_PLAN_SYSTEM}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        max_tokens=4096,
    )
    return _parse_json(content)
