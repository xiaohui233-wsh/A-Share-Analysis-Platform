# -*- coding: utf-8 -*-
"""系统自检：库表规模与最新日期、模型与嵌入配置、依赖可用性、最近失败运行。"""
from __future__ import annotations

import importlib
import os

from fastapi import APIRouter

from src.config import load_settings
from src.db.config import llm_config
from src.db.connector import DbClient
from src.kb import index as kb_index
from src.web import jobs
from src.workflow import registry

router = APIRouter()

# 展示名 -> (库表, 判断「新不新」的日期列)；对外只出展示名，不暴露表名
_TABLES = {
    "公司名录": ("trade_stock_basic", None),
    "日线行情": ("trade_stock_daily", "trade_date"),
    "利润表": ("trade_stock_income", "ann_date"),
    "资产负债表": ("trade_stock_balancesheet", "ann_date"),
    "现金流量表": ("trade_stock_cashflow", "ann_date"),
    "财务指标": ("trade_stock_fina_indicator", "ann_date"),
    "分红": ("trade_stock_dividend", "ann_date"),
    "个股新闻": ("trade_stock_news", "published_at"),
    "公司公告": ("co_announcement", "ann_date"),
    "知识库文档": ("co_document", "created_at"),
    "研究报告": ("co_report", "created_at"),
    "运行记录": ("co_analysis_run", "started_at"),
}

# 依赖名 -> import 名；缺哪个就直接在自检页暴露出来
_DEPS = {
    "pandas": "pandas",
    "numpy": "numpy",
    "pymysql": "pymysql",
    "openai": "openai",
    "tushare": "tushare",
    "akshare": "akshare",
    "langchain-community": "langchain_community",
    "langchain-text-splitters": "langchain_text_splitters",
    "faiss-cpu": "faiss",
    "rank-bm25": "rank_bm25",
    "jieba": "jieba",
    "PyPDF2": "PyPDF2",
    "python-docx": "docx",
    "reportlab": "reportlab",
}


def _db_row(item: str, value: str, status: str = "OK") -> dict:
    return {"item": item, "value": value, "status": status}


def _table_checks(db: DbClient) -> list[dict]:
    rows: list[dict] = []
    for label, (table, date_col) in _TABLES.items():
        if not db.table_exists(table):
            rows.append(_db_row(label, "尚未建表，请先初始化数据库", "ERROR"))
            continue
        try:
            count = db.query_one(f"SELECT COUNT(*) AS n FROM `{table}`")["n"]
            if date_col:
                latest = db.query_one(f"SELECT MAX(`{date_col}`) AS d FROM `{table}`")["d"]
                value = f"{int(count):,} 行，最新 {latest or '—'}"
            else:
                value = f"{int(count):,} 行"
            rows.append(_db_row(label, value, "OK" if count else "WARN"))
        except Exception as exc:  # 单表异常不阻断整页自检
            rows.append(_db_row(label, f"{type(exc).__name__}: {exc}", "ERROR"))
    return rows


def _dependency_checks() -> list[dict]:
    rows: list[dict] = []
    for label, module in _DEPS.items():
        try:
            importlib.import_module(module)
            rows.append(_db_row(f"依赖 {label}", "已安装", "OK"))
        except Exception as exc:
            rows.append(_db_row(f"依赖 {label}", f"缺失（{type(exc).__name__}）", "ERROR"))
    return rows


def _config_checks(settings: dict) -> list[dict]:
    rows: list[dict] = []
    try:
        cfg = llm_config(settings)
        rows.append(_db_row("对话模型", f"{cfg['provider']} / {cfg['model']}"))
        rows.append(_db_row("模型端点", cfg["base_url"]))
        rows.append(_db_row("联网检索", cfg["search_api_path"] or "该服务商无独立检索接口", "OK" if cfg["search_api_path"] else "WARN"))
    except Exception as exc:
        rows.append(_db_row("对话模型", str(exc), "ERROR"))

    charles = settings.get("charles") or {}
    emb = charles["embedding_model"]
    key_env = charles["siliconflow_api_key_env"]
    key = os.getenv(key_env, "").strip()
    rows.append(_db_row("嵌入模型", f"硅基流动 / {emb}"))
    rows.append(_db_row("嵌入密钥", "已配置" if key else f"缺失 {key_env}，知识库无法向量化和检索",
                        "OK" if key else "ERROR"))
    return rows


def _kb_check(settings: dict) -> list[dict]:
    try:
        meta = kb_index.read_meta(settings)
    except Exception as exc:
        return [_db_row("知识库索引", f"{type(exc).__name__}: {exc}", "ERROR")]
    if not meta:
        return [_db_row("知识库索引", "还没有建立索引", "WARN")]
    rows = [
        _db_row("知识库索引", f"{meta.get('total_chunks', 0):,} 个片段，"
                             f"{len(meta.get('documents') or [])} 份文档"),
        _db_row("索引构建时间", f"{meta.get('built_at')}（模型 {meta.get('embedding_model')}）"),
    ]
    current_model = settings["charles"]["embedding_model"]
    if meta.get("embedding_model") != current_model:
        rows.append(_db_row("索引模型", "嵌入模型已更换，请重新建立索引后再检索", "ERROR"))
    return rows


@router.get("/health")
def api_health() -> list[dict]:
    """自检项列表；任何一项失败只标状态，不抛错，保证页面能看到全貌。"""
    settings = load_settings()
    rows: list[dict] = []
    try:
        with DbClient(settings) as db:
            db.query_one("SELECT 1 AS ok")
            rows.append(_db_row("数据库连接", "正常"))
            rows.extend(_table_checks(db))
    except Exception as exc:
        rows.append(_db_row("数据库连接", f"{type(exc).__name__}: {exc}", "ERROR"))
    rows.extend(_config_checks(settings))
    rows.extend(_kb_check(settings))
    rows.extend(_dependency_checks())
    return rows


@router.get("/system/runs")
def api_system_runs(limit: int = 20, only_error: bool = False) -> list[dict]:
    """最近运行记录；only_error 只看失败，便于排查。"""
    rows = registry.recent_runs(limit=int(limit))
    if only_error:
        rows = [r for r in rows if r["status"] != "done"]
    for row in rows:
        row["log_text"] = (row.get("log_text") or "")[-2000:]
    return rows


@router.get("/jobs/{job_id}")
def api_job(job_id: str) -> dict:
    """后台任务进度；页面轮询这个接口。"""
    return jobs.snapshot(job_id)
