# -*- coding: utf-8 -*-
"""
PDF 解析：PyPDF2 抽文字层，扫描页可选走多模态 OCR。

落盘约定：data/kb/parsed/<ts_code>/<doc_id>.txt，
每页以「<!-- 第 N 页 -->」开头，索引层据此把 chunk 映射回页码（PDF 原件不动）。
整份可读字符太少说明是扫描件：需要显式传 ocr=True，
不静默把空文本当解析成功，否则索引里全是空壳。
"""
from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from src.db.connector import DbClient
from src.kb import store as kb_store
from src.paths import ROOT

PAGE_MARK = "<!-- 第 {} 页 -->"
_PAGE_RE = re.compile(r"<!--\s*第\s*(\d+)\s*页\s*-->")
# 单页少于这些字符，认为是扫描页（页眉页脚与页码撑不到这个量级）
_MIN_PAGE_CHARS = 120
_MIN_DOC_CHARS = 200

_OCR_PROMPT = (
    "这是一页财报或公告的截图。请逐字提取页面中的全部文字："
    "正文按阅读顺序输出，表格用 Markdown 表格输出并保留行列表头与原始数字，"
    "不要总结、不要补全、不要添加原文没有的内容。"
)


def _log(log_sink: list[str] | None) -> list[str]:
    return log_sink if log_sink is not None else []


def extract_pages(pdf_path: str | Path) -> list[dict]:
    """逐页抽文字层；单页损坏不影响整份。"""
    from PyPDF2 import PdfReader

    reader = PdfReader(str(pdf_path))
    if reader.is_encrypted:
        reader.decrypt("")
    pages: list[dict] = []
    for no, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # 个别页字体损坏，抽不出就留空，由 OCR 补
            text = ""
        pages.append({"page": no, "text": text.strip()})
    return pages


def render_page_text(pages: list[dict]) -> str:
    """按页拼成带页码标记的全文。"""
    parts: list[str] = []
    for item in pages:
        parts.append(PAGE_MARK.format(item["page"]))
        if item["text"]:
            parts.append(item["text"])
        parts.append("")
    return "\n".join(parts)


def split_pages(text: str) -> list[dict]:
    """把带页码标记的全文还原成 [{page, text}]，供索引层按页切片。"""
    pages: list[dict] = []
    current = 0
    buf: list[str] = []
    for line in text.splitlines():
        m = _PAGE_RE.fullmatch(line.strip())
        if m:
            if current:
                pages.append({"page": current, "text": "\n".join(buf).strip()})
            current = int(m.group(1))
            buf = []
            continue
        if current:
            buf.append(line)
    if current:
        pages.append({"page": current, "text": "\n".join(buf).strip()})
    return pages


def _ocr_client(settings: dict):
    """OCR 走百炼多模态模型，使用 DASHSCOPE_API_KEY，与嵌入服务相互独立。"""
    from openai import OpenAI

    from src.db.config import load_env

    load_env()
    prov = ((settings.get("llm") or {}).get("providers") or {}).get("dashscope") or {}
    base_url = (os.getenv("DASHSCOPE_BASE_URL") or prov.get("base_url") or "").strip()
    api_key = os.getenv(prov.get("api_key_env") or "DASHSCOPE_API_KEY") or ""
    if not base_url or not api_key:
        raise RuntimeError(
            "扫描件 OCR 走百炼多模态模型：请在 settings.yaml::llm.providers.dashscope.base_url "
            "填写端点并配置 DASHSCOPE_API_KEY"
        )
    return OpenAI(api_key=api_key, base_url=base_url, timeout=120)


def _render_png(pdf_path: str | Path, page_no: int) -> bytes:
    """PyMuPDF 渲染单页为 PNG；渲染依赖缺失直接报错。"""
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("OCR 需要 PyMuPDF 渲染页面，请先 pip install PyMuPDF") from exc
    doc = fitz.open(str(pdf_path))
    try:
        if page_no < 1 or page_no > doc.page_count:
            return b""
        pix = doc[page_no - 1].get_pixmap(matrix=fitz.Matrix(1.6, 1.6))
        return pix.tobytes("png")
    finally:
        doc.close()


def ocr_page(client, model: str, pdf_path: str | Path, page_no: int) -> str:
    """单页 OCR，返回 Markdown 文本。"""
    png = _render_png(pdf_path, page_no)
    if not png:
        return ""
    b64 = base64.b64encode(png).decode("ascii")
    completion = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": _OCR_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ],
        }],
    )
    return (completion.choices[0].message.content or "").strip()


def _read_docx(path: Path) -> str:
    """Word 文档直读段落文本。"""
    from docx import Document

    doc = Document(str(path))
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


def parse_document(
    settings: dict,
    db: DbClient,
    doc_id: int,
    *,
    ocr: bool = False,
    max_ocr_pages: int = 40,
    log_sink: list[str] | None = None,
) -> dict:
    """
    解析一份已登记的文档，文本落 parsed 目录并回写 co_document。

    pdf 走文字层抽取；ocr=True 时只对文字层缺失的页做 OCR（最多 max_ocr_pages 页），
    有文字层的页一律用原文，避免模型改写数字。txt/md/docx 直读文本，整篇视为第 1 页。
    """
    log = _log(log_sink)
    doc = kb_store.get_document(db, doc_id)
    if not doc:
        raise ValueError(f"文档 {doc_id} 不存在")
    ts_code = doc["ts_code"]
    file_path = kb_store.abs_path(doc["source_path"])
    if not file_path.is_file():
        kb_store.mark_document(db, doc_id, "failed", error_text=f"文件不存在: {doc['source_path']}")
        raise RuntimeError(f"文件不存在: {doc['source_path']}")

    suffix = file_path.suffix.lower()
    ocr_done = 0
    if suffix in (".txt", ".md"):
        pages = [{"page": 1, "text": file_path.read_text(encoding="utf-8", errors="ignore").strip()}]
        total_chars = len(pages[0]["text"])
        log.append(f"文本直读：{total_chars} 字符")
    elif suffix == ".docx":
        pages = [{"page": 1, "text": _read_docx(file_path)}]
        total_chars = len(pages[0]["text"])
        log.append(f"Word 直读：{total_chars} 字符")
    else:
        pages = extract_pages(file_path)
        total_chars = sum(len(p["text"]) for p in pages)
        log.append(f"文字层：{len(pages)} 页 / {total_chars} 字符")

        if ocr:
            empty = [p for p in pages if len(p["text"]) < _MIN_PAGE_CHARS]
            model = ((settings.get("kb") or {}).get("ocr_model") or "qwen-vl-plus")
            if len(empty) > max_ocr_pages:
                log.append(f"待 OCR 页数 {len(empty)} 超过上限 {max_ocr_pages}，只处理前 {max_ocr_pages} 页")
                empty = empty[:max_ocr_pages]
            if empty:
                client = _ocr_client(settings)
                for item in empty:
                    text = ocr_page(client, model, file_path, item["page"])
                    if text:
                        item["text"] = text
                        ocr_done += 1
                log.append(f"OCR 完成 {ocr_done} 页（模型 {model}）")

    content = render_page_text(pages)
    char_count = sum(len(p["text"]) for p in pages)
    if char_count < _MIN_DOC_CHARS:
        message = "没有可用文字内容" + ("，请用 OCR 重新解析（扫描件）" if suffix == ".pdf" else "")
        kb_store.mark_document(
            db, doc_id, "failed", page_count=len(pages), error_text=message
        )
        raise RuntimeError(f"{doc['title']}：{message}")

    out = kb_store.parsed_path(ts_code, doc_id)
    out.write_text(content, encoding="utf-8")
    rel = out.resolve().relative_to(ROOT).as_posix()
    kb_store.mark_document(
        db, doc_id, "parsed", parsed_path=rel, page_count=len(pages), error_text=""
    )
    log.append(f"已解析 {doc['title']}：{len(pages)} 页 / {char_count} 字符")
    return {
        "doc_id": doc_id,
        "ts_code": ts_code,
        "title": doc["title"],
        "page_count": len(pages),
        "char_count": char_count,
        "ocr_pages": ocr_done,
        "parsed_path": rel,
    }


def parse_pending(
    settings: dict,
    db: DbClient,
    *,
    ts_code: str | None = None,
    ocr: bool = False,
    log_sink: list[str] | None = None,
) -> dict:
    """把待解析与解析失败的文档批量跑一遍，单份失败不阻断整批。"""
    log = _log(log_sink)
    sql = "SELECT doc_id, title FROM co_document WHERE status IN ('pending', 'failed')"
    params: tuple = ()
    if ts_code:
        sql += " AND ts_code = %s"
        params = (ts_code,)
    rows = db.query(sql + " ORDER BY doc_id", params)

    ok, failed = 0, 0
    for row in rows:
        try:
            parse_document(settings, db, int(row["doc_id"]), ocr=ocr, log_sink=log)
            ok += 1
        except Exception as exc:
            failed += 1
            log.append(f"[失败] {row['title']}: {exc}")
    log.append(f"解析完成 {ok} 份，失败 {failed} 份")
    return {"parsed": ok, "failed": failed, "total": len(rows)}
