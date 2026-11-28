"""闯关历史: 只读 quiz_sessions / answer_records, 不写库. """

from __future__ import annotations

from app.models.user import QuizHistoryItem, QuizHistoryList, QuizDetailResponse
from app.repositories import quiz_repository


async def get_quiz_history(user_id: int, page: int = 1, page_size: int = 10) -> QuizHistoryList:
    """分页查列表; page/page_size 已由路由层的 Query(ge=1, le=50) 卡过, 这里不再校验. """
    items, total = await quiz_repository.get_user_quiz_list(user_id, page, page_size)
    return QuizHistoryList(
        items=[QuizHistoryItem(**item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_quiz_detail(quiz_id: str, user_id: int) -> QuizDetailResponse | None:
    """返回 None 表示"不存在"或"不属于该用户"--合并成一个结果, 避免泄露 quiz_id 是否存在. """
    detail = await quiz_repository.get_quiz_detail(quiz_id, user_id)
    if detail is None:
        return None
    return QuizDetailResponse(**detail)
