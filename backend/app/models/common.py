"""通用响应模型: HTTP 状态码只表达传输层结果, 业务成败看 code, 前端两者都要判."""

from typing import Any, Optional
from pydantic import BaseModel


class ApiResponse(BaseModel):
    # 0 才是成功; 非 0 业务码主要在 main.py 的 exception_handler 里分配
    code: int = 0
    message: str = "ok"
    data: Optional[Any] = None

    @classmethod
    def success(cls, data: Any = None, message: str = "ok") -> "ApiResponse":
        return cls(code=0, message=message, data=data)

    @classmethod
    def error(cls, code: int, message: str) -> "ApiResponse":
        return cls(code=code, message=message, data=None)
