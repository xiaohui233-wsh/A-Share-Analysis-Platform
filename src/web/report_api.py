# -*- coding: utf-8 -*-
"""报告接口：列表、详情、多轮整理保存、导出与下载。"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.collect.company import company_name, resolve_company
from src.config import load_settings
from src.market_rules import normalize_ts_code
from src.paths import ROOT
from src.report import builder, export
from src.report.consolidate import build_chat_report, build_report_title, ensure_report_title

router = APIRouter()


class Turn(BaseModel):
    role: str = Field(..., description="user 或 assistant")
    content: str = Field(..., description="该轮正文")


class SaveBody(BaseModel):
    ts_code: str = ""
    title: str = ""
    turns: list[Turn]


_LEAD = re.compile(
    r"^(请|帮我|帮忙|麻烦)?(分析|看一下|看看|查一下|查查|梳理|总结|对比|评价|研究)(一下)?[，,：:\s]*"
)


def _matter(question: str, code: str = "", name: str = "") -> str:
    """从首个提问提取报告事项：去掉代码、公司名与「分析/看一下」等前缀。"""
    text = question or ""
    for token in (code, code.split(".")[0] if code else "", name):
        if token:
            text = text.replace(token, " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = _LEAD.sub("", text).strip("。！？；，,.!?;:：（）()【】[] ")
    if not text:
        return "研究结论"
    return text[:8] + ("…" if len(text) > 8 else "")


@router.get("/reports")
def api_reports(ts_code: str | None = None, limit: int = 50) -> list[dict]:
    code = normalize_ts_code(ts_code) if ts_code else None
    return builder.list_reports(load_settings(), code, limit=int(limit))


@router.get("/reports/{report_id}")
def api_report_detail(report_id: int) -> dict:
    report = builder.get_report(load_settings(), int(report_id))
    if not report:
        raise HTTPException(status_code=404, detail=f"报告 {report_id} 不存在")
    return report


@router.post("/reports/save")
def api_report_save(body: SaveBody) -> dict:
    """把多轮问答整理成一份报告入库；标题不规范时自动补齐。"""
    turns = [t.model_dump() for t in body.turns if (t.content or "").strip()]
    if not turns:
        raise HTTPException(status_code=400, detail="对话为空，无法保存报告")

    settings = load_settings()
    question = next((t["content"] for t in turns if t["role"] == "user"), "")
    # 页面不再单独选公司：优先用提问里的代码或公司简称，其次用页面记忆的公司
    code, name = resolve_company(settings, question)
    if not code and body.ts_code.strip():
        code = normalize_ts_code(body.ts_code)
        name = company_name(settings, code) if code else "未归类"
    try:
        content = build_chat_report(settings, code, name, turns)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"报告整理失败: {exc}") from exc
    fallback = _matter(question, code, name)
    title = body.title.strip() or build_report_title(
        settings, code, name, turns, fallback
    )
    content = ensure_report_title(content, title)
    report_id = builder.save_report(settings, code, "chat", title, content)
    return {"ok": True, "report_id": report_id, "title": title}


@router.post("/reports/{report_id}/export")
def api_report_export(report_id: int) -> dict:
    """生成 docx 与 pdf 副本；正文早已落库，导出失败不丢报告。"""
    settings = load_settings()
    try:
        result = export.export_report(settings, int(report_id))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"导出失败: {exc}") from exc
    return {"ok": True, **result}


@router.get("/reports/{report_id}/download")
def api_report_download(report_id: int, fmt: str = "docx") -> FileResponse:
    report = builder.get_report(load_settings(), int(report_id))
    if not report:
        raise HTTPException(status_code=404, detail=f"报告 {report_id} 不存在")
    key = "docx_path" if fmt == "docx" else "pdf_path"
    rel = report.get(key)
    if not rel:
        raise HTTPException(status_code=404, detail=f"该报告还没有 {fmt} 副本，请先导出")
    path = ROOT / rel
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"{fmt} 文件已不在磁盘上，请重新导出")
    media = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if fmt == "docx" else "application/pdf"
    )
    return FileResponse(path, media_type=media, filename=path.name)
