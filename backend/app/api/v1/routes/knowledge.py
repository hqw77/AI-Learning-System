"""知识库路由: 文档上传, 列表, 状态查询与删除. """

from fastapi import APIRouter, Depends, UploadFile, File

from app.core.auth import get_current_user
from app.models.common import ApiResponse
from app.services import knowledge_service

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/documents", response_model=ApiResponse)
async def upload_document(
    file: UploadFile = File(...),
    user_id: int = Depends(get_current_user),
):
    # 全量读进内存才校验大小(handle_upload 只收 bytes), 大文件在校验前就占内存: 已知限制
    content = await file.read()
    result = await knowledge_service.handle_upload(
        user_id=user_id, filename=file.filename or "unknown", content=content
    )
    # 解析此刻还没开始, 状态恒为 processing: 前端要轮询 GET /documents/{doc_id}
    return ApiResponse.success(data=result.model_dump())


@router.get("/documents", response_model=ApiResponse)
async def list_documents(user_id: int = Depends(get_current_user)):
    result = await knowledge_service.list_documents(user_id)
    return ApiResponse.success(data=result.model_dump())


@router.get("/documents/{doc_id}", response_model=ApiResponse)
async def get_document_status(doc_id: str, user_id: int = Depends(get_current_user)):
    result = await knowledge_service.get_document_status(user_id, doc_id)
    return ApiResponse.success(data=result.model_dump())


@router.delete("/documents/{doc_id}", response_model=ApiResponse)
async def delete_document(doc_id: str, user_id: int = Depends(get_current_user)):
    await knowledge_service.delete_document(user_id, doc_id)
    return ApiResponse.success()
