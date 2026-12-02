# -*- coding: utf-8 -*-
"""增量更新数据：默认刷「关注公司」，也可只更新指定代码。"""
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

from src.collect.company import collect_and_vectorize
from src.config import load_settings
from src.data.update_pipeline import run_update_watchlist


def main() -> None:
    parser = argparse.ArgumentParser(description="按代码或关注公司增量更新行情与财务")
    parser.add_argument("--code", default="", help="只更新这一只，如 600519")
    parser.add_argument(
        "--tasks",
        nargs="+",
        default=["basic", "bars", "finance"],
        help="采集项，默认 basic bars finance；可选 announce news consensus",
    )
    args = parser.parse_args()

    settings = load_settings()
    if args.code.strip():
        log: list[str] = []
        result = collect_and_vectorize(settings, args.code.strip(), args.tasks, log_sink=log)
        print("\n".join(log))
        print(f"完成：{result['name']}（{result['ts_code']}）")
        return

    result = run_update_watchlist(settings)
    print(result["message"])


if __name__ == "__main__":
    main()
