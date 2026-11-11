"""演示级去标记与基础脱敏；仍需要人工检查间接身份信息。"""

import hashlib
import re
from datetime import UTC, datetime
from html.parser import HTMLParser


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        if tag in ("p", "br", "div", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(value):
    parser = PlainText()
    parser.feed(value if isinstance(value, str) else "")
    text = "".join(parser.parts)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    for pattern in (r"https?://\S+", r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
                    r"(?<!\d)1[3-9]\d{9}(?!\d)", r"(?<!\d)\d{10}(?!\d)"):
        text = re.sub(pattern, "[已脱敏]", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def make_document(item, keyword, raw_path, source_url, fetched_at):
    pid = int(item["pid"])
    main = clean_text(item["post"].get("text"))
    if not main:
        raise ValueError("清洗后无主帖正文")
    title = f"树洞讨论 #{pid}（{keyword}）"
    parts = [f"# {title}", "## 主帖", main]
    # 只使用正文，不复制作者名、头像、账号等字段。保留原评论序号便于追溯。
    seen = set()
    for order, comment in enumerate(item["comments"]["items"], 1):
        text = clean_text(comment.get("text"))
        if text and text not in seen:
            parts.extend([f"## 评论 {order}", text])
            seen.add(text)
    content = "\n\n".join(parts)
    timestamp = item["post"].get("timestamp")
    try:
        published = datetime.fromtimestamp(float(timestamp), UTC).isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        published = None
    return {
        "doc_id": f"treehole-{pid}", "domain": "treehole", "source_url": source_url,
        "source_type": "community", "department": "北大树洞", "category": "社区经验",
        "title": title, "content": content, "raw_path": str(raw_path),
        "fetched_at": fetched_at, "cleaned_at": datetime.now(UTC).isoformat(),
        "published_at": published, "content_hash": hashlib.sha256(content.encode()).hexdigest(),
        "extra": {"thread_id": pid, "keyword": keyword, "access_required": True,
                  "restricted": True, "deleted": False, "review_status": "pending",
                  "comments_complete": item["comments"]["complete"],
                  "comments_reason": item["comments"]["reason"],
                  "source_url_kind": "entry_page_use_thread_id_to_locate",
                  "warning": "个人经验；政策及日期须核对官方来源。未完成匿名化人工复核。"},
    }
