# -*- coding: utf-8 -*-
"""
Agent 自定义工具：本地数据查询、本地新闻、知识库检索、联网检索、跑工作流出报告。

工具执行体本身是同步的重活（MySQL、向量检索、LLM 调用），一律用
asyncio.to_thread 丢到线程里，避免堵住 nanobot 的事件循环。
返回值统一是 JSON 文本，便于模型直接读，也便于在对话里展示。
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from nanobot.agent.tools.base import Tool

from src.analysis import indicators, peer
from src.config import load_settings
from src.db.collect.announce import list_announcements
from src.db.connector import DbClient
from src.intel.news_brief import sentiment_zh
from src.kb import retrieve
from src.llm.search import evidence_items, web_search
from src.market_rules import normalize_ts_code

# 财务列 -> (中文名, 单位换算)；亿元换算只作用于金额列
_YI = 1e8
_RATIO_COLS = {
    "sq_revenue_yoy": "营收同比",
    "sq_revenue_qoq": "营收环比",
    "sq_n_income_attr_p_yoy": "净利同比",
}
_MONEY_COLS = {
    "sq_revenue": "单季营收",
    "sq_n_income_attr_p": "单季归母净利",
    "ttm_sq_revenue": "TTM营收",
    "ttm_sq_n_income_attr_p": "TTM归母净利",
    "sq_n_cashflow_act": "单季经营现金流",
    "total_liab": "负债合计",
    "total_assets": "资产合计",
}


def _clean(value: Any) -> Any:
    """把 NaN、Timestamp、Decimal 之类转成 JSON 能表达的值。"""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return round(value, 6)
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _dumps(payload: Any) -> str:
    return json.dumps(_clean(payload), ensure_ascii=False)


def _finance_row(row: dict) -> dict:
    """一行季度数据转中文键；金额折亿元，比率保留两位小数百分比。"""
    out: dict = {}
    end = row.get("end_date")
    out["报告期"] = end.isoformat() if hasattr(end, "isoformat") else end
    for col, label in _MONEY_COLS.items():
        if col in row and row[col] is not None:
            out[f"{label}(亿元)"] = float(row[col]) / _YI
    for col, label in _RATIO_COLS.items():
        if col in row and row[col] is not None:
            out[f"{label}(%)"] = round(float(row[col]) * 100, 2)
    liab, assets = row.get("total_liab"), row.get("total_assets")
    if liab is not None and assets:
        out["资产负债率(%)"] = round(float(liab) / float(assets) * 100, 2)
    return out


def _company_payload(settings: dict, code: str, section: str) -> dict:
    """按 section 取一块公司数据；取不到时给可读原因，不抛给模型。"""
    if section == "market":
        return indicators.market_snapshot(settings, code)

    if section == "finance":
        quarters = indicators.build_quarters(settings, code, periods=8)
        rows = [_finance_row(r) for _, r in quarters.iterrows()]
        quality = indicators.cashflow_quality(settings, code)
        return {
            "ts_code": code,
            "季度": rows,
            "现金流质量": {
                "经营现金流/净利润": quality.get("ocf_to_profit"),
                "单季营收同比(%)": None if quality.get("revenue_yoy") is None
                else round(float(quality["revenue_yoy"]) * 100, 2),
                "应收账款同比(%)": None if quality.get("ar_yoy") is None
                else round(float(quality["ar_yoy"]) * 100, 2),
                "应收增速-营收增速(%)": None if quality.get("ar_minus_revenue_yoy") is None
                else round(float(quality["ar_minus_revenue_yoy"]) * 100, 2),
            },
        }

    if section == "peer":
        return peer.peer_compare(settings, code)

    if section == "announcement":
        with DbClient(settings) as db:
            if not db.table_exists("co_announcement"):
                return {"ts_code": code, "公告": [], "提示": "本地还没有公告数据"}
            return {"ts_code": code, "公告": list_announcements(db, code, limit=20)}

    if section == "news":
        with DbClient(settings) as db:
            if not db.table_exists("trade_stock_news"):
                return {"ts_code": code, "新闻": [], "提示": "本地还没有新闻数据"}
            rows = db.query(
                "SELECT title, sentiment, sentiment_score, is_important, event_category, "
                "source, source_url, published_at FROM trade_stock_news WHERE ts_code = %s "
                "ORDER BY published_at DESC LIMIT 20",
                (code,),
            )
        return {
            "ts_code": code,
            "新闻": [
                {
                    "标题": r["title"],
                    "情绪": sentiment_zh(r.get("sentiment")),
                    "情绪分": r.get("sentiment_score"),
                    "是否重大": bool(r.get("is_important")),
                    "事件": r.get("event_category"),
                    "来源": r.get("source"),
                    "链接": r.get("source_url"),
                    "时间": r.get("published_at"),
                }
                for r in rows
            ],
        }

    raise ValueError(f"未知数据块 {section}")


class QueryCompanyDataTool(Tool):
    """查本地库里的行情、财务、同业分位、公告与新闻。"""

    @property
    def name(self) -> str:
        return "query_company_data"

    @property
    def description(self) -> str:
        return (
            "查询本平台本地数据库中某家 A 股上市公司的数据，可选块："
            "market（最新行情与估值）、finance（近 8 个季度财务与现金流质量）、"
            "peer（申万一级行业内分位）、announcement（公告列表）、news（新闻与情感标注）。"
            "回答涉及具体数字时必须先调本工具，不要凭记忆编数。"
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "ts_code": {"type": "string", "description": "股票代码，6 位数字或带交易所后缀，如 600519"},
                "section": {
                    "type": "string",
                    "enum": ["market", "finance", "peer", "announcement", "news"],
                    "description": "要取的数据块",
                },
            },
            "required": ["ts_code", "section"],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, ts_code: str, section: str, **_: Any) -> str:
        settings = load_settings()
        code = normalize_ts_code(ts_code)
        payload = await asyncio.to_thread(_company_payload, settings, code, section)
        return _dumps(payload)


class SearchLocalNewsTool(Tool):
    """在本地新闻库里按公司、关键词、时间窗检索。"""

    @property
    def name(self) -> str:
        return "search_local_news"

    @property
    def description(self) -> str:
        return (
            "检索本平台本地新闻库，可按公司代码、标题关键词与最近天数过滤，"
            "返回标题、情绪标注、事件类别与原文链接。适合看一家公司近期舆情全貌。"
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "ts_code": {"type": "string", "description": "股票代码，留空则不限公司"},
                "keyword": {"type": "string", "description": "标题关键词，留空则不限"},
                "days": {"type": "integer", "description": "最近多少天，默认 30", "minimum": 1, "maximum": 3650},
                "limit": {"type": "integer", "description": "返回条数，默认 10", "minimum": 1, "maximum": 50},
            },
            "required": [],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(
        self,
        ts_code: str | None = None,
        keyword: str | None = None,
        days: int = 30,
        limit: int = 10,
        **_: Any,
    ) -> str:
        payload = await asyncio.to_thread(
            _news_query, ts_code or "", keyword or "", int(days), int(limit)
        )
        return _dumps(payload)


def _news_query(ts_code: str, keyword: str, days: int, limit: int) -> dict:
    settings = load_settings()
    sql = (
        "SELECT ts_code, title, content, sentiment, sentiment_score, is_important, "
        "event_category, source, source_url, published_at FROM trade_stock_news WHERE 1 = 1 "
    )
    params: list = []
    if ts_code.strip():
        sql += "AND ts_code = %s "
        params.append(normalize_ts_code(ts_code))
    if keyword.strip():
        sql += "AND title LIKE %s "
        params.append(f"%{keyword.strip()}%")
    sql += "AND published_at >= DATE_SUB(NOW(), INTERVAL %s DAY) ORDER BY published_at DESC LIMIT %s"
    params.extend([days, limit])
    with DbClient(settings) as db:
        if not db.table_exists("trade_stock_news"):
            return {"新闻": [], "提示": "本地还没有新闻数据，可先在「采集」页勾选新闻"}
        rows = db.query(sql, tuple(params))
    return {
        "新闻": [
            {
                "代码": r["ts_code"],
                "标题": r["title"],
                "摘要": (r.get("content") or "")[:300],
                "情绪": sentiment_zh(r.get("sentiment")),
                "情绪分": r.get("sentiment_score"),
                "是否重大": bool(r.get("is_important")),
                "事件": r.get("event_category"),
                "来源": r.get("source"),
                "链接": r.get("source_url"),
                "时间": r.get("published_at"),
            }
            for r in rows
        ]
    }


class SearchKnowledgeBaseTool(Tool):
    """在本平台统一索引上做混合检索，返回片段与来源页码。"""

    @property
    def name(self) -> str:
        return "search_knowledge_base"

    @property
    def description(self) -> str:
        return (
            "在本平台知识库（年报、研报、公告 PDF 的统一索引）里检索，"
            "返回相关片段、融合得分与来源页码。引用知识库内容时必须标注文档名与页码。"
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索问题或关键词"},
                "ts_code": {"type": "string", "description": "限定公司代码，留空则全库检索"},
                "k": {"type": "integer", "description": "返回片段数，默认 6", "minimum": 1, "maximum": 20},
            },
            "required": ["query"],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, query: str, ts_code: str | None = None, k: int = 6, **_: Any) -> str:
        settings = load_settings()
        code = normalize_ts_code(ts_code) if ts_code else None
        try:
            hits = await asyncio.to_thread(retrieve.search, settings, query, code, int(k))
        except RuntimeError as exc:
            return _dumps({"命中": [], "提示": str(exc)})
        return _dumps(
            {
                "命中": [
                    {
                        "片段": h["text"],
                        "得分": h["score"],
                        "公司": (h.get("meta") or {}).get("stock_name"),
                        "文档": (h.get("meta") or {}).get("filename"),
                        "页码": (h.get("meta") or {}).get("page"),
                    }
                    for h in hits
                ]
            }
        )


class WebSearchTool(Tool):
    """联网检索：走当前 provider 的独立检索接口。"""

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return (
            "联网检索公开网页信息（新闻、公告、行业动态），返回标题、站点、日期、链接与摘要。"
            "仅当本地 MySQL（财务/行情/同业/公告/舆情）与本地知识库都没有所需信息时调用；"
            "本地已有数据不要重复联网。引用时必须给出链接。"
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索词，不超过 128 字"},
                "count": {"type": "integer", "description": "返回条数，默认 5", "minimum": 1, "maximum": 10},
            },
            "required": ["query"],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, query: str, count: int = 5, **_: Any) -> str:
        settings = load_settings()
        try:
            raw = await asyncio.to_thread(web_search, query, settings, int(count))
        except Exception as exc:  # 检索失败要让模型知道，不要静默返回空
            return _dumps({"结果": [], "提示": f"{type(exc).__name__}: {exc}"})
        return _dumps({"结果": evidence_items(raw, settings)})


def register_all(loop) -> list[str]:
    """把自定义工具挂到 nanobot 的工具表上，返回已注册的名字。"""
    tools = (
        QueryCompanyDataTool(),
        SearchLocalNewsTool(),
        SearchKnowledgeBaseTool(),
        WebSearchTool(),
    )
    for tool in tools:
        loop.tools.register(tool)
    return [tool.name for tool in tools]
