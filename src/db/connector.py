# -*- coding: utf-8 -*-
"""
MySQL 连接与执行封装。

设计要点：
- 连接可复用（DbClient），批量写入时不必每批重连；
- 所有写库入口都走 execute，参数化 SQL，不做字符串拼接；
- 提供 upsert_many，统一 ON DUPLICATE KEY UPDATE 语义，
  幂等写入（INSERT IGNORE / ON DUPLICATE KEY）与历史 Charles SQL 脚本一致。
"""
from __future__ import annotations

from pathlib import Path

import pymysql
import pymysql.cursors

from src.db.config import db_config


def connect(settings: dict, include_database: bool = True) -> pymysql.connections.Connection:
    """按 settings + 环境变量建立连接。autocommit 关闭，由调用方控制事务边界。"""
    return pymysql.connect(
        **db_config(settings, include_database=include_database),
        autocommit=False,
    )


def ensure_database(settings: dict) -> str:
    """建库（不存在则创建），返回库名。用不含 database 的连接执行。"""
    name = settings["db"]["database"]
    conn = connect(settings, include_database=False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{name}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
            )
        conn.commit()
    finally:
        conn.close()
    return name


class DbClient:
    """持有单个连接的轻量客户端。"""

    def __init__(self, settings: dict):
        self.settings = settings
        self.conn = connect(settings)

    def __enter__(self) -> "DbClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    def execute(self, sql: str, params: tuple | list | None = None) -> int:
        """执行单条语句并提交，返回受影响行数。"""
        with self.conn.cursor() as cur:
            affected = cur.execute(sql, params or ())
        self.conn.commit()
        return affected

    def execute_many(self, sql: str, rows: list[tuple], batch_size: int = 1000) -> int:
        """分批 executemany 并在同一事务提交，返回累计受影响行数。"""
        if not rows:
            return 0
        total = 0
        with self.conn.cursor() as cur:
            for start in range(0, len(rows), batch_size):
                total += cur.executemany(sql, rows[start:start + batch_size])
        self.conn.commit()
        return total

    def upsert_many(
        self,
        table: str,
        columns: list[str],
        rows: list[tuple],
        batch_size: int = 1000,
    ) -> int:
        """按列名生成 INSERT ... ON DUPLICATE KEY UPDATE，主键冲突时覆盖。"""
        if not rows:
            return 0
        cols = ", ".join(f"`{c}`" for c in columns)
        placeholders = ", ".join(["%s"] * len(columns))
        updates = ", ".join(f"`{c}`=VALUES(`{c}`)" for c in columns)
        sql = (
            f"INSERT INTO `{table}` ({cols}) VALUES ({placeholders}) "
            f"ON DUPLICATE KEY UPDATE {updates}"
        )
        return self.execute_many(sql, rows, batch_size=batch_size)

    def query(self, sql: str, params: tuple | list | None = None) -> list[dict]:
        with self.conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())

    def query_one(self, sql: str, params: tuple | list | None = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def table_exists(self, table: str) -> bool:
        row = self.query_one(
            "SELECT COUNT(*) AS n FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = %s",
            (table,),
        )
        return bool(row and row["n"])

    def run_script(self, path: Path) -> int:
        """执行 .sql 文件。按分号切分语句，跳过注释行。返回执行语句数。"""
        text = Path(path).read_text(encoding="utf-8")
        statements = [s.strip() for s in text.split(";") if s.strip()]
        count = 0
        with self.conn.cursor() as cur:
            for stmt in statements:
                # 丢弃纯注释块（-- 开头且无有效语句）
                body = "\n".join(
                    line for line in stmt.splitlines() if not line.strip().startswith("--")
                ).strip()
                if not body:
                    continue
                cur.execute(body)
                count += 1
        self.conn.commit()
        return count
