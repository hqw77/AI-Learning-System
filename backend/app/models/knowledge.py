"""知识库文档的请求与响应模型. """

from typing import Literal, Optional
from pydantic import BaseModel


class KnowledgeUploadResponse(BaseModel):
    """上传文档后的响应"""
    doc_id: str
    file_name: str
    status: Literal["processing", "ready", "failed"]


class KnowledgeDocumentItem(BaseModel):
    """知识库文档列表项"""
    doc_id: str
    file_name: str
    file_type: str
    file_size: int
    # 与 kb_documents.status 的 ENUM 一一对应: ready 之前这个 doc_id 不能拿去出题
    status: Literal["processing", "ready", "failed"]
    chunk_count: int
    error_message: Optional[str] = None
    created_at: str  # 已是格式化字符串而非 datetime: 仓储层 strftime 后直接透传


class KnowledgeListResponse(BaseModel):
    """知识库文档列表响应"""
    items: list[KnowledgeDocumentItem]


class KnowledgeStatusResponse(BaseModel):
    """文档状态查询响应"""
    doc_id: str
    file_name: str
    status: Literal["processing", "ready", "failed"]
    chunk_count: int
    error_message: Optional[str] = None
