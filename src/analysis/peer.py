# -*- coding: utf-8 -*-
"""
同业对比：申万一级行业内横截面分位与中位数。

行业取自 trade_sw_member（is_new=1），财务一律用 ann_date 已公告的最新一期，
同一行业对齐到同一报告期；银行、非银等金融口径跳过毛利率与负债率门槛。
"""
from __future__ import annotations

from statistics import mean, median

import pandas as pd

from src.analysis.indicators import SKIP_MARGIN_INDUSTRIES
from src.db.connector import DbClient

# (字段, 中文名, 单位, 是否越大越好, 是否金融口径跳过)
METRICS = (
    ("roe", "ROE", "%", True, False),
    ("grossprofit_margin", "销售毛利率", "%", True, True),
    ("netprofit_margin", "销售净利率", "%", True, False),
    ("debt_to_assets", "资产负债率", "%", False, True),
    ("netprofit_yoy", "净利润同比", "%", True, False),
    ("or_yoy", "营收同比", "%", True, False),
    ("pe_ttm", "PE(TTM)", "倍", False, False),
    ("pb", "PB", "倍", False, False),
)

_LATEST_FINA_SQL = """
SELECT f.ts_code, f.end_date, f.roe, f.grossprofit_margin, f.netprofit_margin,
       f.debt_to_assets, f.netprofit_yoy, f.or_yoy
FROM trade_stock_fina_indicator f
INNER JOIN (
  SELECT ts_code, MAX(end_date) AS end_date
  FROM trade_stock_fina_indicator
  WHERE ann_date <= CURDATE()
  GROUP BY ts_code
) e ON f.ts_code = e.ts_code AND f.end_date = e.end_date
INNER JOIN (
  SELECT ts_code, end_date, MAX(ann_date) AS ann_date
  FROM trade_stock_fina_indicator
  WHERE ann_date <= CURDATE()
  GROUP BY ts_code, end_date
) a ON f.ts_code = a.ts_code AND f.end_date = a.end_date AND f.ann_date = a.ann_date
INNER JOIN trade_sw_member sw ON sw.ts_code = f.ts_code AND sw.is_new = 1
WHERE sw.l1_name = %s
"""


def industry_of(settings: dict, ts_code: str) -> str | None:
    with DbClient(settings) as db:
        row = db.query_one(
            "SELECT l1_name FROM trade_sw_member WHERE ts_code = %s AND is_new = 1 "
            "ORDER BY in_date DESC LIMIT 1",
            (ts_code,),
        )
    return (row or {}).get("l1_name")


def _num(value) -> float | None:
    if value is None:
        return None
    val = float(value)
    if val != val:
        return None
    return val


def _valuation(settings: dict, codes: list[str]) -> dict[str, dict]:
    """最新交易日的 PE/PB。"""
    if not codes:
        return {}
    marks = ", ".join(["%s"] * len(codes))
    sql = (
        "SELECT b.ts_code, b.pe_ttm, b.pb FROM trade_stock_daily_basic b "
        "INNER JOIN (SELECT ts_code, MAX(trade_date) AS d FROM trade_stock_daily_basic "
        f"WHERE ts_code IN ({marks}) GROUP BY ts_code) m "
        "ON m.ts_code = b.ts_code AND m.d = b.trade_date"
    )
    with DbClient(settings) as db:
        rows = db.query(sql, codes)
    return {r["ts_code"]: r for r in rows}


def _names(settings: dict, codes: list[str]) -> dict[str, str]:
    if not codes:
        return {}
    marks = ", ".join(["%s"] * len(codes))
    with DbClient(settings) as db:
        rows = db.query(
            f"SELECT ts_code, name FROM trade_stock_basic WHERE ts_code IN ({marks})", codes
        )
    return {r["ts_code"]: r["name"] for r in rows}


def peer_compare(settings: dict, ts_code: str, max_peer: int = 8) -> dict:
    """
    同业对比：目标公司各项指标在行业内的分位，按综合分取前 max_peer 家列出。

    返回 {"ok", "industry", "end_date", "metrics": [...], "peers": [...]}。
    """
    industry = industry_of(settings, ts_code)
    if not industry:
        return {"ok": False, "message": "库内没有该公司的申万行业归属，请先勾选「基础信息」采集"}

    with DbClient(settings) as db:
        rows = db.query(_LATEST_FINA_SQL, (industry,))
    if not rows:
        return {"ok": False, "message": f"{industry} 行业暂无已公告财务数据，请先采集财务"}

    frame = pd.DataFrame(rows)
    frame["end_date"] = pd.to_datetime(frame["end_date"])
    latest_end = frame["end_date"].max()
    cross = frame[frame["end_date"] == latest_end].copy()
    own = frame[frame["ts_code"] == ts_code]
    if own.empty:
        own = cross[cross["ts_code"] == ts_code]
    if own.empty:
        return {"ok": False, "message": f"{industry} 行业最新报告期 {latest_end.date()} 里没有该公司"}
    target_row = own.sort_values("end_date").iloc[-1]
    if target_row["ts_code"] not in set(cross["ts_code"]):
        cross = pd.concat([cross, target_row.to_frame().T], ignore_index=True)

    codes = cross["ts_code"].tolist()
    vals_raw = _valuation(settings, codes)
    names = _names(settings, codes)
    cross["pe_ttm"] = [(_num(vals_raw.get(c, {}).get("pe_ttm"))) for c in codes]
    cross["pb"] = [(_num(vals_raw.get(c, {}).get("pb"))) for c in codes]

    skip_margin = industry in SKIP_MARGIN_INDUSTRIES
    metrics: list[dict] = []
    for key, label, unit, higher_better, skip_fin in METRICS:
        if key not in cross.columns:
            continue
        if skip_fin and skip_margin:
            continue
        series = pd.to_numeric(cross[key], errors="coerce").dropna()
        if series.empty:
            continue
        value = _num(target_row.get(key))
        values = [float(v) for v in series.tolist()]
        pct = None
        if value is not None and len(values) > 1:
            pct = sum(1 for v in values if v < value) / (len(values) - 1)
            pct = round(min(max(pct, 0.0), 1.0), 4)
        metrics.append({
            "key": key,
            "label": label,
            "unit": unit,
            "value": value,
            "median": round(median(values), 4),
            "avg": round(mean(values), 4),
            "pct": pct,
            "higher_better": higher_better,
            "n": len(values),
        })

    peer_rows = []
    for _, row in cross.iterrows():
        peer_rows.append({
            "ts_code": row["ts_code"],
            "name": names.get(row["ts_code"], row["ts_code"]),
            "roe": _num(row.get("roe")),
            "netprofit_yoy": _num(row.get("netprofit_yoy")),
            "grossprofit_margin": _num(row.get("grossprofit_margin")),
            "debt_to_assets": _num(row.get("debt_to_assets")),
            "pe_ttm": _num(row.get("pe_ttm")),
            "pb": _num(row.get("pb")),
            "is_target": bool(row["ts_code"] == ts_code),
        })
    peer_rows.sort(key=lambda r: (r["is_target"], -(r["roe"] or -1e9)))
    return {
        "ok": True,
        "ts_code": ts_code,
        "name": names.get(ts_code, ts_code),
        "industry": industry,
        "end_date": latest_end.date().isoformat(),
        "metric_count": len(metrics),
        "metrics": metrics,
        "peers": peer_rows[: max(1, int(max_peer))],
        "peer_total": len(peer_rows),
    }
