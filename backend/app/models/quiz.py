"""题库领域模型: 题目, 选项, 出题请求与任务状态. """

from typing import Literal
from pydantic import BaseModel, Field


class QuestionOption(BaseModel):
    key: str = Field(description="选项标识，如 A、B、C、D")
    text: str = Field(description="选项文本")


class Question(BaseModel):
    id: str = Field(description="题目编号，如 q1")
    type: Literal["single", "multiple", "judge"] = Field(description="题型")
    stem: str = Field(description="题干")
    # judge 题的选项由 prompt 固定成 A 正确 / B 错误, 后端不复核模型是否照做
    options: list[QuestionOption] = Field(description="选项列表")
    # schema 强制为列表: 单选和判断也只会有一个元素, 别按字符串处理
    answer: list[str] = Field(description="正确答案的 key 列表")
    explanation: str = Field(description="详细讲解")
    knowledge_point: str = Field(description="知识点标签")
    difficulty: Literal["easy", "medium", "hard"] = Field(description="难度")
    image_url: str | None = Field(default=None, description="AI 生成的题目配图 URL（可选）")


class QuizOutput(BaseModel):
    """AI 生成题库的结构化输出 Schema"""

    title: str = Field(description="学习主题")
    summary: str = Field(description="本次题库的主题摘要")
    questions: list[Question] = Field(description="题目列表")


class QuizGenerateRequest(BaseModel):
    user_input: str = Field(
        min_length=1,
        max_length=2000,
        description="用户输入的学习内容",
    )
    question_count: int = Field(default=5, ge=3, le=10, description="题目数量")
    difficulty: Literal["easy", "medium", "hard", "mixed"] = Field(
        default="mixed", description="难度"
    )
    # 传了就必须登录且文档已 ready: 校验在 quiz_service._validate_doc_id
    doc_id: str | None = Field(
        default=None, description="可选，指定基于某篇知识库文档出题"
    )
    generate_images: bool = Field(
        default=False, description="是否为每道题目生成配图"
    )


class QuizGenerateResponse(BaseModel):
    quiz_id: str
    title: str
    summary: str
    questions: list[Question]
    # 有值不代表失败: 生图降级只在这里留提示, 题目本身照常返回
    image_notice: str | None = Field(
        default=None, description="配图相关的提示信息（如未登录/额度已用完/部分题目未配图等），无异常时为 None"
    )


class AnswerRecord(BaseModel):
    question_id: str
    selected_answers: list[str]
    is_correct: bool
    # 前端自己计时上报, 只用于统计; 游客数据不校验, 别当审计依据
    duration_ms: int = Field(ge=0)


# ---- 异步任务模型 ----

class QuizTaskCreateResponse(BaseModel):
    """创建出题任务的响应"""
    task_id: str


class QuizTaskStatusResponse(BaseModel):
    """轮询任务状态的响应"""
    task_id: str
    status: Literal["pending", "running", "completed", "failed"]
    # 只有 completed 才非空; failed 时原因在上面的 error_message 里
    result: "QuizGenerateResponse | None" = None
    error_message: str | None = None
