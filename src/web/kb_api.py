# -*- coding: utf-8 -*-
"""知识库接口：手动上传后自动解析并建索引，供 AI 分析检索引用。"""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from src.config import load_settings
from src.db.connector import DbClient
from src.kb import index as kb_index
from src.kb import parse as kb_parse
from src.kb import retrieve, store
from src.market_rules import normalize_ts_code
from src.web import jobs

router = APIRouter()


def _ingest_job(settings: dict, ts_code: str, *, log_sink: list[str] | None = None) -> dict:
    """后台任务：解析该司待处理文档，再增量建索引并清缓存。"""
    with DbClient(settings) as db:
        parsed = kb_parse.parse_pending(settings, db, ts_code=ts_code, log_sink=log_sink)
    with DbClient(settings) as db:
        built = kb_index.build_index(settings, db, log_sink=log_sink)
    retrieve.clear_cache()
    return {"parsed": parsed, "index": built}


@router.get("/kb/overview")
def api_kb_overview(ts_code: str | None = None) -> dict:
    """页面顶部：文档清单、状态统计与当前索引信息。"""
    settings = load_settings()
    code = normalize_ts_code(ts_code) if ts_code else None
    with DbClient(settings) as db:
        documents = store.list_documents(db, code) if code else store.list_documents(db, limit=200)
        stats = kb_index.document_stats(db)
    return {
        "documents": documents,
        "stats": stats,
        "index": kb_index.read_meta(settings),
        "doc_types": list(store.DOC_TYPES),
    }


@router.post("/kb/upload")
async def api_kb_upload(
    file: UploadFile = File(...),
    ts_code: str = Form(...),
    doc_type: str = Form("other"),
    title: str = Form(""),
) -> dict:
    """上传文档（PDF/TXT/MD/Word）后自动解析并建索引。"""
    settings = load_settings()
    code = normalize_ts_code(ts_code)
    if doc_type not in store.DOC_TYPES:
        raise HTTPException(status_code=400, detail=f"文档类型只支持 {'/'.join(store.DOC_TYPES)}")
    content = await file.read()
    try:
        path = store.save_upload(code, doc_type, file.filename or "upload.pdf", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with DbClient(settings) as db:
        doc_id = store.register_pdf(db, code, path, doc_type, (title or (file.filename or "")).strip())
    job_id = jobs.start(_ingest_job, settings, code, kind="kb_ingest")
    return {
        "ok": True,
        "doc_id": doc_id,
        "ts_code": code,
        "filename": path.name,
        "job_id": job_id,
    }
