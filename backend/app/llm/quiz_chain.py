"""出题 Chain: Prompt → 模型 → 手工解析 JSON → Pydantic 校验.

没用 with_structured_output: 换兼容端点时它对 function calling / response_format 的要求不可控,
手工剥 JSON + model_validate 只依赖文本输出. 空响应抛 ValueError, 
解析失败抛JSONDecodeError / ValidationError, 都由 quiz_service 收敛成 QuizGenerationError.
"""

import json
import re

import structlog
from langchain_core.prompts import ChatPromptTemplate

from app.llm.langchain_factory import get_chat_model
from app.models.quiz import QuizOutput
from app.prompts.quiz_prompt import QUIZ_HUMAN_PROMPT, QUIZ_SYSTEM_PROMPT, SEARCH_CONTEXT_TEMPLATE

logger = structlog.get_logger()


def _extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON, 兼容 markdown 代码块包裹.

    没匹配到代码块就整段当裸 JSON; 解析失败抛 JSONDecodeError, 不在这里吞.
    """
    # 先找 ```json 代码块; 找不到就把整段当裸 JSON. (?:json)? 兼容带语言标记和不带的两种写法
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    raw = match.group(1).strip() if match else text.strip()
    return json.loads(raw)


async def generate_quiz(
    user_input: str,
    question_count: int = 5,
    difficulty: str = "mixed",
    search_context: str = "",
) -> QuizOutput:
    # 0.4: 题目要有变化, 又不能高到让 JSON 结构跑偏; 报告链用 0.5 是同样的取舍
    llm = get_chat_model(temperature=0.4)

    # 没参考资料就整段留空: 拼出空标题会让模型以为有资料, 转而编造来源
    search_context_section = (
        SEARCH_CONTEXT_TEMPLATE.format(search_context=search_context)
        if search_context
        else ""
    )

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", QUIZ_SYSTEM_PROMPT),
            ("human", QUIZ_HUMAN_PROMPT),
        ]
    )

    chain = prompt | llm

    result = await chain.ainvoke(
        {
            "user_input": user_input,
            "question_count": question_count,
            "difficulty": difficulty,
            "search_context_section": search_context_section,
        }
    )

    content = result.content
    # 记录原始响应, 方便排查问题(只截取前200字符)
    logger.debug("llm_quiz_raw_response", content_length=len(content), content_preview=content[:200] if content else "<empty>")

    if not content:
        raise ValueError("LLM 返回内容为空")

    data = _extract_json(content)
    # 只有真正符合 QuizOutput 模型的数据才能被返回.
    return QuizOutput.model_validate(data)
