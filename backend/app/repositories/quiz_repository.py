"""会话, 答题记录, 报告三张表的数据访问. """

from __future__ import annotations

import json
from typing import Optional

import aiomysql
import structlog

from app.core.db import get_mysql_pool

logger = structlog.get_logger()


async def save_quiz_session(
    quiz_id: str,
    user_id: Optional[int],
    title: str,
    summary: str,
    user_input: str,
    questions_json: list,
) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO quiz_sessions (quiz_id, user_id, title, summary, user_input, questions_json) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    quiz_id,
                    user_id,
                    title,
                    summary,
                    user_input,
                    json.dumps(questions_json, ensure_ascii=False),
                ),
            )


async def save_answer_record(
    quiz_id: str,
    user_id: Optional[int],
    records_json: list,
    total_questions: int,
    correct_count: int,
    accuracy: float,
) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO answer_records (quiz_id, user_id, records_json, total_questions, correct_count, accuracy) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    quiz_id,
                    user_id,
                    json.dumps(records_json, ensure_ascii=False),
                    total_questions,
                    correct_count,
                    accuracy,
                ),
            )


async def save_report(
    quiz_id: str,
    user_id: Optional[int],
    report_json: dict,
) -> None:
    pool = get_mysql_pool()
    if pool is None:
        return
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO reports (quiz_id, user_id, report_json) VALUES (%s, %s, %s)",
                (
                    quiz_id,
                    user_id,
                    json.dumps(report_json, ensure_ascii=False),
                ),
            )


async def save_report_bundle(
    *,
    user_id: int,
    quiz_id: str,
    records_json: list,
    total_questions: int,
    correct_count: int,
    accuracy: float,
    report_json: dict,
    xp_gain: int,
) -> bool:
    """一个事务内写完 答题记录 + 报告 + 经验值, 返回是否为首次结算.

    幂等: 两个 INSERT 走 ON DUPLICATE KEY UPDATE, 重复提交只覆盖不报错;
    只有 reports 里原本不存在这条记录时才加 XP, 所以重复点「生成报告」不会白送经验值.
    """
    pool = get_mysql_pool()
    if pool is None:
        return False

    async with pool.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id FROM reports WHERE quiz_id = %s FOR UPDATE", (quiz_id,)
                )
                settled_before = await cur.fetchone() is not None

                await cur.execute(
                    "INSERT INTO answer_records "
                    "(quiz_id, user_id, records_json, total_questions, correct_count, accuracy) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE user_id = VALUES(user_id), "
                    "records_json = VALUES(records_json), "
                    "total_questions = VALUES(total_questions), "
                    "correct_count = VALUES(correct_count), "
                    "accuracy = VALUES(accuracy)",
                    (
                        quiz_id,
                        user_id,
                        json.dumps(records_json, ensure_ascii=False),
                        total_questions,
                        correct_count,
                        accuracy,
                    ),
                )
                await cur.execute(
                    "INSERT INTO reports (quiz_id, user_id, report_json) VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE user_id = VALUES(user_id), "
                    "report_json = VALUES(report_json)",
                    (quiz_id, user_id, json.dumps(report_json, ensure_ascii=False)),
                )

                if not settled_before:
                    await cur.execute(
                        "UPDATE users SET total_xp = total_xp + %s WHERE id = %s",
                        (xp_gain, user_id),
                    )
            await conn.commit()
            return not settled_before
        except Exception:
            await conn.rollback()
            raise


async def get_user_quiz_count(user_id: int) -> int:
    pool = get_mysql_pool()
    if pool is None:
        return 0
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT COUNT(*) FROM quiz_sessions WHERE user_id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            return row[0] if row else 0


async def get_user_answer_stats(user_id: int) -> dict:
    """返回总答对题数与平均正确率; 空池时返回 0, 和"新用户"区分不开."""
    pool = get_mysql_pool()
    if pool is None:
        return {"correct_count": 0, "average_accuracy": 0}
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT COALESCE(SUM(correct_count), 0), COALESCE(AVG(accuracy), 0) "
                "FROM answer_records WHERE user_id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            return {
                "correct_count": int(row[0]) if row else 0,
                "average_accuracy": round(float(row[1])) if row else 0,
            }


async def get_user_quiz_list(user_id: int, page: int, page_size: int) -> tuple[list[dict], int]:
    """分页取闯关历史, 返回 (items, total)."""
    pool = get_mysql_pool()
    if pool is None:
        return [], 0
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            # 总数
            await cur.execute(
                "SELECT COUNT(*) FROM quiz_sessions WHERE user_id = %s",
                (user_id,),
            )
            total = (await cur.fetchone())[0]

            # 列表
            offset = (page - 1) * page_size
            await cur.execute(
                "SELECT qs.quiz_id, qs.title, "
                "COALESCE(ar.accuracy, 0), COALESCE(ar.total_questions, 0), "
                "qs.created_at "
                "FROM quiz_sessions qs "
                "LEFT JOIN answer_records ar ON qs.quiz_id = ar.quiz_id "
                "WHERE qs.user_id = %s "
                "ORDER BY qs.created_at DESC "
                "LIMIT %s OFFSET %s",
                (user_id, page_size, offset),
            )
            rows = await cur.fetchall()
            items = [
                {
                    "quiz_id": r[0],
                    "title": r[1],
                    "accuracy": float(r[2]),
                    "question_count": r[3],
                    "created_at": r[4].strftime("%Y-%m-%d %H:%M:%S") if r[4] else "",
                }
                for r in rows
            ]
            return items, total


async def get_quiz_detail(quiz_id: str, user_id: int) -> Optional[dict]:
    """取单次闯关详情; 带 user_id 过滤, 否则知道 quiz_id 就能读别人的答题记录."""
    pool = get_mysql_pool()
    if pool is None:
        return None
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT quiz_id, title, summary, user_input, questions_json, created_at "
                "FROM quiz_sessions WHERE quiz_id = %s AND user_id = %s",
                (quiz_id, user_id),
            )
            qs_row = await cur.fetchone()
            if qs_row is None:
                return None

            # MySQL JSON 列可能返回 str, 也可能已被驱动解析好, 三处 json.loads 都要兼容
            result = {
                "quiz_id": qs_row[0],
                "title": qs_row[1],
                "summary": qs_row[2],
                "user_input": qs_row[3],
                "questions": json.loads(qs_row[4]) if isinstance(qs_row[4], str) else qs_row[4],
                "created_at": qs_row[5].strftime("%Y-%m-%d %H:%M:%S") if qs_row[5] else "",
            }

            # 答题记录
            await cur.execute(
                "SELECT records_json FROM answer_records WHERE quiz_id = %s",
                (quiz_id,),
            )
            ar_row = await cur.fetchone()
            if ar_row:
                result["answer_records"] = json.loads(ar_row[0]) if isinstance(ar_row[0], str) else ar_row[0]

            # 报告
            await cur.execute(
                "SELECT report_json FROM reports WHERE quiz_id = %s",
                (quiz_id,),
            )
            rp_row = await cur.fetchone()
            if rp_row:
                result["report"] = json.loads(rp_row[0]) if isinstance(rp_row[0], str) else rp_row[0]

            return result
