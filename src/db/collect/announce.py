# -*- coding: utf-8 -*-
"""
公司公告采集：巨潮公告列表 + 巨潮静态 PDF 下载，写 co_announcement。

列表接口 ak.stock_zh_a_disclosure_report_cninfo 返回 代码/简称/公告标题/公告时间/公告链接；
公告链接里的 announcementId 拼成 static.cninfo.com.cn/finalpage/<公告日>/<id>.PDF 即正文。
唯一键 (ts_code, ann_date, title) 让重复采集只刷新 PDF 路径，不新增行。
定期报告（年报/半年报/季报）按需下载正文 PDF 供知识库解析，临时公告只留列表。
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import requests

from src.data.akshare_client import AkshareClient
from src.db.collect._util import to_date, to_text
from src.db.connector import DbClient
from src.kb.store import normalize_title
from src.paths import KB_DIR, ROOT

_ANN_ID = re.compile(r"announcementId=(\d+)")
_PDF_HOST = "http://static.cninfo.com.cn/finalpage"
_PERIODIC = ("年报", "半年报", "季报")


def ann_type_of(title: str) -> str:
    """按标题归类：年报 / 半年报 / 季报 / 临时公告。"""
    text = title.replace(" ", "")
    if "半年度报告" in text:
        return "半年报"
    if "年度报告" in text:
        return "年报"
    if "季度报告" in text:
        return "季报"
    return "临时公告"


def _fetch_list(ts_code: str, start: str, end: str) -> list[dict]:
    """巨潮公告列表；category 留空即全类别。"""
    client = AkshareClient()
    df = client.call(
        "stock_zh_a_disclosure_report_cninfo",
        _cninfo_list,
        symbol=ts_code.split(".")[0],
        market="沪深京",
        start_date=start,
        end_date=end,
    )
    out: list[dict] = []
    for _, row in df.iterrows():
        title = to_text(row.get("公告标题"))
        ann_date = to_date(row.get("公告时间"))
        if not title or ann_date is None:
            continue
        out.append({
            "title": title,
            "ann_date": ann_date,
            "url": to_text(row.get("公告链接")),
            "ann_type": ann_type_of(title),
        })
    return out


def _cninfo_list(**kwargs):
    """延迟导入 akshare：只有真正采集公告时才加载。"""
    import akshare as ak

    return ak.stock_zh_a_disclosure_report_cninfo(**kwargs)


def pdf_url_of(detail_url: str, ann_date: date) -> str | None:
    """公告详情页 URL -> 巨潮静态 PDF 地址。"""
    if not detail_url:
        return None
    m = _ANN_ID.search(detail_url)
    if not m:
        return None
    return f"{_PDF_HOST}/{ann_date.isoformat()}/{m.group(1)}.PDF"


def download_pdf(url: str, ts_code: str, ann_date: date, title: str) -> Path:
    """下载公告 PDF 到 data/kb/docs/<ts_code>/announce/，返回落盘路径。"""
    safe = re.sub(r"[\\/:*?\"<>|\s]+", "_", title)[:80]
    out_dir = KB_DIR / "docs" / ts_code / "announce"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{ann_date.strftime('%Y%m%d')}_{safe}.pdf"
    if path.is_file() and path.stat().st_size > 0:
        return path
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise RuntimeError(f"公告 PDF 内容异常: {url}")
    path.write_bytes(resp.content)
    return path


def collect_announcements(
    db: DbClient,
    ts_code: str,
    *,
    years: int = 2,
    with_pdf: bool = True,
    skip_titles: set[str] | None = None,
    log_sink: list[str] | None = None,
) -> dict:
    """
    采集一只公司的公告列表；定期报告顺带下载 PDF。

    返回 {"rows": 写入行数, "pdfs": [{path, title, ann_date, ann_type}], "type_count": {...}}。
    """
    log = log_sink if log_sink is not None else []
    end = date.today()
    start = end - timedelta(days=365 * int(years) + 30)
    items = _fetch_list(ts_code, start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
    log.append(f"公告列表 {len(items)} 条（{start.isoformat()} ~ {end.isoformat()}）")
    if not items:
        return {"rows": 0, "pdfs": [], "type_count": {}}

    # 先落列表：PDF 下载失败不影响列表入库
    db.upsert_many(
        "co_announcement",
        ["ts_code", "ann_date", "title", "ann_type", "url", "pdf_path", "source"],
        [
            (ts_code, it["ann_date"], it["title"], it["ann_type"], it["url"], None, "cninfo")
            for it in items
        ],
    )

    pdfs: list[dict] = []
    skip = skip_titles or set()
    if with_pdf:
        for it in items:
            if it["ann_type"] not in _PERIODIC:
                continue
            if normalize_title(it["title"]) in skip:
                log.append(f"本地已有，跳过 {it['title']}")
                continue
            url = pdf_url_of(it["url"] or "", it["ann_date"])
            if not url:
                continue
            try:
                path = download_pdf(url, ts_code, it["ann_date"], it["title"])
            except Exception as exc:  # 单份失败不阻断整轮采集
                log.append(f"[跳过] {it['title']} 下载失败: {type(exc).__name__}")
                continue
            db.execute(
                "UPDATE co_announcement SET pdf_path = %s "
                "WHERE ts_code = %s AND ann_date = %s AND title = %s",
                (str(path.relative_to(ROOT)), ts_code, it["ann_date"], it["title"]),
            )
            pdfs.append({
                "path": str(path),
                "title": it["title"],
                "ann_date": it["ann_date"],
                "ann_type": it["ann_type"],
            })
        log.append(f"定期报告 PDF 已下载 {len(pdfs)} 份")

    type_count: dict[str, int] = {}
    for it in items:
        type_count[it["ann_type"]] = type_count.get(it["ann_type"], 0) + 1
    return {"rows": len(items), "pdfs": pdfs, "type_count": type_count}


def list_announcements(db: DbClient, ts_code: str, limit: int = 40) -> list[dict]:
    """页面用：按公告日倒序列出公司公告。"""
    rows = db.query(
        "SELECT ann_date, title, ann_type, url, pdf_path, source "
        "FROM co_announcement WHERE ts_code = %s ORDER BY ann_date DESC, id DESC LIMIT %s",
        (ts_code, int(limit)),
    )
    out = []
    for r in rows:
        row = dict(r)
        if hasattr(row.get("ann_date"), "isoformat"):
            row["ann_date"] = row["ann_date"].isoformat()
        out.append(row)
    return out
