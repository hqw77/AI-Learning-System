"""测量「创建异步出题任务」接口的响应耗时（不调用大模型）.

做法:
- 启动真实 MySQL 连接池, 用 ASGI 客户端直接打 /api/v1/quiz/generate/async;
- 把后台执行体 `_run_quiz_task` 替换成空实现, 避免真的去调 DeepSeek;
- 分别测「串行 30 次」与「并发 30 次」, 输出 P50 / P95 / P99 / max;
- 结束后删掉本次写入的 quiz_tasks 记录.

用法（在 backend 目录下）:
    python scripts/bench_task_create.py
"""

from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.db import close_mysql_pool, get_mysql_pool, init_mysql  # noqa: E402
from app.main import app  # noqa: E402
from app.services import quiz_service  # noqa: E402

PAYLOAD = {"user_input": "JWT 的结构与签名验证", "question_count": 3, "difficulty": "easy"}


async def _noop(*args, **kwargs) -> None:
    """替代后台任务: 只让 create_task 立刻结束, 不触发模型调用."""
    return None


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((pct / 100) * (len(ordered) - 1))))
    return ordered[index]


async def main() -> int:
    await init_mysql()
    pool = get_mysql_pool()
    if pool is None:
        print("MySQL 未初始化, 无法测真实写入")
        return 1

    original_runner = quiz_service._run_quiz_task
    quiz_service._run_quiz_task = _noop  # type: ignore[assignment]

    task_ids: list[str] = []
    transport = ASGITransport(app=app)

    try:
        async with AsyncClient(transport=transport, base_url="http://bench") as client:
            # 串行 30 次
            serial: list[float] = []
            for _ in range(30):
                started = time.perf_counter()
                resp = await client.post("/api/v1/quiz/generate/async", json=PAYLOAD)
                serial.append((time.perf_counter() - started) * 1000)
                body = resp.json()
                if body.get("code") != 0:
                    print("请求失败:", body)
                    return 1
                task_ids.append(body["data"]["task_id"])

            # 并发 30 次
            async def one() -> float:
                started = time.perf_counter()
                resp = await client.post("/api/v1/quiz/generate/async", json=PAYLOAD)
                elapsed = (time.perf_counter() - started) * 1000
                body = resp.json()
                if body.get("code") == 0:
                    task_ids.append(body["data"]["task_id"])
                return elapsed

            concurrent_started = time.perf_counter()
            concurrent = await asyncio.gather(*(one() for _ in range(30)))
            wall = (time.perf_counter() - concurrent_started) * 1000
    finally:
        quiz_service._run_quiz_task = original_runner  # type: ignore[assignment]

    def report(label: str, values: list[float]) -> None:
        print(
            f"{label}: n={len(values)} "
            f"P50={statistics.median(values):.1f}ms "
            f"P95={_percentile(values, 95):.1f}ms "
            f"P99={_percentile(values, 99):.1f}ms "
            f"max={max(values):.1f}ms"
        )

    report("串行 30 次", serial)
    report("并发 30 次", concurrent)
    print(f"并发 30 次总墙钟: {wall:.1f}ms, 平均吞吐 {30 / (wall / 1000):.0f} req/s")

    # 清理本次写入的任务记录
    if task_ids:
        placeholders = ",".join(["%s"] * len(task_ids))
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"DELETE FROM quiz_tasks WHERE task_id IN ({placeholders})", tuple(task_ids)
                )
            await conn.commit()
        print(f"已清理 {len(task_ids)} 条 quiz_tasks 记录")

    await close_mysql_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
