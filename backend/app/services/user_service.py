"""用户服务: 微信登录(code -> openid)与个人档案读写.

登录态只放在 JWT 里, 用户表不存 token; 老用户按 openid 复用, 新用户首次登录自动建.
"""

from __future__ import annotations

import httpx
import structlog

from app.core.auth import create_token
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.models.user import LoginResponse, UserBrief, UserProfile
from app.repositories import user_repository, quiz_repository

logger = structlog.get_logger()

WX_CODE2SESSION_URL = "https://api.weixin.qq.com/sns/jscode2session"


async def wx_code_to_openid(code: str) -> str:
    """用 js_code 换 openid; 任何失败都收敛成 AuthenticationError, 不把 errcode 透给前端.

    HTTP 超时设 10 秒: 微信侧偶发变慢, 不设上限会把登录请求拖到网关超时.
    """
    settings = get_settings()
    if not settings.wechat_app_id or not settings.wechat_app_secret:
        raise AuthenticationError("微信登录未配置")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                WX_CODE2SESSION_URL,
                params={
                    "appid": settings.wechat_app_id,
                    "secret": settings.wechat_app_secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
            data = resp.json()
    except httpx.HTTPError as exc:
        logger.error("wx_login_request_failed", error=str(exc), exc_info=True)
        raise AuthenticationError("微信登录服务暂时不可用，请稍后重试") from exc
    except ValueError as exc:  # resp.json() 解析失败
        logger.error("wx_login_invalid_response", error=str(exc), exc_info=True)
        raise AuthenticationError("微信登录失败，请重试") from exc

    if "openid" not in data:
        # 常见 errcode: 40029 code 无效, 40163 已被用过, 45011 频率限制; 都只能提示重试
        logger.error(
            "wx_login_failed",
            errcode=data.get("errcode"),
            errmsg=data.get("errmsg"),
            appid=settings.wechat_app_id,
        )
        raise AuthenticationError("微信登录失败，请重试")

    return data["openid"]


async def handle_login(code: str) -> LoginResponse:
    """查/建用户再签 JWT; 新用户由 create_user 给默认昵称和 0 XP. """
    openid = await wx_code_to_openid(code)

    # 先查后建: 同一用户并发首登会撞 uk_users_openid, 这里不重试, 交给前端再点一次
    user = await user_repository.find_user_by_openid(openid)
    if user is None:
        user = await user_repository.create_user(openid)

    token = create_token(user_id=user["id"], openid=openid)

    return LoginResponse(
        token=token,
        user=UserBrief(
            id=user["id"],
            nickname=user["nickname"],
            avatar_url=user["avatar_url"],
            total_xp=user["total_xp"],
        ),
    )


async def get_profile(user_id: int) -> UserProfile:
    """档案 + 统计聚合(闯关数/答对数/平均正确率); 用户不存在按 401 处理, 正常流程不会走到. """
    user = await user_repository.get_user_by_id(user_id)
    if user is None:
        raise AuthenticationError("用户不存在")

    quiz_count = await quiz_repository.get_user_quiz_count(user_id)
    answer_stats = await quiz_repository.get_user_answer_stats(user_id)

    return UserProfile(
        id=user["id"],
        nickname=user["nickname"],
        avatar_url=user["avatar_url"],
        total_xp=user["total_xp"],
        quiz_count=quiz_count,
        correct_count=answer_stats["correct_count"],
        average_accuracy=answer_stats["average_accuracy"],
    )


async def update_profile(user_id: int, nickname: str | None, avatar_url: str | None) -> None:
    """只更新传了的字段; 两个都为 None 时 repository 直接返回, 不会发空 UPDATE. """
    await user_repository.update_user_profile(user_id, nickname, avatar_url)
