"""LangChain ChatOpenAI 工厂.

DeepSeek 提供 OpenAI 兼容协议, 所以直接复用 ChatOpenAI: 换 base_url + api_key 就能连,
不用为它单独接 SDK.
"""

from functools import lru_cache

from langchain_openai import ChatOpenAI

from app.core.config import get_settings


@lru_cache()
def get_chat_model(temperature: float = 0.4) -> ChatOpenAI:
    """按 temperature 缓存实例: 0.4 出题 / 0.5 报告各一份, 避免每次请求重建 ChatOpenAI.

    缓存键里没有 settings, 改 .env 的 key 或模型名后必须重启进程才生效.
    """
    settings = get_settings()
    return ChatOpenAI(
        model=settings.deepseek_model,
        base_url=settings.deepseek_base_url,
        api_key=settings.deepseek_api_key,
        temperature=temperature,
        max_tokens=4096,
    )
