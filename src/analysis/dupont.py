# -*- coding: utf-8 -*-
"""
杜邦分解：三因子与五因子。

ROE = 净利率 × 总资产周转率 × 权益乘数；
五因子再拆成 税负 × 利息负担 × 营业利润率 × 资产周转率 × 权益乘数。
分子分母统一取 TTM 流量与期初期末平均存量，避免季节性把结论带偏。
"""
from __future__ import annotations

import pandas as pd

from src.analysis import indicators


def _avg(series: pd.Series, idx: int, span: int = 4) -> float | None:
    """期初期末平均：取当前期与 span 个报告期之前的存量。"""
    if idx < span or idx >= len(series):
        return None
    cur, prev = series.iloc[idx], series.iloc[idx - span]
    if pd.isna(cur) or pd.isna(prev):
        return None
    return (float(cur) + float(prev)) / 2


def decompose(
    settings: dict, ts_code: str, periods: int = 8, asof: pd.Timestamp | None = None
) -> list[dict]:
    """按报告期给出杜邦三因子与五因子，最新期在前。"""
    df = indicators.build_quarters(settings, ts_code, periods=periods + 4, asof=asof)
    if df.empty:
        return []
    rows: list[dict] = []
    for i in range(len(df)):
        row = df.iloc[i]
        revenue = row.get("ttm_sq_revenue")
        n_income = row.get("ttm_sq_n_income")
        attr = row.get("ttm_sq_n_income_attr_p")
        op = row.get("ttm_sq_operate_profit")
        pretax = row.get("ttm_sq_total_profit")
        if pd.isna(revenue) or not revenue:
            continue
        assets_avg = _avg(df["total_assets"], i)
        equity_avg = _avg(df["total_hldr_eqy_exc_min_int"], i)
        if assets_avg is None or equity_avg in (None, 0):
            continue
        net_margin = float(attr) / float(revenue) if pd.notna(attr) else None
        turnover = float(revenue) / assets_avg
        leverage = assets_avg / equity_avg
        roe = net_margin * turnover * leverage if net_margin is not None else None
        item = {
            "end_date": row["end_date"].date().isoformat(),
            "net_margin": net_margin,
            "asset_turnover": turnover,
            "equity_multiplier": leverage,
            "roe": roe,
        }
        if pd.notna(pretax) and pretax and pd.notna(n_income):
            item["tax_burden"] = float(n_income) / float(pretax)
            item["interest_burden"] = float(pretax) / float(op) if pd.notna(op) and op else None
            item["op_margin"] = float(op) / float(revenue) if pd.notna(op) else None
        rows.append(item)
    rows.sort(key=lambda r: r["end_date"], reverse=True)
    return rows[:periods]


def summary(factors: list[dict]) -> dict:
    """把最新一期的因子变化翻译成一句可读结论。"""
    if len(factors) < 2:
        return {"text": "报告期不足，暂不做变化归因", "dominant": ""}
    cur, prev = factors[0], factors[1]
    if cur.get("roe") is None or prev.get("roe") is None:
        return {"text": "ROE 缺数据，暂不做变化归因", "dominant": ""}
    parts = []
    for key, label in (
        ("net_margin", "净利率"),
        ("asset_turnover", "资产周转率"),
        ("equity_multiplier", "权益乘数"),
    ):
        a, b = cur.get(key), prev.get(key)
        if a is None or b is None or not b:
            continue
        parts.append((label, a / b - 1))
    if not parts:
        return {"text": "因子缺数据，暂不做变化归因", "dominant": ""}
    label, chg = max(parts, key=lambda p: abs(p[1]))
    direction = "抬升" if chg >= 0 else "拖累"
    text = (
        f"ROE 由 {prev['roe']:.2%} 变为 {cur['roe']:.2%}，"
        f"主要由{label}{direction}（{chg:+.1%}）驱动"
    )
    return {"text": text, "dominant": label}
