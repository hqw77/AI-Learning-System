"""知识库文档: 上传校验 -> 落盘 -> 后台解析入向量库 -> 状态查询 / 删除.

上传同步完成, 解析丢给 asyncio.create_task: 单实例部署, 进程重启会把 processing 的文档永久卡住,
没有恢复扫描. 删除时向量 / 文件 / 库记录三步各自 try, 任一步失败都只记日志, 不阻断其余两步.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import structlog

from app.core.config import get_settings
from app.core.exceptions import KnowledgeBaseError
from app.models.knowledge import (
    KnowledgeDocumentItem,
    KnowledgeListResponse,
    KnowledgeStatusResponse,
    KnowledgeUploadResponse,
)
from app.repositories import knowledge_repository
from app.services import document_loader_service, vector_store_service

logger = structlog.get_logger()

SUPPORTED_EXTENSIONS = {"pdf", "docx", "md", "txt"}


def _get_extension(filename: str) -> str:
    _, ext = os.path.splitext(filename)
    return ext.lstrip(".").lower()


async def handle_upload(user_id: int, filename: str, content: bytes) -> KnowledgeUploadResponse:
    """三道校验(格式 / 大小 / 数量)全放在入口: 后台解析时才报错, 只会留下一个 failed 文档. """
    settings = get_settings()

    file_type = _get_extension(filename)
    if file_type not in SUPPORTED_EXTENSIONS:
        raise KnowledgeBaseError(
            f"不支持的文件格式：{file_type or '未知'}，仅支持 PDF/Word/Markdown/文本文件"
        )

    max_size_bytes = settings.kb_max_file_size_mb * 1024 * 1024
    if len(content) > max_size_bytes:
        raise KnowledgeBaseError(f"文件大小超过限制（最大 {settings.kb_max_file_size_mb}MB）")

    # 用户文档数量上限(防恶意刷接口导致向量库爆炸)
    existing_count = await knowledge_repository.count_documents(user_id)
    if existing_count >= settings.kb_max_documents_per_user:
        raise KnowledgeBaseError(
            f"知识库文档数量已达上限（最多 {settings.kb_max_documents_per_user} 篇），请先删除部分文档"
        )

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"

    os.makedirs(settings.kb_upload_dir, exist_ok=True)
    # 安全防范(防目录穿越). 落盘只信系统生成的 doc_id, 绝不用用户上传的原始 filename.
    # 如果用户传个 "../../etc/passwd" 或者同名文件, 会引发严重的安全漏洞或覆盖.
    file_path = os.path.join(settings.kb_upload_dir, f"{doc_id}.{file_type}")
    with open(file_path, "wb") as f:
        f.write(content)

    # 先落库记录, 状态默认为 processing
    await knowledge_repository.create_document(
        doc_id=doc_id,
        user_id=user_id,
        file_name=filename,
        file_type=file_type,
        file_size=len(content),
    )

    # 不 await: 让前端秒回 processing; 代价是进程重启会把 processing 的文档永久卡住(单机部署的妥协)
    asyncio.create_task(_process_document(doc_id, user_id, file_path, file_type))

    return KnowledgeUploadResponse(doc_id=doc_id, file_name=filename, status="processing")


async def _process_document(doc_id: str, user_id: int, file_path: str, file_type: str) -> None:
    """后台解析体: 失败必须落 failed + 原因, 否则前端只会一直看到转圈. """
    try:
        logger.info("kb_document_processing_started", doc_id=doc_id, user_id=user_id)

        # 解析和向量化都是同步阻塞调用, 大文件会占住事件循环(已知取舍, 没走线程池)
        chunks = document_loader_service.load_and_split(file_path, file_type)
        if not chunks:
            raise ValueError("文档解析后未提取到任何内容")

        chunk_count = vector_store_service.add_document_chunks(user_id, doc_id, chunks)

        await knowledge_repository.update_document_status(
            doc_id, "ready", chunk_count=chunk_count
        )
        logger.info(
            "kb_document_processing_completed", doc_id=doc_id, user_id=user_id, chunk_count=chunk_count
        )
    except Exception as e:
        logger.error("kb_document_processing_failed", doc_id=doc_id, user_id=user_id, error=str(e))
        # error_message 列是 VARCHAR(500), 不截断会让这次 UPDATE 自己失败
        await knowledge_repository.update_document_status(
            doc_id, "failed", error_message=str(e)[:500]
        )


async def list_documents(user_id: int) -> KnowledgeListResponse:
    rows = await knowledge_repository.list_documents(user_id)
    items = [KnowledgeDocumentItem.model_validate(row) for row in rows]
    return KnowledgeListResponse(items=items)


async def get_document_status(user_id: int, doc_id: str) -> KnowledgeStatusResponse:
    """查询按 user_id 限定: 别人的 doc_id 同样返回"文档不存在", 不区分"无权访问". """
    row = await knowledge_repository.get_document(doc_id, user_id)
    if row is None:
        raise KnowledgeBaseError("文档不存在")
    return KnowledgeStatusResponse(
        doc_id=row["doc_id"],
        file_name=row["file_name"],
        status=row["status"],
        chunk_count=row["chunk_count"],
        error_message=row.get("error_message"),
    )


async def delete_document(user_id: int, doc_id: str) -> None:
    """级联清理向量 / 本地文件 / 库记录, 三步各 try: 一步失败不能让用户卡在"删不掉". """
    row = await knowledge_repository.get_document(doc_id, user_id)
    if row is None:
        raise KnowledgeBaseError("文档不存在")

    settings = get_settings()

    try:
        vector_store_service.delete_document_vectors(user_id, doc_id)
    except Exception as e:
        logger.warning("kb_document_vector_delete_failed", doc_id=doc_id, error=str(e))

    try:
        file_path = os.path.join(settings.kb_upload_dir, f"{doc_id}.{row['file_type']}")
        if os.path.exists(file_path):
            os.remove(file_path)
    except Exception as e:
        logger.warning("kb_document_file_delete_failed", doc_id=doc_id, error=str(e))

    # 库记录最后删: 先删了就再也查不到 doc_id, 前两步失败时没法补删
    try:
        await knowledge_repository.delete_document(doc_id, user_id)
    except Exception as e:
        logger.warning("kb_document_db_delete_failed", doc_id=doc_id, error=str(e))
