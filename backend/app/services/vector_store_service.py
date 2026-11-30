"""Chroma 向量库: 按用户隔离 collection, 负责写入, 检索与删除. """

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

import structlog
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from app.core.config import get_settings

logger = structlog.get_logger()


@lru_cache
def get_embeddings() -> Embeddings:
    """百炼 text-embedding-v4, 走 OpenAI 兼容模式.

    @lru_cache 缓存的是实例: 改 .env 里的 embedding 模型或 Key 后必须重启进程才生效.
    """
    from langchain_openai import OpenAIEmbeddings

    settings = get_settings()
    return OpenAIEmbeddings(
        model=settings.dashscope_embedding_model,
        base_url=settings.dashscope_base_url,
        api_key=settings.dashscope_api_key,
        # 关掉 tiktoken 预分词: 默认会先把文本编码成 token id 数组再发, DashScope 兼容端点只认字符串,
        # 会报 "contents is neither str nor list of str". 换回 OpenAI 官方端点时应恢复默认 True.
        check_embedding_ctx_length=False,
    )


def get_user_vector_store(user_id: int, embeddings: Optional[Embeddings] = None):
    """取用户级 collection; embeddings 可注入, 测试里用它绕开真实 embedding 调用. """
    from langchain_chroma import Chroma

    settings = get_settings()

    # 新版 chromadb(Rust) 不会自动建持久化目录, 缺目录直接抛 unable to open database file;
    # 容器里 /app/data 也可能是空的, 所以每次取库前都确认一次目录存在
    os.makedirs(settings.chroma_persist_dir, exist_ok=True)

    return Chroma(
        collection_name=f"kb_user_{user_id}",
        embedding_function=embeddings or get_embeddings(),
        persist_directory=settings.chroma_persist_dir,
    )


def add_document_chunks(
    user_id: int,
    doc_id: str,
    chunks: list[Document],
    embeddings: Optional[Embeddings] = None,
) -> int:
    """写入前把 doc_id / user_id 盖进每个 chunk 的 metadata: 检索靠它过滤, 缺了就只能整库查. """
    if not chunks:
        return 0

    vector_store = get_user_vector_store(user_id, embeddings=embeddings)

    for chunk in chunks:
        chunk.metadata = {
            **chunk.metadata,
            "doc_id": doc_id,
            "user_id": user_id,
        }

    ids = vector_store.add_documents(documents=chunks)
    logger.info("document_chunks_added", user_id=user_id, doc_id=doc_id, chunk_count=len(ids))
    return len(ids)


def delete_document_vectors(
    user_id: int,
    doc_id: str,
    embeddings: Optional[Embeddings] = None,
) -> None:
    """只删这个 doc 的向量, collection 留着(用户其他文档还在). """
    vector_store = get_user_vector_store(user_id, embeddings=embeddings)
    vector_store.delete(where={"doc_id": doc_id})
    logger.info("document_vectors_deleted", user_id=user_id, doc_id=doc_id)


def similarity_search(
    user_id: int,
    doc_id: str,
    query: str,
    k: Optional[int] = None,
    embeddings: Optional[Embeddings] = None,
) -> list[Document]:
    """按 doc_id 过滤的 top_k 检索; k 默认 4: 少了答不全, 多了只是稀释出题 Prompt. """
    settings = get_settings()
    k = k or settings.kb_retrieve_top_k

    vector_store = get_user_vector_store(user_id, embeddings=embeddings)
    return vector_store.similarity_search(query, k=k, filter={"doc_id": doc_id})
