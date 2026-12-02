# -*- coding: utf-8 -*-
"""
报告装配：数值格式化、Markdown 表格、报告落库与读取。

正文一律先落 Markdown（co_report.content_md），网页直接渲染，
docx/pdf 只是导出副本，导出失败不影响正文留档。
"""
from __future__ import annotations

from datetime import datetime

from src.db.connector import DbClient

# 元 -> 亿元
YI = 1e8


def fmt_yi(value, digits: int = 2) -> str:
    """金额（元）转亿元；缺值给 —。"""
    if value is None:
        return "—"
    try:
        val = float(value)
    except (TypeError, ValueError):
        return "—"
    if val != val:
        return "—"
    return f"{val / YI:,.{digits}f}"


def fmt_pct(value, digits: int = 1) -> str:
    """小数比率转百分比字符串；已是百分数的字段不要走这里。"""
    if value is None:
        return "—"
    try:
        val = float(value)
    except (TypeError, ValueError):
        return "—"
    if val != val:
        return "—"
    return f"{val * 100:.{digits}f}%"


def fmt_num(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        val = float(value)
    except (TypeError, ValueError):
        return "—"
    if val != val:
        return "—"
    return f"{val:,.{digits}f}"


def md_table(headers: list[str], rows: list[list[str]], align: str = "right") -> str:
    """Markdown 表格；第一列默认左对齐，其余按 align。"""
    head = "| " + " | ".join(headers) + " |"
    seps = ["---"] + [f"---:{' ' if align == 'right' else ''}".strip() for _ in headers[1:]]
    lines = [head, "| " + " | ".join(seps) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def bullet(items: list[str]) -> str:
    return "\n".join(f"- {it}" for it in items if it)


def save_report(
    settings: dict,
    ts_code: str,
    report_type: str,
    title: str,
    content_md: str,
    *,
    workflow: str | None = None,
    asof_date: str | None = None,
) -> int:
    """报告落 co_report，返回 report_id。"""
    with DbClient(settings) as db:
        db.execute(
            "INSERT INTO co_report (ts_code, report_type, title, content_md, workflow, asof_date) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (ts_code, report_type, title[:255], content_md, workflow, asof_date),
        )
        row = db.query_one("SELECT LAST_INSERT_ID() AS id")
    return int(row["id"]) if row else 0


def set_export_paths(
    settings: dict, report_id: int, *, docx_path: str | None = None, pdf_path: str | None = None
) -> None:
    sets, params = [], []
    if docx_path is not None:
        sets.append("docx_path = %s")
        params.append(docx_path)
    if pdf_path is not None:
        sets.append("pdf_path = %s")
        params.append(pdf_path)
    if not sets:
        return
    params.append(int(report_id))
    with DbClient(settings) as db:
        db.execute(f"UPDATE co_report SET {', '.join(sets)} WHERE report_id = %s", params)


def get_report(settings: dict, report_id: int) -> dict | None:
    with DbClient(settings) as db:
        row = db.query_one("SELECT * FROM co_report WHERE report_id = %s", (int(report_id),))
    if not row:
        return None
    out = dict(row)
    for key in ("created_at", "asof_date"):
        if hasattr(out.get(key), "isoformat"):
            out[key] = out[key].isoformat(sep=" ") if key == "created_at" else out[key].isoformat()
    return out


def list_reports(
    settings: dict, ts_code: str | None = None, limit: int = 50
) -> list[dict]:
    # 联名录补公司名，供页面分组展示；名录表还没建时退化为只有代码
    with DbClient(settings) as db:
        has_basic = db.table_exists("trade_stock_basic")
        name_col = ", b.name AS name" if has_basic else ""
        join = "LEFT JOIN trade_stock_basic b ON b.ts_code = r.ts_code " if has_basic else ""
        sql = (
            "SELECT r.report_id, r.ts_code, r.report_type, r.title, r.workflow, r.asof_date, "
            f"r.created_at, r.docx_path, r.pdf_path{name_col} FROM co_report r {join}"
        )
        params: list = []
        if ts_code:
            sql += "WHERE r.ts_code = %s "
            params.append(ts_code)
        sql += "ORDER BY r.report_id DESC LIMIT %s"
        params.append(int(limit))
        rows = db.query(sql, params)
    out = []
    for r in rows:
        row = dict(r)
        for key in ("created_at", "asof_date"):
            if hasattr(row.get(key), "isoformat"):
                row[key] = row[key].isoformat(sep=" ") if key == "created_at" else row[key].isoformat()
        out.append(row)
    return out


def stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
