import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(_env_path)
    load_dotenv()
except Exception:
    pass

try:
    from pymongo import MongoClient
    from pymongo.database import Database
except ImportError:
    MongoClient = None
    Database = None

_client: Optional[Any] = None
_db: Optional[Any] = None
_memory: Dict[str, Any] = {"documents": {}, "requirements": {}, "scores": {}, "plans": {}}


def get_db():
    return _get_db()


def _get_db():
    global _client, _db
    if _db is not None:
        return _db
    if MongoClient is None:
        return None
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        try:
            from pathlib import Path
            from dotenv import load_dotenv
            _env = Path(__file__).resolve().parent.parent / ".env"
            load_dotenv(_env)
            uri = os.environ.get("MONGODB_URI")
        except Exception:
            pass
    if not uri:
        return None
    db_name = os.environ.get("MONGODB_DB_NAME", "policypulse")
    _client = MongoClient(uri)
    _db = _client[db_name]
    return _db


def insert_document(
    source_type: str,
    title: str,
    raw_content: str,
    parsed_content: Any = None,
    source_url: Optional[str] = None,
    filename: Optional[str] = None,
    status: str = "processing",
) -> dict:
    doc_id = str(uuid.uuid4())
    row = {
        "id": doc_id,
        "source_type": source_type,
        "source_url": source_url,
        "filename": filename,
        "title": title,
        "raw_content": raw_content,
        "parsed_content": parsed_content if parsed_content is not None else {},
        "status": status,
    }
    db = _get_db()
    if db is not None:
        db.documents.insert_one(row)
        return row
    _memory["documents"][doc_id] = row
    return row


def list_documents(limit: int = 50) -> List[dict]:
    db = _get_db()
    if db is not None:
        cursor = db.documents.find(
            {"status": "complete"},
            {"id": 1, "title": 1},
        ).sort("_id", -1).limit(limit)
        return [{"id": d["id"], "title": d.get("title") or d.get("filename") or d["id"][:8]} for d in cursor]
    docs = [
        {"id": doc["id"], "title": doc.get("title") or doc.get("filename") or doc["id"][:8]}
        for doc in _memory["documents"].values()
        if doc.get("status") == "complete"
    ]
    return sorted(docs, key=lambda x: x["id"], reverse=True)[:limit]


def get_document_by_source_url(source_url: str) -> Optional[dict]:
    if not source_url or not source_url.strip():
        return None
    url = source_url.strip()
    db = _get_db()
    if db is not None:
        doc = db.documents.find_one({"source_type": "url", "source_url": url, "status": "complete"})
        if doc:
            doc = dict(doc)
            if doc.get("_id") is not None:
                doc["_id"] = str(doc["_id"])
            return doc
    for d in _memory["documents"].values():
        if d.get("source_type") == "url" and (d.get("source_url") or "").strip() == url and d.get("status") == "complete":
            return d
    return None


def get_document(document_id: str) -> Optional[dict]:
    db = _get_db()
    if db is not None:
        doc = db.documents.find_one({"id": document_id})
        if doc:
            doc = dict(doc)
            if doc.get("_id") is not None:
                doc["_id"] = str(doc["_id"])
        return doc
    return _memory["documents"].get(document_id)


def get_analysis_progress(document_id: str) -> int:
    db = _get_db()
    if db is not None:
        req_count = db.extracted_requirements.count_documents({"document_id": document_id})
        score_count = db.industry_impact_scores.count_documents({"document_id": document_id})
        plan_count = db.industry_action_plans.count_documents({"document_id": document_id})
    else:
        req_count = len(_memory["requirements"].get(document_id, []))
        score_count = len(_memory["scores"].get(document_id, []))
        plan_count = len(_memory["plans"].get(document_id, []))
    if req_count == 0:
        return 2
    if score_count < 12:
        return 3
    if plan_count < 5:
        return 4
    return 4


def update_document_status(document_id: str, status: str, error_message: Optional[str] = None) -> None:
    updates = {"status": status}
    if error_message is not None:
        updates["error_message"] = error_message
    db = _get_db()
    if db is not None:
        db.documents.update_one({"id": document_id}, {"$set": updates})
        return
    if document_id in _memory["documents"]:
        _memory["documents"][document_id]["status"] = status
        if error_message is not None:
            _memory["documents"][document_id]["error_message"] = error_message


def insert_requirements(document_id: str, requirements: Any) -> None:
    db = _get_db()
    reqs = requirements if isinstance(requirements, list) else (requirements.get("requirements") or [requirements])
    for i, r in enumerate(reqs):
        if not isinstance(r, dict):
            continue
        row = {
            "document_id": document_id,
            "requirement_id": r.get("id") or f"REQ-{i+1:03d}",
            "requirement_name": r.get("name") or r.get("requirement_name", ""),
            "description": r.get("description"),
            "scope": r.get("scope"),
            "deadline": r.get("deadline"),
            "penalty": r.get("penalty"),
            "compliance_actions": r.get("compliance_actions") or [],
        }
        if db is not None:
            db.extracted_requirements.insert_one(row)
        else:
            _memory["requirements"].setdefault(document_id, []).append({**row, "id": str(uuid.uuid4())})


def insert_industry_scores(
    document_id: str,
    industry_name: str,
    score: dict,
) -> None:
    app = score.get("applicability") or score.get("applicability_score", 0)
    bur = score.get("burden") or score.get("burden_score", 0)
    impact = score.get("impact_score") or (app * bur / 100.0)
    row = {
        "document_id": document_id,
        "industry_name": industry_name,
        "applicability_score": app,
        "burden_score": bur,
        "impact_score": float(impact),
        "affected_functions": score.get("affected_functions") or [],
        "cost_estimate": score.get("cost_estimate"),
    }
    db = _get_db()
    if db is not None:
        db.industry_impact_scores.insert_one(row)
        return
    _memory["scores"].setdefault(document_id, []).append({**row, "id": str(uuid.uuid4())})


def get_top5_and_plans(document_id: str, plans_only: bool = True) -> List[dict]:
    db = _get_db()
    if db is not None:
        rows = list(
            db.industry_impact_scores.find({"document_id": document_id}).sort("impact_score", -1).limit(5)
        )
    else:
        rows = sorted(
            _memory["scores"].get(document_id, []),
            key=lambda x: x.get("impact_score", 0),
            reverse=True,
        )[:5]
    if not rows:
        return []
    if not plans_only:
        return rows
    plans_map = {}
    if db is not None:
        for p in db.industry_action_plans.find({"document_id": document_id}):
            plans_map[p.get("industry_name", "")] = {k: v for k, v in p.items() if k != "_id"}
    else:
        for p in _memory["plans"].get(document_id, []):
            plans_map[p.get("industry_name", "")] = p
    out = []
    for rank, row in enumerate(rows, 1):
        name = row.get("industry_name", "")
        item = {
            "rank": rank,
            "industry": name,
            "industry_name": name,
            "impact_score": row.get("impact_score"),
            "applicability_score": row.get("applicability_score"),
            "burden_score": row.get("burden_score"),
            "action_plan": plans_map.get(name),
        }
        out.append(item)
    return out


def insert_action_plan(document_id: str, industry_name: str, plan: dict) -> None:
    row = {
        "document_id": document_id,
        "industry_name": industry_name,
        "executive_summary": plan.get("executive_summary"),
        "affected_functions": plan.get("affected_functions") or plan.get("affected_functions", []),
        "actions_by_role": plan.get("actions_by_role") or {},
        "timeline": plan.get("timeline") or {},
        "compliance_checklist": plan.get("compliance_checklist") or plan.get("checklist") or [],
        "budget_total": plan.get("budget") or plan.get("budget_total"),
        "budget_breakdown": plan.get("budget_breakdown") or {},
    }
    db = _get_db()
    if db is not None:
        db.industry_action_plans.insert_one(row)
        return
    _memory["plans"].setdefault(document_id, []).append({**row, "id": str(uuid.uuid4())})


def get_action_plan_for_industry(document_id: str, industry_name: str) -> Optional[dict]:
    db = _get_db()
    if db is not None:
        p = db.industry_action_plans.find_one({"document_id": document_id, "industry_name": industry_name})
        if p:
            return {k: v for k, v in p.items() if k != "_id"}
        return None
    for p in _memory["plans"].get(document_id, []):
        if p.get("industry_name") == industry_name:
            return p
    return None
