"""AI 复盘报告: 计分 -> 生成报告 -> 登录态落库.

落库三步(答题记录 / 报告 / XP)不保证原子, 中途失败只记日志: 报告已经生成出来了,
不能因为写库出错就让用户白等一次.
"""

from typing import Optional

import structlog

from app.core.exceptions import ReportGenerationError
from app.llm.report_chain import generate_report
from app.models.report import ReportGenerateRequest, ReportGenerateResponse
from app.services.scoring_service import compute_score_summary
from app.repositories import quiz_repository, user_repository

logger = structlog.get_logger()


async def handle_report_generate(
    req: ReportGenerateRequest,
    user_id: Optional[int] = None,
) -> ReportGenerateResponse:
    """生成复盘报告; LLM 失败转 ReportGenerationError, 落库失败不外抛(见下方).

    XP 规则: 完成闯关 10 + 每题答对 2, 只奖励完成度与正确率, 题量本身不另计.
    """
    score_summary = compute_score_summary(req.answer_records)

    try:
        report_output = await generate_report(
            topic=req.topic,
            questions=req.questions,
            answer_records=req.answer_records,
            score_summary=score_summary,
        )
    except Exception as e:
        logger.error("report_generation_failed", error=str(e))
        raise ReportGenerationError(f"报告生成失败：{e}") from e

    # 游客也能看报告, 只是不落库: 没历史, 也不加 XP
    if user_id is not None:
        try:
            # 三步写库没有事务: 中途失败会留下半套数据(有答题记录没报告), 取舍是保报告可用
            await quiz_repository.save_answer_record(
                quiz_id=req.quiz_id,
                user_id=user_id,
                records_json=[r.model_dump() for r in req.answer_records],
                total_questions=score_summary["total"],
                correct_count=score_summary["correct"],
                accuracy=score_summary["accuracy"],
            )
            await quiz_repository.save_report(
                quiz_id=req.quiz_id,
                user_id=user_id,
                report_json=report_output.model_dump(),
            )
            xp_gain = 10 + score_summary["correct"] * 2
            await user_repository.add_user_xp(user_id, xp_gain)
        except Exception as e:
            logger.error("report_persist_failed", error=str(e))

    return ReportGenerateResponse(
        accuracy=report_output.accuracy,
        mastered_points=report_output.mastered_points,
        weak_points=report_output.weak_points,
        three_line_summary=report_output.three_line_summary,
        advice=report_output.advice,
        share_quote=report_output.share_quote,
    )
