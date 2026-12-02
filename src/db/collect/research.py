# -*- coding: utf-8 -*-
"""
研报一致预期采集：AKShare -> trade_report_consensus。

源一：东财机构评级明细 stock_institute_recommend_detail（逐券商评级/目标价）。
源二：同花顺一致预期 stock_profit_forecast_ths（年度净利润预测均值，作为锚点行）。
唯一键 (ts_code, broker, report_date)，重复采集覆盖。
"""
from __future__ import annotations

from src.db.collect._util import to_date, to_num, to_text

_COLUMNS = [
    "ts_code", "broker", "report_date", "rating", "target_price",
    "profit_forecast", "source",
]


def _from_eastmoney(ts_code: str) -> list[tuple]:
    import akshare as ak

    df = ak.stock_institute_recommend_detail(symbol=ts_code.split(".")[0])
    if df is None or df.empty:
        return []
    rows = []
    for _, r in df.iterrows():
        broker = to_text(r.get("评级机构"))
        rd = to_date(r.get("评级日期"))
        if not broker or rd is None:
            continue
        rows.append((ts_code, broker, rd, to_text(r.get("最新评级")),
                     to_num(r.get("目标价")), None, "eastmoney"))
    return rows


def _from_ths(ts_code: str) -> list[tuple]:
    import akshare as ak

    df = ak.stock_profit_forecast_ths(symbol=ts_code.split(".")[0], indicator="预测年报净利润")
    if df is None or df.empty:
        return []
    rows = []
    for _, r in df.iterrows():
        year = to_text(r.get("年度"))
        if not (year and year.isdigit()):
            continue
        # 同花顺一致预期无具体发布日，用年末日期占位，broker 标记为一致预期锚点
        rows.append((ts_code, "同花顺一致预期", to_date(f"{year}1231"), None, None,
                     to_num(r.get("均值")), "ths"))
    return rows


def collect_consensus(client, ts_code: str) -> int:
    """采集单只标的研报评级与盈利预测，返回写入行数。"""
    rows = _from_eastmoney(ts_code) + _from_ths(ts_code)
    return client.upsert_many("trade_report_consensus", _COLUMNS, rows)
