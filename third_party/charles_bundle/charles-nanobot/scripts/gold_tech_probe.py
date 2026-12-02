# -*- coding: utf-8 -*-
"""探查可用的黄金价格数据源"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import akshare as ak

TESTS = [
    ('futures_foreign_hist(GC)', lambda: ak.futures_foreign_hist(symbol='GC')),
    ('futures_main_sina(AU0)', lambda: ak.futures_main_sina(symbol='AU0')),
    ('spot_hist_sge(Au99.99)', lambda: ak.spot_hist_sge(symbol='Au99.99')),
    ('macro_cons_gold()', lambda: ak.macro_cons_gold()),
]

for name, fn in TESTS:
    print('=' * 60)
    try:
        df = fn()
        print('OK  ', name, df.shape)
        print('cols:', list(df.columns))
        print(df.tail(3).to_string())
    except Exception as e:
        print('FAIL', name, type(e).__name__, str(e)[:200])
