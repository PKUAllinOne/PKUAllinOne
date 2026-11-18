"""资料编号和最终引用校验；来源性质、权限和真实发布时间不能在合并时丢失。"""

from __future__ import annotations

import re

from server.agent.errors import AgentError

SNIPPET_CHARS = 80  # 仅供来源卡片，模型证据使用 text
MAX_SOURCES = 30  # 三次工具调用，每次最多十条元数据，不丢弃后续调用的必要依据
LABELS = {"official": "官方资料", "community": "学生分享资料"}
CITATION_PATTERN = re.compile(r"\[(\d+)\]")
URL_PATTERN = re.compile(r"https?://[^\s)）,，、;；。！？：:\"'<>[\]【】]+")


def _identity(material: dict) -> tuple:
    source_type = material.get("source_type") or "community"
    if source_type not in LABELS:
        raise AgentError("internal_error", "资料来源性质无效", False)
    # URL 相同不代表同一来源：性质、文档或真实日期不同则分别保留。
    return (material["url"], source_type, material.get("doc_id") or "",
            material.get("published_at"))


def _merge(materials: list[dict]) -> list[dict]:
    merged = {}
    for material in materials:
        identity = _identity(material)
        known = merged.get(identity)
        if known is None:
            known = dict(material)
            known["source_type"] = identity[1]
            known["label"] = LABELS[identity[1]]
            known["access_required"] = bool(material.get("access_required", False))
            merged[identity] = known
            continue
        known["access_required"] |= bool(material.get("access_required", False))
        if material["text"] != known["text"]:
            known["text"] = f"{known['text']}\n\n{material['text']}"
    return list(merged.values())


def group_by_source(hits: list[dict]) -> list[dict]:
    """同一真实来源的 chunk 合并；追溯 ID 不拼造成假 ID。"""
    materials = []
    for hit in hits:
        materials.append({
            "title": hit["title"], "url": hit["source_url"],
            "snippet": hit["text"][:SNIPPET_CHARS],
            "source_type": hit.get("source_type") or "community",
            "doc_id": hit.get("doc_id", ""), "chunk_id": hit["chunk_id"],
            "section_path": hit.get("section_path", ""),
            "published_at": hit.get("published_at"),
            "access_required": bool(hit.get("access_required", False)), "text": hit["text"],
        })
    materials = _merge(materials)
    for index, material in enumerate(materials, start=1):
        material["citation_id"] = str(index)
    return materials


def cited_ids(answer: str) -> set[str]:
    return set(CITATION_PATTERN.findall(answer or ""))


def assign_citations(batches: list[list[dict]]) -> list[dict]:
    """跨轮合并同一真实来源，统一编号后供 prompt 和 sources 共用。"""
    materials = _merge([material for batch in batches for material in batch])[:MAX_SOURCES]
    for index, material in enumerate(materials, start=1):
        material["citation_id"] = str(index)
    return materials


def to_sources(materials: list[dict], answer: str = "") -> list[dict]:
    """仅认已有编号与证据中的链接；非法编号报错而非静默删除正文。

    拒答可以没有 sources。漏编号但使用真实资料链接时仍保留来源权限标识；
    无编号的事实依据要求由 prompt 约束，不凭关键词猜测引用。
    """
    cited = cited_ids(answer)
    available = {m["citation_id"] for m in materials if URL_PATTERN.fullmatch(m.get("url", ""))}
    if cited - available:
        raise AgentError("internal_error", "回答包含无效资料引用，请重试", True)
    links = set(URL_PATTERN.findall(answer or ""))
    if links:
        cited |= {m["citation_id"] for m in materials if m["citation_id"] in available
                  and links & set(URL_PATTERN.findall(f"{m.get('url', '')}\n{m.get('text', '')}"))}
    payload_fields = (
        "citation_id", "title", "url", "snippet", "source_type",
        "doc_id", "chunk_id", "section_path", "published_at", "access_required",
    )
    items = [
        {key: material[key] for key in payload_fields if material.get(key) is not None}
        for material in materials if material["citation_id"] in cited
    ]
    for item in items:
        item.setdefault("access_required", False)
    return items
