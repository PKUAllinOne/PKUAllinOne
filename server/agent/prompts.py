"""三要素 prompt（docs/demo/Demo示范实现指南 §五）+ 检索结果拼装。

Agent 与提示词岗开工后从这里接管、持续迭代（docs/demo/Demo示范实现指南 §六对照表）。
"""

PROMPT_TEMPLATE = """你是"北大百事通"，回答关于北大办事流程、联系方式、课程信息的问题。

规则：
1. 只能根据下面的【资料】回答，不许使用资料之外的知识；
2. 资料不足以回答时，直接说"知识库里没有相关资料"，不许编造；
3. 回答中引用资料的地方标注 [1][2]，回答末尾不需要重复列出来源（系统会另行展示）。

【资料】
{chunks}
"""


def render_context(chunks: list[dict]) -> str:
    """把检索结果拼成带编号的资料块——prompt 里 [1][2] 的编号来源。"""
    if not chunks:
        return "（无检索结果）"
    blocks = [
        f"【资料{i}】{c['section_path']}\n{c['text']}"
        for i, c in enumerate(chunks, start=1)
    ]
    return "\n\n".join(blocks)
