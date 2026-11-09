"""独立于 pipeline 的默认切片基线，供各数据域选择使用。"""

import hashlib
import re

from server.retrieval.types import RetrievalError

DEFAULT_CHUNKING = {"strategy": "heading_paragraph_v1", "target_chars": 400,
                    "overlap_chars": 50}


def chunk_document(document: dict, target_chars: int = 400, overlap_chars: int = 50) -> list[dict]:
    """标题/段落优先；表格和代码块整块保留，必要时允许超过目标长度。"""
    if (type(target_chars) is not int or type(overlap_chars) is not int
            or target_chars < 1 or not 0 <= overlap_chars < target_chars):
        raise RetrievalError("invalid_input", "切片要求 0 <= overlap_chars < target_chars")
    sections: list[tuple[list[str], str]] = []
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []
    fence = None
    for line in document["content"].splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker[1][0]
            fence = None if fence == token else token if fence is None else fence
        heading = re.match(r"^(#{1,6})\s+(.+)$", line) if fence is None else None
        if heading:
            if "\n".join(buffer).strip():
                sections.append(([h[1] for h in headings], "\n".join(buffer).strip()))
            buffer = []
            level = len(heading[1])
            headings = [h for h in headings if h[0] < level] + [(level, heading[2].strip())]
        else:
            buffer.append(line)
    if "\n".join(buffer).strip():
        sections.append(([h[1] for h in headings], "\n".join(buffer).strip()))

    chunks, occurrences = [], {}
    for path, text in sections:
        # 连续的表格行/代码块不按字数截断；常规长段在句末或字数边界切开。
        pieces, current = [], ""
        units = ([text] if re.search(r"(?m)^\s*(```|~~~)", text)
                 else re.split(r"\n\s*\n", text))
        for unit in units:
            protected = any(line.lstrip().startswith(("|", "```", "~~~"))
                            for line in unit.splitlines())
            segments = [unit] if protected else re.split(r"(?<=[。！？；])", unit)
            for segment in segments:
                if not segment.strip():
                    continue
                if protected:
                    if current.strip():
                        pieces.append(current.strip())
                        current = ""
                    pieces.append(segment.strip())
                    continue
                while len(segment) > target_chars:
                    if current.strip():
                        pieces.append(current.strip())
                        current = ""
                    pieces.append(segment[:target_chars].strip())
                    segment = segment[target_chars - overlap_chars:]
                if len(current) + len(segment) + 2 > target_chars:
                    pieces.append(current.strip())
                    prefix = current[-overlap_chars:] if overlap_chars else ""
                    current = prefix if len(prefix) + len(segment) + 2 <= target_chars else ""
                current = f"{current}\n\n{segment}".strip()
        if current.strip():
            pieces.append(current.strip())
        suffix = path[1:] if path and path[0] == document["title"] else path
        section_path = " > ".join([document["department"], document["title"], *suffix])
        for piece in pieces:
            if not piece:
                continue
            digest = hashlib.sha256(f"{section_path}\n{piece}".encode()).hexdigest()[:20]
            occurrences[digest] = occurrences.get(digest, 0) + 1
            chunks.append({
                "chunk_id": f"{document['doc_id']}-c{digest}-{occurrences[digest]}",
                "doc_id": document["doc_id"], "text": piece,
                "heading": path[-1] if path else document["title"],
                "section_path": section_path, "order_in_doc": len(chunks) + 1,
                "extra": {"strategy": DEFAULT_CHUNKING["strategy"],
                          "target_chars": target_chars, "overlap_chars": overlap_chars},
            })
    return chunks
