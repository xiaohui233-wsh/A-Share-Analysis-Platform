# -*- coding: utf-8 -*-
"""建库建表：创建 xiaohui_trade 库，执行镜像层与采集层 DDL，列出结果。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings
from src.db import connector
from src.db.connector import DbClient

SCHEMA_DIR = ROOT / "src" / "db" / "schema"
SCHEMA_FILES = ["mirror.sql", "collect.sql"]


def main() -> None:
    settings = load_settings()
    dbname = connector.ensure_database(settings)
    print(f"数据库已就绪: {dbname}")
    with DbClient(settings) as db:
        for name in SCHEMA_FILES:
            count = db.run_script(SCHEMA_DIR / name)
            print(f"  执行 {name}: {count} 条语句")
        rows = db.query(
            "SELECT TABLE_NAME AS tbl, TABLE_ROWS AS n FROM information_schema.tables "
            "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME"
        )
        print(f"\n共 {len(rows)} 张表:")
        for r in rows:
            print(f"  {r['tbl']:<28} ~{r['n'] or 0} 行")


if __name__ == "__main__":
    main()
