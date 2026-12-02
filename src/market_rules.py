# -*- coding: utf-8 -*-
"""证券代码规则：交易所后缀、品种标签。"""
from __future__ import annotations


def is_spot(ts_code: str) -> bool:
    """国际现货研究代码，后缀 .SPOT，如 XAUUSD.SPOT。"""
    return str(ts_code).strip().upper().endswith(".SPOT")


def is_bse(ts_code: str) -> bool:
    return ts_code.endswith(".BJ")


def is_etf(ts_code: str) -> bool:
    """场内股票 ETF：沪市 51/52/56/58，深市 15/16/18。"""
    prefix = ts_code.split(".")[0][:2]
    return prefix in {"15", "16", "18", "51", "52", "56", "58"}


def instr_kind(ts_code: str) -> str:
    """品种类型中文标签，页面表格统一用它，不再各页自己判前缀。"""
    if is_spot(ts_code):
        return "现货"
    if is_etf(ts_code):
        return "ETF"
    return "股票"


def normalize_ts_code(raw: str) -> str:
    """支持 600519.SH 或 6 位数字，用于页面输入与对话工具。"""
    s = str(raw).strip().upper().replace(" ", "")
    if not s:
        raise ValueError("代码不能为空")
    if "." in s:
        return s
    if len(s) != 6 or not s.isdigit():
        raise ValueError(f"代码格式无效: {raw}")
    if s.startswith(("5", "6", "9")):
        return f"{s}.SH"
    if s.startswith(("0", "1", "2", "3")):
        return f"{s}.SZ"
    if s.startswith(("4", "8")):
        return f"{s}.BJ"
    raise ValueError(f"无法识别交易所后缀: {raw}")
