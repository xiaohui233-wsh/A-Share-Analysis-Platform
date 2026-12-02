# -*- coding: utf-8 -*-
"""采集页接口：采集项清单与按公司提交后台采集任务。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.collect.company import TASKS, collect_and_vectorize
from src.config import load_settings
from src.market_rules import normalize_ts_code
from src.web import jobs

router = APIRouter()

# 采集项在页面上的说明；顺序即页面展示顺序
TASK_LABELS = {
    "basic": "公司名录、交易日历、申万行业",
    "bars": "日线行情、复权因子、每日估值",
    "finance": "利润表、资产负债表、现金流量表、财务指标、分红",
    "announce": "公告列表与定期报告 PDF",
    "news": "个股新闻与逐条情感标注",
    "consensus": "研报一致预期",
}


class CollectBody(BaseModel):
    ts_code: str = Field(..., description="股票代码，可只写 6 位数字")
    tasks: list[str] | None = Field(None, description="采集项，空则用 settings.yaml 默认值")
    start: str | None = Field(None, description="起始日期 YYYYMMDD")
    end: str | None = Field(None, description="结束日期 YYYYMMDD")


@router.get("/collect/tasks")
def api_collect_tasks() -> list[dict]:
    """采集项清单：页面勾选框与默认值都从这里取。"""
    default = (load_settings().get("collect") or {}).get("default_tasks") or []
    return [
        {
            "key": key,
            "label": TASK_LABELS.get(key, key),
            "default": key in default,
        }
        for key in TASKS
    ]


@router.get("/collect/defaults")
def api_collect_defaults() -> dict:
    """采集页展示默认区间：已有数据仍按库内最新日期增量。"""
    settings = load_settings()
    data = settings.get("data") or {}
    collect = settings.get("collect") or {}
    return {
        "start_date": str(data.get("start_date") or ""),
        "fina_start_date": str(data.get("fina_start_date") or ""),
        "end_date": date.today().strftime("%Y%m%d"),
        "announce_years": int(collect.get("announce_years") or 2),
        "news_limit": int(collect.get("news_limit") or 200),
    }


@router.post("/collect/run")
def api_collect_run(body: CollectBody) -> dict:
    """提交后台采集；返回 job_id，页面轮询 /api/jobs/{id} 看进度。"""
    settings = load_settings()
    code = normalize_ts_code(body.ts_code)
    job_id = jobs.start(
        collect_and_vectorize,
        settings,
        code,
        body.tasks,
        body.start,
        body.end,
        kind="collect",
    )
    return {"ok": True, "job_id": job_id, "ts_code": code}
