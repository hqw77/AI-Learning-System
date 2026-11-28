"""ID 生成工具; quiz_id 实际在 quiz_service 里内联生成, 这里没有调用方, 改格式时两处要一起改. """

import uuid


def gen_quiz_id() -> str:
    return f"quiz_{uuid.uuid4().hex[:12]}"
