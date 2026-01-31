import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(_env_path)
    load_dotenv()
except Exception:
    pass

from services.mongodb_service import get_document, get_db
from services.openrouter_service import chat_completion, chat_completion_stream

VECTOR_INDEX_NAME = "regulation_chunks_vector_index"
VOYAGE_EMBED_MODEL = "voyage-4-large"
VOYAGE_RERANK_MODEL = "rerank-2.5"
CHUNK_SIZE = 400
CHUNK_OVERLAP = 20
VECTOR_SEARCH_TOP_K = 10
VECTOR_SEARCH_NUM_CANDIDATES = 200
RERANK_TOP_K = 5
EMBED_BATCH_SIZE = 20


def _split_text_recursive(text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
    separators = ["\n\n", "\n", ". ", " ", ""]
    chunks: List[str] = []

    def _split(s: str, sep_idx: int) -> None:
        if not s or len(s) <= chunk_size:
            if s:
                chunks.append(s.strip())
            return
        sep = separators[sep_idx] if sep_idx < len(separators) else ""
        if sep == "":
            for i in range(0, len(s), chunk_size - chunk_overlap):
                chunk = s[i : i + chunk_size].strip()
                if chunk:
                    chunks.append(chunk)
            return
        parts = s.split(sep)
        if len(parts) == 1:
            _split(s, sep_idx + 1)
            return
        current = ""
        for i, part in enumerate(parts):
            candidate = current + (sep if current and sep != "" else "") + part
            if len(candidate) <= chunk_size:
                current = candidate
            else:
                if current:
                    chunks.append(current.strip())
                overlap = current[-chunk_overlap:] if chunk_overlap and len(current) >= chunk_overlap else ""
                current = overlap + (sep if overlap and sep != "" else "") + part
                if len(current) > chunk_size:
                    _split(current, sep_idx + 1)
                    current = ""
        if current:
            chunks.append(current.strip())

    _split(text, 0)
    return [c for c in chunks if c]


def _voyage_ready() -> bool:
    from services.voyage_http import get_api_key
    return get_api_key() is not None


def ensure_chunks_for_document(document_id: str) -> None:
    db = get_db()
    if db is None:
        raise ValueError(
            "RAG requires MongoDB. Install pymongo (pip install pymongo), set MONGODB_URI in .env, and restart."
        )
    doc = get_document(document_id)
    if not doc:
        raise ValueError("Document not found.")
    raw = (doc.get("raw_content") or "").strip()
    if not raw:
        raise ValueError("No content to search.")
    existing = db.regulation_chunks.count_documents({"document_id": document_id})
    if existing > 0:
        return
    from services.voyage_http import voyage_embed
    chunks = _split_text_recursive(raw, CHUNK_SIZE, CHUNK_OVERLAP)
    if not chunks:
        return
    for i in range(0, len(chunks), EMBED_BATCH_SIZE):
        batch = chunks[i : i + EMBED_BATCH_SIZE]
        embeddings = voyage_embed(batch, model=VOYAGE_EMBED_MODEL, input_type="document")
        if not embeddings:
            raise ValueError("RAG requires VOYAGE_API_KEY for embeddings.")
        for j, text in enumerate(batch):
            idx = i + j
            vec = embeddings[j] if idx < len(embeddings) else None
            if vec is None:
                continue
            db.regulation_chunks.insert_one({
                "document_id": document_id,
                "chunk_index": idx,
                "text": text,
                "embedding": vec,
            })


def ask_question(document_id: str, question: str) -> Dict[str, Any]:
    db = get_db()
    if db is None:
        return {
            "error": "RAG requires MongoDB. Install pymongo (pip install pymongo), set MONGODB_URI in .env, and restart. Check /api/health."
        }
    if not _voyage_ready():
        return {"error": "RAG requires VOYAGE_API_KEY."}
    question = (question or "").strip()
    if not question:
        return {"error": "Question is required."}
    try:
        ensure_chunks_for_document(document_id)
    except ValueError as e:
        return {"error": str(e)}
    from services.voyage_http import voyage_embed, voyage_rerank
    query_embeds = voyage_embed([question], model=VOYAGE_EMBED_MODEL, input_type="query")
    if not query_embeds:
        return {"error": "Failed to embed question. Check VOYAGE_API_KEY."}
    query_vector = query_embeds[0]
    pipeline = [
        {
            "$vectorSearch": {
                "index": VECTOR_INDEX_NAME,
                "path": "embedding",
                "queryVector": query_vector,
                "numCandidates": VECTOR_SEARCH_NUM_CANDIDATES,
                "limit": VECTOR_SEARCH_TOP_K,
                "filter": {"document_id": document_id},
            }
        },
        {"$project": {"text": 1, "chunk_index": 1, "_id": 0}},
    ]
    cursor = db.regulation_chunks.aggregate(pipeline)
    candidates = list(cursor)
    if not candidates:
        return {
            "answer": "No relevant passages were found for this question in the regulation.",
            "sources": [],
        }
    doc_texts = [c["text"] for c in candidates]
    rerank_results = voyage_rerank(
        query=question,
        documents=doc_texts,
        model=VOYAGE_RERANK_MODEL,
        top_k=RERANK_TOP_K,
    )
    top_indices = [
        r.get("index", i) if isinstance(r, dict) else getattr(r, "index", i)
        for i, r in enumerate(rerank_results or [])
    ]
    top_chunks = [candidates[i] for i in top_indices if 0 <= i < len(candidates)]
    if not top_chunks:
        top_chunks = candidates[:RERANK_TOP_K]
    context = "\n\n".join(c["text"] for c in top_chunks)
    system = (
        "You are a helpful assistant that answers questions about regulations based only on the provided context. "
        "If the context does not contain enough information, say so. Quote or cite the relevant parts of the context when possible."
    )
    user_content = f"""Context from the regulation:

{context}

Question: {question}

Answer:"""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]
    answer = chat_completion(messages, max_tokens=2048)
    if not answer:
        answer = "Sorry, I could not generate an answer."
    sources = [{"text": c["text"], "chunk_index": c.get("chunk_index", 0)} for c in top_chunks]
    return {"answer": answer.strip(), "sources": sources}


def ask_question_stream(document_id: str, question: str):
    db = get_db()
    if db is None:
        yield {
            "error": "RAG requires MongoDB. Install pymongo (pip install pymongo), set MONGODB_URI in .env, and restart. Check /api/health."
        }
        return
    if not _voyage_ready():
        yield {"error": "RAG requires VOYAGE_API_KEY."}
        return
    question = (question or "").strip()
    if not question:
        yield {"error": "Question is required."}
        return
    try:
        ensure_chunks_for_document(document_id)
    except ValueError as e:
        yield {"error": str(e)}
        return
    from services.voyage_http import voyage_embed, voyage_rerank
    query_embeds = voyage_embed([question], model=VOYAGE_EMBED_MODEL, input_type="query")
    if not query_embeds:
        yield {"error": "Failed to embed question. Check VOYAGE_API_KEY."}
        return
    query_vector = query_embeds[0]
    pipeline = [
        {
            "$vectorSearch": {
                "index": VECTOR_INDEX_NAME,
                "path": "embedding",
                "queryVector": query_vector,
                "numCandidates": VECTOR_SEARCH_NUM_CANDIDATES,
                "limit": VECTOR_SEARCH_TOP_K,
                "filter": {"document_id": document_id},
            }
        },
        {"$project": {"text": 1, "chunk_index": 1, "_id": 0}},
    ]
    cursor = db.regulation_chunks.aggregate(pipeline)
    candidates = list(cursor)
    if not candidates:
        yield {"answer": "No relevant passages were found for this question in the regulation.", "sources": []}
        return
    doc_texts = [c["text"] for c in candidates]
    rerank_results = voyage_rerank(
        query=question, documents=doc_texts, model=VOYAGE_RERANK_MODEL, top_k=RERANK_TOP_K
    )
    top_indices = [
        r.get("index", i) if isinstance(r, dict) else getattr(r, "index", i)
        for i, r in enumerate(rerank_results or [])
    ]
    top_chunks = [candidates[i] for i in top_indices if 0 <= i < len(candidates)]
    if not top_chunks:
        top_chunks = candidates[:RERANK_TOP_K]
    context = "\n\n".join(c["text"] for c in top_chunks)
    sources = [{"text": c["text"], "chunk_index": c.get("chunk_index", 0)} for c in top_chunks]
    system = (
        "You are a helpful assistant that answers questions about regulations based only on the provided context. "
        "If the context does not contain enough information, say so. Quote or cite the relevant parts of the context when possible."
    )
    user_content = f"""Context from the regulation:

{context}

Question: {question}

Answer:"""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]
    try:
        for chunk in chat_completion_stream(messages, max_tokens=2048):
            yield {"type": "content", "text": chunk}
    except Exception as e:
        yield {"type": "error", "error": str(e)}
        return
    yield {"type": "done", "sources": sources}
