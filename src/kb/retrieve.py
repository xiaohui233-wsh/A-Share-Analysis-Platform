# -*- coding: utf-8 -*-
"""
混合检索：jieba 分词 + BM25Okapi 关键词 + FAISS 向量语义，按 alpha 加权融合。

对外只暴露 search(settings, query, stock_code=None, k=None) -> [{text, score, meta}]。
FAISS 与 BM25 在进程内缓存，按 chunks.json 的修改时间失效：
网页与 Agent 反复检索不必每次重新加载索引、重算全量分词。
"""
from __future__ import annotations

import json

from langchain_community.vectorstores import FAISS

from src.kb import index as kb_index

_CACHE: dict[str, tuple[float, "HybridRetriever"]] = {}


class HybridRetriever:
    """关键词与向量双路召回，过滤在排序前完成，页码来自 chunk 元数据。"""

    def __init__(self, chunks: list[dict], vectorstore: FAISS, alpha: float = 0.5):
        import jieba
        from rank_bm25 import BM25Okapi

        self.chunks = chunks
        self.texts = [c["text"] for c in chunks]
        self.vectorstore = vectorstore
        self.alpha = float(alpha)
        self.bm25 = BM25Okapi([list(jieba.cut(t)) for t in self.texts])
        self.text_to_idxs: dict[str, list[int]] = {}
        for idx, text in enumerate(self.texts):
            self.text_to_idxs.setdefault(text, []).append(idx)

    def search(self, query: str, k: int = 6, stock_code: str | None = None) -> list[dict]:
        import jieba

        allowed = range(len(self.texts))
        if stock_code:
            allowed = [
                i for i, c in enumerate(self.chunks)
                if c.get("metadata", {}).get("stock_code") == stock_code
            ]
            if not allowed:
                return []

        tokens = [w for w in jieba.cut(query) if w.strip()]
        bm25_scores = self.bm25.get_scores(tokens)
        top_bm25 = float(max(bm25_scores)) if len(bm25_scores) else 0.0
        top_bm25 = top_bm25 if top_bm25 > 0 else 1.0

        # k 取全量，保证被过滤掉的其它公司的命中也能给过滤后的块贡献距离
        hits = self.vectorstore.similarity_search_with_score(query, k=len(self.texts))
        max_dist = max((float(d) for _, d in hits), default=1.0) or 1.0
        vector_scores: dict[int, float] = {}
        for doc, dist in hits:
            for idx in self.text_to_idxs.get(doc.page_content, []):
                vector_scores[idx] = 1.0 - float(dist) / max_dist

        ranked = sorted(
            (
                (
                    idx,
                    self.alpha * vector_scores.get(idx, 0.0)
                    + (1 - self.alpha) * (float(bm25_scores[idx]) / top_bm25),
                )
                for idx in allowed
            ),
            key=lambda item: item[1],
            reverse=True,
        )[: max(int(k), 1)]
        return [
            {
                "text": self.texts[idx],
                "score": round(float(score), 4),
                "meta": self.chunks[idx].get("metadata", {}),
            }
            for idx, score in ranked
        ]


def _retriever(settings: dict) -> tuple[HybridRetriever, dict]:
    """加载（或复用缓存的）检索器；索引没建过时显式报错，不做关键词兜底。"""
    target = kb_index.index_dir(settings)
    chunks_json = target / "chunks.json"
    meta_file = target / "index_meta.json"
    if not chunks_json.is_file() or not meta_file.is_file():
        raise RuntimeError("知识库索引还不存在：请先在「知识库」页解析 PDF 并建立索引")

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    current_model = settings["charles"]["embedding_model"]
    indexed_model = meta.get("embedding_model")
    if indexed_model != current_model:
        raise RuntimeError(
            f"索引模型为 {indexed_model or '未知'}，当前配置为 {current_model}，请先重新建立索引"
        )

    stamp = chunks_json.stat().st_mtime
    key = str(target)
    cached = _CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1], meta

    chunks = json.loads(chunks_json.read_text(encoding="utf-8"))
    if not chunks:
        raise RuntimeError("索引里没有文本块：请重新建立索引")
    embeddings, _ = kb_index._embedder(settings)
    vectorstore = kb_index._load_faiss_safe(target, embeddings)

    kb = settings.get("kb") or {}
    alpha = float(kb.get("hybrid_alpha") or 0.5)
    retriever = HybridRetriever(chunks, vectorstore, alpha=alpha)
    _CACHE[key] = (stamp, retriever)
    return retriever, meta


def search(
    settings: dict, query: str, stock_code: str | None = None, k: int | None = None
) -> list[dict]:
    """混合检索入口：返回按融合得分降序的片段，带来源页码与文档名。"""
    if not query.strip():
        raise ValueError("检索问题不能为空")
    retriever, _ = _retriever(settings)
    kb = settings.get("kb") or {}
    top_k = int(k or kb.get("top_k") or 6)
    return retriever.search(query, k=top_k, stock_code=stock_code)


def context_block(hits: list[dict], max_chars: int = 4000) -> str:
    """把命中片段拼成送进模型的上下文，每段带来源标注，超长截断。"""
    parts: list[str] = []
    used = 0
    for hit in hits:
        meta = hit.get("meta") or {}
        head = (
            f"［{meta.get('stock_name') or ''}{meta.get('stock_code') or ''} "
            f"{meta.get('filename') or ''} 第{meta.get('page') or '?'}页］"
        )
        body = f"{head}\n{hit['text'].strip()}"
        if used + len(body) > max_chars:
            break
        parts.append(body)
        used += len(body)
    return "\n\n---\n\n".join(parts)


def clear_cache() -> None:
    """重建索引后由调用方清理，避免继续用旧索引作答。"""
    _CACHE.clear()
