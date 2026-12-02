# -*- coding: utf-8 -*-
"""
报告图表：用已算好的确定性数值画 PNG，图片路径写进 content_md。

网页渲染 Markdown 图片、Word/PDF 导出解析同一图片路径，三端展示同一张图。
图表只负责呈现数值，不重新取数、不做预测。
"""
from __future__ import annotations

import math
from datetime import datetime
from uuid import uuid4

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager
from pathlib import Path

from src.paths import CHART_DIR

# 金额统一由元转亿元
YI = 1e8


def _setup_font(font_path: str) -> None:
    """图表用字体与 PDF 导出保持一致，缺字体直接报错。"""
    path = Path(font_path)
    if not path.is_file():
        raise RuntimeError(f"报告中文字体不存在: {font_path}，请修改 report.pdf_font")
    font_manager.fontManager.addfont(str(path))
    name = font_manager.FontProperties(fname=str(path)).get_name()
    plt.rcParams["font.family"] = name
    plt.rcParams["axes.unicode_minus"] = False


def _save(fig, ts_code: str, report_type: str, label: str) -> str:
    """落盘并返回网页与导出共用的图片路径。"""
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    name = (
        f"{ts_code}_{report_type}_{label}_{datetime.now():%Y%m%d%H%M%S}_"
        f"{uuid4().hex[:6]}.png"
    )
    fig.savefig(CHART_DIR / name, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return f"/charts/{name}"


def _frame(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values("end_date").tail(8).copy()


def _labels(df: pd.DataFrame) -> list[str]:
    return [
        f"{r.end_date.year}Q{(r.end_date.month - 1) // 3 + 1}"
        for r in df.itertuples()
    ]


def _yi(df: pd.DataFrame, col: str) -> list[float]:
    if col not in df.columns:
        return [math.nan] * len(df)
    return [
        float(v) / YI if pd.notna(v) else math.nan
        for v in df[col]
    ]


def _ends(values: list[float]) -> tuple[float | None, float | None]:
    valid = [v for v in values if not math.isnan(v)]
    if not valid:
        return None, None
    return valid[0], valid[-1]


def _bar_compare(
    labels: list[str], left: list[float], right: list[float],
    left_name: str, right_name: str, title: str,
) -> None:
    """两组单季金额对照图，单位亿元。"""
    fig, ax = plt.subplots(figsize=(9, 4.2))
    x = list(range(len(labels)))
    ax.bar([i - 0.2 for i in x], left, width=0.4, label=left_name, color="#4C78A8")
    ax.bar([i + 0.2 for i in x], right, width=0.4, label=right_name, color="#F58518")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("亿元")
    ax.set_title(title)
    ax.axhline(0, color="#888888", linewidth=0.8)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()


def financial_charts(
    settings: dict, ts_code: str, quarters: pd.DataFrame,
    quality: dict, comp: dict,
) -> list[dict]:
    """生成财务报告图表，返回按正文顺序排列的 {title, url, caption}。"""
    font_path = str((settings.get("report") or {}).get("pdf_font") or "")
    _setup_font(font_path)
    charts: list[dict] = []
    df = _frame(quarters)

    if not df.empty:
        labels = _labels(df)
        revenue = _yi(df, "sq_revenue")
        profit = _yi(df, "sq_n_income_attr_p")
        if not all(math.isnan(v) for v in revenue + profit):
            _bar_compare(labels, revenue, profit, "单季营收", "单季归母净利润", "单季营收与归母净利润趋势")
            r0, r1 = _ends(revenue)
            p0, p1 = _ends(profit)
            caption = (
                f"最近 {len(df)} 个报告期，单季营收由 {builder_value(r0)} 亿元变为 {builder_value(r1)} 亿元，"
                f"归母净利润由 {builder_value(p0)} 亿元变为 {builder_value(p1)} 亿元。"
            )
            charts.append({
                "title": "单季营收与归母净利润趋势",
                "url": _save(plt.gcf(), ts_code, "financial", "trend"),
                "caption": caption,
            })

        cash = _yi(df, "sq_n_cashflow_act")
        if not all(math.isnan(v) for v in profit + cash):
            _bar_compare(labels, profit, cash, "单季归母净利润", "单季经营现金流", "单季利润与经营现金流对照")
            cover = quality.get("ocf_to_profit")
            cover_text = f"，TTM 现金流覆盖净利润 {cover:.2f} 倍" if cover is not None else ""
            charts.append({
                "title": "单季利润与经营现金流对照",
                "url": _save(plt.gcf(), ts_code, "financial", "cashflow"),
                "caption": f"最近 {len(df)} 个报告期归母净利润与经营现金流的逐季对照{cover_text}。",
            })

    metrics = [m for m in (comp.get("metrics") or []) if m.get("pct") is not None][:6]
    if comp.get("ok") and metrics:
        show = list(reversed(metrics))
        fig, ax = plt.subplots(figsize=(8.5, 4))
        names = [m["label"] for m in show]
        values = [m["pct"] * 100 for m in show]
        ax.barh(names, values, color="#55A868", height=0.55)
        ax.axvline(50, color="#888888", linestyle="--", linewidth=1)
        ax.set_xlim(0, 100)
        ax.set_xlabel("行业内分位（%）")
        ax.set_title(f"{comp.get('industry') or '同业'}关键指标分位")
        ax.grid(axis="x", alpha=0.25)
        for i, value in enumerate(values):
            ax.text(value + 1.5, i, f"{value:.0f}%", va="center", fontsize=9)
        fig.tight_layout()
        top = metrics[0]
        charts.append({
            "title": "同业关键指标分位",
            "url": _save(fig, ts_code, "financial", "peer"),
            "caption": (
                f"本公司{top['label']}位于行业 {top['pct'] * 100:.0f}% 分位，"
                f"同业样本 {comp.get('peer_total') or '—'} 家。"
            ),
        })

    return charts


def builder_value(value: float | None) -> str:
    """图表说明里的金额文本，保留两位小数。"""
    if value is None or math.isnan(value):
        return "—"
    return f"{value:,.2f}"
