# -*- coding: utf-8 -*-
"""
网页检索取证：调用 provider 登记的独立 Search 接口。

DeepSeek 的 /v1/tools/search 由其自研搜索引擎提供，与对话共用同一把 key：
请求 {query, count}，响应 {"results": [{title, url, date, site_name, authority,
rerank_score, summary, snippet, content}]}。按成功请求次数计费，空结果与失败不计费；
限流按账号粒度计数，超限返回 HTTP 429，故逐事件检索之间由调用方留 sleep 间隔。

provider 未登记 search_api_path 时显式报错（例如百炼的联网搜索是 chat 的
enable_search 参数，不是独立检索接口）——不静默返回空结果，否则催化剂取证
会悄悄退化成日程推演，而调用方毫不知情。
"""
from __future__ import annotations

import time

import requests

from src.db.config import llm_config

QUERY_MAX_CHARS = 128          # 接口的 query 长度硬上限
HTTP_TIMEOUT = 30
_RETRY_STATUS = {408, 429, 502, 503, 504}   # 限流与网关类可重试，其余 4xx 直接抛


def web_search(query: str, settings: dict, count: int | None = None) -> list[dict]:
    """检索网页并返回原始结果列表；无命中返回空列表。"""
    cfg = llm_config(settings)
    path = cfg["search_api_path"]
    if not path:
        raise RuntimeError(
            f"provider '{cfg['provider']}' 未提供独立检索接口，无法取证："
            f"需要检索链路请把 settings.yaml::llm.provider 切回 deepseek，"
            f"或为该 provider 适配 chat 的 enable_search 参数"
        )
    if len(query) > QUERY_MAX_CHARS:
        raise ValueError(f"检索词超过接口上限 {QUERY_MAX_CHARS} 字：{query[:40]}...")
    url = cfg["base_url"].rstrip("/") + path
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    payload = {"query": query, "count": int(count or cfg["search"].get("count", 3))}

    last_err: Exception | None = None
    for _ in range(cfg["max_retries"] + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=HTTP_TIMEOUT)
        except requests.RequestException as exc:      # 连接/超时等网络层异常
            last_err = exc
            time.sleep(1.0)
            continue
        if resp.status_code in _RETRY_STATUS:
            last_err = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:120]}")
            time.sleep(1.0)
            continue
        resp.raise_for_status()                       # 鉴权/参数类错误不重试
        return resp.json().get("results") or []
    raise RuntimeError(f"网页检索失败（{cfg['provider']}）: {last_err}")


def evidence_items(results: list[dict], settings: dict) -> list[dict]:
    """按权威度门槛筛除低质结果，摘要裁到预算长度，返回可直接送进提示词的精简条目。"""
    scfg = llm_config(settings)["search"]
    min_authority = int(scfg.get("min_authority", 0))
    max_chars = int(scfg.get("max_summary_chars", 160))
    items = []
    for r in results:
        if int(r.get("authority") or 0) < min_authority:
            continue
        summary = (r.get("summary") or r.get("snippet") or "").strip()
        items.append({
            "title": (r.get("title") or "").strip(),
            "url": r.get("url") or "",
            "date": r.get("date") or "",
            "site": r.get("site_name") or "",
            "authority": int(r.get("authority") or 0),
            "summary": summary[:max_chars],
        })
    return items
