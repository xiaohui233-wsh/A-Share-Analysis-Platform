# -*- coding: utf-8 -*-
"""
公告日对齐：财务截面取数的统一入口。

同一报告期不同公司公告日不同，用报告期期末对齐会把还没公告的数字提前用上，
因此分析层与同业对比一律先用这里裁到「asof 之前已公告」再取最新一期。
"""
from __future__ import annotations

import pandas as pd


def to_dates(df: pd.DataFrame, cols: tuple[str, ...] = ("ann_date", "end_date")) -> pd.DataFrame:
    """YYYYMMDD 字符串/日期 -> Timestamp，便于比较与窗口裁剪。"""
    if df.empty:
        return df
    out = df.copy()
    for col in cols:
        if col in out.columns:
            out[col] = pd.to_datetime(
                out[col].astype(str).str.replace("-", "").str[:8], format="%Y%m%d", errors="coerce"
            )
    return out


def dedup_latest(df: pd.DataFrame) -> pd.DataFrame:
    """同一股票同一报告期保留最晚公告（财报更正后的口径）。"""
    if df.empty:
        return df
    return (
        df.sort_values(["ts_code", "end_date", "ann_date"])
        .drop_duplicates(["ts_code", "end_date"], keep="last")
    )


def slice_reports(
    df: pd.DataFrame, codes: list[str], asof: pd.Timestamp, annual: bool = False
) -> pd.DataFrame:
    """裁到 asof 已公告、指定股票池，并可只留年报。"""
    if df.empty:
        return df
    sub = df[df["ts_code"].isin(codes) & (df["ann_date"] <= asof)]
    if sub.empty:
        return sub
    if annual:
        sub = sub[sub["end_date"].dt.month == 12]
    return dedup_latest(sub)


def latest_report(df: pd.DataFrame, asof: pd.Timestamp) -> pd.DataFrame:
    """每只股票最新一期已公告报告，索引为 ts_code。"""
    if df.empty:
        return df
    sub = df[df["ann_date"] <= asof]
    if sub.empty:
        return sub
    return (
        dedup_latest(sub)
        .sort_values(["ts_code", "end_date"])
        .groupby("ts_code", as_index=False)
        .tail(1)
        .set_index("ts_code")
    )


def annual_reports(df: pd.DataFrame, asof: pd.Timestamp, years: int) -> pd.DataFrame:
    """最近 years 期年报（已公告），按股票分组升序。"""
    if df.empty:
        return df
    sub = df[(df["ann_date"] <= asof) & (df["end_date"].dt.month == 12)]
    sub = dedup_latest(sub)
    return sub.sort_values(["ts_code", "end_date"]).groupby("ts_code", as_index=False).tail(years)
