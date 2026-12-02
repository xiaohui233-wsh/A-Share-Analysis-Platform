# -*- coding: utf-8 -*-
"""
数据库与 LLM 配置。

敏感值一律来自环境变量，settings.yaml 只放结构性参数（库名、表名、批次大小）。
加载顺序：先读项目根 .env（若存在）到 os.environ，再读 os.environ。
与 tushare_client.py 读 TUSHARE_TOKEN 的做法保持一致：缺失即显式报错，不做兜底。
"""
from __future__ import annotations

import os

from dotenv import dotenv_values

from src.paths import ROOT

ENV_FILE = ROOT / ".env"

# 进程内只加载一次，避免重复 IO
_loaded = False


def load_env() -> None:
    """把 .env 中的键值注入 os.environ（不覆盖已存在的系统环境变量）。"""
    global _loaded
    if _loaded:
        return
    if ENV_FILE.exists():
        for key, value in dotenv_values(ENV_FILE).items():
            if value is None:
                continue
            # 系统环境变量优先，.env 只补缺
            os.environ.setdefault(key, value)
    _loaded = True


def _require(name: str) -> str:
    load_env()
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"未找到环境变量 {name}，请在项目根 .env 中配置（参考 .env.example）"
        )
    return value


def db_config(settings: dict, include_database: bool = True) -> dict:
    """返回 pymysql 连接参数。include_database=False 用于建库前的连接。"""
    load_env()
    cfg = settings["db"]
    conn = {
        "host": _require("MYSQL_HOST"),
        "port": int(os.getenv("MYSQL_PORT", cfg["port"])),
        "user": _require("MYSQL_USER"),
        "password": _require("MYSQL_PASSWORD"),
        "charset": cfg["charset"],
    }
    if include_database:
        conn["database"] = cfg["database"]
    return conn


def llm_config(settings: dict) -> dict:
    """解析当前 provider 的调用参数。

    provider 取 settings.llm.provider，可被环境变量 LLM_PROVIDER 覆盖；模型名可被 LLM_MODEL 覆盖；
    base_url 可被 {PROVIDER}_BASE_URL 覆盖。provider 未登记、base_url 未填或密钥缺失均显式报错，不做兜底。
    """
    load_env()
    cfg = settings["llm"]
    provider = os.getenv("LLM_PROVIDER") or cfg["provider"]
    prov = (cfg.get("providers") or {}).get(provider)
    if not prov:
        raise RuntimeError(f"settings.yaml::llm.providers 没有登记 provider '{provider}'")
    base_url = os.getenv(f"{provider.upper()}_BASE_URL") or prov["base_url"]
    if not base_url:
        raise RuntimeError(
            f"provider '{provider}' 的 base_url 未配置：该端点含地域与业务空间 ID，"
            f"请在 settings.yaml::llm.providers.{provider}.base_url 或环境变量 "
            f"{provider.upper()}_BASE_URL 填写"
        )
    return {
        "provider": provider,
        "api_key": _require(prov["api_key_env"]),
        "base_url": base_url,
        "model": os.getenv("LLM_MODEL") or prov["model"],
        "timeout": cfg["timeout"],
        "max_retries": cfg["max_retries"],
        # 空串表示该 provider 没有独立检索接口，由调用方显式报错而不静默降级
        "search_api_path": prov.get("search_api_path") or "",
        "search": cfg.get("search") or {},
    }
