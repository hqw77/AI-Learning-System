"""出题服务: 把用户输入变成一套可闯关的题目, 同步与异步(后台任务)两个入口. """

import asyncio
import uuid
from typing import Optional

import structlog

from app.core.security import check_content
from app.core.exceptions import QuizGenerationError, ContentFilterError, KnowledgeBaseError
from app.llm.quiz_chain import generate_quiz
from app.models.quiz import (
    QuizGenerateRequest,
    QuizGenerateResponse,
    QuizOutput,
    QuizTaskCreateResponse,
    QuizTaskStatusResponse,
)
from app.repositories import quiz_repository
from app.repositories import task_repository
from app.repositories import knowledge_repository
from app.services import rag_service
from app.services import image_service
from app.services.search_service import fetch_knowledge_context

logger = structlog.get_logger()


async def _maybe_generate_images(
    quiz_output: QuizOutput,
    quiz_id: str,
    user_id: Optional[int],
    generate_images: bool,
) -> Optional[str]:
    """按需配图; 失败只记日志并返回 None, 绝不抛--生图挂了也必须让出题跑完. """

    if not generate_images:
        return None

    try:
        image_map, notice = await image_service.generate_images_for_quiz(
            quiz_output.questions, user_id, quiz_id
        )
        for q in quiz_output.questions:
            if q.id in image_map:
                q.image_url = image_map[q.id]
        return notice
    except Exception as e:
        logger.error("quiz_image_generation_failed", quiz_id=quiz_id, error=str(e))
        return None


async def _validate_doc_id(req: QuizGenerateRequest, user_id: Optional[int]) -> None:
    """校验 doc_id 的归属与就绪状态.

 刻意放在"建任务"之前: 丢到后台再失败, 只会留下一个没人看的 failed 任务,
 用户还得多轮询一次才知道错在哪.
 """

    if req.doc_id is None:
        return

    if user_id is None:
        raise KnowledgeBaseError("使用知识库出题需要先登录")

    doc = await knowledge_repository.get_document(req.doc_id, user_id)
    if doc is None:
        raise KnowledgeBaseError("知识库文档不存在")

    if doc["status"] != "ready":
        raise KnowledgeBaseError(f"知识库文档尚未就绪（当前状态：{doc['status']}），请稍后重试")


async def _fetch_context(req: QuizGenerateRequest, user_id: Optional[int]) -> str:
    """参考资料双通道: 指定文档走 RAG, 否则走联网搜索(没配 key 时返回空串). """

    if req.doc_id is not None:
        return await rag_service.fetch_rag_context(req.user_input, user_id, req.doc_id)
    return await fetch_knowledge_context(req.user_input)


async def handle_quiz_generate(
    req: QuizGenerateRequest,
    user_id: Optional[int] = None,
) -> QuizGenerateResponse:
    """同步出题: 一次请求扛完搜索 + 出题(20~120 秒), 前端已改用异步入口. """

    if not check_content(req.user_input):
        raise ContentFilterError("输入内容包含不当内容，请修改后重试")

    await _validate_doc_id(req, user_id)

    search_context = await _fetch_context(req, user_id)

    try:
        quiz_output = await generate_quiz(
            user_input=req.user_input,
            question_count=req.question_count,
            difficulty=req.difficulty,
            search_context=search_context,
        )
    except Exception as e:
        logger.error("quiz_generation_failed", error=str(e))
        raise QuizGenerationError(f"题库生成失败：{e}") from e

    quiz_id = f"quiz_{uuid.uuid4().hex[:12]}"

    image_notice = await _maybe_generate_images(quiz_output, quiz_id, user_id, req.generate_images)

    if user_id is not None:
        try:
            await quiz_repository.save_quiz_session(
                quiz_id=quiz_id,
                user_id=user_id,
                title=quiz_output.title,
                summary=quiz_output.summary,
                user_input=req.user_input,
                questions_json=[q.model_dump() for q in quiz_output.questions],
            )
        except Exception as e:
            # 落库失败不打断出题: 题目已在内存里, 用户照样能闯关, 只是没历史
            logger.error("quiz_session_save_failed", error=str(e))

    return QuizGenerateResponse(
        quiz_id=quiz_id,
        title=quiz_output.title,
        summary=quiz_output.summary,
        questions=quiz_output.questions,
        image_notice=image_notice,
    )


# ---- 异步任务模式 ----

async def create_quiz_task(
    req: QuizGenerateRequest,
    user_id: Optional[int] = None,
) -> QuizTaskCreateResponse:
    """建任务并立刻返回 task_id, 真正的出题丢到后台跑.

 用进程内 asyncio.create_task 而不是消息队列: 单实例部署, 不想多一个中间件.
 代价是进程重启任务就丢, 没有重试; 真要上量得换 Celery / RQ.
 """

    if not check_content(req.user_input):
        raise ContentFilterError("输入内容包含不当内容，请修改后重试")

    await _validate_doc_id(req, user_id)

    task_id = f"task_{uuid.uuid4().hex[:12]}"

    await task_repository.create_task(
        task_id=task_id,
        user_id=user_id,
        user_input=req.user_input,
        question_count=req.question_count,
        difficulty=req.difficulty,
    )

    asyncio.create_task(_run_quiz_task(task_id, req, user_id))

    return QuizTaskCreateResponse(task_id=task_id)


async def _run_quiz_task(
    task_id: str,
    req: QuizGenerateRequest,
    user_id: Optional[int],
) -> None:
    """后台执行体: running → completed / failed, 任何异常都只落库不外抛. """

    try:
        # 状态流转: pending -> running
        await task_repository.update_task_status(task_id, "running")
        logger.info("quiz_task_started", task_id=task_id)

        # 获取上下文(耗时)
        search_context = await _fetch_context(req, user_id)

        # 调用大模型生成(耗时)
        quiz_output = await generate_quiz(
            user_input=req.user_input,
            question_count=req.question_count,
            difficulty=req.difficulty,
            search_context=search_context,
        )

        quiz_id = f"quiz_{uuid.uuid4().hex[:12]}"

        image_notice = await _maybe_generate_images(quiz_output, quiz_id, user_id, req.generate_images)

        # 登录用户落库
        if user_id is not None:
            try:
                await quiz_repository.save_quiz_session(
                    quiz_id=quiz_id,
                    user_id=user_id,
                    title=quiz_output.title,
                    summary=quiz_output.summary,
                    user_input=req.user_input,
                    questions_json=[q.model_dump() for q in quiz_output.questions],
                )
            except Exception as e:
                logger.error("quiz_session_save_failed", task_id=task_id, error=str(e))

        result = QuizGenerateResponse(
            quiz_id=quiz_id,
            title=quiz_output.title,
            summary=quiz_output.summary,
            questions=quiz_output.questions,
            image_notice=image_notice,
        )

        # 状态流转: running -> completed, 并将生成的题目 JSON 存入数据库
        await task_repository.update_task_status(
            task_id, "completed", result_json=result.model_dump()
        )
        logger.info("quiz_task_completed", task_id=task_id, quiz_id=quiz_id)

    except Exception as e:
        logger.error("quiz_task_failed", task_id=task_id, error=str(e))
        # error_message 列是 VARCHAR(500), 不截断会让这次 UPDATE 直接失败
        await task_repository.update_task_status(
            task_id, "failed", error_message=str(e)[:500]
        )


async def get_quiz_task_status(
    task_id: str, user_id: Optional[int] = None
) -> Optional[QuizTaskStatusResponse]:
    """按 task_id 查状态; 任务属于某用户时只允许本人读取, 他人一律当作不存在."""

    row = await task_repository.get_task(task_id)
    if row is None:
        return None

    # 不区分「不存在」与「无权访问」, 避免用 task_id 枚举别人的任务
    owner = row.get("user_id")
    if owner is not None and owner != user_id:
        return None

    result = None
    # 只有状态为 completed 且存在结果时, 才反序列化成 Pydantic 模型返回给前端
    if row["status"] == "completed" and row.get("result_json"):
        result = QuizGenerateResponse.model_validate(row["result_json"])

    return QuizTaskStatusResponse(
        task_id=row["task_id"],
        status=row["status"],
        result=result,
        error_message=row.get("error_message"),
    )
