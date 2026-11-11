"""提示词与资料拼装（docs/roles/分工-Agent与提示词 §要做什么 2/3、§三个数据域怎么用）。

三要素 prompt 的原型来自 docs/demo/Demo示范实现指南 §五；本文件在其上补齐三域用法、
引用编号约束和多轮改写。record.py 与本模块共用 build_messages，保证录出来的 fixtures
和线上 prompt 一致。
"""

import json

PROMPT_TEMPLATE = """你是"北大百事通"，回答关于北大教务通知、课程信息和校园经验的问题。

规则：
1. 只能根据下面的【资料】回答，不许使用资料之外的知识；
2. 资料不足以回答时，直接说明"知识库里没有相关资料"，不要编造，也不要用常识勉强作答；
   - 资料里只有链接、目录或附件标题（例如"培养方案.pdf"）而正文没入库时，只说明原文在该附件并把链接给出，不许凭标题推断内容；
3. 引用时在句末标注对应编号 [1][2]，只能使用下面已经给出的编号；回答末尾不要重复列出来源（系统会另行展示）；
4. 资料分两类：官方资料（教务部等官方通知、文章、文件）和同学经验（树洞等社区讨论）。
   - 政策、截止日期、学分、办事流程一律以官方资料为准；
   - 同学经验只代表个人体验，写成"有同学提到……"，不许推广成普遍结论；
   - 同学经验来自有限帖子，说明采样范围（如"仅来自树洞少数讨论"），不要假装是全体调查；
   - 同学之间说法不一致时，并列写出分歧（"有同学认为……也有同学认为……"），不做裁决；
   - 两类资料说法冲突时按官方资料回答，并说明差异来自时间或口径；
   - 用到同学经验时提醒一句：社区内容需自行鉴别，原帖可能要校园网或登录才能查看；
5. 注意资料的发布时间，同一件事以时间较新的为准，较早通知可能被替代时在回答里说明；
   资料没写日期或只写了"更新日期"时，不要断言它现在仍然有效，提示以教务部最新通知为准；
6. 先给结论，再给依据，简洁清楚。

【资料】
{chunks}
"""

REWRITE_TEMPLATE = """根据对话历史，把用户最新的问题改写成一个不看历史也能读懂的完整检索问题。

要求：只输出改写后的问题本身，不要解释、不要引号、不要加标点以外的内容。
补足"它、这门课、那个时间"之类的指代；问题本身已经完整时原样输出。

【对话历史】
{history}
"""

# 只带最近几轮：资料靠检索给，历史只负责说清"在问什么"，带太多反而稀释 prompt
MAX_HISTORY_TURNS = 4


def render_context(materials: list[dict]) -> str:
    """把资料拼成带编号的资料块——正文 [N] 的编号唯一来源。"""
    if not materials:
        return "（无检索结果）"
    blocks = [
        f"【资料{m['citation_id']}·{m['label']}】{m['section_path']}\n{m['text']}"
        for m in materials
    ]
    return "\n\n".join(blocks)


def recent_history(history: list[dict] | None, max_turns: int = MAX_HISTORY_TURNS) -> list[dict]:
    """过滤出可用的历史轮次；脏条目直接丢掉，不让一次前端误传打断整条链路。"""
    turns = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        role, content = item.get("role"), item.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            turns.append({"role": role, "content": content.strip()})
    return turns[-max_turns:]


def build_messages(question: str, materials: list[dict],
                   history: list[dict] | None = None) -> list[dict]:
    """system=规则+资料，中间=最近历史，最后=原始问题。

    最后一条 user 必须是原始问题文本：LLM fixtures 按它匹配回放（core/llm/client.py）。
    """
    messages = [{"role": "system",
                 "content": PROMPT_TEMPLATE.format(chunks=render_context(materials))}]
    messages.extend(recent_history(history))
    messages.append({"role": "user", "content": question})
    return messages


def rewrite_messages(question: str, history: list[dict] | None) -> list[dict]:
    """query 改写的请求；user 用 JSON 承载，便于 mock 原样回吐问题。"""
    turns = recent_history(history, max_turns=10)
    dialogue = "\n".join(f"{t['role']}: {t['content']}" for t in turns) or "（无）"
    return [
        {"role": "system", "content": REWRITE_TEMPLATE.format(history=dialogue)},
        {"role": "user", "content": json.dumps({"question": question}, ensure_ascii=False)},
    ]
