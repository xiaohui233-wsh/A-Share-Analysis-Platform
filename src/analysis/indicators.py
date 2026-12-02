# -*- coding: utf-8 -*-
"""
公司财务指标：累计数还原单季、同比环比、TTM 与现金流质量。

Tushare 的利润表/现金流量表是「年初至今累计」，直接做同比环比会把口径混在一起，
所以先按报告期还原单季，再做同比（对齐去年同一报告期）与环比（对齐上一季）。
对齐一律用 ann_date 裁到「已公告」，不用报告期期末，避免未来函数。
"""
from __future__ import annotations

import pandas as pd

from src.db.connector import DbClient
from src.factors import compute

# 流量项：累计数需要还原单季
FLOW_FIELDS = (
    "total_revenue", "revenue", "operate_profit", "total_profit",
    "n_income", "n_income_attr_p",
)
# 存量项：期末余额，不需要还原
BALANCE_FIELDS = (
    "total_assets", "total_liab", "total_hldr_eqy_exc_min_int",
    "total_cur_assets", "total_cur_liab", "money_cap",
    "accounts_receiv", "inventories", "goodwill", "st_borr", "lt_borr",
)
CASH_FLOW_FIELDS = ("n_cashflow_act",)

# 金融类公司没有销售毛利率/存货周转，同业对比时跳过这两类门槛
SKIP_MARGIN_INDUSTRIES = ("银行", "非银金融", "综合", "房地产")

_TABLES = {
    "income": "trade_stock_income",
    "balancesheet": "trade_stock_balancesheet",
    "cashflow": "trade_stock_cashflow",
    "fina": "trade_stock_fina_indicator",
    "dividend": "trade_stock_dividend",
}


def _load(db: DbClient, key: str, ts_code: str, asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """按公司读一张财务表，裁到已公告并去重（同一报告期只留最晚公告）。"""
    table = _TABLES[key]
    if not db.table_exists(table):
        return pd.DataFrame()
    rows = db.query(
        f"SELECT * FROM `{table}` WHERE ts_code = %s ORDER BY end_date, ann_date", (ts_code,)
    )
    if not rows:
        return pd.DataFrame()
    df = compute.to_dates(pd.DataFrame(rows))
    if "ann_date" in df.columns and asof is not None:
        df = df[df["ann_date"] <= asof]
    return compute.dedup_latest(df)


def load_finance(
    settings: dict, ts_code: str, asof: pd.Timestamp | None = None
) -> dict[str, pd.DataFrame]:
    """四张财务表加分红，一次取齐供指标、杜邦、报告使用。"""
    with DbClient(settings) as db:
        return {key: _load(db, key, ts_code, asof) for key in _TABLES}


def _shift_quarter(date: pd.Timestamp, n: int) -> pd.Timestamp:
    """往前推 n 个报告期；按报告期末（3/6/9/12 月末）对齐，不用月份偏移。"""
    quarters_per_year = 4
    year = date.year - (n // quarters_per_year)
    quarter = ((date.month - 1) // 3 + 1) - (n % quarters_per_year)
    while quarter <= 0:
        quarter += quarters_per_year
        year -= 1
    return pd.Timestamp(year=year, month=quarter * 3, day=1) + pd.offsets.MonthEnd(0)


def single_quarter(df: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
    """累计数折单季：同一会计年度内减去上一期累计，一季度即为当期。"""
    if df.empty:
        return df
    out = df.sort_values("end_date").copy()
    same_year = out["end_date"].dt.year.eq(out["end_date"].dt.year.shift(1))
    for col in cols:
        if col not in out.columns:
            continue
        cum = pd.to_numeric(out[col], errors="coerce")
        out[f"sq_{col}"] = cum.where(~same_year, cum - cum.shift(1))
    return out


def _add_growth(df: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
    """同比按去年同一报告期、环比按上一季对齐后算增长率。"""
    out = df.copy()
    for col in cols:
        if col not in out.columns:
            continue
        values = dict(zip(out["end_date"], out[col]))
        for n, tag in ((4, "yoy"), (1, "qoq")):
            base = pd.Series(
                [values.get(_shift_quarter(d, n)) for d in out["end_date"]],
                index=out.index,
                dtype="float64",
            )
            out[f"{col}_{tag}"] = (out[col] / base - 1).where(base.notna() & (base != 0))
    return out


def _add_ttm(df: pd.DataFrame, cols: tuple[str, ...]) -> pd.DataFrame:
    """TTM = 最近四个单季合计；四个报告期不连续就留空。"""
    out = df.copy()
    index_by_date = {d: i for i, d in out["end_date"].items()}
    for col in cols:
        if col not in out.columns:
            continue
        ttm = pd.Series(index=out.index, dtype="float64")
        for idx, end_date in out["end_date"].items():
            seq = [index_by_date.get(_shift_quarter(end_date, n)) for n in range(4)]
            if any(i is None for i in seq):
                continue
            vals = [out.at[i, col] for i in seq]
            if any(pd.isna(v) for v in vals):
                continue
            ttm.loc[idx] = float(sum(vals))
        out[f"ttm_{col}"] = ttm
    return out


def build_quarters(
    settings: dict, ts_code: str, periods: int = 12, asof: pd.Timestamp | None = None
) -> pd.DataFrame:
    """
    季度宽表（最近 periods 个报告期）。

    列含单季营收/归母净利、同比环比、TTM、资产负债与单季经营现金流。
    """
    asof = asof or pd.Timestamp.today().normalize()
    fin = load_finance(settings, ts_code, asof)
    inc = fin["income"]
    if inc.empty:
        raise RuntimeError(f"{ts_code} 没有利润表数据，请先在「采集」页勾选财务数据")

    df = single_quarter(inc, FLOW_FIELDS)
    bs = fin["balancesheet"]
    if not bs.empty:
        keep = [c for c in BALANCE_FIELDS if c in bs.columns]
        df = df.merge(bs[["end_date", *keep]], on="end_date", how="left")
    cf = fin["cashflow"]
    if not cf.empty:
        cf = single_quarter(cf, CASH_FLOW_FIELDS)
        cols = [c for c in ("sq_n_cashflow_act", "sq_net_profit") if c in cf.columns]
        df = df.merge(cf[["end_date", *cols]], on="end_date", how="left")

    sq_cols = tuple(c for c in df.columns if c.startswith("sq_"))
    df = _add_growth(df, sq_cols)
    df = _add_ttm(df, sq_cols)
    df = df.sort_values("end_date").tail(periods).reset_index(drop=True)
    return df


def cashflow_quality(
    settings: dict, ts_code: str, asof: pd.Timestamp | None = None
) -> dict:
    """现金流质量：TTM 经营现金流 / 归母净利、应收账款与营收增速差。"""
    asof = asof or pd.Timestamp.today().normalize()
    fin = load_finance(settings, ts_code, asof)
    cf = fin["cashflow"]
    inc = fin["income"]
    bs = fin["balancesheet"]
    out: dict = {"ts_code": ts_code}
    ocf_ttm: float | None = None
    ni_ttm: float | None = None

    if not cf.empty:
        cf = single_quarter(cf, CASH_FLOW_FIELDS)
        cf = _add_ttm(cf, ("sq_n_cashflow_act",))
        last = cf.sort_values("end_date").tail(1)
        if not last.empty:
            row = last.iloc[0]
            out["asof"] = row["end_date"].date().isoformat()
            ocf = row.get("ttm_sq_n_cashflow_act")
            if pd.notna(ocf):
                ocf_ttm = float(ocf)
                out["ocf_ttm"] = ocf_ttm

    if not inc.empty:
        inc = single_quarter(inc, ("revenue", "n_income_attr_p"))
        inc = _add_ttm(inc, ("sq_n_income_attr_p",))
        inc = inc.sort_values("end_date")
        last = inc.iloc[-1]
        ni = last.get("ttm_sq_n_income_attr_p")
        if pd.notna(ni):
            ni_ttm = float(ni)
            out["net_profit_ttm"] = ni_ttm
        if ocf_ttm is not None and ni_ttm:
            out["ocf_to_profit"] = ocf_ttm / ni_ttm
        if len(inc) >= 5:
            values = dict(zip(inc["end_date"], inc["sq_revenue"]))
            base = values.get(_shift_quarter(last["end_date"], 4))
            if base and pd.notna(base) and pd.notna(last["sq_revenue"]):
                out["revenue_yoy"] = float(last["sq_revenue"]) / float(base) - 1

    if not inc.empty and not bs.empty:
        ar = bs.set_index("end_date")["accounts_receiv"].sort_index()
        if len(ar) >= 5 and pd.notna(ar.iloc[-1]) and pd.notna(ar.iloc[-5]):
            out["ar_yoy"] = float(ar.iloc[-1]) / float(ar.iloc[-5]) - 1
            if "revenue_yoy" in out:
                out["ar_minus_revenue_yoy"] = out["ar_yoy"] - out["revenue_yoy"]
    return out


def market_snapshot(settings: dict, ts_code: str) -> dict:
    """行情卡：最新收盘、区间涨跌、估值与市值。"""
    with DbClient(settings) as db:
        bars = db.query(
            "SELECT trade_date, close FROM trade_stock_daily WHERE ts_code = %s "
            "ORDER BY trade_date DESC LIMIT 2",
            (ts_code,),
        )
        basic = db.query_one(
            "SELECT trade_date, pe_ttm, pb, turnover_rate, total_mv, circ_mv "
            "FROM trade_stock_daily_basic WHERE ts_code = %s ORDER BY trade_date DESC LIMIT 1",
            (ts_code,),
        )
        year_ago = db.query_one(
            "SELECT close FROM trade_stock_daily WHERE ts_code = %s "
            "AND trade_date >= DATE_SUB(CURDATE(), INTERVAL 370 DAY) "
            "ORDER BY trade_date LIMIT 1",
            (ts_code,),
        )
        high_low = db.query_one(
            "SELECT MAX(close) AS hi, MIN(close) AS lo FROM trade_stock_daily "
            "WHERE ts_code = %s AND trade_date >= DATE_SUB(CURDATE(), INTERVAL 370 DAY)",
            (ts_code,),
        )
    if not bars:
        return {"ok": False, "message": "本地还没有该公司的行情，请先在「采集」页更新行情"}
    bar = bars[0]
    close = float(bar["close"])
    out = {
        "ok": True,
        "ts_code": ts_code,
        "trade_date": str(bar["trade_date"]),
        "close": close,
        "pct_chg": None,
        "pe_ttm": float(basic["pe_ttm"]) if basic and basic.get("pe_ttm") is not None else None,
        "pb": float(basic["pb"]) if basic and basic.get("pb") is not None else None,
        # 库里市值单位是万元，这里统一换成元，下游一律按元转亿元
        "total_mv": float(basic["total_mv"]) * 10000 if basic and basic.get("total_mv") is not None else None,
    }
    if len(bars) > 1 and float(bars[1]["close"]):
        out["pct_chg"] = close / float(bars[1]["close"]) - 1
    if year_ago and year_ago.get("close"):
        out["year_return"] = close / float(year_ago["close"]) - 1
    if high_low and high_low.get("hi"):
        out["high_52w"] = float(high_low["hi"])
        out["low_52w"] = float(high_low["lo"])
    return out
