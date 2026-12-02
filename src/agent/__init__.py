# -*- coding: utf-8 -*-
"""
Agent 工作区：复用 nanobot 框架与 charles 技能，注册本平台自定义工具。

nanobot 与 charles-nanobot 都不在仓库 Python 包内，导入前必须先把
仓库根（供 src.* 导入）与 nanobot 框架根放进 sys.path。
"""
from __future__ import annotations

import sys

from src.paths import ROOT

WORKSPACE = ROOT / "third_party" / "charles_bundle" / "charles-nanobot"
NANOBOT_ROOT = WORKSPACE.parent / "nanobot-main"

for _path in (ROOT, NANOBOT_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

__all__ = ["WORKSPACE", "NANOBOT_ROOT"]
