# -*- coding: utf-8 -*-
"""
统一索引构建：所有公司的 PDF 进同一个索引，检索时按 metadata.stock_code 过滤。

产物（settings.yaml::kb.index_dir）：
  index.faiss / index.pkl   FAISS 向量，与 chunks 顺序一一对应
  chunks.json               每块 {text, metadata{stock_code, stock_name, filename, page, report_type, doc_id}}
  chunks.pkl                纯 text 列表，供 BM25
  index_meta.json           构建参数、入索引的文档清单与时间戳

切片按页做（每页单独切），页码因此是确定的；跨页段落会断开，
换来的是每条命中都能给出准确页码，检索侧不再二次推断。
"""
from __future__ import annotations

import json
import pickle
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from src.db.connector import DbClient
from src.kb import parse as kb_parse
from src.kb import store as kb_store
from src.paths import ROOT

_EMBED_BATCH = 10  # 控制单次向量化请求条数，便于查看进度并限制请求体大小


def index_dir(settings: dict) -> Path:
    kb = settings.get("kb") or {}
    path = Path(kb.get("index_dir") or "data/kb/index")
    return path if path.is_absolute() else ROOT / path


def _log(log_sink: list[str] | None) -> list[str]:
    return log_sink if log_sink is not None else []


def _embedder(settings: dict):
    """硅基流动 OpenAI 兼容嵌入接口；换模型必须重建索引。"""
    from src.charles.models import siliconflow_embeddings

    return siliconflow_embeddings()


def _stock_names(db: DbClient) -> dict[str, str]:
    try:
        rows = db.query("SELECT ts_code, name FROM trade_stock_basic")
    except Exception:  # 基础表还没建库时不影响索引，只是元数据缺股票名
        return {}
    return {r["ts_code"]: (r["name"] or "") for r in rows}


def _doc_chunks(settings: dict, doc: dict, stock_name: str) -> list[dict]:
    """把一份文档的解析文本按页切片，每块带页码与来源元数据。"""
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    kb = settings.get("kb") or {}
    splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", "。", ".", " ", ""],
        chunk_size=int(kb.get("chunk_size") or 800),
        chunk_overlap=int(kb.get("chunk_overlap") or 150),
        length_function=len,
    )
    text_path = kb_store.abs_path(doc["parsed_path"])
    if not text_path.is_file():
        raise RuntimeError(f"解析文本不存在: {doc['parsed_path']}")
    pages = kb_parse.split_pages(text_path.read_text(encoding="utf-8"))

    chunks: list[dict] = []
    for page in pages:
        if not page["text"]:
            continue
        for piece in splitter.split_text(page["text"]):
            piece = piece.strip()
            if not piece:
                continue
            chunks.append({
                "text": piece,
                "metadata": {
                    "stock_code": doc["ts_code"],
                    "stock_name": stock_name,
                    "filename": Path(doc["source_path"]).name,
                    "page": page["page"],
                    "report_type": doc["doc_type"],
                    "doc_id": int(doc["doc_id"]),
                },
            })
    return chunks


def _save_faiss(vectorstore, target: Path) -> None:
    """FAISS 的 C++ 层在 Windows 上可能打不开非 ASCII 路径，先写临时目录再搬回来。"""
    target.mkdir(parents=True, exist_ok=True)
    try:
        vectorstore.save_local(str(target))
        return
    except RuntimeError:
        pass
    tmp = Path(tempfile.mkdtemp(prefix="faiss_save_"))
    try:
        vectorstore.save_local(str(tmp))
        for item in tmp.iterdir():
            shutil.copy2(item, target / item.name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _load_faiss_safe(target: Path, embeddings):
    """FAISS 的 C++ 层在 Windows 上可能打不开非 ASCII 路径，失败则经临时目录中转。"""
    from langchain_community.vectorstores import FAISS

    try:
        return FAISS.load_local(str(target), embeddings, allow_dangerous_deserialization=True)
    except RuntimeError:
        pass
    tmp = Path(tempfile.mkdtemp(prefix="faiss_load_"))
    try:
        for item in target.iterdir():
            if item.suffix in (".faiss", ".pkl"):
                shutil.copy2(item, tmp / item.name)
        return FAISS.load_local(str(tmp), embeddings, allow_dangerous_deserialization=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _index_params(settings: dict) -> dict:
    """影响向量空间与切片结果的参数；任一变化都必须全量重建，不能增量。"""
    kb = settings.get("kb") or {}
    return {
        "embedding_model": settings["charles"]["embedding_model"],
        "chunk_size": int(kb.get("chunk_size") or 800),
        "chunk_overlap": int(kb.get("chunk_overlap") or 150),
    }


def _can_increment(settings: dict, meta: dict | None) -> bool:
    """已有索引且参数与当前配置一致时才允许增量，否则全量重建。"""
    if not meta:
        return False
    params = _index_params(settings)
    target = index_dir(settings)
    return (
        meta.get("embedding_model") == params["embedding_model"]
        and int(meta.get("chunk_size") or 0) == params["chunk_size"]
        and int(meta.get("chunk_overlap") or 0) == params["chunk_overlap"]
        and (target / "index.faiss").is_file()
        and (target / "chunks.json").is_file()
    )


def _embed_chunks(chunks: list[dict], embeddings, emb_model: str, log: list[str]) -> list[tuple[str, list[float]]]:
    """分批向量化，返回 (text, vector) 列表。"""
    log.append(f"向量化 {len(chunks)} 块，模型 {emb_model}")
    pairs: list[tuple[str, list[float]]] = []
    for start in range(0, len(chunks), _EMBED_BATCH):
        batch = [c["text"] for c in chunks[start:start + _EMBED_BATCH]]
        vectors = embeddings.embed_documents(batch)
        pairs.extend(zip(batch, vectors))
        log.append(f"向量化进度 {min(start + _EMBED_BATCH, len(chunks))}/{len(chunks)}")
    return pairs


def _write_meta(settings: dict, target: Path, chunks: list[dict], documents: list[dict], per_doc: dict[int, int]) -> dict:
    """统一写 index_meta.json，全量与增量共用。"""
    kb = settings.get("kb") or {}
    built_at = datetime.now().isoformat(sep=" ", timespec="seconds")
    meta = {
        "total_chunks": len(chunks),
        "embedding_model": settings["charles"]["embedding_model"],
        "chunk_size": int(kb.get("chunk_size") or 800),
        "chunk_overlap": int(kb.get("chunk_overlap") or 150),
        "hybrid_alpha": float(kb.get("hybrid_alpha") or 0.5),
        "stocks": sorted({c["metadata"]["stock_code"] for c in chunks}),
        "documents": [
            {
                "doc_id": int(d["doc_id"]),
                "ts_code": d["ts_code"],
                "doc_type": d["doc_type"],
                "title": d["title"],
                "chunks": per_doc.get(int(d["doc_id"]), 0),
            }
            for d in documents
            if int(d["doc_id"]) in per_doc
        ],
        "built_at": built_at,
    }
    (target / "index_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return meta


def build_index(
    settings: dict, db: DbClient, *, log_sink: list[str] | None = None
) -> dict:
    """
    更新统一索引。默认增量：只把新解析（status='parsed'）的文档切片入索引，
    已在索引里的内容不重取向量化；嵌入模型或切片参数变了才自动全量重建。
    """
    log = _log(log_sink)
    meta = read_meta(settings)
    if _can_increment(settings, meta):
        return _increment(settings, db, meta, log)
    if meta:
        log.append("嵌入模型或切片参数与现有索引不一致，执行全量重建")
    return _full_rebuild(settings, db, log)


def _increment(settings: dict, db: DbClient, meta: dict, log: list[str]) -> dict:
    """增量入索引：追加切片与向量到现有 FAISS，只回写新文档状态。"""
    target = index_dir(settings)
    rows = db.query(
        "SELECT doc_id, ts_code, doc_type, title, source_path, parsed_path "
        "FROM co_document WHERE status = 'parsed' AND parsed_path IS NOT NULL ORDER BY doc_id"
    )
    if not rows:
        log.append("没有新解析的文档，索引保持不变")
        return {
            "mode": "incremental",
            "index_dir": str(target.relative_to(ROOT)),
            "added_documents": 0,
            "added_chunks": 0,
            "total_chunks": int(meta.get("total_chunks") or 0),
            "embedding_model": meta.get("embedding_model"),
            "built_at": meta.get("built_at"),
        }

    names = _stock_names(db)
    new_chunks: list[dict] = []
    per_doc: dict[int, int] = {}
    for doc in rows:
        row = dict(doc)
        try:
            pieces = _doc_chunks(settings, row, names.get(row["ts_code"], ""))
        except Exception as exc:
            log.append(f"[跳过] {row['title']}: {exc}")
            continue
        new_chunks.extend(pieces)
        per_doc[int(row["doc_id"])] = len(pieces)
        log.append(f"切片 {row['title']}：{len(pieces)} 块")

    if not new_chunks:
        raise RuntimeError("新解析文档里没有可用文本，索引未更新")

    embeddings, _ = _embedder(settings)
    pairs = _embed_chunks(new_chunks, embeddings, meta["embedding_model"], log)
    vectorstore = _load_faiss_safe(target, embeddings)
    vectorstore.add_embeddings(pairs)
    _save_faiss(vectorstore, target)

    chunks_path = target / "chunks.json"
    chunks: list[dict] = json.loads(chunks_path.read_text(encoding="utf-8"))
    chunks.extend(new_chunks)
    chunks_path.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(target / "chunks.pkl", "wb") as f:
        pickle.dump([c["text"] for c in chunks], f)

    old_docs = {int(d["doc_id"]): int(d.get("chunks") or 0) for d in meta.get("documents") or []}
    merged_docs = [
        {"doc_id": d["doc_id"], "ts_code": d["ts_code"], "doc_type": d["doc_type"], "title": d["title"]}
        for d in meta.get("documents") or []
    ] + [dict(d) for d in rows if int(d["doc_id"]) in per_doc]
    merged_per_doc = {**old_docs, **per_doc}
    out_meta = _write_meta(settings, target, chunks, merged_docs, merged_per_doc)

    for doc_id, count in per_doc.items():
        kb_store.mark_document(db, doc_id, "indexed", chunk_count=count)
    log.append(f"增量入索引完成：新增 {len(per_doc)} 份 / {len(new_chunks)} 块，全库共 {len(chunks)} 块")
    return {
        "mode": "incremental",
        "index_dir": str(target.relative_to(ROOT)),
        "added_documents": len(per_doc),
        "added_chunks": len(new_chunks),
        "total_chunks": len(chunks),
        "embedding_model": out_meta["embedding_model"],
        "built_at": out_meta["built_at"],
    }


def _full_rebuild(settings: dict, db: DbClient, log: list[str]) -> dict:
    """全量重建：读全部已解析文档，切片、向量化、落盘、回写 co_document。"""
    from langchain_community.vectorstores import FAISS

    rows = db.query(
        "SELECT doc_id, ts_code, doc_type, title, source_path, parsed_path "
        "FROM co_document WHERE status IN ('parsed', 'indexed') "
        "AND parsed_path IS NOT NULL ORDER BY doc_id"
    )
    if not rows:
        raise RuntimeError("没有已解析的文档：请先在「知识库」页解析 PDF 再建索引")

    names = _stock_names(db)
    chunks: list[dict] = []
    per_doc: dict[int, int] = {}
    for doc in rows:
        row = dict(doc)
        try:
            pieces = _doc_chunks(settings, row, names.get(row["ts_code"], ""))
        except Exception as exc:
            log.append(f"[跳过] {row['title']}: {exc}")
            continue
        chunks.extend(pieces)
        per_doc[int(row["doc_id"])] = len(pieces)
        log.append(f"切片 {row['title']}：{len(pieces)} 块")

    if not chunks:
        raise RuntimeError("已解析文档里没有可用文本，索引未生成")

    embeddings, emb_model = _embedder(settings)
    pairs = _embed_chunks(chunks, embeddings, emb_model, log)

    vectorstore = FAISS.from_embeddings(pairs, embeddings)
    target = index_dir(settings)
    _save_faiss(vectorstore, target)
    (target / "chunks.json").write_text(
        json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    with open(target / "chunks.pkl", "wb") as f:
        pickle.dump([c["text"] for c in chunks], f)

    meta = _write_meta(settings, target, chunks, [dict(d) for d in rows], per_doc)

    for doc_id, count in per_doc.items():
        kb_store.mark_document(db, doc_id, "indexed", chunk_count=count)
    log.append(f"索引完成：{len(per_doc)} 份文档 / {len(chunks)} 块")
    return {
        "mode": "full",
        "index_dir": str(target.relative_to(ROOT)),
        "documents": len(per_doc),
        "total_chunks": len(chunks),
        "embedding_model": meta["embedding_model"],
        "built_at": meta["built_at"],
    }


def read_meta(settings: dict) -> dict | None:
    """读索引元数据；没建过索引返回 None，由页面提示先建索引。"""
    path = index_dir(settings) / "index_meta.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def document_stats(db: DbClient) -> dict:
    """文档与索引的规模统计，供页面展示。"""
    rows = db.query("SELECT status, COUNT(*) AS cnt FROM co_document GROUP BY status")
    by_status = {r["status"]: int(r["cnt"]) for r in rows}
    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
    }
