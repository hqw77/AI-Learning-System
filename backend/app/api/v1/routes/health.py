"""健康检查路由: 不挂鉴权也不查 MySQL, 探活不该被 token 缺失或下游抖动拖垮."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health_check():
    return {"status": "ok"}
