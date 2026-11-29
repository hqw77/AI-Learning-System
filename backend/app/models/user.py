"""用户模型: 登录, 资料, 历史列表与详情. """

from typing import Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    code: str = Field(min_length=1, description="wx.login() 返回的 code")


class LoginResponse(BaseModel):
    token: str
    # 前置引用: UserBrief 定义在本类之后, 不加引号会在导入时 NameError
    user: "UserBrief"


class UserBrief(BaseModel):
    # 登录只回精简版: 统计字段要额外两次聚合查询, 留给 /profile 再算
    id: int
    nickname: str
    avatar_url: str
    total_xp: int


class UserProfile(BaseModel):
    id: int
    nickname: str
    avatar_url: str
    total_xp: int
    quiz_count: int
    correct_count: int
    # SQL AVG 后取整成 int, 列表里的 accuracy 却是 float: 前端别当同一类型处理
    average_accuracy: int


class UpdateProfileRequest(BaseModel):
    # None 表示"这个字段不改"(仓储层直接跳过该列), 不是清空
    nickname: Optional[str] = Field(default=None, max_length=100)
    avatar_url: Optional[str] = Field(default=None, max_length=500)


class QuizHistoryItem(BaseModel):
    quiz_id: str
    title: str
    # 未闯关的 quiz 也会出现在列表里, 这时 accuracy 是 COALESCE 出来的 0.0
    accuracy: float
    question_count: int
    created_at: str


class QuizHistoryList(BaseModel):
    items: list[QuizHistoryItem]
    total: int
    page: int
    page_size: int


class QuizDetailResponse(BaseModel):
    quiz_id: str
    title: str
    summary: str
    user_input: Optional[str] = None
    questions: list  # raw JSON: 库里的结构原样透传, 不再过 Question 校验
    # 出题后没闯关就没有答题记录, 报告也是后补的: 两个字段都可能缺, 前端要判空
    answer_records: Optional[list] = None
    report: Optional[dict] = None
    created_at: str
