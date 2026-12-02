# -*- coding: utf-8 -*-
"""LLM Prompt 配置，供 src/llm/client.py 读取。阈值与字段约定见各段注释。"""
from __future__ import annotations

import json

import yaml

from src.paths import ROOT

PROMPTS_FILE = ROOT / "src" / "llm" / "prompts.yaml"
_cache: dict | None = None


def load_prompts() -> dict:
    global _cache
    if _cache is None:
        with open(PROMPTS_FILE, "r", encoding="utf-8") as f:
            _cache = yaml.safe_load(f)
    return _cache


def get(*path: str) -> str:
    """按 a.b.c 取提示词文本。"""
    node = load_prompts()
    for key in path:
        node = node[key]
    return node


def dump(value) -> str:
    """把结构化数据塞进提示词，保证中文不被转义。"""
    return json.dumps(value, ensure_ascii=False, indent=2)
