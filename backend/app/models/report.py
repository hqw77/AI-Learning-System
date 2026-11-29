"""报告模型: 生成请求与结构化输出. """

from pydantic import BaseModel, Field
from .quiz import Question, AnswerRecord


class ReportGenerateRequest(BaseModel):
    quiz_id: str
    topic: str
    questions: list[Question]
    answer_records: list[AnswerRecord]


class ReportOutput(BaseModel):
    """AI 生成报告的结构化输出 Schema"""

    # 模型自报的百分比, 可能和本地 compute_score_summary 不一致(库里存的是本地值)
    accuracy: int = Field(description="正确率百分比")
    mastered_points: list[str] = Field(description="掌握较好的知识点")
    weak_points: list[str] = Field(description="薄弱知识点")
    # prompt 要求正好三句, 但列表长度没有校验: 前端别按固定行数排版
    three_line_summary: list[str] = Field(description="三句知识总结")
    advice: list[str] = Field(description="后续建议")
    share_quote: str = Field(description="一句可用于分享的学习金句")


class ReportGenerateResponse(BaseModel):
    # 字段与 ReportOutput 手工一一拷贝: 给模型加字段必须在这里补上, 否则接口看不到
    accuracy: int
    mastered_points: list[str]
    weak_points: list[str]
    three_line_summary: list[str]
    advice: list[str]
    share_quote: str
