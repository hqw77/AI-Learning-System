"""出题路由.

出题走 get_optional_user: 游客也能出题, 只是题目不落库, 没有历史(见 quiz_service);
轮询只认 task_id, 不校验归属(已知限制). 业务异常由 main.py 转成 5001 / 4000.
"""

from typing import Optional

from fastapi import APIRouter, Depends

from app.core.auth import get_optional_user
from app.models.common import ApiResponse
from app.models.quiz import QuizGenerateRequest
from app.services.quiz_service import (
    handle_quiz_generate,
    create_quiz_task,
    get_quiz_task_status,
)

router = APIRouter(prefix="/quiz", tags=["quiz"])


@router.post("/generate", response_model=ApiResponse)
async def quiz_generate(
    req: QuizGenerateRequest,
    user_id: Optional[int] = Depends(get_optional_user),
):
    # 同步老入口, 仅为兼容保留: 一次请求要等 20~120 秒, 小程序端已切到 /generate/async
    result = await handle_quiz_generate(req, user_id=user_id)
    return ApiResponse.success(data=result.model_dump())


@router.post("/generate/async", response_model=ApiResponse)
async def quiz_generate_async(
    req: QuizGenerateRequest,
    user_id: Optional[int] = Depends(get_optional_user),
):
    """异步建任务, 立刻返回 task_id; 生成在后台跑, 前端轮询下面的状态接口."""
    result = await create_quiz_task(req, user_id=user_id)
    return ApiResponse.success(data=result.model_dump())


@router.get("/task/{task_id}", response_model=ApiResponse)
async def quiz_task_status(task_id: str):
    """轮询任务状态: 纯读库, 不触发任务也不改状态, 前端重试无副作用."""
    result = await get_quiz_task_status(task_id)
    return ApiResponse.success(data=result.model_dump())
