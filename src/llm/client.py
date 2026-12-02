# -*- coding: utf-8 -*-
"""
对话客户端：按 settings.yaml::llm.provider 选服务商，各家均按 OpenAI 兼容协议调用。

- 端点、模型名与密钥变量名在 llm.providers 登记（当前默认 deepseek，备用 dashscope），
  密钥值只走环境变量；可用 LLM_PROVIDER / LLM_MODEL / {PROVIDER}_BASE_URL 覆盖，缺失即显式报错。
- 网页检索取证不在本模块：它走 provider 的独立接口，见 src/llm/search.py。
  chat.completions 不传检索工具，因此单次对话本身拿不到实时网页内容。
  通义 qwen-max 联网检索在本项目改走服务端检索接口，
  好处是能把来源 URL、权威度与公告日期一并落库 trade_catalyst_event，而非只拿一段结论。
输出统一走 JSON 解析，解析失败即抛错，不做关键词兜底。
"""
from __future__ import annotations

import json
import re
import time

from openai import OpenAI

from src.db.config import llm_config

# 从 ```json ... ``` 或裸 JSON 中取出第一个数组/对象
_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)


def get_client(settings: dict) -> OpenAI:
    cfg = llm_config(settings)
    return OpenAI(
        api_key=cfg["api_key"],
        base_url=cfg["base_url"],
        timeout=cfg["timeout"],
        max_retries=cfg["max_retries"],
    )


def ask(client: OpenAI, settings: dict, prompt: str, system: str | None = None,
        temperature: float = 0.3, json_mode: bool = False) -> str:
    """单轮调用，返回文本内容。"""
    cfg = llm_config(settings)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    kwargs: dict = {"temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    completion = client.chat.completions.create(
        model=cfg["model"],
        messages=messages,
        **kwargs,
    )
    content = completion.choices[0].message.content
    if content is None:
        raise RuntimeError("DeepSeek 返回空内容")
    return content


def parse_json(text: str):
    """把模型输出转成 Python 对象。容错仅限代码块包裹与首尾杂字，不猜测结构。"""
    fence = _FENCE.search(text)
    raw = fence.group(1) if fence else text
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    # json_mode 下模型偶尔在对象外多写一句话，截取最外层括号
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start, end = raw.find(open_ch), raw.rfind(close_ch)
        if start != -1 and end > start:
            return json.loads(raw[start:end + 1])
    raise ValueError(f"无法解析为 JSON: {text[:200]}")


def ask_json(client: OpenAI, settings: dict, prompt: str, system: str | None = None,
             temperature: float = 0.3, retry: int = 1):
    """要求模型返回 JSON 并解析；解析失败重试 retry 次后抛错。"""
    # json_object 模式要求 prompt 内出现 json 字样，这里统一补上输出格式要求
    prompt = f"{prompt}\n\n输出要求：只输出一个 JSON 对象，不要附加解释文字。"
    last_err: Exception | None = None
    for _ in range(retry + 1):
        text = ask(client, settings, prompt, system=system,
                   temperature=temperature, json_mode=True)
        try:
            return parse_json(text)
        except (json.JSONDecodeError, ValueError) as exc:
            last_err = exc
            time.sleep(1)
    raise RuntimeError(f"DeepSeek JSON 输出解析失败: {last_err}")
