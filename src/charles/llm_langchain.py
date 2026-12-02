# -*- coding: utf-8 -*-
"""LangChain 用 DeepSeek 对话（RAG / 五步法脚本）。"""
from __future__ import annotations

import os

from src.charles.models import deepseek_chat_model


def invoke_text(llm, prompt: str) -> str:
    out = llm.invoke(prompt)
    if hasattr(out, "content"):
        return str(out.content)
    return str(out)


def build_deepseek_chat_llm(model: str | None = None, temperature: float = 0.3):
    from langchain_openai import ChatOpenAI

    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置 DEEPSEEK_API_KEY")
    name = (model or "").strip() or deepseek_chat_model()
    return ChatOpenAI(
        model=name,
        api_key=api_key,
        base_url="https://api.deepseek.com",
        temperature=temperature,
        max_retries=2,
    )
