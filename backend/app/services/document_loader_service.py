"""文档解析: 按扩展名选 Loader, 再统一分块.

分块参数在 config 里(kb_chunk_size=1000, kb_chunk_overlap=150): 1000 字符约等于一小节,
150 的重叠是为了让定义/公式卡在切点时两边都留半句; 块再大切不准, 再小检索时上下文不够.
"""

from __future__ import annotations

from typing import Optional

import structlog
from langchain_core.documents import Document

from app.core.config import get_settings

logger = structlog.get_logger()

SUPPORTED_FILE_TYPES = {"pdf", "docx", "md", "txt"}


def _load_documents(file_path: str, file_type: str) -> list[Document]:
    """按扩展名挑 Loader; 具体依赖在分支里才 import, 没装某个库不影响其他格式. """
    file_type = file_type.lower().lstrip(".")

    if file_type == "pdf":
        from langchain_community.document_loaders import PyPDFLoader

        return PyPDFLoader(file_path).load()

    if file_type == "docx":
        from langchain_community.document_loaders import Docx2txtLoader

        return Docx2txtLoader(file_path).load()

    if file_type in ("md", "txt"):
        from langchain_community.document_loaders import TextLoader

        return TextLoader(file_path, encoding="utf-8").load()

    raise ValueError(f"不支持的文件格式: {file_type}")


def load_and_split(
    file_path: str,
    file_type: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> list[Document]:
    """加载并分块; 不传参就用配置里的 1000/150, 后台解析一般不传. """
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    settings = get_settings()
    chunk_size = chunk_size or settings.kb_chunk_size
    chunk_overlap = chunk_overlap or settings.kb_chunk_overlap

    docs = _load_documents(file_path, file_type)

    # 中文没空格, 默认分隔符里只有段落/换行真生效; PDF 整页一段时就是硬切, 属已知取舍
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    splits = splitter.split_documents(docs)

    logger.info(
        "document_loaded_and_split",
        file_type=file_type,
        raw_doc_count=len(docs),
        chunk_count=len(splits),
    )
    return splits
