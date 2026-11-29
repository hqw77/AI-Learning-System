"""报告 Chain: 答题记录 + 统计 → Prompt → 模型 → JSON → ReportOutput.

温度 0.5 比出题的 0.4 稍高: 报告要的是自然的鼓励式措辞, 结构跑偏的风险比题库小. JSON 解析
同样兼容 markdown 代码块, 失败抛 JSONDecodeError / ValidationError, 由 report_service
收敛成 ReportGenerationError.
"""

import json
import re

from langchain_core.prompts import ChatPromptTemplate

from app.llm.langchain_factory import get_chat_model
from app.models.quiz import Question, AnswerRecord
from app.models.report import ReportOutput
from app.prompts.report_prompt import REPORT_HUMAN_PROMPT, REPORT_SYSTEM_PROMPT


def _extract_json(text: str) -> dict:
    """剥掉 markdown 代码块壳, 返回解析后的 dict.

    没有代码块时按裸 JSON 解析; 解析失败抛 JSONDecodeError, 不在这里吞.
    """
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    raw = match.group(1).strip() if match else text.strip()
    return json.loads(raw)


async def generate_report(
    topic: str,
    questions: list[Question],
    answer_records: list[AnswerRecord],
    score_summary: dict,
) -> ReportOutput:
    llm = get_chat_model(temperature=0.5)

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", REPORT_SYSTEM_PROMPT),
            ("human", REPORT_HUMAN_PROMPT),
        ]
    )

    chain = prompt | llm

    # ensure_ascii=False: 中文原样进上下文, 转 \uXXXX 既费 token 又伤可读性
    result = await chain.ainvoke(
        {
            "topic": topic,
            "quiz_json": json.dumps(
                [q.model_dump() for q in questions], ensure_ascii=False
            ),
            "answer_records": json.dumps(
                [r.model_dump() for r in answer_records], ensure_ascii=False
            ),
            "score_summary": json.dumps(score_summary, ensure_ascii=False),
        }
    )

    data = _extract_json(result.content)
    return ReportOutput.model_validate(data)
