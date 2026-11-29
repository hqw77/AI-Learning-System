"""报告路由: 根据答题记录生成复盘报告. """

from typing import Optional

from fastapi import APIRouter, Depends

from app.core.auth import get_optional_user
from app.models.common import ApiResponse
from app.models.report import ReportGenerateRequest
from app.services.report_service import handle_report_generate

router = APIRouter(prefix="/report", tags=["report"])


@router.post("/generate", response_model=ApiResponse)
async def report_generate(
    req: ReportGenerateRequest,
    user_id: Optional[int] = Depends(get_optional_user),
):
    # quiz_id 和答题记录全由客户端给, 服务端不复核(可伪造); 有登录态才落库加经验值
    result = await handle_report_generate(req, user_id=user_id)
    return ApiResponse.success(data=result.model_dump())
