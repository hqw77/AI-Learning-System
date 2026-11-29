"""题目配图: 按题目内容生图, 下载后传 COS, 返回永久 URL.

流程: 拼 Prompt -> 线程池里调百炼 qwen-image(同步 SDK) -> 下载临时 URL -> 上传 COS.
额度按"每人每天"记在 image_generation_logs, 并发由信号量压着.
铁律: 生图是锦上添花, 任何失败都只降级成"这题没图", 绝不能影响出题主流程.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Optional

import httpx
import structlog

from app.core.config import get_settings
from app.models.quiz import Question
from app.repositories import image_repository
from app.services.cos_service import upload_image_bytes

logger = structlog.get_logger()

IMAGE_DOWNLOAD_TIMEOUT = 30.0  # 临时 URL 有效期短, CDN 偶尔慢; 30 秒拿不到就弃掉这题


def _derive_image_base_url(dashscope_base_url: str) -> str:
    """生图只走 DashScope 原生接口, 兼容模式端点不提供 MultiModalConversation.

    兼容地址 .../compatible-mode/v1 对应原生 .../api/v1; 没有该后缀时原样返回(自建网关).
    """
    if dashscope_base_url.endswith("/compatible-mode/v1"):
        return dashscope_base_url[: -len("/compatible-mode/v1")] + "/api/v1"
    return dashscope_base_url


def build_image_prompt(question: Question) -> str:
    """把知识点和题干拼进 Prompt, 并明确禁止出现文字 / 答案: 否则模型真的会把答案画上去. """
    return (
        f"为一道学习闯关题目生成配图。知识点：{question.knowledge_point}。"
        f"题目内容：{question.stem}。\n"
        "要求：画面聚焦题目描述的核心主体（如具体的单词实物、动植物、历史场景、地理风貌等），"
        "根据内容自行选择最合适的写实摄影或扁平插画风格，构图简洁、主体突出、色彩明快，"
        "适合作为教学配图；画面中不要出现任何文字、字母、水印或题目答案。"
    )


def _call_image_model_sync(prompt: str) -> str:
    """同步 SDK, 会一直阻塞到出图: 只能在 to_thread 里跑, 否则整个服务跟着卡住. """
    import dashscope
    from dashscope import MultiModalConversation

    settings = get_settings()

    base_url = settings.dashscope_image_base_url or _derive_image_base_url(settings.dashscope_base_url)
    if base_url:
        # 改的是 dashscope 模块级全局变量, 进程内只能有一个值; 多套配置会互相覆盖
        dashscope.base_http_api_url = base_url

    response = MultiModalConversation.call(
        api_key=settings.dashscope_image_api_key or settings.dashscope_api_key,
        model=settings.dashscope_image_model,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        result_format="message",
        size=settings.image_gen_size,
        watermark=False,
        prompt_extend=True,
    )

    if response.status_code != 200:
        raise RuntimeError(f"生图失败：{response.code} {response.message}")

    return response.output.choices[0].message.content[0]["image"]


async def _download_image(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=IMAGE_DOWNLOAD_TIMEOUT) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


async def generate_image_for_question(question: Question, quiz_id: str) -> Optional[str]:
    """单题生图; 失败只 warning 并返回 None--调用方用 gather 并发, 一个异常会拖垮整批. """
    try:
        prompt = build_image_prompt(question)
        temp_url = await asyncio.to_thread(_call_image_model_sync, prompt)
        image_bytes = await _download_image(temp_url)

        settings = get_settings()
        key = f"{settings.cos_upload_prefix}{quiz_id}/{question.id}_{uuid.uuid4().hex[:8]}.png"
        return await upload_image_bytes(image_bytes, key)
    except Exception as e:
        logger.warning(
            "question_image_generation_failed",
            question_id=question.id,
            quiz_id=quiz_id,
            error=str(e),
        )
        return None


async def generate_images_for_quiz(
    questions: list[Question],
    user_id: Optional[int],
    quiz_id: str,
) -> tuple[dict[str, str], Optional[str]]:
    """批量生图; 永远不抛异常, 返回 (question_id -> url 映射, 给前端的一句话提示).

    不抛的理由: 题目已经生成好了, 配图失败只该少几张图, 不该让用户重来一次.
    """
    settings = get_settings()

    if user_id is None:
        return {}, "登录后才能使用生成图片功能，本次出题未生成配图"

    try:
        used = await image_repository.get_today_usage_count(user_id)
    except Exception as e:
        logger.warning("image_quota_check_failed", user_id=user_id, error=str(e))
        # 查不到额度就按 0 算: 生图是增值功能, 宁可多给一张, 也别误伤正常出题
        used = 0

    remaining = max(0, settings.image_gen_daily_limit - used)

    if remaining <= 0:
        return {}, f"今日生成图片次数已用完（{settings.image_gen_daily_limit} 张/天），本次出题未生成配图"

    target_questions = questions[:remaining]
    notice = None
    if len(target_questions) < len(questions):
        notice = (
            f"今日生图额度剩余 {remaining} 张，已为前 {len(target_questions)} 题生成配图，"
            "其余题目未配图"
        )

    # 并发压到 image_gen_max_concurrency(默认 5): 同一个 key 并发太高会被上游批量 429
    semaphore = asyncio.Semaphore(settings.image_gen_max_concurrency)

    async def _run(q: Question) -> tuple[str, Optional[str]]:
        async with semaphore:
            url = await generate_image_for_question(q, quiz_id)
            return q.id, url

    results = await asyncio.gather(*(_run(q) for q in target_questions))

    image_map: dict[str, str] = {}
    for question_id, url in results:
        if not url:
            continue
        image_map[question_id] = url
        try:
            await image_repository.log_image_generation(user_id, quiz_id, question_id, url)
        except Exception as e:
            logger.warning("image_usage_log_failed", user_id=user_id, error=str(e))

    return image_map, notice
