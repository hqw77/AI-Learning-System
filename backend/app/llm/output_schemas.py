"""LangChain 结构化输出 Schema.

models 里两个输出模型的再导出, 定义只留一份; 目前没有调用方, chain 直接 import models.
将来真接 with_structured_output 时才会用到这里.
"""

from app.models.quiz import QuizOutput
from app.models.report import ReportOutput

__all__ = ["QuizOutput", "ReportOutput"]
