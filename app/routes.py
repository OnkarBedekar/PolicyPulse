import os
import traceback
from flask import jsonify, request, render_template, send_file, Response, stream_with_context
import io
import json
import threading


def _user_friendly_error(e: Exception) -> str:
    s = str(e)
    if "MongoServerError" in s or "pymongo" in s.lower() or "MONGODB" in s.upper():
        return "Check MONGODB_URI and that the database is reachable."
    return s


from services.openrouter_service import extract_requirements, score_industry, generate_action_plan
from services.mongodb_service import (
    insert_document,
    get_document,
    get_document_by_source_url,
    list_documents,
    get_db,
    get_analysis_progress,
    insert_requirements,
    insert_industry_scores,
    insert_action_plan,
    get_top5_and_plans,
    get_action_plan_for_industry,
    update_document_status,
)
from services.rag_service import ask_question as rag_ask_question, ask_question_stream as rag_ask_question_stream
from services.firecrawl_service import firecrawl_scrape, firecrawl_scrape_with_sublinks
from services.reducto_service import reducto_parse_pdf, reducto_parse_pdf_from_url
from app.utils import (
    INDUSTRIES,
    build_full_text_from_reducto_chunks,
    extract_tables_from_reducto_result,
    filter_pdf_links,
    MAX_PDF_LINKS,
    MAX_SUBLINKS,
)


def run_analysis_pipeline(document_id: str, source_type: str, **kwargs):
    try:
        update_document_status(document_id, "processing")
        doc = get_document(document_id)
        if not doc or not doc.get("raw_content"):
            update_document_status(document_id, "failed", "No document content to analyze.")
            return
        raw_content = doc["raw_content"]
        reqs = extract_requirements(raw_content)
        if reqs:
            insert_requirements(document_id, reqs)
        requirements_summary = json.dumps(reqs)[:8000] if reqs else raw_content[:8000]
        for industry in INDUSTRIES:
            score = score_industry(requirements_summary, industry)
            if score:
                insert_industry_scores(document_id, industry, score)
        # Get top 5 industry names (scores already inserted)
        top5_rows = get_top5_and_plans(document_id, plans_only=False)
        if not top5_rows:
            update_document_status(document_id, "complete")
            return
        for row in top5_rows:
            industry = row.get("industry_name")
            if not industry:
                continue
            plan = generate_action_plan(
                requirements_summary,
                industry,
                raw_content[:6000],
                impact_score=row.get("impact_score"),
                applicability_score=row.get("applicability_score"),
                burden_score=row.get("burden_score"),
            )
            if plan:
                insert_action_plan(document_id, industry, plan)
        update_document_status(document_id, "complete")
    except Exception as e:
        err_msg = str(e)
        if not err_msg or len(err_msg) > 500:
            err_msg = err_msg[:500] if err_msg else type(e).__name__
        update_document_status(document_id, "failed", err_msg)
        traceback.print_exc()
        raise e


def register_routes(app):
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/health")
    def api_health():
        try:
            import pymongo
            pymongo_installed = True
        except ImportError:
            pymongo_installed = False
        db = None
        try:
            db = get_db()
            if db is not None:
                db.command("ping")
        except Exception:
            db = None
        voyage_ok = bool(os.environ.get("VOYAGE_API_KEY"))
        return jsonify({
            "mongodb_configured": db is not None,
            "voyage_configured": voyage_ok,
            "rag_ready": db is not None and voyage_ok,
            "pymongo_installed": pymongo_installed,
            "mongodb_uri_set": bool(os.environ.get("MONGODB_URI")),
        })

    @app.route("/api/analyze", methods=["POST"])
    def api_analyze():
        body = request.get_json(silent=True) or {}
        url = (request.form.get("url") or body.get("url") or "").strip()
        file = request.files.get("file")

        if url:
            try:
                existing = get_document_by_source_url(url)
                if existing:
                    return jsonify({"document_id": existing["id"], "status": "complete"})
                data = firecrawl_scrape(url)
                if not data or not data.get("raw_content"):
                    return jsonify({"error": "Failed to scrape URL or no content"}), 400
                data = firecrawl_scrape_with_sublinks(data, url, max_sublinks=MAX_SUBLINKS)
                web_len = len(data.get("raw_content", ""))
                all_tables = []
                pdf_urls = filter_pdf_links(data.get("links", []), url, max_n=MAX_PDF_LINKS)
                pdfs_parsed = 0
                if pdf_urls and os.environ.get("REDUCTO_API_KEY"):
                    for pdf_url in pdf_urls:
                        result = reducto_parse_pdf_from_url(pdf_url)
                        if result:
                            text = build_full_text_from_reducto_chunks(result)
                            if text:
                                data["raw_content"] += "\n\n---\n\n## PDF: " + pdf_url + "\n\n" + text
                                pdfs_parsed += 1
                            all_tables.extend(extract_tables_from_reducto_result(result))
                if os.environ.get("POLICYPULSE_DEBUG"):
                    print(f"[PolicyPulse] URL sources: website={web_len} chars, pdf_links_found={len(pdf_urls or [])}, pdfs_parsed={pdfs_parsed}, tables={len(all_tables)}")
                parsed_content = {
                    "tables": all_tables,
                    "sources": {"website_chars": web_len, "pdf_urls_found": len(pdf_urls or []), "pdfs_parsed": pdfs_parsed, "tables_from_pdfs": len(all_tables)},
                }
                doc = insert_document(
                    source_type="url",
                    source_url=url,
                    title=data.get("title", url),
                    raw_content=data["raw_content"],
                    parsed_content=parsed_content,
                )
            except Exception as e:
                return jsonify({"error": _user_friendly_error(e)}), 500
        elif file and file.filename and file.filename.lower().endswith(".pdf"):
            if not os.environ.get("REDUCTO_API_KEY"):
                return jsonify({
                    "error": "PDF upload requires a Reducto API key. Add REDUCTO_API_KEY to .env, or use Paste URL for now."
                }), 400
            try:
                result = reducto_parse_pdf(file)
                raw_content = build_full_text_from_reducto_chunks(result)
                if not raw_content:
                    return jsonify({"error": "PDF parsing produced no text"}), 400
                tables = extract_tables_from_reducto_result(result)
                doc = insert_document(
                    source_type="pdf",
                    filename=file.filename,
                    title=file.filename,
                    raw_content=raw_content,
                    parsed_content={"chunks": [], "tables": tables},
                )
            except Exception as e:
                return jsonify({"error": _user_friendly_error(e)}), 500
        else:
            return jsonify({"error": "Provide url or file (PDF)"}), 400

        document_id = doc["id"]
        thread = threading.Thread(target=run_analysis_pipeline, args=(document_id, doc.get("source_type", "")))
        thread.daemon = True
        thread.start()
        return jsonify({"document_id": document_id, "status": "processing"})

    @app.route("/api/results/<document_id>")
    def api_results(document_id):
        doc = get_document(document_id)
        if not doc:
            return jsonify({"error": "Document not found"}), 404
        data = get_top5_and_plans(document_id, plans_only=True)
        parsed = doc.get("parsed_content") or {}
        tables = parsed.get("tables") if isinstance(parsed, dict) else []
        sources = parsed.get("sources") if isinstance(parsed, dict) else None
        status = doc.get("status", "processing")
        progress_step = get_analysis_progress(document_id) if status == "processing" else 4
        out = {
            "document_id": document_id,
            "document": {
                "title": doc.get("title"),
                "status": status,
                "error_message": doc.get("error_message"),
                "source_type": doc.get("source_type"),
            },
            "top_5_industries": data,
            "tables": tables,
            "status": status,
            "progress_step": progress_step,
        }
        if sources:
            out["sources"] = sources
        return jsonify(out)

    @app.route("/api/report/<document_id>/<industry>")
    def api_report(document_id, industry):
        plan = get_action_plan_for_industry(document_id, industry)
        if not plan:
            return jsonify({"error": "Report not found"}), 404
        return jsonify(plan)

    @app.route("/api/download/<document_id>", methods=["POST", "GET"])
    def api_download(document_id):
        fmt = (request.form or request.args or {}).get("format", "json")
        data = get_top5_and_plans(document_id, plans_only=True)
        doc = get_document(document_id)
        if not doc:
            return jsonify({"error": "Document not found"}), 404
        payload = {"document": doc, "top_5_industries": data}
        if fmt == "json":
            return send_file(
                io.BytesIO(json.dumps(payload, indent=2).encode("utf-8")),
                mimetype="application/json",
                as_attachment=True,
                download_name=f"policypulse_{document_id}.json",
            )
        return jsonify({"error": "Unsupported format. Use format=json"}), 400

    @app.route("/api/ask", methods=["POST"])
    def api_ask():
        body = request.get_json(silent=True) or {}
        document_id = (body.get("document_id") or request.form.get("document_id") or "").strip()
        question = (body.get("question") or request.form.get("question") or "").strip()
        if not document_id or not question:
            return jsonify({"error": "document_id and question are required"}), 400
        doc = get_document(document_id)
        if not doc:
            return jsonify({"error": "Document not found"}), 404
        result = rag_ask_question(document_id, question)
        if "error" in result:
            return jsonify({"error": result["error"]}), 400
        return jsonify({"answer": result["answer"], "sources": result["sources"]})

    @app.route("/api/ask/stream", methods=["POST"])
    def api_ask_stream():
        body = request.get_json(silent=True) or {}
        document_id = (body.get("document_id") or request.form.get("document_id") or "").strip()
        question = (body.get("question") or request.form.get("question") or "").strip()
        if not document_id or not question:
            return jsonify({"error": "document_id and question are required"}), 400
        doc = get_document(document_id)
        if not doc:
            return jsonify({"error": "Document not found"}), 404

        def generate():
            try:
                for item in rag_ask_question_stream(document_id, question):
                    if "error" in item and "type" not in item:
                        yield f"data: {json.dumps({'type': 'error', 'error': item['error']})}\n\n"
                        return
                    if "answer" in item:
                        yield f"data: {json.dumps({'type': 'done', 'answer': item['answer'], 'sources': item.get('sources', [])})}\n\n"
                        return
                    yield f"data: {json.dumps(item)}\n\n"
            except Exception as e:
                errmsg = str(e)
                if "localhost:28000" in errmsg or "HostUnreachable" in errmsg or "vector" in errmsg.lower():
                    errmsg = (
                        "Vector Search is not available. Create the Vector Search index in MongoDB Atlas: "
                        "Atlas → Search → Create Search Index on regulation_chunks. See docs/GUIDE.md"
                    )
                else:
                    errmsg = _user_friendly_error(e)
                yield f"data: {json.dumps({'type': 'error', 'error': errmsg})}\n\n"

        return Response(
            stream_with_context(generate()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.route("/api/documents")
    def api_documents():
        docs = list_documents(limit=50)
        return jsonify({"documents": docs})

    @app.route("/compare")
    def compare_page():
        return render_template("compare.html")

    @app.route("/api/compare")
    def api_compare():
        id1 = (request.args.get("id1") or "").strip()
        id2 = (request.args.get("id2") or "").strip()
        if not id1 or not id2:
            return jsonify({"error": "id1 and id2 are required"}), 400
        doc1 = get_document(id1)
        doc2 = get_document(id2)
        if not doc1:
            return jsonify({"error": "Document 1 not found"}), 404
        if not doc2:
            return jsonify({"error": "Document 2 not found"}), 404
        data1 = get_top5_and_plans(id1, plans_only=True)
        data2 = get_top5_and_plans(id2, plans_only=True)
        return jsonify({
            "doc1": {"id": id1, "title": doc1.get("title"), "top_5_industries": data1},
            "doc2": {"id": id2, "title": doc2.get("title"), "top_5_industries": data2},
        })

    @app.route("/api/ask/compare", methods=["POST"])
    def api_ask_compare():
        body = request.get_json(silent=True) or {}
        id1 = (body.get("document_id_1") or request.form.get("document_id_1") or "").strip()
        id2 = (body.get("document_id_2") or request.form.get("document_id_2") or "").strip()
        question = (body.get("question") or "").strip()
        if not id1 or not id2 or not question:
            return jsonify({"error": "document_id_1, document_id_2 and question are required"}), 400
        if get_document(id1) is None:
            return jsonify({"error": "Document 1 not found"}), 404
        if get_document(id2) is None:
            return jsonify({"error": "Document 2 not found"}), 404
        result1 = rag_ask_question(id1, question)
        result2 = rag_ask_question(id2, question)
        if "error" in result1:
            return jsonify({"error": result1["error"]}), 400
        if "error" in result2:
            return jsonify({"error": result2["error"]}), 400
        return jsonify({
            "answer1": result1.get("answer", ""),
            "answer2": result2.get("answer", ""),
            "sources1": result1.get("sources", []),
            "sources2": result2.get("sources", []),
        })

    @app.route("/results/<document_id>")
    def results_page(document_id):
        return render_template("results.html", document_id=document_id)

    @app.route("/report/<document_id>/<industry>")
    def report_page(document_id, industry):
        return render_template("report.html", document_id=document_id, industry=industry)
