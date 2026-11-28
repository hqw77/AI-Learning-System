"""输入敏感词预检.

已知限制: 本地关键词表, 不是内容安全接口--只做 substring 匹配, 分词/拼音/拆字都能绕过.
"""

# 中文没有词边界, "爆炸性增长" 这类正常说法也会命中--加词前先评估误杀
BLOCKED_KEYWORDS = [
    "暴力",
    "色情",
    "赌博",
    "毒品",
    "自杀",
    "恐怖",
    "炸弹",
    "爆炸",
    "入侵",
    "黑客攻击",
    "武器",
]


def check_content(text: str) -> bool:
    """返回 True 表示安全; 调用方写的是 if not check_content(...), 别把返回值当"命中". """
    text_lower = text.lower()
    for kw in BLOCKED_KEYWORDS:
        if kw in text_lower:
            return False
    return True
