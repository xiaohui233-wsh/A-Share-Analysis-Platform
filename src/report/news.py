# -*- coding: utf-8 -*-
"""舆情报告：本地新闻表 -> 情绪分布 -> 重要事件 -> 综述。"""
from __future__ import annotations

from datetime import datetime, timedelta

from src.analysis import text
from src.intel.news_brief import latest_news, sentiment_zh
from src.report import builder

REPORT_TYPE = "news"

# 库内情绪标签 -> 页面与统计用中文
_SENT_KEYS = ("正面", "负面", "中性")


def _within_days(published_at: str | None, days: int) -> bool:
    if not published_at:
        return False
    try:
        dt = datetime.strptime(str(published_at)[:10], "%Y-%m-%d")
    except ValueError:
        return False
    return dt >= datetime.now() - timedelta(days=int(days))


def build(
    settings: dict,
    ts_code: str,
    name: str | None = None,
    *,
    days: int = 14,
    limit: int = 60,
    with_llm: bool = True,
    workflow: str | None = None,
) -> dict:
    """生成舆情报告（Markdown）。"""
    name = name or ts_code
    items = latest_news(ts_code, limit=limit)
    items = [it for it in items if _within_days(it.get("published_at"), days)]
    if not items:
        raise RuntimeError(f"{name} 近 {days} 天没有新闻记录，请先在「采集」页采集新闻")

    counts = {key: 0 for key in _SENT_KEYS}
    for it in items:
        label = sentiment_zh(it.get("sentiment"))
        counts[label] = counts.get(label, 0) + 1
    important = [it for it in items if int(it.get("is_important") or 0)]
    today = datetime.now().strftime("%Y-%m-%d")
    title = f"{name}（{ts_code}）舆情报告 · 近 {days} 天"

    parts = [
        f"# {title}",
        "",
        f"生成时间：{builder.stamp()}　样本：{len(items)} 条（其中重要 {len(important)} 条）",
        "",
        "## 一、情绪分布",
        "",
        builder.md_table(
            ["情绪", "条数", "占比"],
            [
                [k, str(v), f"{v / len(items) * 100:.0f}%"]
                for k, v in counts.items()
            ],
        ),
        "",
        "## 二、重要事件",
        "",
    ]
    if important:
        parts += [
            builder.md_table(
                ["时间", "标题", "情绪", "类别"],
                [
                    [
                        str(it.get("published_at") or "")[:16],
                        (it.get("title") or "")[:50],
                        sentiment_zh(it.get("sentiment")),
                        it.get("event_category") or "—",
                    ]
                    for it in important[:15]
                ],
            ),
            "",
        ]
    else:
        parts += ["近窗内没有命中重要事件。", ""]

    if with_llm:
        digest = text.summarize_news(settings, ts_code, name, items)
        parts += ["## 三、综述", "", digest["summary"] or "（模型未给出综述）", ""]
        if digest["key_risks"]:
            parts += ["风险点：", "", builder.bullet(digest["key_risks"]), ""]
        if digest["focus"]:
            parts += [f"接下来最该盯：{digest['focus']}", ""]

    parts += [
        "## 四、资讯清单",
        "",
        builder.bullet([
            f"{str(it.get('published_at') or '')[:16]}　{it.get('title')}"
            for it in items[:30]
        ]),
        "",
        "## 五、口径说明",
        "",
        builder.bullet([
            "新闻来自东方财富个股资讯接口，入库时由模型逐条标注情绪、重要性与事件类别。",
            "情绪标签是模型判断，不等同于事实；重要事件须回到原文核实。",
            f"统计窗口为最近 {days} 天，未做去重合并同一事件的多篇报道。",
        ]),
        "",
    ]

    content = "\n".join(parts)
    report_id = builder.save_report(
        settings, ts_code, REPORT_TYPE, title, content, workflow=workflow, asof_date=today
    )
    return {
        "report_id": report_id,
        "title": title,
        "content_md": content,
        "report_type": REPORT_TYPE,
        "asof_date": today,
        "ts_code": ts_code,
        "name": name,
    }
