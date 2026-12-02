# -*- coding: utf-8 -*-
"""
四条内置工作流：公司速览 / 公告解读 / 舆情周报 / 深度研究。

步骤顺序固定、不做条件分支；单步失败整条工作流记为 error，
已落库的中间产物（报告、运行记录）保留，便于定位到具体一步。
每次运行与每个步骤都写 co_analysis_run。
"""
from __future__ import annotations

import math
from collections.abc import Callable

from src.analysis import five_step, indicators, peer
from src.collect.company import collect_company, company_name
from src.config import load_settings
from src.db.connector import DbClient
from src.kb import index as kb_index
from src.kb import parse as kb_parse
from src.kb import retrieve
from src.market_rules import normalize_ts_code
from src.report import announce as report_announce
from src.report import financial as report_financial
from src.report import news as report_news
from src.workflow.registry import run_record

StepFn = Callable[[dict, str, str, dict, list[str]], dict]


def _step_collect(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    """名录 + 行情 + 财务 + 公告一次拉齐，后续步骤都以库内数据为准。"""
    result = collect_company(
        settings, ts_code=code, tasks=["basic", "bars", "finance", "announce"], log_sink=log
    )
    return {"tasks": result.get("tasks"), "name": result.get("name")}


def _step_metrics(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    quarters = indicators.build_quarters(settings, code)
    quality = indicators.cashflow_quality(settings, code)
    market = indicators.market_snapshot(settings, code)
    last = quarters.iloc[-1] if not quarters.empty else None
    log.append(
        f"季度宽表 {len(quarters)} 期，最新报告期 {last['end_date'].date() if last is not None else '—'}"
    )
    return {
        "quarters": int(len(quarters)),
        "last_end": last["end_date"].date().isoformat() if last is not None else None,
        "revenue_ttm": None if last is None else _float(last.get("ttm_sq_revenue")),
        "net_profit_ttm": None if last is None else _float(last.get("ttm_sq_n_income_attr_p")),
        "ocf_to_profit": quality.get("ocf_to_profit"),
        "close": market.get("close"),
        "pe_ttm": market.get("pe_ttm"),
    }


def _step_peer(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    data = peer.peer_compare(settings, code)
    log.append(f"同业对比：{data['industry']}，样本 {data['peer_total']} 家")
    return {
        "industry": data["industry"],
        "peer_total": data["peer_total"],
        "metric_count": data["metric_count"],
    }


def _step_finance_report(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    report = report_financial.build(settings, code, name, workflow="company_profile")
    log.append(f"财务分析报告已生成 #{report['report_id']}")
    return {"report_id": report["report_id"], "title": report["title"]}


def _step_collect_announce(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    result = collect_company(settings, ts_code=code, tasks=["announce"], log_sink=log)
    return {"tasks": result.get("tasks")}


def _step_parse_docs(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    """新下载的公告 PDF 就地解析；已解析过的会自动跳过。"""
    with DbClient(settings) as db:
        result = kb_parse.parse_pending(settings, db, ts_code=code, log_sink=log)
    return result


def _step_announce_report(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    report = report_announce.build(settings, code, name, workflow="announcement_digest")
    log.append(f"公告解读报告已生成 #{report['report_id']}")
    return {"report_id": report["report_id"], "title": report["title"]}


def _step_collect_news(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    result = collect_company(settings, ts_code=code, tasks=["news"], log_sink=log)
    return {"tasks": result.get("tasks")}


def _step_news_report(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    report = report_news.build(settings, code, name, workflow="news_sentiment")
    log.append(f"舆情报告已生成 #{report['report_id']}")
    return {"report_id": report["report_id"], "title": report["title"]}


def _step_kb_check(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    """手动补充的文档先解析、增量入索引，再校验本公司可检索；已在库内容不重算。"""
    with DbClient(settings) as db:
        parsed = kb_parse.parse_pending(settings, db, ts_code=code, log_sink=log)
    if parsed["total"]:
        log.append(f"补齐解析 {parsed['parsed']} 份，失败 {parsed['failed']} 份")
    with DbClient(settings) as db:
        row = db.query_one("SELECT COUNT(*) AS cnt FROM co_document WHERE status = 'parsed'")
    if row and int(row["cnt"]):
        with DbClient(settings) as db:
            built = kb_index.build_index(settings, db, log_sink=log)
        retrieve.clear_cache()
        log.append(f"索引增量更新：新增 {built.get('added_chunks', 0)} 块")
    hits = retrieve.search(settings, f"{name} 经营情况 主要风险", stock_code=code, k=6)
    if not hits:
        raise RuntimeError(f"{name} 在知识库里没有可检索内容，请先在「知识库」页入索引")
    log.append(f"知识库命中 {len(hits)} 段，最高分 {hits[0]['score']}")
    return {"hits": len(hits), "top_score": hits[0]["score"]}


def _step_deep_report(settings: dict, code: str, name: str, ctx: dict, log: list[str]) -> dict:
    result = five_step.run(settings, code, name, workflow="deep_report", log_sink=log)
    log.append(f"深度研究报告已生成 #{result['report_id']}")
    return {"report_id": result["report_id"], "title": result["title"]}


WORKFLOWS: dict[str, dict] = {
    "company_profile": {
        "label": "公司速览",
        "desc": "拉齐行情、财务与公告，算指标与同业分位，出一份财务分析报告。",
        "steps": [
            ("collect", "采集公司与财务数据", _step_collect),
            ("metrics", "计算季度指标与现金流质量", _step_metrics),
            ("peer", "同业分位对比", _step_peer),
            ("report", "生成财务分析报告", _step_finance_report),
        ],
    },
    "announcement_digest": {
        "label": "公告解读",
        "desc": "抓公告、解析 PDF 入知识库，逐条判定事件性质后出解读报告。",
        "steps": [
            ("collect", "抓取公告与定期报告 PDF", _step_collect_announce),
            ("parse", "解析 PDF 入库", _step_parse_docs),
            ("report", "生成公告解读报告", _step_announce_report),
        ],
    },
    "news_sentiment": {
        "label": "舆情周报",
        "desc": "采集近两周新闻，统计情绪分布与重要事件，出舆情报告。",
        "steps": [
            ("collect", "采集新闻与情感标注", _step_collect_news),
            ("report", "生成舆情报告", _step_news_report),
        ],
    },
    "deep_report": {
        "label": "深度研究",
        "desc": "检索本地知识库，按五步法逐层推演，出一份带来源页码的深度报告。",
        "steps": [
            ("kb", "确认知识库可检索", _step_kb_check),
            ("five_step", "五步法推演并成文", _step_deep_report),
        ],
    },
}


def list_workflows() -> list[dict]:
    """页面用：工作流清单与步骤名。"""
    return [
        {
            "key": key,
            "label": wf["label"],
            "desc": wf["desc"],
            "steps": [label for _, label, _ in wf["steps"]],
        }
        for key, wf in WORKFLOWS.items()
    ]


def run_workflow(
    settings: dict | None = None,
    name: str | None = None,
    ts_code: str | None = None,
    *,
    params: dict | None = None,
    log_sink: list[str] | None = None,
) -> dict:
    """跑一条工作流；返回各步结果与最终报告编号。"""
    cfg = settings or load_settings()
    key = (name or "").strip()
    wf = WORKFLOWS.get(key)
    if not wf:
        raise ValueError(f"未知工作流 {key}，可选 {'/'.join(WORKFLOWS)}")
    code = normalize_ts_code(ts_code or "")
    title = company_name(cfg, code)
    log = log_sink if log_sink is not None else []

    with run_record("workflow", key, ts_code=code, params=params, log_sink=log):
        ctx: dict = {}
        steps: dict = {}
        log.append(f"工作流「{wf['label']}」开始：{title}（{code}）")
        for step_key, label, fn in wf["steps"]:
            log.append(f"—— {label}")
            steps[step_key] = fn(cfg, code, title, ctx, log)
        report_id = next(
            (v["report_id"] for v in steps.values() if isinstance(v, dict) and v.get("report_id")),
            None,
        )
        log.append(f"工作流「{wf['label']}」结束，报告编号 {report_id or '—'}")
        return {
            "ok": True,
            "workflow": key,
            "label": wf["label"],
            "ts_code": code,
            "name": title,
            "report_id": report_id,
            "steps": steps,
        }


def _float(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) else out
