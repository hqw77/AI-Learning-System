"""生图流水与额度统计的数据访问. """

from __future__ import annotations

from typing import Optional

import structlog

from app.core.db import get_mysql_pool

logger = structlog.get_logger()


async def get_today_usage_count(user_id: int) -> int:
    """返回用户当天已生图数量; 日期口径是 CURDATE(), 即 MySQL 服务器时区的今天.

 空池返回 0 而不是报错: 本地未配库时按不限制处理, 让出题流程能跑通.
 """
    pool = get_mysql_pool()
    if pool is None:
        return 0
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT COUNT(*) FROM image_generation_logs "
                "WHERE user_id = %s AND created_at >= CURDATE()",
                (user_id,),
            )
            row = await cur.fetchone()
            return row[0] if row else 0


async def log_image_generation(
    user_id: int,
    quiz_id: Optional[str],
    question_id: Optional[str],
    image_url: str,
) -> None:
    """记录一次成功的生图, 用于每日额度统计; 失败不记, 所以这张表是账单不是审计日志."""
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO image_generation_logs (user_id, quiz_id, question_id, image_url) "
                "VALUES (%s, %s, %s, %s)",
                (user_id, quiz_id, question_id, image_url),
            )
