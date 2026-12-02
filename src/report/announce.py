# -*- coding: utf-8 -*-
"""公告解读报告：公告列表 -> 事件判定 -> 按重要性排序 -> 解读。"""
from __future__ import annotations

from src.analysis import text
from src.db.collect.announce import list_announcements
from src.db.connector import DbClient
from src.report import builder

REPORT_TYPE = "announce"

_IMPACT_ZH = {"positive": "利好", "negative": "利空", "neutral": "中性"}


def build(
    settings: dict,
    ts_code: str,
    name: str | None = None,
    *,
    limit: int = 25,
    with_llm: bool = True,
    workflow: str | None = None,
) -> dict:
    """生成公告解读报告（Markdown）。"""
    name = name or ts_code
    with DbClient(settings) as db:
        items = list_announcements(db, ts_code, limit=limit)
    if not items:
        raise RuntimeError(f"{name} 本地没有公告记录，请先在「采集」页采集公告")

    judged = text.analyze_announcements(settings, ts_code, name, items) if with_llm else []
    rows: list[dict] = []
    for idx, item in enumerate(items):
        label = judged[idx] if idx < len(judged) else {}
        rows.append({**item, **label})
    rows.sort(key=lambda r: (r.get("importance") or 0, r.get("ann_date") or ""), reverse=True)

    latest = max((r["ann_date"] for r in rows if r.get("ann_date")), default="")
    title = f"{name}（{ts_code}）公告解读 · 截至 {latest}"
    parts = [
        f"# {title}",
        "",
        f"生成时间：{builder.stamp()}　公告样本：最近 {len(rows)} 条",
        "",
        "## 一、关键公告",
        "",
        builder.md_table(
            ["公告日", "类型", "判定", "影响", "重要度", "要点"],
            [
                [
                    r.get("ann_date") or "—",
                    r.get("ann_type") or "—",
                    r.get("event_type") or "—",
                    _IMPACT_ZH.get(r.get("impact") or "neutral", "中性"),
                    str(r.get("importance") or "—"),
                    (r.get("point") or r.get("title") or "")[:60],
                ]
                for r in rows
            ],
        ),
        "",
    ]

    if with_llm:
        digest = text.summarize_announcements(settings, ts_code, name, rows)
        parts += ["## 二、解读", "", digest["summary"] or "（模型未给出解读）", ""]
        if digest["key_points"]:
            parts += ["关注点：", "", builder.bullet(digest["key_points"]), ""]

    parts += [
        "## 三、公告清单",
        "",
        builder.bullet([
            f"{r.get('ann_date')}　{r.get('title')}"
            for r in rows
        ]),
        "",
        "## 四、口径说明",
        "",
        builder.bullet([
            "公告标题取自巨潮资讯网披露列表，PDF 正文按期下载后进入知识库。",
            "事件判定由模型逐条给出，重要度 3 表示可能改变盈利预期或治理结构。",
            "判定结果只作为筛选线索，涉及金额与条款须回到公告原文核对。",
        ]),
        "",
    ]

    content = "\n".join(parts)
    report_id = builder.save_report(
        settings, ts_code, REPORT_TYPE, title, content, workflow=workflow, asof_date=latest or None
    )
    return {
        "report_id": report_id,
        "title": title,
        "content_md": content,
        "report_type": REPORT_TYPE,
        "asof_date": latest,
        "ts_code": ts_code,
        "name": name,
    }
