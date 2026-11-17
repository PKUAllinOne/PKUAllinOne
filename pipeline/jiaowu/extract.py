"""Offline extraction of archived public pages and attachments."""
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile, is_zipfile

from bs4 import BeautifulSoup, NavigableString


def render(node, base):
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))
    if node.name in {"script", "style", "iframe"}:
        return ""
    if node.name == "img":
        alt = node.get("alt", "").strip()
        return f"[图片：{alt or '正文图片，未进行OCR'}]"
    if node.name == "table":
        return "\n\n" + "\n".join(
            " | ".join(c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"]))
            for tr in node.find_all("tr")) + "\n\n"
    inner = "".join(render(c, base) for c in node.children).strip()
    if node.name == "a":
        url = urljoin(base, node.get("href", ""))
        return f"[{inner}](<{url}>)" if inner and urlsplit(url).scheme in {"http", "https"} else inner
    if node.name in {"h1", "h2", "h3", "h4"}:
        return "\n\n" + "#" * int(node.name[1]) + " " + inner + "\n\n" if inner else ""
    if node.name in {"p", "li", "div", "section"}:
        return "\n\n" + ("- " if node.name == "li" else "") + inner + "\n\n"
    return "\n" if node.name == "br" else inner


def html_sections(raw, row):
    soup = BeautifulSoup(raw, "html.parser")
    if row["kind"] == "list":
        # Download pages are provenance parents, not policy evidence.
        box = soup.select_one(".download")
        if box is None:
            return None
        title = "教务信息下载目录 " + row["url"].split("/web/")[-1]
    else:
        boxes = soup.select(".main_con, .newsinfo_box")
        if len(boxes) != 1 or not boxes[0].find("h1"):
            raise ValueError("unrecognized article structure or access gate")
        box = boxes[0]
        title = box.find("h1").get_text("", strip=True)
    dates = []
    if "notice_details.php" in row["url"]:
        for node in box.find_all("span", recursive=False):
            match = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})\s*", node.get_text())
            if match:
                dates.append(match[1])
        if not dates and row.get("list_date"):
            dates.append(row["list_date"])
    # Site-owned section icons have no policy content; keep genuine body images flagged.
    for icon in box.find_all("img"):
        if urlsplit(urljoin(row["url"], icon.get("src", ""))).path.startswith("/web/images/icon/"):
            icon.decompose()
    extra = {"images_unparsed": len(box.find_all("img")) if row["kind"] != "list" else 0}
    update = box.select_one(".update_time")
    if update:
        extra["page_update_label"] = update.get_text(" ", strip=True)
    links = [{"title": a.get_text(" ", strip=True), "url": urljoin(row["url"], a["href"])}
             for a in box.find_all("a", href=True)
             if urlsplit(urljoin(row["url"], a["href"])).scheme in {"https", "http"}]
    extra["links"] = links
    for node in box.select(".share_ds, .iaaa-more-tip, script, style, .tab_btn, .load_data .num"):
        node.decompose()
    content = re.sub(r"\n\s*\n", "\n\n", render(box, row["url"])).strip()
    if not content or len(content) < len(title) + 5:
        raise ValueError("empty article body")
    revision = re.search(r"[（(](\d{4}年\d{1,2}月修订)[）)]", content)
    if revision:
        extra["revision_label"] = revision[1]
    return title, [{"heading": title, "text": content}], dates[0] if dates else None, extra


def attachment_sections(path):
    raw = Path(path).read_bytes()
    if raw.startswith(b"%PDF"):
        import pymupdf
        # Damaged public files can emit millions of native warnings. Reject them
        # explicitly instead of publishing partial text or flooding the terminal.
        pymupdf.TOOLS.mupdf_display_errors(False)
        pymupdf.TOOLS.mupdf_display_warnings(False)
        pymupdf.TOOLS.mupdf_warnings(reset=True)
        sections, empty = [], []
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ValueError("encrypted PDF")
            if pdf.is_repaired or pymupdf.TOOLS.mupdf_warnings(reset=True):
                raise ValueError("damaged PDF structure; original retained for review")
            if len(pdf) > 2000:
                raise ValueError("PDF exceeds 2000-page extraction budget")
            for number, page in enumerate(pdf, 1):
                if pymupdf.TOOLS.mupdf_warnings(reset=True):
                    raise ValueError(f"damaged PDF page {number}; original retained for review")
                text = page.get_text(sort=True).strip()
                if pymupdf.TOOLS.mupdf_warnings(reset=True):
                    raise ValueError(f"PDF extraction warning on page {number}; review required")
                if len(text) < 10:
                    empty.append(number)
                if text:
                    sections.append({"heading": f"第{number}页", "text": text, "page": number})
            metadata = {"format": "pdf", "page_count": len(pdf), "low_text_pages": empty,
                        "extraction": "pymupdf text; complex tables and scans require review"}
        return sections, metadata
    is_ole = raw.startswith(bytes.fromhex("D0CF11E0A1B11AE1"))
    # OLE Word/Excel files may contain embedded theme ZIPs; do not mistake the
    # embedded archive for an OOXML document.
    if not is_ole and is_zipfile(path):
        with ZipFile(path) as archive:
            if sum(i.file_size for i in archive.infolist()) > 300_000_000:
                raise ValueError("expanded archive too large")
            if "word/document.xml" in archive.namelist():
                tree = ET.fromstring(archive.read("word/document.xml"))
                ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                sections = []
                for child in tree.find("w:body", ns):
                    if child.tag.endswith("}tbl"):
                        text = "\n".join(" | ".join(
                            "".join(c.itertext()) for c in tr.findall("w:tc", ns))
                            for tr in child.findall("w:tr", ns))
                    else:
                        text = "".join(t.text or "" for t in child.findall(".//w:t", ns))
                    if text.strip():
                        sections.append({"heading": "正文", "text": text.strip()})
                return sections, {"format": "docx"}
            if "xl/workbook.xml" in archive.namelist():
                from openpyxl import load_workbook
                # File objects allow content-signature detection despite .bin archive names.
                with Path(path).open("rb") as f:
                    workbook = load_workbook(f, read_only=True, data_only=False)
                    try:
                        return sheet_sections([(s.title, s.iter_rows(values_only=True))
                                               for s in workbook.worksheets]), {"format": "xlsx"}
                    finally:
                        workbook.close()
        raise ValueError("unsupported ZIP archive")
    if is_ole:
        import xlrd
        try:
            workbook = xlrd.open_workbook(file_contents=raw)
        except xlrd.XLRDError as exc:
            raise ValueError("legacy DOC/OLE not parsed; original retained") from exc
        return sheet_sections([(s.name, [s.row_values(i) for i in range(s.nrows)])
                               for s in workbook.sheets()]), {"format": "xls"}
    raise ValueError("unsupported attachment format; original retained")


def sheet_sections(sheets):
    sections = []
    for title, rows in sheets:
        for number, row in enumerate(rows, 1):
            cells = [str(c) if c is not None else "" for c in row]
            if any(cells):
                sections.append({"heading": title, "text": " | ".join(cells), "row": number})
    return sections
