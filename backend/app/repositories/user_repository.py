"""用户数据访问层.

create_user 在空池时抛 RuntimeError, 不像其他函数静默返回: 没有 DB 还"创建成功"会给出一个
查不到的 user_id, 之后所有登录态都指向幽灵用户.
"""

from __future__ import annotations

from typing import Optional

import structlog

from app.core.db import get_mysql_pool

logger = structlog.get_logger()


async def find_user_by_openid(openid: str) -> Optional[dict]:
    pool = get_mysql_pool()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, openid, nickname, avatar_url, total_xp, created_at, updated_at "
                "FROM users WHERE openid = %s",
                (openid,),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            return {
                "id": row[0],
                "openid": row[1],
                "nickname": row[2],
                "avatar_url": row[3],
                "total_xp": row[4],
                "created_at": row[5],
                "updated_at": row[6],
            }


async def create_user(openid: str) -> dict:
    pool = get_mysql_pool()
    if pool is None:
        raise RuntimeError("数据库未初始化")
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO users (openid) VALUES (%s)",
                (openid,),
            )
            user_id = cur.lastrowid
            # 省一次 SELECT: nickname / total_xp 的默认值要和建表语句手工保持一致
            return {
                "id": user_id,
                "openid": openid,
                "nickname": "学习者",
                "avatar_url": "",
                "total_xp": 0,
            }


async def update_user_profile(user_id: int, nickname: Optional[str], avatar_url: Optional[str]) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    fields = []
    values = []
    if nickname is not None:
        fields.append("nickname = %s")
        values.append(nickname)
    if avatar_url is not None:
        fields.append("avatar_url = %s")
        values.append(avatar_url)
    if not fields:
        return
    values.append(user_id)
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            # 列名来自上面白名单拼的 fields, 值仍走 %s; 不要把任何入参拼进 f-string
            await cur.execute(
                f"UPDATE users SET {', '.join(fields)} WHERE id = %s",
                tuple(values),
            )


async def add_user_xp(user_id: int, xp: int) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            # 用 SQL 自增而不是先读后写: 并发完赛时后写会覆盖前一次加的经验值
            await cur.execute(
                "UPDATE users SET total_xp = total_xp + %s WHERE id = %s",
                (xp, user_id),
            )


async def get_user_by_id(user_id: int) -> Optional[dict]:
    pool = get_mysql_pool()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, openid, nickname, avatar_url, total_xp FROM users WHERE id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            return {
                "id": row[0],
                "openid": row[1],
                "nickname": row[2],
                "avatar_url": row[3],
                "total_xp": row[4],
            }
