# -*- coding: utf-8 -*-
"""采集层公共工具：akshare 中文日期解析、数值清洗。"""
from __future__ import annotations

import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation

_NON_DIGIT = re.compile(r"\D")


def month_end(text: str) -> date | None:
    """akshare 日期列形如 '2026年09月份' / '201501' / '2026-09'，统一转成当月最后一天。

    策略：剔除所有非数字后取前 6 位 YYYYMM，兼容带中文/无分隔/带连字符等多种形式。
    """
    if text is None:
        return None
    digits = _NON_DIGIT.sub("", str(text))
    if len(digits) < 5:  # 至少 YYYYM
        return None
    year, mon = int(digits[:4]), int(digits[4:6])
    if mon < 1 or mon > 12:
        return None
    return _last_day(year, mon)


def _last_day(year: int, mon: int) -> date:
    """当月最后一天。"""
    nxt = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def to_num(value):
    """把 akshare 单元格转 Decimal；空、nan、非数返回 None。"""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip().replace(",", "")
    if text in ("", "-", "nan", "None", "NaN", "--"):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def to_text(value):
    if value is None:
        return None
    text = str(value).strip()
    if text in ("", "nan", "None", "NaT"):
        return None
    return text


def to_date(value):
    """'2026-11-04' / '20261104' / datetime -> date。"""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if text in ("", "nan", "None", "NaT"):
        return None
    import pandas as pd

    try:
        return pd.to_datetime(text.replace("-", "")[:8]).date()
    except (ValueError, TypeError):
        return None
