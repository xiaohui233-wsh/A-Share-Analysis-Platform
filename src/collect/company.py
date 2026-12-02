# -*- coding: utf-8 -*-
"""按公司采集入口：勾选数据类型 -> 增量拉取 -> 写运行记录。"""
from __future__ import annotations

import re

import pandas as pd

from src.config import load_settings
from src.data.calendar import ymd
from src.data.tushare_client import TushareClient
from src.data.update_pipeline import (
    update_company_finance,
    update_company_market,
    update_stock_basic,
    update_sw_member,
    update_trade_cal,
)
from src.data.warehouse import Warehouse
from src.db.collect.announce import collect_announcements
from src.db.collect.news import collect_news
from src.db.collect.research import collect_consensus
from src.db.connector import DbClient
from src.kb import index as kb_index
from src.kb import parse as kb_parse
from src.kb import retrieve
from src.kb.store import existing_titles, register_pdf
from src.llm.client import get_client
from src.market_rules import normalize_ts_code
from src.workflow.registry import run_record

TASKS = ("basic", "bars", "finance", "announce", "news", "consensus")


def _clean_tasks(tasks: list[str] | None, default: list[str]) -> list[str]:
    picked = [str(t).strip().lower() for t in (tasks or default) if str(t).strip()]
    bad = [t for t in picked if t not in TASKS]
    if bad:
        raise ValueError(f"未知采集类型 {bad}，可选 {'/'.join(TASKS)}")
    return list(dict.fromkeys(picked))


def company_name(settings: dict, ts_code: str) -> str:
    """简称取库内名录；尚未采集过名录时用代码占位。"""
    with DbClient(settings) as db:
        if not db.table_exists("trade_stock_basic"):
            return ts_code
        row = db.query_one("SELECT name FROM trade_stock_basic WHERE ts_code = %s", (ts_code,))
    return (row or {}).get("name") or ts_code


def resolve_company(settings: dict, text: str) -> tuple[str, str]:
    """从提问中识别公司：优先 6 位代码，其次匹配库内公司简称。"""
    matched = re.search(r"(?<!\d)(\d{6})(?!\d)", text or "")
    if matched:
        code = normalize_ts_code(matched.group(1))
        return code, company_name(settings, code)
    with DbClient(settings) as db:
        if not db.table_exists("trade_stock_basic"):
            return "", "未归类"
        row = db.query_one(
            "SELECT ts_code, name FROM trade_stock_basic "
            "WHERE %s LIKE CONCAT('%%', name, '%%') "
            "ORDER BY CHAR_LENGTH(name) DESC LIMIT 1",
            (text or "",),
        )
        # 只输入简称的一部分（如“茅台”）时，反向匹配库内公司名
        if not row and 0 < len((text or "").strip()) <= 6:
            row = db.query_one(
                "SELECT ts_code, name FROM trade_stock_basic "
                "WHERE name LIKE CONCAT('%%', %s, '%%') "
                "ORDER BY CHAR_LENGTH(name) ASC LIMIT 1",
                (text.strip(),),
            )
    if row:
        return str(row["ts_code"]), str(row["name"] or "")
    return "", "未归类"


def collect_company(
    settings: dict | None = None,
    ts_code: str | None = None,
    tasks: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    log_sink: list[str] | None = None,
) -> dict:
    """
    采集一家公司。

    tasks 取值 basic / bars / finance / announce / news / consensus，默认取
    settings.yaml::collect.default_tasks；行情与财务按库内水位增量，不重拉历史。
    """
    cfg = settings or load_settings()
    code = normalize_ts_code(ts_code or "")
    task_list = _clean_tasks(tasks, list((cfg.get("collect") or {}).get("default_tasks") or TASKS))
    log = log_sink if log_sink is not None else []

    data_cfg = cfg["data"]
    start_use = str(start or data_cfg["start_date"])
    fina_start = str(data_cfg.get("fina_start_date") or start_use)
    end_use = str(end or ymd(pd.Timestamp.today()))

    with run_record(
        "collect",
        "collect_company",
        ts_code=code,
        params={"tasks": task_list, "start": start_use, "end": end_use},
        log_sink=log,
    ):
        name = company_name(cfg, code)
        log.append(f"公司 {code} {name}，采集项 {'、'.join(task_list)}")
        result: dict = {
            "ok": True,
            "ts_code": code,
            "name": name,
            "tasks": {},
            "period": {"start": start_use, "end": end_use, "fina_start": fina_start},
        }

        if set(task_list) & {"basic", "bars", "finance"}:
            _collect_tushare(cfg, code, task_list, start_use, fina_start, end_use, result, log)

        if "announce" in task_list:
            _collect_announce(cfg, code, result, log)

        if "news" in task_list:
            with DbClient(cfg) as db:
                n = collect_news(db, get_client(cfg), cfg, code, name)
            result["tasks"]["news"] = n
            log.append(f"新闻 {n} 条（含情感标注）")

        if "consensus" in task_list:
            with DbClient(cfg) as db:
                n = collect_consensus(db, code)
            result["tasks"]["consensus"] = n
            log.append(f"研报一致预期 {n} 条")

        return result


def _collect_tushare(
    cfg: dict,
    code: str,
    task_list: list[str],
    start: str,
    fina_start: str,
    end: str,
    result: dict,
    log: list[str],
) -> None:
    data_cfg = cfg["data"]
    client = TushareClient(sleep_seconds=float(data_cfg["sleep_seconds"]))
    wh = Warehouse(cfg)
    try:
        if "basic" in task_list:
            update_stock_basic(client, wh)
            update_trade_cal(client, wh, start, end)
            update_sw_member(client, wh)
            log.append("名录、交易日历、申万行业已全量刷新")
        if "bars" in task_list:
            update_company_market(client, wh, [code], start, end)
            result["tasks"]["bars"] = wh.max_date("daily", "trade_date", code)
            log.append(f"行情已更新至 {result['tasks']['bars']}")
        if "finance" in task_list:
            update_company_finance(client, wh, [code], fina_start, end)
            result["tasks"]["finance"] = wh.max_date("fina_indicator", "ann_date", code)
            log.append(f"财务已更新至公告日 {result['tasks']['finance']}")
    except Exception as exc:
        message = str(exc)
        if "getaddrinfo failed" in message or "NameResolutionError" in message:
            log.append(
                "[提示] 无法解析 api.waditu.com，请检查网络/DNS 或代理设置；"
                "Tushare 不通时 basic/bars/finance 无法采集，新闻与公告走其他数据源。"
            )
        raise
    finally:
        wh.close()


def _collect_announce(cfg: dict, code: str, result: dict, log: list[str]) -> None:
    collect_cfg = cfg.get("collect") or {}
    kb_cfg = cfg.get("kb") or {}
    with DbClient(cfg) as db:
        info = collect_announcements(
            db,
            code,
            years=int(collect_cfg.get("announce_years") or 2),
            with_pdf=bool(kb_cfg.get("auto_download_annual", True)),
            skip_titles=existing_titles(db, code),
            log_sink=log,
        )
        for pdf in info["pdfs"]:
            register_pdf(db, code, pdf["path"], "announce", pdf["title"])
    result["tasks"]["announce"] = info["rows"]
    log.append(f"公告 {info['rows']} 条，已登记知识库文档 {len(info['pdfs'])} 份")


def collect_and_vectorize(
    settings: dict | None = None,
    ts_code: str | None = None,
    tasks: list[str] | None = None,
    start: str | None = None,
    end: str | None = None,
    log_sink: list[str] | None = None,
) -> dict:
    """采集入库后自动解析文档并增量建索引，完成后即可用于 AI 分析。"""
    cfg = settings or load_settings()
    log = log_sink if log_sink is not None else []
    result = collect_company(cfg, ts_code, tasks, start, end, log_sink=log)
    code = result["ts_code"]

    with DbClient(cfg) as db:
        parsed = kb_parse.parse_pending(cfg, db, ts_code=code, log_sink=log)
    log.append(f"RAG 解析 {parsed['parsed']} 份，失败 {parsed['failed']} 份")

    built: dict = {}
    try:
        with DbClient(cfg) as db:
            built = kb_index.build_index(cfg, db, log_sink=log)
        retrieve.clear_cache()
    except Exception as exc:
        log.append(f"[提示] RAG 索引未更新: {exc}")
    result["rag"] = {"parsed": parsed, "index": built}
    return result
