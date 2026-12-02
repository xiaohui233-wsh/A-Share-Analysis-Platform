# -*- coding: utf-8 -*-
"""
个股新闻采集 + LLM 情感标注（当前 provider=deepseek）：AKShare stock_news_em -> trade_stock_news。

新闻情感：标题批量交给模型判定方向/强度/是否重大。
去重靠唯一键 (ts_code, title)，重复采集覆盖情感标注而不新增行。
"""
from __future__ import annotations

from src.db.collect._util import to_text
from src.db.config import llm_config
from src.llm import prompts
from src.llm.client import ask_json


def _fetch(ts_code: str):
    import akshare as ak

    code_num = ts_code.split(".")[0]
    df = ak.stock_news_em(symbol=code_num)
    if df is None or df.empty:
        return []
    items = []
    for _, r in df.iterrows():
        title = to_text(r.get("新闻标题"))
        if not title:
            continue
        items.append({
            "title": title,
            "content": (to_text(r.get("新闻内容")) or "")[:2000],
            "published_at": to_text(r.get("发布时间")),
            "source": to_text(r.get("文章来源")) or "eastmoney",
            "url": to_text(r.get("新闻链接")),
        })
    return items


def _label(client, settings, ts_code: str, name: str, titles: list[str]) -> list[dict]:
    """调用当前 provider 批量标注，返回与 titles 等长、按 index 对齐的结果列表。"""
    numbered = [{"index": i, "title": t} for i, t in enumerate(titles)]
    prompt = prompts.get("news", "sentiment").format(
        ts_code=ts_code, name=name, items_json=prompts.dump(numbered)
    )
    system = prompts.get("news", "system")
    data = ask_json(client, settings, prompt, system=system)
    model_name = llm_config(settings)["model"]
    labeled = [{"sentiment": "neutral", "sentiment_score": 0.0,
                "is_important": 0, "event_category": "其他", "ai_model": model_name}
               for _ in titles]
    for item in data.get("items", []):
        idx = int(item.get("index", -1))
        if 0 <= idx < len(labeled):
            labeled[idx] = {
                "sentiment": item.get("sentiment", "neutral"),
                "sentiment_score": item.get("sentiment_score", 0.0),
                "is_important": 1 if item.get("is_important") else 0,
                "event_category": item.get("event_category", "其他"),
                "ai_model": model_name,
            }
    return labeled


def collect_news(client, llm_client, settings, ts_code: str, name: str) -> int:
    """采集单只标的新闻并写入，返回写入行数。"""
    items = _fetch(ts_code)
    if not items:
        return 0
    labels = _label(llm_client, settings, ts_code, name, [it["title"] for it in items])
    columns = [
        "ts_code", "news_type", "title", "content", "sentiment", "sentiment_score",
        "is_important", "event_category", "ai_model", "source", "source_url", "published_at",
    ]
    rows = []
    for it, lab in zip(items, labels):
        rows.append((
            ts_code, "news", it["title"], it["content"],
            lab["sentiment"], lab["sentiment_score"], lab["is_important"],
            lab["event_category"], lab["ai_model"],
            it["source"], it["url"], it["published_at"],
        ))
    return client.upsert_many("trade_stock_news", columns, rows)
