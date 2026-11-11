import argparse
import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from pipeline.clean import CHUNK_VALIDATOR, DOC_VALIDATOR


class Node:
    def __init__(self, tag="root", attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def find(self, tag=None, cls=None):
        found = []
        if (tag is None or self.tag == tag) and (
                cls is None or cls in self.attrs.get("class", "").split()):
            found.append(self)
        for child in self.children:
            if isinstance(child, Node):
                found.extend(child.find(tag, cls))
        return found

    def text(self):
        return "".join(c.text() if isinstance(c, Node) else c for c in self.children).strip()


class PageParser(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.stack = [self.root]
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input",
                       "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def safe_link(base, href):
    url = urljoin(base, href)
    return url if urlsplit(url).scheme in {"http", "https"} else ""


def markdown(node, base):
    if isinstance(node, str):
        return re.sub(r"\s+", " ", node)
    if node.tag in {"script", "style", "img"}:
        return ""
    inner = "".join(markdown(c, base) for c in node.children).strip()
    if node.tag == "a":
        url = safe_link(base, node.attrs.get("href", ""))
        return f"[{inner}](<{url}>)" if url and inner else inner
    if node.tag in {"h1", "h2", "h3"}:
        return "\n\n" + "#" * int(node.tag[1]) + " " + inner + "\n\n"
    if (node.tag == "p" and re.match(r"^[一二三四五六七八九十]+、", node.text())
            and len(node.text()) < 20 and "。" not in node.text()):
        return "\n\n## " + inner + "\n\n"
    if node.tag in {"p", "li", "tr"}:
        return "\n\n" + inner + "\n\n"
    if node.tag in {"td", "th"}:
        return inner + " | "
    return "\n" if node.tag == "br" else inner


def clean(record):
    raw = Path(record["saved_path"]).read_bytes()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != record["content_hash"]:
        raise ValueError("原始文件哈希不一致")
    tree = PageParser(raw.decode("utf-8-sig")).root
    boxes = tree.find(cls="main_con") or tree.find(cls="newsinfo_box")
    if len(boxes) != 1 or not boxes[0].find("h1"):
        raise ValueError("未识别到唯一正文区，请检查网站结构")
    box, url = boxes[0], record["url"]
    title = box.find("h1")[0].text()
    parts, links = [], []
    for node in box.children:
        if not isinstance(node, Node):
            continue
        classes = node.attrs.get("class", "").split()
        if "share_ds" in classes or "tab_info" in classes:
            continue
        text = markdown(node, url).strip()
        if text:
            parts.append(text)
    groups = box.find(cls="dis")
    for label, group in zip(("相关政策", "相关通知", "相关下载"), groups):
        for anchor in group.find("a"):
            target = safe_link(url, anchor.attrs.get("href", ""))
            if not target or not anchor.text():
                continue
            item = {"kind": label, "title": anchor.text(), "url": target, "status": "link_only"}
            if item not in links:
                links.append(item)
    for label in ("相关政策", "相关通知", "相关下载"):
        selected = [x for x in links if x["kind"] == label]
        if selected:
            parts.append("## " + label + "（仅链接，未解析目标内容）")
            parts.extend(f"- [{x['title']}](<{x['url']}>)" for x in selected)
    content = re.sub(r"\n\s*\n", "\n\n", "\n\n".join(parts))
    updates = box.find(cls="update_time")
    update = updates[0].text() if updates else None
    revision = re.search(r"（\d{4}年\d{1,2}月修订）", content)
    return {"doc_id": "jiaowu-web-" + hashlib.sha256(url.encode()).hexdigest()[:16],
                "domain": "jiaowu-web", "source_url": url, "source_type": "official",
                "department": "教务部", "category": "学生服务", "title": title, "content": content,
                "raw_path": record["saved_path"], "fetched_at": record["fetched_at"],
                "published_at": None,
                "cleaned_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
                "content_hash": "sha256:" + hashlib.sha256(content.encode()).hexdigest(),
                "extra": {"links": links, "page_update_label": update, "access_required": False,
                           "revision_label": revision[0] if revision else None,
                           "scope": "公开页面正文与链接；附件未下载；不代表本学期通知"}}


def chunks_for(doc):
    heading, chunks = doc["title"], []
    date_note = doc["extra"].get("revision_label") or doc["extra"].get("page_update_label")
    context = f"{doc['title']}（{date_note or '页面未标注日期'}；具体日程以当学期通知为准）"
    for block in doc["content"].split("\n\n"):
        if not block.strip():
            continue
        if block.startswith("#"):
            heading = block.lstrip("# ")
            continue
        # 一条完整自然段/条款或下载链接为一片，避免截断条件与 URL。
        order = len(chunks) + 1
        chunks.append({"chunk_id": f"{doc['doc_id']}-c{order:03d}", "doc_id": doc["doc_id"],
                           "text": f"{context} · {heading}\n{block}", "heading": heading,
                           "section_path": f"教务部 > {doc['title']} > {heading}",
                           "order_in_doc": order, "extra": {"strategy": "whole_paragraph_v1"}})
    return chunks


def build(log_path, output):
    records = {}
    for line in log_path.read_text("utf-8").splitlines():
        row = json.loads(line)
        records[row["url"]] = row
    if not records or any(r["status"] != "success" for r in records.values()):
        raise ValueError("本批存在抓取失败或为空，不覆盖上一次产物")
    docs = [clean(r) for r in records.values()]
    chunks = [c for d in docs for c in chunks_for(d)]
    for d in docs:
        DOC_VALIDATOR.validate(d)
    for c in chunks:
        CHUNK_VALIDATOR.validate(c)
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("documents", docs), ("chunks", chunks)):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    cards = []
    for d in docs:
        cards.append(f"<article><h2>{html.escape(d['title'])}</h2>"
                     f"<a href='{html.escape(d['source_url'], quote=True)}'>官方原文</a>"
                     f"<pre>{html.escape(d['content'])}</pre></article>")
    links = [f"<li>{html.escape(x['kind'])}：<a href='{html.escape(x['url'], quote=True)}'>"
             f"{html.escape(x['title'])}</a></li>" for d in docs for x in d["extra"]["links"]]
    (output / "preview.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>教务部数据演示</title>'
        '<style>body{max-width:1000px;margin:40px auto;font:17px/1.8 sans-serif;'
        'background:#fafafa;color:#222}article{background:white;padding:24px;margin:20px 0}'
        'pre{white-space:pre-wrap;font:inherit}a{color:#9b1724}</style>'
        f'<h1>教务部 · 学生资料演示</h1><p>{len(docs)} 篇正文 / {len(chunks)} 个片段 / '
        f'{len(links)} 条关联链接。附件仅整理链接，未读取全文；旧通知不代表本学期安排。</p>'
        + '<h2>关联链接目录</h2><ul>' + ''.join(links) + '</ul>' + ''.join(cards), 'utf-8')
    return docs, chunks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线清洗抓取批次并生成审查预览")
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/clean/jiaowu-web"))
    args = parser.parse_args()
    docs, chunks = build(args.log, args.output)
    print(f"documents={len(docs)}, chunks={len(chunks)}; schema OK")
