# -*- coding: utf-8 -*-
"""Charles 技能脚本导入本仓库 src/ 与 .env。"""
from __future__ import annotations

import sys
from pathlib import Path


def repo_root() -> Path:
    # charles-nanobot -> charles_bundle -> third_party -> quant_practice
    return Path(__file__).resolve().parents[3]


def setup_repo_imports() -> Path:
    root = repo_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from dotenv import load_dotenv

        load_dotenv(root / ".env")
    except ImportError:
        pass
    return root
