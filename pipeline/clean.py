"""一次性清洗切片脚本（契约②的活样本）——产出通过 contracts/ 真实 schema 校验。

用法：
  1. 手工收集的页面放进 data/raw/（登记方式见 crawler/README.md）；
  2. 在下方 SOURCES 里为每份文件登记元数据；
  3. uv run python -m pipeline.clean
产出：data/clean/documents.jsonl、data/clean/chunks.jsonl

TODO(你)：
- clean_html() 目前是最粗暴的标签剔除，按实际收集的页面完善——
  剔导航栏/页脚/相关链接，保留标题层级和表格（契约②"清洗到什么程度算干净"）；
- section_path 目前是"部门 > 标题"的简化版，正式版应使用真实站点层级
  （契约②示例：教务部 > 本科生教育 > 选课管理 > 时间安排）。
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from core.config import CONTRACTS_DIR, DATA_DIR

RAW_DIR = DATA_DIR / "raw"
CLEAN_DIR = DATA_DIR / "clean"

# 契约不是装饰：产出必须通过 contracts/ 的机器校验（契约②验收标准 #1）
DOC_VALIDATOR = Draft202012Validator(
    json.loads((CONTRACTS_DIR / "document.schema.json").read_text(encoding="utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)
CHUNK_VALIDATOR = Draft202012Validator(
    json.loads((CONTRACTS_DIR / "chunk.schema.json").read_text(encoding="utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)

# 手工登记：每份原始文件一条（file 是相对 data/raw/ 的路径）
# fetched_at 由 _load_crawl_log() 从契约①的登记自动回填，无需手写
SOURCES: list[dict] = [
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_751.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=751",
     "department": "教务部", "category": "课程", "domain": "jiaowu-web",
     "title": "2026-2027学年第一学期本科生选课通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_703.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=703",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "2025-2026学年秋季学期本科生中期退课通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_756.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=756",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "2026年校本部转（院）系转专业手续办理通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_734.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=734",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "北京大学校本部2026年转院（系）转专业工作通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_764.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=764",
     "department": "教务部", "category": "考试", "domain": "jiaowu-web",
     "title": "2026年下半年全国大学英语四、六级考试报名通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_743.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=743",
     "department": "教务部", "category": "考试", "domain": "jiaowu-web",
     "title": "关于2025－2026学年第二学期期末考试工作安排的通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_758.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=758",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "北京大学关于推荐2027届优秀本科毕业生免试攻读研究生的办法（校本部）"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_747.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=747",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "2026届本科毕业生办理成绩单和学历证明工作安排的通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_753.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=753",
     "department": "教务部", "category": "课程", "domain": "jiaowu-web",
     "title": "2026年暑期学校课程评估通知"},
    {"file": "jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_760.html",
     "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=760",
     "department": "教务部", "category": "办事流程", "domain": "jiaowu-web",
     "title": "关于2026级本科新生图像采集的通知"},
]


def _load_crawl_log() -> dict[str, str]:
    """从契约①的 crawl_log.jsonl 建 url → fetched_at 映射（数据流：①的登记喂给②）。"""
    lookup = {}
    for log_path in sorted(RAW_DIR.rglob("crawl_log.jsonl")):
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entry = json.loads(line)
                lookup[entry["url"]] = entry["fetched_at"]
    return lookup

CHUNK_TARGET_CHARS = 400  # 契约②建议起点 300–500 字，等实验推翻


def extract_main(raw: str) -> str:
    """站点定向提取：教务部通知详情页的正文在 <div class="newsinfo_box"> 里。

    这是数据域负责人的核心工作——每个站点都有自己的正文容器，
    找到它就能把导航/侧边栏/页脚一次性挡在门外（契约②"干净"的验收直觉）。
    """
    start = raw.find('<div class="newsinfo_box">')
    if start >= 0:
        end = raw.find('<div class="share_ds">', start)  # 正文后紧跟的分享栏
        fragment = raw[start : end if end > start else len(raw)]
        # 只保留正文里的内容标签，丢弃容器属性
        return fragment
    return raw  # 其他站点/页面：回退整页，靠标签清洗兜底


def clean_html(raw: str) -> str:
    """HTML → Markdown。先做站点定向提取，再粗暴转标签。TODO(你)：按新站点逐个完善。"""
    import html as html_mod

    text = extract_main(raw)
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", text)
    text = re.sub(r"(?i)<h1[^>]*>(.*?)</h1>", r"# \1", text)
    text = re.sub(
        r"(?i)<h([2-6])[^>]*>(.*?)</h\1>",
        lambda m: "#" * int(m.group(1)) + " " + m.group(2),
        text,
    )
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_mod.unescape(text)  # &nbsp; &mdash; 等实体还原
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_markdown(content: str, department: str, doc_title: str) -> list[dict]:
    """按标题切块（契约②：标题边界 > 字数边界）。

    教务部通知多为扁平结构（只有一级标题），此时每个子块的 heading 取文档标题，
    section_path 为"部门 > 标题"——heading 的语义是"本块所属的最近一级标题"。
    """
    current_heading = doc_title  # 一级标题先兜底
    parts: list[tuple[str, str]] = []
    lines = content.split("\n")
    buf: list[str] = []
    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.+)$", line.strip())
        if m:
            if buf:
                parts.append((current_heading, "\n".join(buf).strip()))
                buf = []
            current_heading = m.group(2).strip()
        else:
            buf.append(line)
    if buf and "\n".join(buf).strip():
        parts.append((current_heading, "\n".join(buf).strip()))

    chunks: list[dict] = []
    for heading, text in parts:
        for start in range(0, len(text), CHUNK_TARGET_CHARS):
            piece = text[start : start + CHUNK_TARGET_CHARS]
            if not piece.strip():
                continue
            chunks.append({"heading": heading, "text": piece})
    for i, c in enumerate(chunks, start=1):
        c["order_in_doc"] = i
        c["section_path"] = f"{department} > {c['heading']}" if c["heading"] else department
    return chunks


def validate(demo_documents: list[dict], demo_chunks: list[dict]) -> None:
    for d in demo_documents:
        DOC_VALIDATOR.validate(d)  # 校验失败直接抛错：契约面前没有例外
    for c in demo_chunks:
        CHUNK_VALIDATOR.validate(c)


def main() -> None:
    if not SOURCES:
        raise SystemExit("请先在 pipeline/clean.py 的 SOURCES 里登记你收集的文件（见文件头说明）。")

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fetched_lookup = _load_crawl_log()
    documents, chunks = [], []

    for i, src in enumerate(SOURCES, start=1):
        path = RAW_DIR / src["file"]
        raw = path.read_text(encoding="utf-8", errors="replace")
        content = clean_html(raw)
        doc_id = f"demo-{i:03d}"
        fetched = fetched_lookup.get(src["source_url"], now)

        documents.append(
            {
                "doc_id": doc_id,
                "domain": src.get("domain", "demo"),
                "source_url": src["source_url"],
                "department": src["department"],
                "category": src["category"],
                "title": src["title"],
                "content": f"# {src['title']}\n\n{content}",
                "raw_path": f"data/raw/{src['file']}",
                "fetched_at": fetched,  # 回填自契约①的登记
                "cleaned_at": now,
                "extra": {},
            }
        )
        for c in chunk_markdown(content, src["department"], src["title"]):
            chunks.append(
                {
                    "chunk_id": f"{doc_id}-c{c['order_in_doc']:03d}",
                    "doc_id": doc_id,
                    "text": c["text"],
                    "heading": c["heading"],
                    "section_path": c["section_path"],
                    "order_in_doc": c["order_in_doc"],
                    "extra": {},
                }
            )

    validate(documents, chunks)

    with open(CLEAN_DIR / "documents.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in documents)
    with open(CLEAN_DIR / "chunks.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks)

    print(f"产出 {len(documents)} 份 document、{len(chunks)} 个 chunk，全部通过 contracts/ schema 校验")
    print("下一步：uv run python -m server.retrieval.ingest")


if __name__ == "__main__":
    main()
