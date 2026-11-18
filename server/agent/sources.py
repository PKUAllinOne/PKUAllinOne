"""检索结果 → 资料与来源。

正文里的 [N] 与 sources 的 citation_id 必须同源生成（契约④ §3：不能仅靠数组位置猜），
所以去重、编号都只在这里做一次，下游 prompt 和 API 载荷都读同一个 citation_id。
"""

from __future__ import annotations

import re

SNIPPET_CHARS = 80
MAX_SOURCES = 6  # 一次回答最多拼几份资料（语义检索 + 目录查询合起来算）
LABELS = {"official": "官方资料", "community": "学生分享资料"}
CITATION_PATTERN = re.compile(r"\[(\d+)\]")
URL_PATTERN = re.compile(r"https?://[^\s)）,，、;；。！？：:\"'<>[\]【】]+")


def group_by_source(hits: list[dict]) -> list[dict]:
    """同一来源的多个 chunk 合成一条资料，顺序即引用编号。

    返回项含两个内部字段（`text` 拼 prompt 用、`label` 标来源性质），不进对外载荷。
    """
    groups: dict[str, list[dict]] = {}
    for hit in hits:
        groups.setdefault(hit["source_url"], []).append(hit)

    materials = []
    for index, group in enumerate(groups.values(), start=1):
        best = group[0]
        source_type = best.get("source_type") or "official"
        materials.append(
            {
                "citation_id": str(index),
                "title": best["title"],
                "url": best["source_url"],
                "snippet": best["text"][:SNIPPET_CHARS],
                "source_type": source_type,
                "label": LABELS.get(source_type, "官方资料"),
                "doc_id": best.get("doc_id", ""),
                "chunk_id": best["chunk_id"],
                "section_path": best.get("section_path", ""),
                "published_at": best.get("published_at"),
                "access_required": bool(best.get("access_required", False)),
                "text": "\n\n".join(hit["text"] for hit in group),
            }
        )
    return materials


def cited_ids(answer: str) -> set[str]:
    """从回答正文里收集实际引用到的编号。"""
    return set(CITATION_PATTERN.findall(answer or ""))


def assign_citations(batches: list[list[dict]]) -> list[dict]:
    """把多次工具调用收到的资料合成一份编号表。

    ReAct 一次回答可能查好几轮，同一来源会重复出现：按 URL 合并正文，再顺序编号，
    编号只在这里定一次，prompt 与 sources 读同一份，正文 [3] 不会对应不上（契约④ §3）。
    """
    merged: dict[str, dict] = {}
    for batch in batches:
        for material in batch:
            known = merged.get(material["url"])
            if known is None:
                merged[material["url"]] = dict(material)
                continue
            known["text"] = f"{known['text']}\n\n{material['text']}"

    materials = list(merged.values())[:MAX_SOURCES]
    for index, material in enumerate(materials, start=1):
        material["citation_id"] = str(index)
    return materials


def to_sources(materials: list[dict], answer: str = "") -> list[dict]:
    """落到契约④ 的 Source：只返回正文实际引用且编号匹配的来源。

    模型整段没打编号时（例如拒答）返回空，避免把未被使用的召回展示成答案依据。
    正文照抄了资料里的链接却漏标编号同样算"用到了"——目录类回答经常这样，
    此时若不列来源，前端就丢了 community 与需登录标识（契约④ §3 要求必须展示）。
    """
    cited = cited_ids(answer)
    links = set(URL_PATTERN.findall(answer or ""))
    if links:
        cited |= {m["citation_id"] for m in materials
                  if links & set(URL_PATTERN.findall(f"{m.get('url', '')}\n{m.get('text', '')}"))}
    payload_fields = (
        "citation_id", "title", "url", "snippet", "source_type",
        "doc_id", "chunk_id", "section_path", "published_at", "access_required",
    )
    items = [
        {key: material[key] for key in payload_fields if material.get(key) is not None}
        for material in materials
        if material["citation_id"] in cited
    ]
    for item in items:
        item.setdefault("access_required", False)
    return items
