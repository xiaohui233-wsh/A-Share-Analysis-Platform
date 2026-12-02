# -*- coding: utf-8 -*-
"""Charles / 技能脚本的模型名：以 settings.yaml 为准，环境变量可覆盖。"""
from __future__ import annotations

import os

from src.config import load_settings


def deepseek_chat_model() -> str:
    name = os.environ.get("LLM_MODEL", "").strip()
    if name:
        return name
    settings = load_settings()
    return settings["llm"]["providers"]["deepseek"]["model"]


def dashscope_chat_model() -> str:
    name = os.environ.get("DASHSCOPE_CHAT_MODEL", "").strip()
    if name:
        return name
    settings = load_settings()
    cfg = settings["llm"]["providers"]["dashscope"]
    return (cfg.get("model") or "").strip() or "qwen-plus"


def embedding_model() -> str:
    """统一嵌入模型配置入口。"""
    settings = load_settings()
    return settings["charles"]["embedding_model"]


def siliconflow_embeddings():
    """硅基流动 OpenAI 兼容嵌入对象；换模型必须重建索引。"""
    from langchain_openai import OpenAIEmbeddings

    charles = load_settings().get("charles") or {}
    key_env = charles["siliconflow_api_key_env"]
    api_key = os.getenv(key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"知识库向量化和检索需要 {key_env}（硅基流动），请配置本机环境变量")
    model = embedding_model()
    embeddings = OpenAIEmbeddings(
        model=model,
        api_key=api_key,
        base_url=charles["siliconflow_base_url"],
        check_embedding_ctx_length=False,
    )
    return embeddings, model
