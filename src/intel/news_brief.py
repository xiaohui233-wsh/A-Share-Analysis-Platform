# -*- coding: utf-8 -*-
"""个股舆情读取：本地新闻表检索与情绪标签转中文。"""
from __future__ import annotations

from decimal import Decimal

from src.config import load_settings
from src.db.connector import DbClient

_SENT_ZH = {
    "positive": "正面",
    "pos": "正面",
    "bullish": "偏多",
    "negative": "负面",
    "neg": "负面",
    "bearish": "偏空",
    "neutral": "中性",
}


def sentiment_zh(raw: object) -> str:
    """把库内英文情绪标签转成页面用中文；已是中文则原样返回。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    return _SENT_ZH.get(s.lower(), s)


def _json_row(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if hasattr(v, "isoformat"):
            out[k] = v.isoformat(sep=" ")
        elif isinstance(v, Decimal):
            out[k] = float(v)
        elif v is None:
            out[k] = None
        else:
            out[k] = v
    return out


def latest_news(ts_code: str | None = None, limit: int = 20) -> list[dict]:
    settings = load_settings()
    sql = (
        "SELECT ts_code, title, sentiment, sentiment_score, is_important, "
        "event_category, published_at, source "
        "FROM trade_stock_news "
    )
    params: tuple = ()
    if ts_code:
        sql += "WHERE ts_code = %s "
        params = (ts_code.strip(),)
    sql += "ORDER BY published_at DESC, id DESC LIMIT %s"
    params = params + (int(limit),)
    with DbClient(settings) as db:
        return [_json_row(r) for r in (db.query(sql, params) or [])]


