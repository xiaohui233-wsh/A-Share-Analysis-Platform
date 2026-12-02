# -*- coding: utf-8 -*-
"""财务分析报告：季度经营表 -> 杜邦分解 -> 现金流与资产负债 -> 同业对比 -> 经营结论。"""
from __future__ import annotations

import pandas as pd

from src.analysis import dupont as dupont_mod
from src.analysis import indicators, peer
from src.llm import prompts
from src.llm.client import ask_json, get_client
from src.report import builder, charts as chart_mod

REPORT_TYPE = "financial"


def _value(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _quarter_rows(df: pd.DataFrame, limit: int = 8) -> list[list[str]]:
    rows = []
    for _, r in df.sort_values("end_date", ascending=False).head(limit).iterrows():
        rows.append([
            r["end_date"].date().isoformat(),
            builder.fmt_yi(r.get("sq_revenue")),
            builder.fmt_pct(r.get("sq_revenue_yoy")),
            builder.fmt_pct(r.get("sq_revenue_qoq")),
            builder.fmt_yi(r.get("sq_n_income_attr_p")),
            builder.fmt_pct(r.get("sq_n_income_attr_p_yoy")),
            builder.fmt_yi(r.get("ttm_sq_n_income_attr_p")),
        ])
    return rows


def _dupont_rows(factors: list[dict]) -> list[list[str]]:
    rows = []
    for f in factors[:8]:
        rows.append([
            f["end_date"],
            builder.fmt_pct(f.get("net_margin")),
            builder.fmt_num(f.get("asset_turnover")),
            builder.fmt_num(f.get("equity_multiplier")),
            builder.fmt_pct(f.get("roe")),
            builder.fmt_num(f.get("tax_burden")),
            builder.fmt_num(f.get("interest_burden")),
            builder.fmt_pct(f.get("op_margin")),
        ])
    return rows


def _balance_rows(df: pd.DataFrame, limit: int = 8) -> list[list[str]]:
    rows = []
    for _, r in df.sort_values("end_date", ascending=False).head(limit).iterrows():
        assets = r.get("total_assets")
        liab = r.get("total_liab")
        ratio = None
        if pd.notna(assets) and pd.notna(liab) and assets:
            ratio = float(liab) / float(assets)
        ocf = r.get("sq_n_cashflow_act")
        profit = r.get("sq_n_income_attr_p")
        cover = None
        if pd.notna(ocf) and pd.notna(profit) and profit:
            cover = float(ocf) / float(profit)
        rows.append([
            r["end_date"].date().isoformat(),
            builder.fmt_yi(ocf),
            builder.fmt_yi(profit),
            builder.fmt_num(cover),
            builder.fmt_yi(r.get("accounts_receiv")),
            builder.fmt_yi(r.get("inventories")),
            builder.fmt_pct(ratio),
        ])
    return rows


def _peer_rows(comp: dict) -> list[list[str]]:
    rows = []
    for m in comp.get("metrics") or []:
        unit = m["unit"]
        value = m.get("value")
        median = m.get("median")
        if unit == "%":
            val_txt, med_txt = f"{builder.fmt_num(value)}%", f"{builder.fmt_num(median)}%"
        elif unit == "倍":
            val_txt, med_txt = builder.fmt_num(value), builder.fmt_num(median)
        else:
            val_txt, med_txt = builder.fmt_num(value), builder.fmt_num(median)
        pct = m.get("pct")
        rows.append([
            m["label"],
            val_txt,
            med_txt,
            f"{pct * 100:.0f}%" if pct is not None else "—",
            m.get("higher_better") and "越大越好" or "越小越好",
        ])
    return rows


def _debt_ratio(latest: pd.Series) -> float | None:
    assets, liab = _value(latest.get("total_assets")), _value(latest.get("total_liab"))
    if not assets or liab is None:
        return None
    return liab / assets


def _card_rows(latest: pd.Series, factors: list[dict], quality: dict, comp: dict) -> list[list[str]]:
    """核心指标按 2 组指标/数值排版，网页显示为卡片，导出仍是一张表。"""
    roe_metric = next(
        (m for m in comp.get("metrics") or [] if m.get("key") == "roe"), {}
    )
    items = [
        ("单季营收(亿元)", builder.fmt_yi(latest.get("sq_revenue"))),
        ("营收同比", builder.fmt_pct(latest.get("sq_revenue_yoy"))),
        ("单季归母(亿元)", builder.fmt_yi(latest.get("sq_n_income_attr_p"))),
        ("归母同比", builder.fmt_pct(latest.get("sq_n_income_attr_p_yoy"))),
        ("TTM 归母(亿元)", builder.fmt_yi(latest.get("ttm_sq_n_income_attr_p"))),
        ("现金流/净利(倍)", builder.fmt_num(quality.get("ocf_to_profit"))),
        ("ROE(TTM)", builder.fmt_pct(factors[0].get("roe")) if factors else "—"),
        ("行业 ROE 分位", (
            f"{roe_metric['pct'] * 100:.0f}%" if roe_metric.get("pct") is not None else "—"
        )),
    ]
    return [
        [items[i][0], items[i][1], items[i + 1][0], items[i + 1][1]]
        for i in range(0, len(items), 2)
    ]


def _core_judgement(
    latest: pd.Series, factors: list[dict], quality: dict, comp: dict
) -> str:
    """从已算好的数值直接写出判断，先给结论再给依据。"""
    rev = builder.fmt_pct(latest.get("sq_revenue_yoy"))
    profit = builder.fmt_pct(latest.get("sq_n_income_attr_p_yoy"))
    roe = builder.fmt_pct(factors[0].get("roe")) if factors else "—"
    cover = quality.get("ocf_to_profit")
    parts = [f"最新单季营收同比 {rev}、归母净利润同比 {profit}，TTM ROE 为 {roe}。"]
    if factors:
        parts.append(f"{dupont_mod.summary(factors)['text']}。")
    if cover is not None:
        parts.append(f"TTM 经营现金流对归母净利润覆盖 {builder.fmt_num(cover)} 倍。")
    if comp.get("ok"):
        parts.append(f"同业对比覆盖 {comp['industry']} 行业 {comp['peer_total']} 家公司。")
    return "".join(parts)


def _risk_points(
    latest: pd.Series, quality: dict, comp: dict
) -> list[str]:
    """按固定阈值挑出最多三条关注点，不用文字推断代替数值。"""
    risks: list[str] = []
    rev_yoy = _value(latest.get("sq_revenue_yoy"))
    if rev_yoy is not None and rev_yoy < 0:
        risks.append(f"最新单季营收同比下降 {builder.fmt_pct(abs(rev_yoy))}，需求端变化需继续跟踪。")
    cover = quality.get("ocf_to_profit")
    if cover is not None and float(cover) < 1:
        risks.append(f"TTM 经营现金流对归母净利润覆盖 {builder.fmt_num(cover)} 倍，利润现金含量偏低。")
    gap = quality.get("ar_minus_revenue_yoy")
    if gap is not None and float(gap) > 0.05:
        risks.append(f"应收账款同比增速快于营收 {builder.fmt_pct(gap)}，回款节奏需持续关注。")
    for m in comp.get("metrics") or []:
        if m.get("key") == "roe" and m.get("pct") is not None and float(m["pct"]) < 0.25:
            risks.append(f"ROE 位于行业 {float(m['pct']) * 100:.0f}% 分位，盈利能力落后于多数同业。")
    if not risks:
        risks.append("季度营收、现金流与同业分位暂未触发关注阈值，继续跟踪下一期报告。")
    return risks[:3]


def _peer_brief(comp: dict) -> tuple[str, str]:
    """正文只留四项关键对比，完整表进附录。"""
    keys = ("roe", "netprofit_margin", "debt_to_assets", "netprofit_yoy")
    selected = [m for m in comp.get("metrics") or [] if m.get("key") in keys]
    rows = []
    for m in selected:
        suffix = m["unit"] if m["unit"] == "%" else ""
        rows.append([
            m["label"],
            f"{builder.fmt_num(m.get('value'))}{suffix}",
            f"{builder.fmt_num(m.get('median'))}{suffix}",
            f"{m['pct'] * 100:.0f}%" if m.get("pct") is not None else "—",
        ])
    if not rows:
        return "", ""
    table = builder.md_table(["指标", "本公司", "行业中位数", "分位"], rows)
    roe = next((m for m in selected if m.get("key") == "roe"), {})
    sentence = (
        f"行业：{comp['industry']}，报告期 {comp['end_date']}，样本 {comp['peer_total']} 家；"
        f"ROE 分位 {roe['pct'] * 100:.0f}%。" if roe.get("pct") is not None
        else f"行业：{comp['industry']}，报告期 {comp['end_date']}，样本 {comp['peer_total']} 家。"
    )
    return sentence, table


def _conclusion(
    settings: dict, ts_code: str, name: str, quarters: pd.DataFrame,
    factors: list[dict], quality: dict, comp: dict,
) -> str:
    """只写一段简短经营结论，数值仍由上面的确定性计算给出。"""
    payload = {
        "quarters": [
            {
                "period": r["end_date"].date().isoformat(),
                "revenue_q": builder.fmt_yi(r.get("sq_revenue")),
                "revenue_yoy": builder.fmt_pct(r.get("sq_revenue_yoy")),
                "net_profit_q": builder.fmt_yi(r.get("sq_n_income_attr_p")),
                "net_profit_yoy": builder.fmt_pct(r.get("sq_n_income_attr_p_yoy")),
            }
            for _, r in quarters.sort_values("end_date", ascending=False).head(4).iterrows()
        ],
        "dupont": factors[:3],
        "cashflow_quality": quality,
        "peer": [
            {"label": m["label"], "value": m.get("value"), "median": m.get("median"),
             "percentile": m.get("pct")}
            for m in comp.get("metrics") or []
        ],
    }
    prompt = prompts.get("report", "finance").format(
        ts_code=ts_code, name=name, data_json=prompts.dump(payload)
    )
    data = ask_json(get_client(settings), settings, prompt, system=prompts.get("report", "system"))
    return str(data.get("conclusion") or "").strip()


def build(
    settings: dict,
    ts_code: str,
    name: str | None = None,
    *,
    with_llm: bool = True,
    workflow: str | None = None,
) -> dict:
    """生成财务分析报告（Markdown），返回 report_id 与正文。"""
    name = name or ts_code
    quote = indicators.market_snapshot(settings, ts_code)
    quarters = indicators.build_quarters(settings, ts_code, periods=8)
    factors = dupont_mod.decompose(settings, ts_code, periods=8)
    quality = indicators.cashflow_quality(settings, ts_code)
    comp = peer.peer_compare(settings, ts_code, max_peer=int((settings.get("report") or {}).get("max_peer") or 8))

    latest = quarters.sort_values("end_date").iloc[-1]
    asof = latest["end_date"].date().isoformat()
    title = f"{name}（{ts_code}）财务分析报告 · {asof}"
    charts = chart_mod.financial_charts(settings, ts_code, quarters, quality, comp)
    core = _core_judgement(latest, factors, quality, comp)
    risks = _risk_points(latest, quality, comp)
    peer_sentence, peer_table = _peer_brief(comp) if comp.get("ok") else ("", "")

    parts: list[str] = [f"# {title}", "", f"数据截止：{asof}　生成时间：{builder.stamp()}", ""]

    parts += ["## 一、经营结论", "", f"**核心判断**：{core}", ""]
    if with_llm:
        conclusion = _conclusion(settings, ts_code, name, quarters, factors, quality, comp)
        if conclusion:
            parts += [conclusion, ""]

    parts += [
        "## 二、核心指标", "",
        builder.md_table(
            ["指标", "数值", "指标", "数值"],
            _card_rows(latest, factors, quality, comp),
        ),
        "",
    ]

    parts += ["## 三、图表分析", ""]
    if charts:
        for i, chart in enumerate(charts, 1):
            parts += [
                f"**图{i}｜{chart['title']}**", "",
                f"![{chart['title']}]({chart['url']})", "",
                f"图{i}：{chart['caption']}", "",
            ]
    else:
        parts += ["本期缺少可绘图数据。", ""]

    parts += [
        "## 四、精简数据表", "",
        "关键季度数据（单季口径，金额单位亿元）：", "",
        builder.md_table(
            ["报告期", "单季营收", "营收同比", "营收环比", "单季归母", "归母同比", "TTM 归母"],
            _quarter_rows(quarters),
        ),
        "",
    ]
    if peer_sentence:
        parts += ["同业关键指标：", "", peer_sentence, "", peer_table, ""]

    parts += ["## 五、关注要点", "", builder.bullet(risks), ""]

    parts += ["## 附录：计算口径与完整数据", "", "### 行情与估值", ""]
    if quote.get("ok"):
        parts += [
            builder.md_table(["项目", "取值"], [
                ["最新收盘（元）", builder.fmt_num(quote.get("close"))],
                ["最近交易日涨跌", builder.fmt_pct(quote.get("pct_chg"))],
                ["近一年涨跌", builder.fmt_pct(quote.get("year_return"))],
                ["PE(TTM)", builder.fmt_num(quote.get("pe_ttm"))],
                ["PB", builder.fmt_num(quote.get("pb"))],
                ["总市值（亿元）", builder.fmt_yi(quote.get("total_mv"))],
                ["52 周区间（元）", f"{builder.fmt_num(quote.get('low_52w'))} ~ {builder.fmt_num(quote.get('high_52w'))}"],
            ]),
            "",
        ]
    else:
        parts += [quote.get("message", ""), ""]

    parts += ["### 杜邦分解", ""]
    if factors:
        parts += [
            "ROE = 净利率 × 总资产周转率 × 权益乘数；分子用 TTM 流量，分母用期初期末平均存量。", "",
            builder.md_table(
                ["报告期", "净利率", "资产周转率", "权益乘数", "ROE", "税负", "利息负担", "营业利润率"],
                _dupont_rows(factors),
            ),
            "",
            f"最新一期归因：{dupont_mod.summary(factors)['text']}。", "",
        ]
    else:
        parts += ["报告期不足四个季度，暂不做杜邦分解。", ""]

    parts += [
        "### 现金流与资产负债", "",
        builder.md_table(
            ["报告期", "经营现金流(亿)", "归母净利(亿)", "现金/利润", "应收账款(亿)", "存货(亿)", "资产负债率"],
            _balance_rows(quarters),
        ),
        "",
    ]
    if quality.get("ocf_to_profit") is not None:
        parts += [f"TTM 口径经营现金流对净利润覆盖率 {builder.fmt_num(quality['ocf_to_profit'])} 倍。"]
    if quality.get("ar_minus_revenue_yoy") is not None:
        gap = quality["ar_minus_revenue_yoy"]
        tag = "快于" if gap > 0 else "慢于"
        parts += [f"应收账款同比{tag}营收同比 {builder.fmt_pct(abs(gap))}。"]
    parts += [""]

    parts += ["### 同业对比明细", ""]
    if comp.get("ok"):
        parts += [
            builder.md_table(["指标", "本公司", "行业中位数", "分位", "方向"], _peer_rows(comp)), "",
            builder.md_table(
                ["公司", "ROE", "净利同比", "毛利率", "资产负债率", "PE", "PB"],
                [
                    [
                        ("★ " if p["is_target"] else "") + f"{p['name']}",
                        f"{builder.fmt_num(p['roe'])}%",
                        f"{builder.fmt_num(p['netprofit_yoy'])}%",
                        f"{builder.fmt_num(p['grossprofit_margin'])}%",
                        f"{builder.fmt_num(p['debt_to_assets'])}%",
                        builder.fmt_num(p["pe_ttm"]),
                        builder.fmt_num(p["pb"]),
                    ]
                    for p in comp["peers"]
                ],
            ),
            "",
        ]
    else:
        parts += [comp.get("message") or "同业数据不足。", ""]

    parts += [
        "### 计算口径", "",
        builder.bullet([
            "财务数据取自已公告最新报告期，按公告日（ann_date）对齐，不使用报告期期末。",
            "单季数值由累计数还原，缺期不外推；TTM 要求四个报告期连续。",
            "同业分位为同行业同一报告期的横截面秩，分位越高表示该指标在行业内越靠前。",
            "图表数据取自本报告同一套季度与同业指标，结论依据上述计算结果撰写。",
        ]),
        "",
    ]

    content = "\n".join(parts)
    report_id = builder.save_report(
        settings, ts_code, REPORT_TYPE, title, content, workflow=workflow, asof_date=asof
    )
    return {
        "report_id": report_id,
        "title": title,
        "content_md": content,
        "report_type": REPORT_TYPE,
        "asof_date": asof,
        "ts_code": ts_code,
        "name": name,
    }
