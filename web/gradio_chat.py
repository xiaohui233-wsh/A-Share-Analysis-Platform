# -*- coding: utf-8 -*-
"""
AI分析页：Gradio 聊天界面 + 本平台流式后端。

保留原来的 Gradio 技术框架，工具调用折叠、流式状态与最终回答由
src.agent.stream 提供；右侧展示数据源、推荐提问与可生成报告。
"""
from __future__ import annotations

import asyncio
import html
import json
import threading
import time
import uuid
from datetime import datetime

import gradio as gr

from src.agent import WORKSPACE
from src.agent.stream import ensure_bot, loaded_bot, stream_chat
from src.collect.company import resolve_company
from src.config import load_settings
from src.report import builder
from src.report.consolidate import build_chat_report, build_report_title, ensure_report_title
from src.web.report_api import _matter

_SESSION = {"id": datetime.now().strftime("%Y%m%d_%H%M%S_%f")}
_TURNS: list[dict] = []
_TASKS: dict[str, dict] = {}
_TASK_LOCK = threading.Lock()
_LAST_TASK_ID = {"id": ""}
_RUNNING: dict[str, asyncio.Task] = {}
_SEGMENT_LOCK = threading.Lock()
_SEGMENT_ID = {"id": 0}
_SEGMENT_TURNS: list[dict] = []

_REPORT_MARKERS = (
    "报告", "简报", "提纲", "深度研究", "行业对比",
    "财务分析", "业绩点评", "公告解读",
)
_SOFT_REPORT_MARKERS = ("公告", "舆情")
_REPORT_VERBS = ("梳理", "生成", "输出", "写", "一份", "分析")


def _is_report_request(message: str) -> bool:
    """判断一句话是否在开启一份新报告，而不是对上一份报告的追问。"""
    text = (message or "").strip()
    if any(marker in text for marker in _REPORT_MARKERS):
        return True
    return any(marker in text for marker in _SOFT_REPORT_MARKERS) and any(
        verb in text for verb in _REPORT_VERBS
    )


def _begin_segment(message: str) -> int:
    """报告请求开启新段；普通追问沿用当前段的编号。"""
    with _SEGMENT_LOCK:
        if _is_report_request(message):
            _SEGMENT_ID["id"] += 1
            _SEGMENT_TURNS.clear()
        return _SEGMENT_ID["id"]


def _append_segment_turn(segment_id: int, message: str, final: str) -> None:
    """只把当前报告段的回答写进段；旧任务完成后不会污染新段。"""
    with _SEGMENT_LOCK:
        if segment_id != _SEGMENT_ID["id"]:
            return
        _SEGMENT_TURNS.extend([
            {"role": "user", "content": message},
            {"role": "assistant", "content": final},
        ])


def _segment_snapshot() -> list[dict]:
    with _SEGMENT_LOCK:
        return [dict(t) for t in _SEGMENT_TURNS]


class _BackgroundLoop:
    """单例后台 event loop：Gradio 生成器在同步线程里消费队列，agent 在 loop 里跑。"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="ai-analysis-loop")
        self._thread.start()
        self._ready.wait(timeout=5)

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self._ready.set()
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)


_BG = _BackgroundLoop()


def _truncate(text, limit: int = 1200) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit] + "\n…（已截断）"


def _tool_label(name: str) -> str:
    return {
        "query_company_data": "本地财务/行情",
        "search_local_news": "本地舆情",
        "search_knowledge_base": "本地知识库",
        "web_search": "联网检索",
    }.get(name, name)


def _status_html(status: str, elapsed: int, tools: list[dict]) -> str:
    parts: list[str] = []
    if status:
        parts.append(
            f"<div class='ai-status'><span class='ai-dot'></span>"
            f"{html.escape(status)} · {elapsed}s</div>"
        )
    for tool in tools:
        body = tool.get("output") or tool.get("args") or ""
        parts.append(
            f"<details class='ai-tool'><summary>工具：{html.escape(tool.get('name') or '')}</summary>"
            f"<pre>{html.escape(_truncate(body))}</pre></details>"
        )
    return "".join(parts)


def _new_task(task_id: str, message: str, segment_id: int) -> None:
    now = time.time()
    with _TASK_LOCK:
        _TASKS[task_id] = {
            "task_id": task_id,
            "message": message,
            "session": _SESSION["id"],
            "segment_id": segment_id,
            "status": "running",
            "status_text": "正在理解问题…",
            "tools": [],
            "final": "",
            "error": "",
            "chars": 0,
            "started": now,
        }
        _LAST_TASK_ID["id"] = task_id


def _task_snapshot(task_id: str) -> dict | None:
    with _TASK_LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return None
        return {**task, "tools": [dict(t) for t in task["tools"]]}


def _update_task(task_id: str, **fields) -> None:
    with _TASK_LOCK:
        task = _TASKS.get(task_id)
        if task:
            task.update(fields)


def _add_tool(task_id: str, event: dict) -> None:
    with _TASK_LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return
        task["tools"].append({
            "id": event.get("id"),
            "name": event.get("name"),
            "args": event.get("args"),
            "output": "",
        })
        task["status_text"] = (
            f"正在检索：{_tool_label(event.get('name'))}（第 {len(task['tools'])} 次）"
        )


def _set_tool_output(task_id: str, tool_id, output: str) -> None:
    with _TASK_LOCK:
        task = _TASKS.get(task_id)
        if not task:
            return
        for tool in reversed(task["tools"]):
            if tool.get("id") == tool_id:
                tool["output"] = output
                break
        task["status_text"] = "已获取数据，继续分析…"


def _render_task(task: dict) -> str:
    running = task.get("status") == "running"
    elapsed = int(time.time() - task.get("started", time.time())) if running else 0
    body = _status_html(
        task.get("status_text") if running else "",
        elapsed,
        task.get("tools") or [],
    )
    if task.get("final"):
        body += "\n\n" + task["final"]
    if task.get("status") == "stopped":
        body += "\n\n（已停止生成）"
    elif task.get("error"):
        body += f"\n\n[异常] {html.escape(task['error'])}"
    return body


def _task_history(task: dict) -> list:
    return [
        {"role": "user", "content": task["message"]},
        {"role": "assistant", "content": _render_task(task)},
    ]


def _history_messages(task: dict | None = None, include_task: bool = False) -> list:
    """把服务端保存的已完成轮次还原成聊天记录，切换页面后可恢复。"""
    messages = [{"role": t["role"], "content": t["content"]} for t in _TURNS]
    if include_task and task:
        messages.extend(_task_history(task))
    return messages


def start_analysis(message: str) -> str:
    """把一轮分析放到后台任务里，页面断开也不影响继续执行。"""
    segment_id = _begin_segment(message)
    task_id = uuid.uuid4().hex[:8]
    _new_task(task_id, message, segment_id)

    async def _run() -> None:
        try:
            async for event in stream_chat(message, session_key=f"ui:{_SESSION['id']}"):
                kind = event.get("type")
                if kind == "token":
                    with _TASK_LOCK:
                        task = _TASKS.get(task_id)
                        if task:
                            task["chars"] += len(event.get("data") or "")
                            task["status_text"] = (
                                f"正在撰写回答…（已生成 {task['chars']} 字）"
                            )
                elif kind == "tool":
                    _add_tool(task_id, event)
                elif kind == "tool_result":
                    _set_tool_output(task_id, event.get("id"), event.get("output") or "")
                elif kind == "done":
                    final = event.get("data") or ""
                    _update_task(task_id, status="done", final=final, status_text="")
                    task = _task_snapshot(task_id)
                    if final and task and task.get("session") == _SESSION["id"]:
                        _append_segment_turn(segment_id, message, final)
                        _TURNS.extend([
                            {"role": "user", "content": message},
                            {"role": "assistant", "content": final},
                        ])
                elif kind == "error":
                    _update_task(
                        task_id, status="error", status_text="",
                        error=event.get("data") or "分析失败",
                    )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _update_task(
                task_id, status="error", status_text="",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def _launch() -> None:
        running = asyncio.create_task(_run())
        with _TASK_LOCK:
            _RUNNING[task_id] = running
        try:
            await running
        except asyncio.CancelledError:
            _update_task(task_id, status="stopped", status_text="", error="")
        else:
            task = _task_snapshot(task_id)
            if task and task["status"] == "running":
                _update_task(task_id, status="done", status_text="")
        finally:
            with _TASK_LOCK:
                _RUNNING.pop(task_id, None)

    _BG.submit(_launch())
    return task_id


def stop_analysis(task_id: str) -> bool:
    """停止当前后台分析任务。"""
    with _TASK_LOCK:
        running = _RUNNING.get(task_id)
        task = _TASKS.get(task_id)
        if task and task["status"] == "running":
            task["status_text"] = "正在停止…"
    if running:
        _BG.loop.call_soon_threadsafe(running.cancel)
        return True
    return False


def stop_last_analysis() -> str:
    """停止按钮：取消最近一次分析。"""
    task_id = _LAST_TASK_ID.get("id") or ""
    if not task_id:
        return "当前没有正在运行的分析。"
    if stop_analysis(task_id):
        return "正在停止当前分析…"
    return "当前没有正在运行的分析。"


def chat_stream(message: str, history: list):
    """页面生成器：只读后台任务状态，页面断开后任务仍在后台继续。"""
    message = (message or "").strip()
    if not message:
        yield history, "", gr.update()
        return

    task_id = start_analysis(message)
    history = history or []
    if not history:
        history = _history_messages()
    history.append({"role": "user", "content": message})
    history.append({"role": "assistant", "content": _render_task(_task_snapshot(task_id))})
    yield history, "", gr.update()

    while True:
        task = _task_snapshot(task_id)
        if not task:
            break
        history[-1]["content"] = _render_task(task)
        yield history, "", gr.update()
        if task["status"] in ("done", "error", "stopped"):
            break
        time.sleep(0.5)
    yield history, "", _history_list_update(_current_session_key())


def resume_last_task():
    """页面重新打开时恢复完整对话；仍在跑就继续显示进度。"""
    task_id = _LAST_TASK_ID.get("id") or ""
    task = _task_snapshot(task_id)
    if not task:
        yield _history_messages()
        return
    while True:
        task = _task_snapshot(task_id)
        if not task:
            yield _history_messages()
            return
        running = task["status"] == "running"
        yield _history_messages(
            task, include_task=running or task["status"] in ("error", "stopped")
        )
        if not running:
            return
        time.sleep(0.5)


def new_analysis():
    """开始新一轮分析：清空当前对话、报告段与历史。"""
    _TURNS.clear()
    _LAST_TASK_ID["id"] = ""
    with _SEGMENT_LOCK:
        _SEGMENT_ID["id"] += 1
        _SEGMENT_TURNS.clear()
    _SESSION["id"] = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return [], "", _history_list_update(reset=True)


def _current_session_key() -> str:
    return f"ui:{_SESSION['id']}"


def _session_manager():
    """会话沿用 nanobot 的 SessionManager，读写工作区 sessions 目录。"""
    import nanobot  # noqa: F401  先完成包初始化，避免直接导入子模块触发循环导入
    from nanobot.session.manager import SessionManager

    return SessionManager(WORKSPACE)


def _plain_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


def _format_tool_args(raw_args) -> str:
    try:
        if isinstance(raw_args, dict):
            return json.dumps(raw_args, ensure_ascii=False, indent=2)
        return str(raw_args)
    except (TypeError, ValueError):
        return str(raw_args)


def _session_brief(path: str) -> tuple[str, str]:
    """读会话文件：标题取第一条用户提问，时间取最近一次更新时间。"""
    title = ""
    updated = ""
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline().strip()
            if first:
                meta = json.loads(first)
                if meta.get("_type") == "metadata":
                    updated = str(meta.get("updated_at") or "")
            for line in f:
                if '"role": "user"' not in line:
                    continue
                data = json.loads(line)
                if data.get("role") != "user":
                    continue
                title = " ".join(_plain_text(data.get("content")).split())
                if title:
                    break
    except (OSError, json.JSONDecodeError):
        return "", ""
    return title, updated


def _fmt_session_time(raw: str) -> str:
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw).strftime("%m-%d %H:%M")
    except ValueError:
        return raw[:16].replace("T", " ")


def _history_choice_pairs() -> list[tuple[str, str]]:
    """按最近更新列出已保存的会话，value 为完整 session_key。"""
    items: list[tuple[str, str, str]] = []
    for info in _session_manager().list_sessions():
        key = str(info.get("key") or "")
        if not key.startswith("ui:"):
            continue
        title, updated = _session_brief(str(info.get("path") or ""))
        if not title:
            continue
        updated = updated or str(info.get("updated_at") or "")
        short = title if len(title) <= 40 else title[:40] + "…"
        clock = _fmt_session_time(updated)
        label = f"{short}  ·  {clock}" if clock else short
        items.append((updated, label, key))
    items.sort(key=lambda row: row[0], reverse=True)
    return [(label, value) for _, label, value in items]


def _history_list_update(selected: str | None = None, *, reset: bool = False):
    """刷新历史列表：reset 清空选中；selected 不在新列表时也清空。"""
    pairs = _history_choice_pairs()
    if reset:
        return gr.update(choices=pairs, value=None)
    if selected is None:
        return gr.update(choices=pairs)
    keys = {value for _, value in pairs}
    return gr.update(choices=pairs, value=selected if selected in keys else None)


def refresh_history_list():
    return _history_list_update(_current_session_key())


def _messages_to_chatbot(messages: list) -> list:
    """把会话消息还原成聊天记录：用户气泡、工具折叠、最终回答。"""
    history: list[dict] = []
    pending: list[dict] = []

    def flush() -> None:
        if pending:
            history.append({"role": "assistant", "content": _status_html("", 0, pending)})

    for msg in messages:
        role = msg.get("role")
        if role == "user":
            flush()
            pending.clear()
            history.append({"role": "user", "content": _plain_text(msg.get("content"))})
            continue
        if role == "assistant":
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                for call in tool_calls:
                    fn = call.get("function") if isinstance(call, dict) else None
                    fn = fn if isinstance(fn, dict) else {}
                    pending.append({
                        "id": call.get("id") if isinstance(call, dict) else None,
                        "name": fn.get("name") or "工具",
                        "args": _format_tool_args(fn.get("arguments", "")),
                        "output": "",
                    })
                continue
            content = _plain_text(msg.get("content"))
            body = _status_html("", 0, pending)
            pending.clear()
            history.append({
                "role": "assistant",
                "content": f"{body}\n\n{content}" if body else content,
            })
            continue
        if role == "tool":
            output = _truncate(_plain_text(msg.get("content")), 800)
            call_id = msg.get("tool_call_id")
            target = next((t for t in pending if call_id and t.get("id") == call_id), None)
            if target is None:
                name = msg.get("name")
                target = next(
                    (t for t in pending if not t.get("output") and (not name or t.get("name") == name)),
                    None,
                )
            if target is not None:
                target["output"] = output
    flush()
    return history


def _switch_session(key: str, messages: list) -> list:
    """切换活动会话：旧任务不再写入，历史回放到聊天区。"""
    _SESSION["id"] = key[3:] if key.startswith("ui:") else key
    _LAST_TASK_ID["id"] = ""
    with _SEGMENT_LOCK:
        _SEGMENT_ID["id"] += 1
        _SEGMENT_TURNS.clear()
    history = _messages_to_chatbot(messages)
    _TURNS.clear()
    _TURNS.extend(history)
    return history


def load_history_session(choice: str):
    """点历史项回放该会话；后续提问沿同一条会话继续。"""
    key = (choice or "").strip()
    if not key.startswith("ui:"):
        return gr.update(), ""
    # 刷新列表会把当前会话选上，这种选中不重新读盘，避免覆盖正在显示的回答。
    if key == _current_session_key():
        return gr.update(), ""
    bot = loaded_bot()
    manager = bot._loop.sessions if bot is not None else _session_manager()
    manager.invalidate(key)
    session = manager.get_or_create(key)
    history = _switch_session(key, session.messages)
    return history, f"已打开历史对话（{len(session.messages)} 条记录），继续提问会接着这条会话。"


def save_report(history: list):
    """整理当前报告段：从最近一次报告请求到当前回答，多轮去重且不合并上一份报告。"""
    last = _task_snapshot(_LAST_TASK_ID.get("id") or "")
    if last and last.get("status") == "running":
        yield "当前回答还在生成，等结束后再保存。"
        return
    turns = _segment_snapshot()
    if not turns or turns[-1].get("role") != "assistant" or not turns[-1].get("content"):
        yield "当前报告段还没有完整回答，等回答结束后再保存。"
        return
    rounds = len(turns) // 2
    yield f"正在整理当前报告段（{rounds} 轮问答），会自动去重并统一前后口径…"
    settings = load_settings()
    question = next((t["content"] for t in turns if t["role"] == "user"), "")
    code, name = resolve_company(settings, question)
    try:
        content = build_chat_report(settings, code, name, turns)
        fallback = _matter(question, code, name)
        title = build_report_title(settings, code, name, turns, fallback)
        content = ensure_report_title(content, title)
        report_id = builder.save_report(settings, code, "chat", title, content)
    except Exception as exc:
        yield f"保存失败：{type(exc).__name__}: {exc}"
        return
    yield (
        f"已保存报告 #{report_id}：**{title}**"
        f"（当前报告段 {rounds} 轮，不会合并上一份报告）。"
    )


_COVER = """
<div style="padding:16px;border-radius:8px;background:#f3efe6;border:1px solid #d9d2c6;">
  <div style="font-size:20px;font-weight:600;color:#2c2824;margin-bottom:6px;">AI分析</div>
  <div style="font-size:12.5px;color:#6f6860;line-height:1.7;">
    本地财务、行情、同业、公告、舆情 + 知识库；本地缺失的时效信息才联网。
  </div>
</div>
"""

_CAPABILITIES = """
<div style="margin-top:14px;padding:14px 16px;border-radius:8px;background:#faf8f3;border:1px solid #e2ded6;">
  <div style="font-size:12px;color:#6f6860;font-weight:600;margin-bottom:8px;">数据源与能力</div>
  <div style="font-size:12.5px;color:#524c46;line-height:1.9;">
    本地 MySQL：财务、行情、同业、公告、舆情情感标注<br/>
    本地知识库：年报、研报、公告原文检索<br/>
    联网搜索：仅在本地缺少时效信息时使用
  </div>
</div>
"""

_TIPS = """
- 先在「采集」完成入库与向量化。
- 回答基于本地数据，本地没有的时效信息才联网。
- 「保存为报告」会整理当前报告段（从最近一次报告请求开始），自动去重、统一前后口径；不会合并上一份报告。
- 「停止」可中止当前生成，「开启新对话」会清空当前对话。
- 「历史对话」列出已保存的会话，点一条即可回看并接着追问。
"""

_CSS = """
.gradio-container {
  background: #e7e2d8 !important;
  color: #2c2824 !important;
  font-family: "Noto Sans SC", "Microsoft YaHei UI", sans-serif !important;
}
.ai-status {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #6f6860;
  font-size: 12.5px;
  margin-bottom: 6px;
}
.ai-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #3f4a3c;
  display: inline-block;
  animation: ai-pulse 1.2s infinite ease-in-out;
}
@keyframes ai-pulse {
  0%, 100% { opacity: .25; transform: scale(.8); }
  50% { opacity: 1; transform: scale(1.15); }
}
.ai-tool { margin: 4px 0; font-size: 12px; color: #6f6860; }
.ai-tool summary { cursor: pointer; }
.ai-tool pre { white-space: pre-wrap; word-break: break-word; font-size: 11.5px; color: #524c46; }
.ai-hint { font-size: 12px; color: #6f6860; margin: 2px 0 6px; }
.ai-history {
  width: 100% !important;
  max-height: 300px !important;
  overflow-y: auto !important;
  padding: 4px !important;
}
.ai-history .wrap:not(.hide),
.ai-history [role="radiogroup"] {
  display: flex !important;
  flex-direction: column !important;
  flex-wrap: nowrap !important;
  gap: 6px !important;
  width: 100% !important;
  overflow: visible !important;
}
.ai-history label {
  display: block !important;
  width: 100% !important;
  box-sizing: border-box !important;
  margin: 0 !important;
  padding: 8px 10px !important;
  font-size: 12.5px !important;
  line-height: 1.45 !important;
  color: #2c2824 !important;
  background: #faf8f3 !important;
  border: 1px solid #e2ded6 !important;
  border-radius: 6px !important;
  cursor: pointer;
}
.ai-history label input {
  position: absolute !important;
  opacity: 0 !important;
  width: 0 !important;
  height: 0 !important;
  margin: 0 !important;
  pointer-events: none;
}
.ai-history label span {
  display: block !important;
  width: 100% !important;
  min-width: 0 !important;
  white-space: nowrap !important;
  overflow: hidden !important;
  text-overflow: ellipsis !important;
}
.ai-history label:has(input:checked) {
  background: #eceae4 !important;
  border-color: #6f6860 !important;
}
"""


def _warm_engine() -> None:
    """启动时预热研究引擎，避免第一次提问再等模型与技能加载。"""
    try:
        ensure_bot()
    except Exception:
        pass


def resolve_company_field(value: str) -> str:
    """把输入的简称补全为代码+名称；识别不到时保留原输入。"""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        code, name = resolve_company(load_settings(), value)
    except Exception:
        return value
    return f"{code} {name}".strip() if code else value


def load_company(request: gr.Request) -> str:
    """从父页面传入的 ts_code 恢复最近公司，供报告按钮拼接提示词。"""
    raw = (request.query_params.get("ts_code") or "").strip()
    return resolve_company_field(raw) if raw else ""


def report_prompt(company: str, prompt: str) -> str:
    """报告提示词统一带上公司，避免只给分析任务却不知道分析谁。"""
    company = (company or "").strip()
    if not company:
        return "请先填写公司代码或名称，再选择报告类型。"
    return f"分析 {resolve_company_field(company)}：{prompt}"


def make_report_click(prompt: str):
    """给每个报告按钮绑定固定提示词，Gradio 只看到一个公司输入。"""
    def _click(company: str) -> str:
        return report_prompt(company, prompt)

    return _click


def build_chat_app() -> gr.Blocks:
    """供 FastAPI mount_gradio_app 使用。"""
    threading.Thread(target=_warm_engine, name="ai-analysis-warm", daemon=True).start()
    chat_cfg = load_settings().get("chat") or {}
    suggestions = [str(x) for x in chat_cfg.get("suggestions") or []]
    report_types = list(chat_cfg.get("report_types") or [])

    with gr.Blocks(
        title="AI分析",
        theme=gr.themes.Soft(
            primary_hue="stone",
            secondary_hue="stone",
            neutral_hue="stone",
            font=["Noto Sans SC", "Microsoft YaHei UI", "sans-serif"],
        ),
        analytics_enabled=False,
        css=_CSS,
    ) as app:
        with gr.Row(equal_height=False):
            with gr.Column(scale=4, min_width=520):
                chatbot = gr.Chatbot(
                    label=None,
                    height=620,
                    type="messages",
                    show_copy_button=True,
                    render_markdown=True,
                    sanitize_html=False,
                    show_label=False,
                    elem_classes=["ai-chatbot"],
                )
                with gr.Row():
                    msg = gr.Textbox(
                        placeholder="问财务、舆情、公告、行业对比，或让 AI 生成一份报告……",
                        lines=2,
                        max_lines=6,
                        show_label=False,
                        container=False,
                        scale=8,
                    )
                    send = gr.Button("发送", variant="primary", scale=1, min_width=80)
                with gr.Row():
                    new_btn = gr.Button("开启新对话", variant="secondary", size="sm")
                    stop_btn = gr.Button("停止", variant="stop", size="sm")
                    save = gr.Button("保存为报告", variant="secondary", size="sm")
                status = gr.Markdown("", container=False)

            with gr.Column(scale=0, min_width=320):
                gr.HTML(_COVER)
                with gr.Accordion("历史对话", open=True):
                    history_list = gr.Radio(
                        choices=_history_choice_pairs(),
                        value=None,
                        show_label=False,
                        container=False,
                        elem_classes=["ai-history"],
                    )
                    refresh_btn = gr.Button("刷新列表", variant="secondary", size="sm")
                gr.HTML(_CAPABILITIES)
                if suggestions:
                    with gr.Accordion("推荐提问", open=True):
                        gr.Examples(examples=[[s] for s in suggestions], inputs=[msg], label="")
                if report_types:
                    with gr.Accordion("可生成报告", open=True):
                        company = gr.Textbox(
                            label="公司代码/名称",
                            placeholder="如 600519 / 贵州茅台",
                            info="输入简称后按回车或点空白处自动补全",
                            show_label=True,
                            container=True,
                        )
                        gr.Markdown(
                            "输入简称后按回车自动补全；选择报告类型会自动带上公司。",
                            elem_classes=["ai-hint"],
                        )
                        for item in report_types:
                            label = str(item.get("label") or "报告")
                            prompt = str(item.get("prompt") or "")
                            btn = gr.Button(label, variant="secondary", size="sm")
                            btn.click(
                                make_report_click(prompt),
                                inputs=[company],
                                outputs=[msg],
                            )
                with gr.Accordion("使用提示", open=True):
                    gr.Markdown(_TIPS)

        msg.submit(chat_stream, [msg, chatbot], [chatbot, msg, history_list])
        send.click(chat_stream, [msg, chatbot], [chatbot, msg, history_list])
        save.click(save_report, [chatbot], [status])
        stop_btn.click(stop_last_analysis, outputs=[status])
        new_btn.click(new_analysis, outputs=[chatbot, status, history_list])
        chatbot.clear(new_analysis, outputs=[chatbot, status, history_list])
        history_list.change(load_history_session, inputs=[history_list], outputs=[chatbot, status])
        refresh_btn.click(refresh_history_list, outputs=[history_list])
        if report_types:
            app.load(load_company, outputs=[company])
            company.submit(resolve_company_field, inputs=[company], outputs=[company])
            company.change(resolve_company_field, inputs=[company], outputs=[company])
        app.load(resume_last_task, outputs=[chatbot])
        app.load(refresh_history_list, outputs=[history_list])

    return app
