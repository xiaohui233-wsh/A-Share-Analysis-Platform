# -*- coding: utf-8 -*-
"""知识库检索入口：直接调本平台统一索引的混合检索（需 SILICONFLOW_API_KEY）。"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if sys.platform == "win32":
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from src.config import load_settings
from src.kb import retrieve


def main() -> None:
    parser = argparse.ArgumentParser(description="知识库混合检索（片段 + 得分 + 来源页码）")
    parser.add_argument("--query", required=True, help="自然语言问题")
    parser.add_argument("--stock", default="", help="按公司代码过滤，如 688981")
    parser.add_argument("--top_k", type=int, default=6)
    args = parser.parse_args()

    settings = load_settings()
    code = args.stock.strip() or None
    try:
        hits = retrieve.search(settings, args.query, stock_code=code, k=args.top_k)
    except RuntimeError as exc:
        raise SystemExit(f"检索不可用：{exc}") from exc

    if not hits:
        print("没有命中片段。")
        return
    for i, hit in enumerate(hits, 1):
        meta = hit.get("meta") or {}
        where = " · ".join(
            str(part) for part in (
                meta.get("stock_name") or meta.get("stock_code"),
                meta.get("filename"),
                f"第 {meta['page']} 页" if meta.get("page") else "",
            ) if part
        )
        print(f"\n[{i}] 得分 {hit['score']} · {where}")
        print(hit["text"])


if __name__ == "__main__":
    main()
