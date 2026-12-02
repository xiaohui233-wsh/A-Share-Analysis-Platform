# -*- coding: utf-8 -*-
"""研究引擎的流式封装：懒加载 bot，把 token 与工具事件交给聊天页消费。

沿用 nanobot 的 AgentHook 接口，把工具调用、工具结果与最终回答作为事件产出；
Gradio 与原生页面都按事件推进状态，避免一次性等完整回答导致显示不全。
"""
from __future__ import annotations

import asyncio
import json
import threading
import traceback
from collections.abc import AsyncIterator

_LOCK = threading.Lock()
_CACHE: dict = {"bot": None, "error": ""}


def ensure_bot():
    """加载研究助手；同一进程内只装一次，失败后保留原因便于页面提示。"""
    with _LOCK:
        if _CACHE["bot"] is not None:
            return _CACHE["bot"]
        if _CACHE["error"]:
            raise RuntimeError(_CACHE["error"])
        from src.agent.build import build_bot

        try:
            bot = build_bot()
        except Exception as exc:
            _CACHE["error"] = (
                f"加载分析引擎失败: {type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            )
            raise RuntimeError(_CACHE["error"]) from exc
        _CACHE["bot"] = bot
        return bot


def loaded_bot():
    """返回已经加载好的引擎；未加载返回 None，供会话缓存失效时使用而不触发重加载。"""
    return _CACHE["bot"]


def _format_args(raw_args) -> str:
    try:
        if isinstance(raw_args, dict):
            return json.dumps(raw_args, ensure_ascii=False, indent=2)
        return str(raw_args)
    except Exception:
        return str(raw_args)


class _CollectorHook:
    """把工具事件塞进 asyncio 队列，token 流由 process_direct 的 on_stream 回调。"""

    def __init__(self, q: asyncio.Queue):
        self._q = q
        self._tool_count = 0

    def wants_streaming(self) -> bool:
        return False

    async def before_iteration(self, context) -> None:
        pass

    async def on_stream(self, context, delta: str) -> None:
        pass

    async def on_stream_end(self, context, *, resuming: bool) -> None:
        pass

    async def before_execute_tools(self, context) -> None:
        for tc in context.tool_calls:
            self._tool_count += 1
            self._q.put_nowait({
                "type": "tool",
                "id": getattr(tc, "id", f"_auto_{self._tool_count}"),
                "name": getattr(tc, "name", "?"),
                "args": _format_args(getattr(tc, "arguments", {})),
            })

    async def after_iteration(self, context) -> None:
        results = getattr(context, "tool_results", None) or []
        calls = getattr(context, "tool_calls", None) or []
        for call, res in zip(calls, results):
            content = res
            if hasattr(res, "content"):
                content = getattr(res, "content")
            elif isinstance(res, dict):
                content = res.get("content", res)
            self._q.put_nowait({
                "type": "tool_result",
                "id": getattr(call, "id", None),
                "output": str(content)[:4000],
            })

    def finalize_content(self, context, content):
        return content


async def stream_chat(message: str, session_key: str) -> AsyncIterator[dict]:
    """跑一轮分析并流式产出事件：token / tool / tool_result / done / error。"""
    bot = await asyncio.to_thread(ensure_bot)
    q: asyncio.Queue = asyncio.Queue()
    hook = _CollectorHook(q)
    loop_obj = bot._loop
    prev_hooks = loop_obj._extra_hooks
    loop_obj._extra_hooks = [hook]
    stream_text = ""

    async def _on_stream(delta: str) -> None:
        nonlocal stream_text
        if delta:
            stream_text += delta
            await q.put({"type": "token", "data": delta})

    async def _runner() -> None:
        try:
            response = await loop_obj.process_direct(
                message, session_key=session_key, on_stream=_on_stream
            )
            content = (response.content if response else None) or stream_text
            await q.put({"type": "done", "data": content})
        except Exception as exc:
            await q.put({"type": "error", "data": f"{type(exc).__name__}: {exc}"})
        finally:
            loop_obj._extra_hooks = prev_hooks

    task = asyncio.create_task(_runner())
    try:
        while True:
            event = await q.get()
            yield event
            if event["type"] in ("done", "error"):
                break
    finally:
        if not task.done():
            task.cancel()
