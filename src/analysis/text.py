# -*- coding: utf-8 -*-
"""
文本信息分析：公告事件抽取与舆情感知。

只做「结构化判定 + 汇总」，不生成自由散文；散文部分在 src/report 里装配，
这样同一份判定结果既能进报告，也能被 agent 的工具复用。
"""
from __future__ import annotations

from src.llm import prompts
from src.llm.client import ask_json, get_client


def analyze_announcements(
    settings: dict, ts_code: str, name: str, items: list[dict]
) -> list[dict]:
    """逐条判定公告性质；返回与输入等长、按 index 对齐的结果。"""
    if not items:
        return []
    numbered = [{"index": i, "title": it["title"]} for i, it in enumerate(items)]
    prompt = prompts.get("announce", "events").format(
        ts_code=ts_code, name=name, items_json=prompts.dump(numbered)
    )
    data = ask_json(get_client(settings), settings, prompt, system=prompts.get("announce", "system"))
    rows = [
        {"event_type": "其他", "impact": "neutral", "importance": 1, "point": ""}
        for _ in items
    ]
    for item in data.get("items", []):
        idx = int(item.get("index", -1))
        if 0 <= idx < len(rows):
            rows[idx] = {
                "event_type": item.get("event_type", "其他"),
                "impact": item.get("impact", "neutral"),
                "importance": int(item.get("importance") or 1),
                "point": (item.get("point") or "").strip(),
            }
    return rows


def summarize_news(
    settings: dict, ts_code: str, name: str, items: list[dict]
) -> dict:
    """舆情综述：整体倾向、主要事件、风险点。"""
    if not items:
        return {"summary": "本地暂无该公司的新闻记录", "key_risks": [], "focus": ""}
    payload = [
        {
            "title": it.get("title"),
            "date": str(it.get("published_at") or ""),
            "sentiment": it.get("sentiment"),
            "score": it.get("sentiment_score"),
            "important": it.get("is_important"),
            "category": it.get("event_category"),
        }
        for it in items
    ]
    prompt = prompts.get("report", "news").format(
        ts_code=ts_code, name=name, data_json=prompts.dump(payload)
    )
    data = ask_json(get_client(settings), settings, prompt, system=prompts.get("report", "system"))
    return {
        "summary": (data.get("summary") or "").strip(),
        "key_risks": [str(x) for x in (data.get("key_risks") or [])],
        "focus": (data.get("focus") or "").strip(),
    }


def summarize_announcements(
    settings: dict, ts_code: str, name: str, judged: list[dict]
) -> dict:
    """公告解读：把逐条判定结果汇总成一段话。"""
    if not judged:
        return {"summary": "本地暂无该公司的公告记录", "key_points": []}
    payload = [
        {
            "date": j.get("ann_date"),
            "title": j.get("title"),
            "type": j.get("event_type"),
            "impact": j.get("impact"),
            "importance": j.get("importance"),
            "point": j.get("point"),
        }
        for j in judged
    ]
    prompt = prompts.get("report", "announce").format(
        ts_code=ts_code, name=name, data_json=prompts.dump(payload)
    )
    data = ask_json(get_client(settings), settings, prompt, system=prompts.get("report", "system"))
    return {
        "summary": (data.get("summary") or "").strip(),
        "key_points": [str(x) for x in (data.get("key_points") or [])],
    }
