# -*- coding: utf-8 -*-
"""技能脚本用 OpenAI 兼容对话客户端（默认跟 settings.yaml llm.provider）。"""
from __future__ import annotations

from openai import OpenAI

from src.config import load_settings
from src.db.config import llm_config


def openai_from_settings() -> tuple[OpenAI, str]:
    settings = load_settings()
    cfg = llm_config(settings)
    client = OpenAI(
        api_key=cfg["api_key"],
        base_url=cfg["base_url"],
        timeout=cfg["timeout"],
        max_retries=cfg["max_retries"],
    )
    return client, cfg["model"]
