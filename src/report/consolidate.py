# -*- coding: utf-8 -*-
"""多轮问答整理：把对话转录压成一份连贯、无重复、无前后矛盾的研究报告。"""
from __future__ import annotations

import re

from src.llm import prompts
from src.llm.client import ask, ask_json, get_client


def _transcript(turns: list[dict]) -> str:
    """只保留角色与正文，工具调用与渲染用 HTML 不进入整理。"""
    lines: list[str] = []
    for turn in turns:
        role = "用户" if str(turn.get("role") or "") == "user" else "研究员"
        text = str(turn.get("content") or "").strip()
        if text:
            lines.append(f"【{role}】{text}")
    return "\n\n".join(lines)


_ALLOWED_TYPES = ("深度研究", "舆情分析", "公告解读", "财务分析", "行业对比", "业绩点评")


def _fallback_type(turns: list[dict]) -> str:
    user_text = " ".join(
        str(t.get("content") or "") for t in turns if t.get("role") == "user"
    )
    text = user_text or " ".join(str(t.get("content") or "") for t in turns)
    if "舆情" in text or "新闻" in text:
        return "舆情分析"
    if "公告" in text:
        return "公告解读"
    if "行业" in text or "同业" in text or "对比" in text:
        return "行业对比"
    if "深度" in text or "五步" in text:
        return "深度研究"
    if "财务" in text or "经营" in text or "业绩" in text:
        return "财务分析"
    return "研究"


def _clean_conclusion(text: str, code: str, name: str, fallback: str) -> str:
    value = str(text or "").strip()
    for token in (code, code.split(".")[0] if code else "", name):
        if token:
            value = value.replace(token, "")
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"[，,]+", "、", value)
    value = re.sub(r"[#*\"“”'‘’：:。；;（）()【】\[\]]+", "", value)
    value = re.sub(r"^(?:结论|判断)[：:\-—、]*", "", value)
    value = value.strip(" #*-—:：（）()【】[]、")
    if len(value) > 10:
        value = value[:10]
    return value or fallback


def format_report_title(code: str, name: str, type_label: str, conclusion: str) -> str:
    type_label = re.sub(r"报告$", "", str(type_label or "").strip())
    if not type_label:
        type_label = "研究"
    return f"{code} {name} {type_label}报告：{conclusion}".strip()


def build_report_title(
    settings: dict, ts_code: str, name: str, turns: list[dict], fallback: str
) -> str:
    """生成「代码 名称 类型报告：简明结论」格式的标题。"""
    prompt = prompts.get("chat", "title").format(
        name=name or "未归类",
        ts_code=ts_code or "未归类",
        transcript=_transcript(turns),
    )
    try:
        data = ask_json(
            get_client(settings),
            settings,
            prompt,
            system="你是研究报告编辑，只输出严格JSON。",
            temperature=0.1,
        )
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    # 用户问题/报告按钮已经把类型说清楚时，优先用它，避免模型把舆情报告归成业绩点评
    hint_type = _fallback_type(turns)
    type_label = re.sub(r"报告$", "", str(data.get("type") or "").strip())
    if hint_type != "研究":
        type_label = hint_type
    elif type_label not in _ALLOWED_TYPES and type_label != "研究":
        type_label = "研究"
    conclusion = _clean_conclusion(
        data.get("conclusion") or fallback, ts_code, name, fallback
    )
    return format_report_title(ts_code, name, type_label, conclusion)


def ensure_report_title(content: str, title: str) -> str:
    """正文一级标题与报告标题保持一致，避免导出后看不出主题。"""
    body = (content or "").strip()
    if not body:
        return f"# {title}"
    lines = body.splitlines()
    if lines[0].startswith("# "):
        lines[0] = f"# {title}"
        return "\n".join(lines)
    return f"# {title}\n\n{body}"


def build_chat_report(
    settings: dict, ts_code: str, name: str, turns: list[dict]
) -> str:
    """把多轮问答合并整理为 Markdown 报告，返回整理后的正文。"""
    prompt = prompts.get("chat", "consolidate").format(
        ts_code=ts_code or "未归类",
        name=name or "未归类",
        transcript=_transcript(turns),
    )
    text = ask(
        get_client(settings),
        settings,
        prompt,
        system=prompts.get("chat", "system"),
        temperature=0.3,
    )
    return text.strip()
