# -*- coding: utf-8 -*-
"""
知识库文档登记：PDF 落盘约定 + co_document 行管理。

目录约定：data/kb/docs/<ts_code>/{annual,report,announce,other}/*.pdf
解析文本：data/kb/parsed/<ts_code>/<doc_id>.txt
统一索引：data/kb/index/（单一索引，按 stock_code 过滤）
状态机：pending（已登记待解析）-> parsed（已抽文本）-> indexed（已入索引），失败置 failed。
"""
from __future__ import annotations

import re
from pathlib import Path

from src.db.connector import DbClient
from src.paths import KB_DIR, ROOT

DOC_TYPES = ("annual", "report", "announce", "other")
# 入库接受的文件后缀：PDF 走文字层抽取，txt/md/docx 直读文本
ALLOWED_SUFFIXES = (".pdf", ".txt", ".md", ".docx")
_SAFE = re.compile(r"[\\/:*?\"<>|\s]+")
_TITLE_CLEAN = re.compile(r"[\s\-—_（）()【】\[\]《》/\\:：,，.。;；]+")


def _rel(path: Path) -> str:
    """库内统一存相对仓库根的 POSIX 路径，换机器迁移不受盘符影响。"""
    return path.resolve().relative_to(ROOT).as_posix()


def abs_path(rel_or_abs: str) -> Path:
    path = Path(rel_or_abs)
    return path if path.is_absolute() else ROOT / path


def doc_dir(ts_code: str, doc_type: str) -> Path:
    if doc_type not in DOC_TYPES:
        raise ValueError(f"doc_type 仅支持 {'/'.join(DOC_TYPES)}")
    path = KB_DIR / "docs" / ts_code / doc_type
    path.mkdir(parents=True, exist_ok=True)
    return path


def parsed_path(ts_code: str, doc_id: int) -> Path:
    path = KB_DIR / "parsed" / ts_code
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{doc_id}.txt"


def save_upload(ts_code: str, doc_type: str, filename: str, content: bytes) -> Path:
    """网页上传的文档落到约定目录；同名覆盖，避免重复登记。"""
    name = _SAFE.sub("_", Path(filename).name)
    if not name.lower().endswith(ALLOWED_SUFFIXES):
        raise ValueError(f"只接受 {' / '.join(ALLOWED_SUFFIXES)} 文件")
    path = doc_dir(ts_code, doc_type) / name
    path.write_bytes(content)
    return path


def register_pdf(
    db: DbClient, ts_code: str, pdf_path: str | Path, doc_type: str, title: str
) -> int:
    """登记一份 PDF（按 ts_code + 相对路径去重），返回 doc_id。"""
    path = Path(pdf_path)
    rel = _rel(path) if path.is_absolute() else str(path)
    db.execute(
        "INSERT INTO co_document (ts_code, doc_type, title, source_path, status) "
        "VALUES (%s, %s, %s, %s, 'pending') "
        "ON DUPLICATE KEY UPDATE title = VALUES(title), doc_type = VALUES(doc_type)",
        (ts_code, doc_type, title[:512], rel),
    )
    row = db.query_one(
        "SELECT doc_id FROM co_document WHERE ts_code = %s AND source_path = %s",
        (ts_code, rel),
    )
    return int(row["doc_id"]) if row else 0


def normalize_title(title: str) -> str:
    """标题归一化：去空白与常见标点，用于判断本地是否已有同一份文档。"""
    return _TITLE_CLEAN.sub("", str(title or ""))


def existing_titles(db: DbClient, ts_code: str) -> set[str]:
    """该司已登记文档的归一化标题集合，供采集前跳过重复资料。"""
    rows = db.query("SELECT title FROM co_document WHERE ts_code = %s", (ts_code,))
    return {normalize_title(r["title"]) for r in rows if r.get("title")}


def list_documents(db: DbClient, ts_code: str | None = None, limit: int = 200) -> list[dict]:
    # 联名录补公司名，供页面分组展示；名录表还没建时退化为只有代码
    has_basic = db.table_exists("trade_stock_basic")
    name_col = ", b.name AS name" if has_basic else ""
    join = "LEFT JOIN trade_stock_basic b ON b.ts_code = d.ts_code " if has_basic else ""
    sql = (
        "SELECT d.doc_id, d.ts_code, d.doc_type, d.title, d.source_path, d.parsed_path, "
        f"d.page_count, d.chunk_count, d.status, d.error_text, d.created_at{name_col} "
        f"FROM co_document d {join}"
    )
    params: tuple = ()
    if ts_code:
        sql += "WHERE d.ts_code = %s "
        params = (ts_code,)
    sql += "ORDER BY d.doc_id DESC LIMIT %s"
    rows = db.query(sql, params + (int(limit),))
    out = []
    for r in rows:
        row = dict(r)
        for key in ("created_at",):
            if hasattr(row.get(key), "isoformat"):
                row[key] = row[key].isoformat(sep=" ")
        out.append(row)
    return out


def get_document(db: DbClient, doc_id: int) -> dict | None:
    return db.query_one("SELECT * FROM co_document WHERE doc_id = %s", (int(doc_id),))


def mark_document(db: DbClient, doc_id: int, status: str, **fields) -> None:
    """回写解析/索引结果；status 由调用方按状态机给。"""
    cols = ["status = %s"]
    params: list = [status]
    for key in ("parsed_path", "page_count", "chunk_count", "error_text"):
        if key in fields:
            cols.append(f"{key} = %s")
            params.append(fields[key])
    params.append(int(doc_id))
    db.execute(f"UPDATE co_document SET {', '.join(cols)} WHERE doc_id = %s", params)
