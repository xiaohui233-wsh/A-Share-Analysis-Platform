# -*- coding: utf-8 -*-
"""
五步法深度研究：信息差 -> 逻辑差 -> 预期差 -> 催化剂 -> 结论。

Prompt 沿用 charles `write-report/five_step_analysis.py` 的五步模板（按文件加载，
不改写文案），检索改走本平台统一索引并按 stock_code 过滤，
结论按本平台报告格式落 co_report，可导出 docx/pdf。
正文先给核心判断与关键证据表，完整推演放附录。
"""
from __future__ import annotations

import importlib.util
import re
import sys
from datetime import datetime

from src.kb import retrieve
from src.llm import prompts
from src.llm.client import ask, get_client
from src.paths import ROOT
from src.report import builder

REPORT_TYPE = "deep"
_CONTEXT_CHARS = 4000


def _step_config() -> list[dict]:
    """从 charles 技能脚本里取五步配置，避免文案分叉。"""
    path = (
        ROOT / "third_party" / "charles_bundle" / "charles-nanobot"
        / "skills" / "write-report" / "scripts" / "prompts.py"
    )
    if not path.is_file():
        raise RuntimeError(f"缺少五步法提示词文件: {path}")
    spec = importlib.util.spec_from_file_location("charles_five_step_prompts", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("charles_five_step_prompts", module)
    spec.loader.exec_module(module)
    return module.FIVE_STEP_CONFIG


def _sentences(text: str) -> list[str]:
    """把长段拆成句子，去掉标题符号，供结论与证据表取用。"""
    clean = re.sub(r"^\s*[#>\-\d.、\s]+", "", str(text or "").strip())
    clean = clean.replace("**", "")
    parts = re.split(r"(?<=[。！？；!?;])[\s\n]*|\n+", clean)
    return [p.strip() for p in parts if p.strip()]


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _lead(text: str, limit: int = 90) -> str:
    items = _sentences(text)
    return _truncate(items[0], limit) if items else "—"


def _evidence(text: str, limit: int = 110) -> str:
    items = _sentences(text)
    return _truncate(items[1], limit) if len(items) > 1 else "—"


def _pick(text: str, keyword: str, limit: int = 90) -> str:
    items = _sentences(text)
    for item in items:
        if keyword in item:
            return _truncate(item, limit)
    return _lead(text, limit)


def _source(item: dict, limit: int = 2) -> str:
    values = item.get("sources") or []
    return "；".join(v[:40] for v in values[:limit]) or "—"


def run(
    settings: dict,
    ts_code: str,
    name: str | None = None,
    *,
    focus: str | None = None,
    top_k: int | None = None,
    workflow: str | None = None,
    log_sink: list[str] | None = None,
) -> dict:
    """
    跑完五步并落库；每步先检索再作答，上下文与页码一并留档。

    focus 非空时只跑对应的一步（information_gap / logic_gap / expectation_gap /
    catalyst / conclusion），用于单步重跑。
    """
    log = log_sink if log_sink is not None else []
    name = name or ts_code
    steps = _step_config()
    if focus:
        picked = [s for s in steps if s["name_en"] == focus]
        if not picked:
            raise ValueError(f"未知步骤 {focus}，可选 {'/'.join(s['name_en'] for s in steps)}")
        steps = picked

    client = get_client(settings)
    system = prompts.get("report", "system")
    done: list[dict] = []
    previous = ""
    for step in steps:
        query = f"{name} {step['rag_query']}"
        hits = retrieve.search(settings, query, stock_code=ts_code, k=top_k)
        if not hits:
            raise RuntimeError(f"{name} 在知识库里没有命中任何片段，请先入索引再跑深度研究")
        context = retrieve.context_block(hits, _CONTEXT_CHARS)
        prompt = step["prompt_template"].format(
            stock_name=name,
            previous_analysis=previous or "（这是第一步，暂无前序分析）",
            context=context,
        )
        text = ask(client, settings, prompt, system=system, temperature=0.4).strip()
        done.append({
            "step": step["step"],
            "name": step["name"],
            "name_en": step["name_en"],
            "text": text,
            "sources": sorted({
                f"{h['meta'].get('filename') or ''} 第{h['meta'].get('page') or '?'}页"
                for h in hits
            }),
        })
        previous = f"【第{step['step']}步 {step['name']}】\n{text}"
        log.append(f"五步法 第{step['step']}步 {step['name']} 完成（命中 {len(hits)} 段）")

    title = f"{name}（{ts_code}）五步法深度研究 · {datetime.now():%Y-%m-%d}"
    by_key = {item["name_en"]: item for item in done}
    conclusion = done[-1]
    catalyst = by_key.get("catalyst")
    info = by_key.get("information_gap")
    logic = by_key.get("logic_gap")
    expectation = by_key.get("expectation_gap")
    risk_text = ""
    if conclusion:
        risk_text = _pick(conclusion["text"], "风险", 90)
    if risk_text == "—" and info:
        risk_text = _pick(info["text"], "风险", 90)

    parts = [
        f"# {title}", "",
        f"检索范围：本地知识库（按本公司过滤）　生成时间：{builder.stamp()}", "",
        "## 一、核心判断", "",
        f"**核心判断**：{_lead(conclusion['text'])}", "",
    ]
    if catalyst:
        parts += [f"**关注价值**：{_lead(catalyst['text'])}", ""]
    parts += [f"来源：{_source(conclusion, 3)}", ""]

    parts += ["## 二、五步结论", ""]
    parts += [
        builder.md_table(
            ["步骤", "一句话结论", "关键证据", "来源"],
            [
                [item["name"], _lead(item["text"]), _evidence(item["text"]), _source(item)]
                for item in done
            ],
        ),
        "",
    ]

    dimension_rows = []
    for name_key, label, item in (
        ("information_gap", "信息差", info),
        ("logic_gap", "逻辑差", logic),
        ("expectation_gap", "预期差", expectation),
        ("catalyst", "催化剂", catalyst),
        ("risk", "风险", conclusion),
    ):
        if item is None:
            continue
        judgment = risk_text if name_key == "risk" else _lead(item["text"])
        evidence = _pick(item["text"], "风险", 110) if name_key == "risk" else _evidence(item["text"])
        dimension_rows.append([label, judgment, evidence, _source(item)])
    parts += [
        "## 三、关键差异与风险", "",
        builder.md_table(["维度", "判断", "依据", "来源"], dimension_rows), "",
    ]

    parts += ["## 附录：完整推演与来源", ""]
    for item in done:
        parts += [f"### 第{item['step']}步　{item['name']}", "", item["text"], ""]
    sources = sorted({src for item in done for src in item["sources"]})
    if sources:
        parts += ["### 来源", "", builder.bullet(sources), ""]
    parts += [
        "### 口径说明", "",
        builder.bullet([
            "五步判断依据来自本公司年报、研报与公告的解析片段，关键数字须回到原文对应页码核对。",
            "结论是研究判断，不构成投资建议。",
            "本步骤只做文本推演，不做显著性检验。",
        ]),
        "",
    ]

    content = "\n".join(parts)
    report_id = builder.save_report(
        settings, ts_code, REPORT_TYPE, title, content, workflow=workflow
    )
    return {
        "report_id": report_id,
        "title": title,
        "content_md": content,
        "report_type": REPORT_TYPE,
        "ts_code": ts_code,
        "name": name,
        "steps": done,
    }
