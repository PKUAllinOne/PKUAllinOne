"""将已有 chunk 文件转换为向量文件；不重新采集、不写数据库。"""

import argparse
import json
from pathlib import Path

from core.embeddings import MODEL_NAME, EmbeddingError, embed_texts
from server.retrieval.types import RetrievalError
from server.retrieval.validation import validate_record


def generate(input_path, output_path):
    source = Path(input_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    root = Path(__file__).resolve().parents[1]
    if target.is_relative_to(root) or target.exists():
        raise ValueError("输出须在仓库外且尚不存在")
    chunks = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()
              if line.strip()]
    if not chunks:
        raise ValueError("chunk 文件为空")
    ids = set()
    for chunk in chunks:
        validate_record("chunk", chunk)
        if chunk["chunk_id"] in ids:
            raise ValueError("chunk_id 重复")
        ids.add(chunk["chunk_id"])
    vectors = embed_texts([chunk["text"] for chunk in chunks])
    records = [{"chunk_id": c["chunk_id"], "doc_id": c["doc_id"],
                "model": MODEL_NAME, "embedding": v}
               for c, v in zip(chunks, vectors, strict=True)]
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"vectors": len(records), "dimension": len(vectors[0]), "output": str(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(generate(args.chunks, args.output), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, EmbeddingError, RetrievalError):
        print("生成失败：请检查chunk格式、输出路径及embedding配置；未输出原文或key。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
