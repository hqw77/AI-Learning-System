"""结构化输出 Schema 的再导出(当前无调用方, chain 直接引用 models). """

from app.models.quiz import QuizOutput
from app.models.report import ReportOutput

__all__ = ["QuizOutput", "ReportOutput"]
