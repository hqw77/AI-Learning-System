"""业务异常定义.

service 层只抛类型, 不关心 HTTP 状态码, main.py 的 exception_handler 负责翻译:
QuizGenerationError 500/5001, ReportGenerationError 500/5002,
ContentFilterError 400/4000, AuthenticationError 401/4010, KnowledgeBaseError 400/4001,
其余未捕获异常落到兜底 500/5000. 选自定义异常而非 HTTPException, 是为了让 service 层
不依赖 web 框架, 状态码只属于传输层.
"""


class QuizGenerationError(Exception):
    """题库生成失败: 模型超时, 输出结构不合规, 上游 5xx 都在 quiz_service 里收敛成它. """

    def __init__(self, message: str = "题库生成失败，请稍后重试"):
        # message 会原样进前端 Toast, 拼上游原因时不要带上堆栈或密钥
        self.message = message
        super().__init__(self.message)


class ReportGenerationError(Exception):
    """报告生成失败; 注意落库失败不会抛它(只记日志), 保证已生成的报告对用户可见. """

    def __init__(self, message: str = "报告生成失败，请稍后重试"):
        self.message = message
        super().__init__(self.message)


class ContentFilterError(Exception):
    """输入命中敏感词; 目前是本地关键词表(core/security.py), 未接内容安全接口. """

    def __init__(self, message: str = "输入内容包含敏感词，请修改后重试"):
        self.message = message
        super().__init__(self.message)


class AuthenticationError(Exception):
    """未登录或 token 失效; get_optional_user 会吞掉它并按游客处理. """

    def __init__(self, message: str = "未登录或登录已过期"):
        self.message = message
        super().__init__(self.message)


class KnowledgeBaseError(Exception):
    """知识库操作失败: 格式/大小/数量校验, 文档不存在或尚未 ready. """

    def __init__(self, message: str = "知识库操作失败"):
        self.message = message
        super().__init__(self.message)
