"""知识获取: 用 ReAct Agent 联网搜索, 给没指定文档的出题场景当参考资料.

ReAct 就是"想一步 -> 调工具 -> 看结果 -> 再决定下一步", 循环到模型给出最终答案;
这里挂 3 个 Tavily 工具(浅搜 / 深搜 / URL 提取), Prompt 里规定最多调 4 次.
"""

import asyncio
import time

import structlog

from app.core.config import get_settings
from app.prompts.search_prompt import SEARCH_AGENT_SYSTEM_PROMPT

logger = structlog.get_logger()

MAX_CONTEXT_LENGTH = 5000  # 参考资料上限: 再长只会稀释出题指令, 分数并不会更高
AGENT_TIMEOUT_SECONDS = 120  # 出题整单的体感上限; 超时按"没搜到"处理, 不算失败


def _build_agent():
    """每次调用都重建 Agent: 工具, Prompt, 回调都绑在实例上, 复用还要处理状态残留;
    建一次是百毫秒级, 相对一次联网搜索可以忽略.
    """
    from langchain_core.callbacks import AsyncCallbackHandler
    from langgraph.prebuilt import create_react_agent
    from langchain_openai import ChatOpenAI
    from langchain_tavily import TavilyExtract, TavilySearch

    settings = get_settings()

    class _ToolLogger(AsyncCallbackHandler):
        """记录每个工具调用的参数和结果"""

        async def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
            tool_name = serialized.get("name", "unknown")
            logger.info("tool_call_start", tool=tool_name, input=str(input_str)[:500])

        async def on_tool_end(self, output, *, run_id, **kwargs):
            logger.info("tool_call_end", output_length=len(str(output)), output_preview=str(output)[:500])

        async def on_tool_error(self, error, *, run_id, **kwargs):
            logger.warning("tool_call_error", error=str(error)[:300])

        async def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
            logger.debug("llm_call_start", model=serialized.get("kwargs", {}).get("model", "unknown"))

        async def on_llm_end(self, response, *, run_id, **kwargs):
            # 打印 LLM 返回的 tool_calls 决策
            try:
                gen = response.generations[0][0]
                msg = getattr(gen, "message", None)
                if msg and getattr(msg, "tool_calls", None):
                    logger.info("llm_tool_decision", tool_calls=[
                        {"name": tc["name"], "args": str(tc["args"])[:200]}
                        for tc in msg.tool_calls
                    ])
                else:
                    content = getattr(msg, "content", "") if msg else str(gen)[:200]
                    logger.debug("llm_call_end", content_preview=str(content)[:200])
            except Exception:
                logger.debug("llm_call_end", raw=str(response)[:200])

    tool_logger = _ToolLogger()

    # description 不只是文档: 模型把它当"什么时候用哪个工具"的行为指令, 改文案等于改检索策略
    tavily_search_basic = TavilySearch(
        name="tavily_search_basic",
        description="轻量搜索，返回最多 10 条结果的摘要。适合首轮广泛搜索，快速了解主题全貌，帮助判断正确领域。",
        max_results=10,
        include_raw_content=False,
        include_answer=False,
        tavily_api_key=settings.tavily_api_key,
    )

    tavily_search_deep = TavilySearch(
        name="tavily_search_deep",
        description="深度搜索，返回最多 10 条结果的完整页面内容。适合深入了解专业、小众或容易混淆的主题，获取详细知识。",
        max_results=10,
        include_raw_content=True,
        include_answer=False,
        tavily_api_key=settings.tavily_api_key,
    )

    tavily_extract = TavilyExtract(
        name="tavily_extract",
        description="从指定 URL 提取页面完整内容。当用户输入包含网址时使用。",
        extract_depth="basic",
        tavily_api_key=settings.tavily_api_key,
    )

    tools = [tavily_search_basic, tavily_search_deep, tavily_extract]

    llm = ChatOpenAI(
        model=settings.deepseek_model,
        base_url=settings.deepseek_base_url,
        api_key=settings.deepseek_api_key,
        temperature=0.1,
        callbacks=[tool_logger],
    )

    agent = create_react_agent(
        llm,
        tools=tools,
        prompt=SEARCH_AGENT_SYSTEM_PROMPT,
    )

    return agent, tool_logger


async def fetch_knowledge_context(user_input: str) -> str:
    """取知识摘要; 开关关闭 / 没配 key / 超时 / 任何异常都返回空串, 不是抛错.

    空串的语义是"没有参考资料", 出题端照常继续: 抛异常等于整单失败, 代价不对等.
    """
    settings = get_settings()

    # 多级降级保护 1: 配置开关
    if not settings.enable_web_search:
        logger.info("web_search_disabled")
        return ""

    # 多级降级保护 2: 密钥检查
    if not settings.tavily_api_key:
        logger.warning("tavily_api_key_not_configured")
        return ""

    try:
        logger.info("search_agent_starting", user_input=user_input[:100])

        t0 = time.monotonic()
        agent, tool_logger = _build_agent()
        logger.debug("search_agent_built", elapsed_ms=round((time.monotonic() - t0) * 1000))

        # 10 superstep ≈ 4 轮工具(每轮思考+调用两步): 与 Prompt 的"最多 4 次"对齐, 再多只是空转
        t1 = time.monotonic()
        result = await asyncio.wait_for(
            agent.ainvoke(
                {"messages": [{"role": "user", "content": user_input}]},
                config={"recursion_limit": 10, "callbacks": [tool_logger]},
            ),
            timeout=AGENT_TIMEOUT_SECONDS,
        )
        elapsed = round((time.monotonic() - t1) * 1000)

        messages = result.get("messages", [])
        logger.info(
            "search_agent_completed",
            elapsed_ms=elapsed,
            message_count=len(messages),
            message_types=[type(m).__name__ for m in messages],
        )
        for i, msg in enumerate(messages):
            msg_type = type(msg).__name__
            content_preview = str(getattr(msg, "content", ""))[:200]
            tool_calls = getattr(msg, "tool_calls", None)
            logger.debug(
                "search_agent_message",
                index=i,
                type=msg_type,
                content_preview=content_preview,
                tool_calls=len(tool_calls) if tool_calls else 0,
            )

        content = result["messages"][-1].content
        if not content:
            logger.warning("search_agent_empty_response")
            return ""

        # 截断大文本. Tavily 返回的网页原文可能很长(几万字),
        # 直接喂给大模型不仅费钱, 还会导致注意力涣散. 截断至 5000 字符, 平衡信息量和成本.
        if len(content) > MAX_CONTEXT_LENGTH:
            content = content[:MAX_CONTEXT_LENGTH]
            logger.info("search_context_truncated", original_length=len(result["messages"][-1].content))

        logger.info("search_context_fetched", length=len(content))
        return content

    except asyncio.TimeoutError:
        # 多级降级保护 3: 超时兜底. 哪怕超时也不阻断主流程, 直接返回空串.
        # _build_agent 抛错时 t1 未赋值, dir() 探一下避免 UnboundLocalError
        elapsed = round((time.monotonic() - t1) * 1000) if 't1' in dir() else -1
        logger.warning("search_agent_timeout", timeout=AGENT_TIMEOUT_SECONDS, elapsed_ms=elapsed, user_input=user_input[:100])
        return ""
    except Exception as e:
        # 多级降级保护 4: 全异常兜底.
        logger.warning("search_agent_error", error=str(e), error_type=type(e).__name__, user_input=user_input[:100])
        return ""
