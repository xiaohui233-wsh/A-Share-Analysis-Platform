# -*- coding: utf-8 -*-
"""黄金技术分析：多指标体系 + 拐点信号检测"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import numpy as np
import pandas as pd
import akshare as ak


def load(symbol):
    if symbol == 'GC':
        df = ak.futures_foreign_hist(symbol='GC')[['date', 'open', 'high', 'low', 'close']].copy()
        df.columns = ['date', 'open', 'high', 'low', 'close']
    elif symbol == 'AU0':
        df = ak.futures_main_sina(symbol='AU0')[['日期', '开盘价', '最高价', '最低价', '收盘价', '成交量', '持仓量']].copy()
        df.columns = ['date', 'open', 'high', 'low', 'close', 'volume', 'oi']
    else:
        df = ak.spot_hist_sge(symbol='Au99.99')[['date', 'open', 'high', 'low', 'close']].copy()
    df['date'] = pd.to_datetime(df['date'])
    df = df.dropna(subset=['close']).sort_values('date').reset_index(drop=True)
    for c in ['open', 'high', 'low', 'close']:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    return df.dropna(subset=['close']).reset_index(drop=True)


def indicators(d):
    c, h, l = d['close'], d['high'], d['low']

    # --- 趋势：均线系统 ---
    for n in (5, 10, 20, 60, 120, 250):
        d[f'ma{n}'] = c.rolling(n).mean()

    # --- 趋势强度：ADX / DMI ---
    up = h.diff()
    dn = -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr14 = tr.rolling(14).mean()
    pdi = 100 * pd.Series(plus_dm, index=d.index).rolling(14).mean() / atr14
    mdi = 100 * pd.Series(minus_dm, index=d.index).rolling(14).mean() / atr14
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    d['atr14'] = atr14
    d['pdi'], d['mdi'] = pdi, mdi
    d['adx'] = dx.rolling(14).mean()

    # --- 动量：RSI ---
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d['rsi14'] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))

    # --- 动量：MACD ---
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    d['dif'] = ema12 - ema26
    d['dea'] = d['dif'].ewm(span=9, adjust=False).mean()
    d['macd'] = 2 * (d['dif'] - d['dea'])

    # --- 通道：布林带 ---
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std()
    d['bb_mid'], d['bb_up'], d['bb_dn'] = mid, mid + 2 * sd, mid - 2 * sd
    d['bb_pctb'] = (c - d['bb_dn']) / (d['bb_up'] - d['bb_dn']).replace(0, np.nan)
    d['bb_width'] = (d['bb_up'] - d['bb_dn']) / mid * 100

    # --- 通道：唐奇安（海龟）---
    d['dc20_hi'] = h.rolling(20).max()
    d['dc20_lo'] = l.rolling(20).min()
    d['dc55_hi'] = h.rolling(55).max()
    d['dc55_lo'] = l.rolling(55).min()

    # --- 波动率 ---
    d['ret'] = c.pct_change()
    d['vol20'] = d['ret'].rolling(20).std() * np.sqrt(252) * 100
    d['hv_ratio'] = d['atr14'] / c * 100

    # --- 随机指标 KDJ ---
    llv = l.rolling(9).min()
    hhv = h.rolling(9).max()
    rsv = (c - llv) / (hhv - llv).replace(0, np.nan) * 100
    d['k'] = rsv.ewm(com=2, adjust=False).mean()
    d['dd'] = d['k'].ewm(com=2, adjust=False).mean()
    d['j'] = 3 * d['k'] - 2 * d['dd']

    # --- OBV（能量潮，需成交量）---
    if 'volume' in d.columns and d['volume'].notna().sum() > 100:
        sign = np.sign(c.diff()).fillna(0)
        d['obv'] = (sign * d['volume']).cumsum()
        d['obv_ma20'] = d['obv'].rolling(20).mean()
    return d


def report(symbol, label, unit):
    d = load(symbol)
    d = indicators(d)
    last = d.iloc[-1]
    prev = d.iloc[-2]

    print('#' * 70)
    print(f'# {label}  ({symbol})   最新交易日: {last["date"].date()}   单位: {unit}')
    print('#' * 70)
    print(f'收盘 {last["close"]:.2f} | 开 {last["open"]:.2f} 高 {last["high"]:.2f} 低 {last["low"]:.2f}')
    print(f'当日涨跌 {last["close"]-prev["close"]:+.2f} ({(last["close"]/prev["close"]-1)*100:+.2f}%)')

    print('\n--- 1. 均线系统（趋势方向）---')
    for n in (5, 10, 20, 60, 120, 250):
        v = last[f'ma{n}']
        pos = '上方' if last['close'] > v else '下方'
        print(f'  MA{n:<3} {v:>9.2f}   价格在其{pos} ({(last["close"]/v-1)*100:+.2f}%)')
    mas = [last['ma5'], last['ma10'], last['ma20'], last['ma60']]
    if mas[0] < mas[1] < mas[2] < mas[3]:
        print('  >> 排列: 空头排列 (MA5<MA10<MA20<MA60) 中期趋势向下')
    elif mas[0] > mas[1] > mas[2] > mas[3]:
        print('  >> 排列: 多头排列 中期趋势向上')
    else:
        print('  >> 排列: 均线缠绕，趋势不明')

    print('\n--- 2. ADX / DMI（趋势强度）---')
    adx = last['adx']
    strength = '极强趋势' if adx > 40 else '强趋势' if adx > 25 else '弱趋势/震荡' if adx > 20 else '无趋势(区间)'
    print(f'  ADX {adx:.1f} -> {strength}')
    print(f'  +DI {last["pdi"]:.1f}  -DI {last["mdi"]:.1f} -> 方向: {"多头主导" if last["pdi"]>last["mdi"] else "空头主导"}')
    print(f'  ADX 5日前 {d["adx"].iloc[-6]:.1f} / 20日前 {d["adx"].iloc[-21]:.1f}')

    print('\n--- 3. RSI(14) 动量 ---')
    print(f'  RSI {last["rsi14"]:.1f}  (5日前 {d["rsi14"].iloc[-6]:.1f}, 20日前 {d["rsi14"].iloc[-21]:.1f})')
    r = last['rsi14']
    zone = '超买' if r > 70 else '超卖' if r < 30 else '偏强' if r > 55 else '偏弱' if r < 45 else '中性'
    print(f'  >> 区间: {zone}')

    print('\n--- 4. MACD ---')
    print(f'  DIF {last["dif"]:.2f}  DEA {last["dea"]:.2f}  柱 {last["macd"]:+.2f}')
    cross = ''
    if prev['macd'] <= 0 < last['macd']:
        cross = '金叉(柱翻红)'
    elif prev['macd'] >= 0 > last['macd']:
        cross = '死叉(柱翻绿)'
    print(f'  >> 状态: {"零轴上方" if last["dif"]>0 else "零轴下方"}'
          + (f' | {cross}' if cross else ''))
    print(f'  MACD柱 3日趋势: {d["macd"].iloc[-3]:+.2f} -> {d["macd"].iloc[-2]:+.2f} -> {last["macd"]:+.2f}')

    print('\n--- 5. 布林带(20,2) ---')
    print(f'  上轨 {last["bb_up"]:.2f} | 中轨 {last["bb_mid"]:.2f} | 下轨 {last["bb_dn"]:.2f}')
    print(f'  %B = {last["bb_pctb"]:.2f}  宽度 {last["bb_width"]:.2f}%')
    bb_state = ('贴下轨/破下轨(超卖)' if last['bb_pctb'] < 0.05
                else '下轨区' if last['bb_pctb'] < 0.25
                else '中轨区' if last['bb_pctb'] < 0.75
                else '上轨区' if last['bb_pctb'] <= 1 else '突破上轨(超买)')
    print(f'  >> 位置: {bb_state}')
    print(f'  带宽20日前 {d["bb_width"].iloc[-21]:.2f}% -> 现在 {last["bb_width"]:.2f}% '
          f'({"开口放大" if last["bb_width"]>d["bb_width"].iloc[-21] else "收口"})')

    print('\n--- 6. 唐奇安通道（海龟突破）---')
    print(f'  20日高 {last["dc20_hi"]:.2f} | 20日低 {last["dc20_lo"]:.2f}')
    print(f'  55日高 {last["dc55_hi"]:.2f} | 55日低 {last["dc55_lo"]:.2f}')
    if last['close'] <= last['dc20_lo']:
        print('  >> 已跌破20日低点 = 海龟空头突破信号')
    elif last['close'] >= last['dc20_hi']:
        print('  >> 已突破20日高点 = 海龟多头突破信号')
    else:
        print(f'  >> 距20日低 {(last["close"]/last["dc20_lo"]-1)*100:+.2f}%，距20日高 {(last["close"]/last["dc20_hi"]-1)*100:+.2f}%')

    print('\n--- 7. KDJ(9,3,3) ---')
    print(f'  K {last["k"]:.1f}  D {last["dd"]:.1f}  J {last["j"]:.1f}')
    if last['k'] < 20 and last['k'] > last['dd'] and prev['k'] <= prev['dd']:
        print('  >> 低位金叉（超卖反弹信号）')
    elif last['k'] > 80 and last['k'] < last['dd'] and prev['k'] >= prev['dd']:
        print('  >> 高位死叉（超买回落信号）')
    else:
        print(f'  >> 位置: {"超卖区" if last["k"]<20 else "超买区" if last["k"]>80 else "中性区"}')

    print('\n--- 8. 波动率 ---')
    print(f'  ATR(14) {last["atr14"]:.2f} ({last["hv_ratio"]:.2f}% of price)')
    print(f'  20日年化波动率 {last["vol20"]:.1f}%  (60日前 {d["vol20"].iloc[-61]:.1f}%)')
    print(f'  >> 单日止损参考宽度 ≈ 1.5~2×ATR = {1.5*last["atr14"]:.2f} ~ {2*last["atr14"]:.2f}')

    print('\n--- 9. 区间统计 ---')
    for n in (20, 60, 120, 250):
        seg = d.tail(n)
        print(f'  近{n:>3}日: 高 {seg["high"].max():>9.2f} 低 {seg["low"].min():>9.2f} '
              f'振幅 {(seg["high"].max()/seg["low"].min()-1)*100:>5.1f}%  涨跌 {(seg["close"].iloc[-1]/seg["close"].iloc[0]-1)*100:>+6.1f}%')

    # --- 拐点信号检测 ---
    print('\n--- 10. 拐点信号检测（程序化）---')
    sig = []

    # RSI 背离：价格新低但RSI不新低
    w = 20
    if last['close'] <= d['close'].tail(w).min() * 1.005 and last['rsi14'] > d['rsi14'].tail(w).min() + 3:
        sig.append('看涨背离(RSI): 价格创20日新低但RSI抬高 -> 下跌动能衰减')
    if last['close'] >= d['close'].tail(w).max() * 0.995 and last['rsi14'] < d['rsi14'].tail(w).max() - 3:
        sig.append('看跌背离(RSI): 价格创20日新高但RSI走低')

    # 连续下跌后的极端偏离
    dev = (last['close'] - last['ma20']) / last['ma20'] * 100
    if dev < -8:
        sig.append(f'价格偏离MA20 {dev:+.1f}% -> 超跌，均值回归概率上升')
    if dev > 8:
        sig.append(f'价格偏离MA20 {dev:+.1f}% -> 超涨')

    # 布林带宽度极值（挤压）
    bw_pct = (d['bb_width'].tail(250) < last['bb_width']).mean() * 100
    if bw_pct < 15:
        sig.append(f'布林带宽度处于近一年{bw_pct:.0f}%分位 -> 波动收缩，变盘临近')

    # ADX 高位转折
    if last['adx'] > 30 and last['adx'] < d['adx'].iloc[-6]:
        sig.append('ADX 高位回落 -> 强趋势可能进入衰竭/震荡')

    if not sig:
        sig.append('未检测到明确的技术拐点信号（趋势延续概率更高）')
    for s in sig:
        print('  *', s)

    # 关键位
    print('\n--- 11. 关键价位（可交易）---')
    print(f'  阻力: 20日高 {last["dc20_hi"]:.2f} / MA20 {last["ma20"]:.2f} / 布林中轨 {last["bb_mid"]:.2f}')
    print(f'  支撑: 20日低 {last["dc20_lo"]:.2f} / 布林下轨 {last["bb_dn"]:.2f} / 55日低 {last["dc55_lo"]:.2f}')
    print()
    return d


gc = report('GC', 'COMEX黄金期货连续', '美元/盎司')
au = report('AU0', '沪金主力连续', '元/克')
