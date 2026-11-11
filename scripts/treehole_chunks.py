"""复用 RAG 基线，给评论切片补充主帖上下文。"""

import hashlib

from server.retrieval.chunking import chunk_document


def prepare_chunks(document, target=400):
    chunks = chunk_document(document, target_chars=target, overlap_chars=50)
    background = document["content"].split("## 主帖\n\n", 1)[1].split("\n\n## 评论", 1)[0][:160]
    for chunk in chunks:
        kind = "comments" if chunk["heading"].startswith("评论") else "main_post"
        if kind == "comments":
            chunk["text"] = f"主帖背景（最多160字）：{background}\n\n{chunk['text']}"
        digest = hashlib.sha256(chunk["text"].encode()).hexdigest()[:20]
        chunk["chunk_id"] = f"{document['doc_id']}-{chunk['order_in_doc']}-{digest}"
        chunk["extra"].update(chunk_kind=kind, context_prefix_chars=160)
    return chunks

