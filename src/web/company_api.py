# -*- coding: utf-8 -*-
"""公司代码检索接口：供各页输入框联想（x-company-picker）。"""
from __future__ import annotations

from fastapi import APIRouter

from src.config import load_settings
from src.db.connector import DbClient
from src.market_rules import normalize_ts_code

router = APIRouter()


def _code_like(keyword: str) -> str:
    """搜索联想的代码匹配串：形如代码时补后缀，名称关键词直接透传。"""
    raw = keyword.strip().upper().replace(" ", "")
    if "." in raw or (len(raw) == 6 and raw.isdigit()):
        return normalize_ts_code(raw)
    return keyword


@router.get("/company/search")
def api_company_search(q: str = "", limit: int = 20) -> list[dict]:
    """按代码或简称搜公司名录，供输入框联想。"""
    keyword = q.strip()
    if not keyword:
        return []
    settings = load_settings()
    with DbClient(settings) as db:
        if not db.table_exists("trade_stock_basic"):
            return []
        rows = db.query(
            "SELECT ts_code, name, industry FROM trade_stock_basic "
            "WHERE ts_code LIKE %s OR name LIKE %s ORDER BY ts_code LIMIT %s",
            (f"%{_code_like(keyword)}%", f"%{keyword}%", int(limit)),
        )
    return [dict(r) for r in rows]
