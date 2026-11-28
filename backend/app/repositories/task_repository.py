"""异步任务数据访问层.

quiz_tasks 是 pending → running → completed/failed 的状态机: 只有 completed 带 result_json,
failed 带 error_message. 这里没有事务, 更新是整行覆盖写.
无连接池时全部静默跳过, 本地不配库时后台任务等于没有任务记录.
"""

from __future__ import annotations

import json
from typing import Optional

import structlog

from app.core.db import get_mysql_pool

logger = structlog.get_logger()


async def create_task(
    task_id: str,
    user_id: Optional[int],
    user_input: str,
    question_count: int,
    difficulty: str,
) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO quiz_tasks (task_id, user_id, user_input, question_count, difficulty, status) "
                "VALUES (%s, %s, %s, %s, %s, 'pending')",
                (task_id, user_id, user_input, question_count, difficulty),
            )


async def update_task_status(
    task_id: str,
    status: str,
    result_json: Optional[dict] = None,
    error_message: Optional[str] = None,
) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            # 整行覆盖: 传 None 会清掉 result_json / error_message, 只适合单向推进状态
            await cur.execute(
                "UPDATE quiz_tasks SET status = %s, result_json = %s, error_message = %s WHERE task_id = %s",
                (
                    status,
                    json.dumps(result_json, ensure_ascii=False) if result_json else None,
                    error_message,
                    task_id,
                ),
            )


async def get_task(task_id: str) -> Optional[dict]:
    pool = get_mysql_pool()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT task_id, status, result_json, error_message FROM quiz_tasks WHERE task_id = %s",
                (task_id,),
            )
            row = await cur.fetchone()
            if row and row.get("result_json"):
                if isinstance(row["result_json"], str):
                    row["result_json"] = json.loads(row["result_json"])
            return row


# 这行 import 本该在文件顶部: 第 67 行已经用了 aiomysql.DictCursor, 之所以没炸,
# 是因为模块导入发生在函数调用之前; 本次只改注释不动代码, 建议后续把它移上去
import aiomysql
