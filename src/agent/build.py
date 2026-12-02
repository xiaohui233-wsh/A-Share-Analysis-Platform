# -*- coding: utf-8 -*-
"""
构建本平台的 Agent：nanobot 内核 + charles 工作区（技能与 AGENTS.md）+ 自定义工具。

与 third_party 里的 charles-nanobot/agent.py 相比，这里做三件事：
1. 工作区仍指向 charles-nanobot，沿用它的技能与身份文档；
2. 关掉框架自带的 Tavily 检索，联网统一走本平台的检索接口（DeepSeek /v1/tools/search）；
3. 注册 query_company_data / search_local_news / search_knowledge_base / web_search。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from src.agent import NANOBOT_ROOT, WORKSPACE
from src.config import load_settings

if sys.platform == "win32":
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from src.agent.tools import register_all
from src.paths import ROOT

from nanobot.agent.hook import AgentHook, AgentHookContext
from nanobot.agent.loop import AgentLoop
from nanobot.bus.queue import MessageBus
from nanobot.config.loader import load_config
from nanobot.nanobot import Nanobot, _make_provider


class ToolTraceHook(AgentHook):
    """把工具调用打到控制台，便于确认每一轮到底调了什么。"""

    async def before_execute_tools(self, ctx: AgentHookContext) -> None:
        for call in ctx.tool_calls:
            print(f"  [{call.name}] {str(call.arguments)[:160]}", flush=True)


def _load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_file)


def _inject_time_context() -> None:
    """把当前日期写进工作区记忆文件，避免模型把已发生的事说成未来。"""
    memory_file: Path = WORKSPACE / "memory" / "MEMORY.md"
    memory_file.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    weekday = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"][now.weekday()]
    memory_file.write_text(
        "## 当前时间\n\n"
        f"今天是 {now:%Y年%m月%d日} {weekday}。\n"
        "历史数据与当期数据的区别要在表述里写清楚，不把已发生的事当作未来。\n\n"
        "## 检索优先级\n\n"
        "先查本地：query_company_data（本地 MySQL 行情/财务/同业/公告/新闻情感）、"
        "search_local_news（本地舆情）、search_knowledge_base（本地 RAG）。\n"
        "本地已能回答时不要调用 web_search；只有本地缺少时效信息才联网，并在回答中附链接。\n\n"
        "## 输出要求\n\n"
        "普通问题直接回答；常规报告也不必读技能文件，只有明确要求「五步法/深度研究」才展开。\n"
        "默认 600-1200 字；用户明确要报告时 1500-2000 字，最多一张表，"
        "按结论、三条关键证据、三条风险组织，达到要点就停；单轮工具调用不超过 8 次。\n",
        encoding="utf-8",
    )


def _apply_provider(config) -> None:
    """按 config.json 里的 provider 填 key 与模型名。"""
    provider = (config.agents.defaults.provider or "deepseek").strip().lower()
    if provider == "dashscope":
        api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("DASHSCOPE_API_KEY 未设置")
        config.providers.dashscope.api_key = api_key
        return

    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY 未设置")
    config.providers.deepseek.api_key = api_key
    if not config.providers.deepseek.api_base:
        config.providers.deepseek.api_base = "https://api.deepseek.com"
    config.agents.defaults.provider = "deepseek"
    try:
        from src.charles.models import deepseek_chat_model

        config.agents.defaults.model = deepseek_chat_model()
    except Exception:  # 模型名取不到时退回 config.json 里的默认值
        pass


def build_bot() -> Nanobot:
    """构建研究助手；同一进程内复用同一个实例（见 src/agent/stream.py 的缓存）。"""
    _load_env()
    config = load_config(WORKSPACE / "config.json")
    _apply_provider(config)

    # 平台统一管模型参数：settings.yaml::agent 覆盖 config.json 的默认值
    agent_cfg = load_settings()["agent"]
    defaults = config.agents.defaults
    defaults.temperature = float(agent_cfg["temperature"])
    defaults.max_tokens = int(agent_cfg["max_tokens"])
    defaults.context_window_tokens = int(agent_cfg["context_window_tokens"])
    defaults.max_tool_iterations = int(agent_cfg["max_tool_iterations"])
    defaults.max_tool_result_chars = int(agent_cfg["max_tool_result_chars"])

    # 联网检索改由自定义 web_search 提供，框架自带的 Tavily 链路整条关掉，
    # 避免出现一个永远失败的同名工具。
    config.tools.web.enable = False
    defaults.workspace = str(WORKSPACE)

    loop = AgentLoop(
        bus=MessageBus(),
        provider=_make_provider(config),
        workspace=WORKSPACE,
        model=defaults.model,
        max_iterations=defaults.max_tool_iterations,
        context_window_tokens=defaults.context_window_tokens,
        max_tool_result_chars=defaults.max_tool_result_chars,
        web_config=config.tools.web,
        exec_config=config.tools.exec,
        restrict_to_workspace=False,
        timezone=defaults.timezone,
    )

    names = register_all(loop)
    # 只保留本平台的数据工具：去掉 read_file / exec 等通用工具，
    # 避免模型读技能文件、执行命令，几轮就耗尽工具迭代次数。
    allowed = set(names)
    for name in list(loop.tools.tool_names):
        if name not in allowed:
            loop.tools.unregister(name)
    print(f"[agent] 已注册工具: {', '.join(loop.tools.tool_names)}", flush=True)
    _inject_time_context()
    return Nanobot(loop)


__all__ = ["build_bot", "ToolTraceHook", "NANOBOT_ROOT", "WORKSPACE"]
