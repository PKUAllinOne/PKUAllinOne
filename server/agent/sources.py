"""检索结果 → 资料与来源。

正文里的 [N] 与 sources 的 citation_id 必须同源生成（契约④ §3：不能仅靠数组位置猜），
所以去重、编号都只在这里做一次，下游 prompt 和 API 载荷都读同一个 citation_id。
"""

from __future__ import annotations

import re

SNIPPET_CHARS = 80
LABELS = {"official": "官方资料", "community": "同学经验"}
CITATION_PATTERN = re.compile(r"\[(\d+)\]")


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


def to_sources(materials: list[dict], answer: str = "") -> list[dict]:
    """落到契约④ 的 Source：只保留公开字段；正文有引用标记时只返回被引到的来源。

    模型整段没打编号时（例如拒答）不做过滤，避免把真实来源凭空丢掉。
    """
    cited = cited_ids(answer)
    payload_fields = (
        "citation_id", "title", "url", "snippet", "source_type",
        "doc_id", "chunk_id", "section_path", "published_at", "access_required",
    )
    items = [
        {key: material[key] for key in payload_fields if material.get(key) is not None}
        for material in materials
        if not cited or material["citation_id"] in cited
    ]
    for item in items:
        item.setdefault("access_required", False)
    return items
