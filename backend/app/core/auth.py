"""JWT 鉴权.

无状态: 不存 session/token 表, 校验只看签名与 exp, 所以没有服务端登出与吊销, 前端丢 token 即登出.
两个依赖分工: get_current_user 必选(未登录 401), get_optional_user 可选(失败当游客);
出题/报告走后者, 保证未登录也能用.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
import structlog
from fastapi import Depends, Request

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

logger = structlog.get_logger()

# 对称密钥: jwt_secret 泄露等于谁都能伪造任意 user_id; 换 RS256 得同步加客户端验签(目前没有)
ALGORITHM = "HS256"


def create_token(user_id: int, openid: str) -> str:
    """签发 token; payload 只放 user_id/openid/exp, 微信 session_key 绝不下发(前端能解出 payload). """
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "user_id": user_id,
        "openid": openid,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """验签并返回 payload; 过期与非法 token 都抛 AuthenticationError, 调用方统一按未登录处理. """
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise AuthenticationError("登录已过期，请重新登录")
    except jwt.InvalidTokenError:
        raise AuthenticationError("无效的登录凭证")


def _extract_token(request: Request) -> Optional[str]:
    """从 Authorization 头取 token; 缺失或格式不对返回 None, 是否必须登录由调用方决定. """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]
    return None


async def get_current_user(request: Request) -> int:
    """必选鉴权依赖; 抛出的 AuthenticationError 由 main.py 统一翻成 401/4010. """
    token = _extract_token(request)
    if not token:
        raise AuthenticationError()
    payload = decode_token(token)
    return payload["user_id"]


async def get_optional_user(request: Request) -> Optional[int]:
    """可选鉴权: 认证失败一律返回 None(游客), 不抛.

    token 过期后前端可能仍带旧 token 来出题, 这里抛 401 游客就连题都出不了; 代价是过期不会被提示.
    """
    token = _extract_token(request)
    if not token:
        return None
    try:
        payload = decode_token(token)
        return payload["user_id"]
    except AuthenticationError:
        return None
