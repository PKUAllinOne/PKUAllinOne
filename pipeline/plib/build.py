import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker


def build(records, output):
    """只接收白名单元数据，不保存 HTML、Cookie 或资料正文。"""
    root = Path(__file__).resolve().parents[2]
    output = Path(output)
    existing = output / "documents.jsonl"
    if existing.exists():
        old = [json.loads(line) for line in existing.read_text("utf-8").splitlines()
               if line.strip()]
        if any(not row.get("doc_id", "").startswith("plib-material-") for row in old):
            raise ValueError("输出目录存在其他课程数据，拒绝覆盖")
    materials, documents, chunks, courses = [], [], [], {}
    seen = set()
    for record in records:
        for key in ("source_url", "source_course_url"):
            if record.get(key):
                url = urlsplit(record[key])
                if url.scheme != "https" or not url.netloc or url.username or url.password:
                    raise ValueError("来源必须为有效的 HTTPS 页面地址")
        mid = record["material_id"]
        if mid in seen:
            raise ValueError("重复 material_id")
        seen.add(mid)
        material = {k: record[k] for k in (
            "material_id", "title", "course_id", "course_name", "department", "type",
            "semester", "downloads", "source_url", "updated_at") if k in record}
        material.update(source_type="community", access_required=True,
                        extra={"provider": "plib", "description": record.get("description", ""),
                               **{k: record[k] for k in ("checked_at", "source_updated_at",
                                                        "content_hash", "index_status")
                                  if k in record}})
        if material.get("semester") in {"未填写", "未标注", "暂无"}:
            material["semester"] = None
        materials.append(material)
        course_key = record.get("course_id") or record.get("source_course_url")
        if course_key:
            course = courses.setdefault(course_key, {
                "course_id": record.get("course_id"), "name": record.get("course_name"),
                "source_course_url": record.get("source_course_url"), "material_ids": []})
            course["material_ids"].append(mid)
        text = "\n".join(f"{label}：{record[key]}" for label, key in (
            ("课程", "course_name"), ("资料标题", "title"), ("类型", "type"),
            ("学期", "semester"), ("资料介绍", "description")) if record.get(key))
        doc_id = "plib-material-" + hashlib.sha256(mid.encode()).hexdigest()[:20]
        document = {"doc_id": doc_id, "domain": "course", "source_url": record["source_url"],
                        "source_type": "community", "department": record.get("department") or "未标注",
                        "category": "资料目录", "title": record["title"], "content": text,
                        "raw_path": record["raw_path"], "fetched_at": record["fetched_at"],
                        "cleaned_at": record["fetched_at"], "extra": {
                            "material_id": mid, "access_required": True,
                            "course_id": record.get("course_id"), "metadata_only": True,
                            "index_status": record.get("index_status", "observed")}}
        documents.append(document)
        # 每份短介绍独立成块；长介绍按段落/长度切分，保留课程和标题。
        prefix = f"课程：{record.get('course_name') or '未标注'}\n资料：{record['title']}\n"
        for i, start in enumerate(range(0, len(text), 600), 1):
            chunks.append({"chunk_id": f"{doc_id}-c{i:03}", "doc_id": doc_id,
                               "text": prefix + text[start:start + 600], "heading": record["title"],
                               "section_path": f"Plib > {record.get('course_name') or '未标注'}",
                               "order_in_doc": i, "extra": {"material_id": mid, "metadata_only": True}})
    for name, rows in (("material", materials), ("document", documents), ("chunk", chunks)):
        schema = json.loads((root / "contracts" / f"{name}.schema.json").read_text("utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for row in rows:
            validator.validate(row)
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("materials", materials), ("documents", documents),
                       ("chunks", chunks), ("courses", list(courses.values()))):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), "utf-8")
    return {"materials": len(materials), "courses": len(courses), "chunks": len(chunks)}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从元数据快照离线重建课程、资料及切片，不访问网络")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/clean/course"))
    args = parser.parse_args()
    records = [json.loads(line) for line in args.input.read_text("utf-8").splitlines() if line.strip()]
    print(json.dumps(build(records, args.output), ensure_ascii=False))
