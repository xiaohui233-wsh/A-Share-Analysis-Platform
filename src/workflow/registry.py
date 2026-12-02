# -*- coding: utf-8 -*-
"""
运行记录：采集、分析、工作流的每一步统一写 co_analysis_run。

进度行既进 co_analysis_run.log_text（事后可查），也进调用方的 log_sink（页面轮询实时看）。
失败时把异常摘要写进 status=error，不吞异常，交给上层决定是否继续。
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager

from src.config import load_settings
from src.db.connector import DbClient


def open_run(
    db: DbClient, kind: str, name: str, ts_code: str | None = None, params: dict | None = None
) -> int:
    db.execute(
        "INSERT INTO co_analysis_run (kind, name, ts_code, params_json, status) "
        "VALUES (%s, %s, %s, %s, 'running')",
        (kind, name, ts_code, json.dumps(params or {}, ensure_ascii=False)),
    )
    row = db.query_one("SELECT LAST_INSERT_ID() AS id")
    return int(row["id"]) if row else 0


def close_run(db: DbClient, run_id: int, status: str, log: list[str]) -> None:
    db.execute(
        "UPDATE co_analysis_run SET status = %s, log_text = %s, finished_at = NOW() "
        "WHERE run_id = %s",
        (status, "\n".join(log), int(run_id)),
    )


@contextmanager
def run_record(
    kind: str,
    name: str,
    *,
    ts_code: str | None = None,
    params: dict | None = None,
    log_sink: list[str] | None = None,
):
    """with run_record("collect", "collect_company", ts_code=code, log_sink=log) as ctx:"""
    log = log_sink if log_sink is not None else []
    settings = load_settings()
    started = time.time()
    with DbClient(settings) as db:
        run_id = open_run(db, kind, name, ts_code, params)
        ctx = {"run_id": run_id, "log": log}
        log.append(f"[{name}] 开始 {time.strftime('%H:%M:%S')}")
        try:
            yield ctx
        except Exception as exc:
            log.append(f"[错误] {type(exc).__name__}: {exc}")
            close_run(db, run_id, "error", log)
            raise
        log.append(f"[{name}] 完成，耗时 {time.time() - started:.1f} 秒")
        close_run(db, run_id, "done", log)


def recent_runs(limit: int = 30, kind: str | None = None) -> list[dict]:
    """页面用：最近运行记录（含失败）。"""
    settings = load_settings()
    sql = (
        "SELECT run_id, kind, name, ts_code, status, log_text, started_at, finished_at "
        "FROM co_analysis_run "
    )
    params: list = []
    if kind:
        sql += "WHERE kind = %s "
        params.append(kind)
    sql += "ORDER BY run_id DESC LIMIT %s"
    params.append(int(limit))
    with DbClient(settings) as db:
        rows = db.query(sql, params)
    out = []
    for r in rows:
        row = dict(r)
        for key in ("started_at", "finished_at"):
            if hasattr(row.get(key), "isoformat"):
                row[key] = row[key].isoformat(sep=" ")
        out.append(row)
    return out
