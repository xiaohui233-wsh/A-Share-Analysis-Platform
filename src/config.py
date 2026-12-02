# -*- coding: utf-8 -*-
"""读取 config/settings.yaml。"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from src.paths import CONFIG_FILE

_KEY_LINE = re.compile(r"^(\s*)([A-Za-z0-9_]+)\s*:(.*)$")
_INLINE_COMMENT = re.compile(r"^(\s+\S.*?)(\s+#.*)$")


def load_settings(path: Path | None = None) -> dict:
    cfg_path = path or CONFIG_FILE
    with open(cfg_path, "r", encoding="utf-8") as f:
        settings = yaml.safe_load(f)
    return settings


def _fmt_yaml_scalar(value: object) -> str:
    if isinstance(value, float) and not isinstance(value, bool):
        if 0 < abs(value) < 1:
            text = f"{value:.6f}".rstrip("0")
            if text.endswith("."):
                text += "0"
            if "." in text and len(text.split(".")[1]) < 2:
                return f"{value:.2f}"
            return text
        if value == int(value):
            return f"{value:.1f}"
    dumped = yaml.safe_dump(value, allow_unicode=True, default_flow_style=True).strip()
    if dumped.endswith("\n..."):
        dumped = dumped[:-4].strip()
    return dumped


def update_settings_scalars(
    updates: dict[tuple[str, ...], object],
    path: Path | None = None,
) -> None:
    """按键路径改已有标量，保留注释与未改行。找不到键则报错。"""
    if not updates:
        return
    cfg_path = path or CONFIG_FILE
    original = cfg_path.read_text(encoding="utf-8")
    newline = "\r\n" if "\r\n" in original else "\n"
    lines = original.splitlines()
    stack: list[tuple[int, str]] = []
    pending = dict(updates)
    out: list[str] = []

    for line in lines:
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            out.append(line)
            continue
        m = _KEY_LINE.match(line.rstrip("\r"))
        if not m:
            out.append(line)
            continue
        indent = len(m.group(1).replace("\t", "  "))
        key = m.group(2)
        rest = m.group(3)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        path_t = tuple(k for _, k in stack)
        rest_stripped = rest.strip()
        is_scalar = bool(rest_stripped) and not rest_stripped.startswith("#")
        if is_scalar and path_t in pending:
            value = pending.pop(path_t)
            comment = ""
            cm = _INLINE_COMMENT.match(rest)
            if cm:
                comment = cm.group(2)
            out.append(f"{m.group(1)}{key}: {_fmt_yaml_scalar(value)}{comment}")
        else:
            out.append(line)

    if pending:
        missing = ", ".join(".".join(p) for p in pending)
        raise KeyError(f"配置中找不到键: {missing}")

    text = newline.join(out)
    if original.endswith(("\n", "\r\n")) and not text.endswith(("\n", "\r\n")):
        text += newline
    cfg_path.write_text(text, encoding="utf-8")
