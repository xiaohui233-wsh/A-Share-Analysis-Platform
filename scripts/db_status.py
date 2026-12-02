# -*- coding: utf-8 -*-
"""数据库体检：连接、逐表行数、单只标的跨源抽样。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings
from src.db.connector import DbClient

TABLES = [
    # 基础与行情
    "trade_stock_basic", "trade_stock_daily", "trade_stock_daily_basic", "trade_stock_adj_factor",
    "trade_sw_member", "trade_trading_calendar", "trade_stock_stk_limit",
    # 财务与分红
    "trade_stock_income", "trade_stock_balancesheet", "trade_stock_cashflow",
    "trade_stock_fina_indicator", "trade_stock_dividend",
    # 文本与研究产物
    "trade_stock_news", "trade_report_consensus", "co_announcement",
    "co_document", "co_report", "co_analysis_run",
]

# 关注公司页面依赖的财务表与日期列
_FINA_SAMPLE = "SELECT end_date, ann_date, roe, debt_to_assets, netprofit_yoy " \
               "FROM trade_stock_fina_indicator WHERE ts_code = %s ORDER BY end_date DESC LIMIT 3"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="", help="对指定 ts_code 做跨源抽样，如 600519.SH")
    args = parser.parse_args()

    settings = load_settings()
    with DbClient(settings) as db:
        ver = db.query_one("SELECT VERSION() AS v")
        print(f"连接成功  MySQL {ver['v']}")
        print("\n各表行数:")
        for t in TABLES:
            if not db.table_exists(t):
                print(f"  {t:<26} [缺表]")
                continue
            n = db.query_one(f"SELECT COUNT(*) AS c FROM `{t}`")["c"]
            print(f"  {t:<26} {n:>10,}")

        if args.code:
            print(f"\n{args.code} 行情尾部 3 条:")
            for r in db.query(
                "SELECT trade_date, `close`, pe_ttm, turnover_rate FROM trade_stock_daily_basic "
                "WHERE ts_code=%s ORDER BY trade_date DESC LIMIT 3", (args.code,)
            ):
                print("  ", dict(r))
            print(f"{args.code} 财务尾部 3 条:")
            for r in db.query(_FINA_SAMPLE, (args.code,)):
                print("  ", dict(r))
            print(f"{args.code} 公告 3 条:")
            for r in db.query(
                "SELECT ann_date, title, ann_type FROM co_announcement "
                "WHERE ts_code=%s ORDER BY ann_date DESC LIMIT 3", (args.code,)
            ):
                print("  ", dict(r))
            print(f"{args.code} 新闻 3 条（含LLM情感）:")
            for r in db.query(
                "SELECT title, sentiment, is_important FROM trade_stock_news "
                "WHERE ts_code=%s ORDER BY published_at DESC LIMIT 3", (args.code,)
            ):
                print("  ", dict(r))


if __name__ == "__main__":
    main()
