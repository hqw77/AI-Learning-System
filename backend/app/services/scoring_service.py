"""计分: 把答题记录聚合成报告用的分数摘要, 纯函数, 不读库也不写库. """

from app.models.quiz import AnswerRecord


def compute_score_summary(answer_records: list[AnswerRecord]) -> dict:
    """accuracy 是 0~100 的整数百分比(前端直接展示), 不是 0~1 小数; 空列表返回全 0 避免除零. """
    total = len(answer_records)
    correct = sum(1 for r in answer_records if r.is_correct)
    accuracy = round(correct / total * 100) if total > 0 else 0
    avg_duration = (
        round(sum(r.duration_ms for r in answer_records) / total) if total > 0 else 0
    )

    return {
        "total": total,
        "correct": correct,
        "wrong": total - correct,
        "accuracy": accuracy,
        "avg_duration_ms": avg_duration,
    }
