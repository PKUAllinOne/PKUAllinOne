"""Public dean site discovery. No login, guessed IDs, or off-site crawling."""
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

HOST = "dean.pku.edu.cn"
LISTS = {"notice.php", "rules.php", "rules_school.php", "student.php", "download.php"}
ARTICLES = {"notice_details.php", "rules_info.php", "student_info.php"}
SEEDS = [f"https://{HOST}/web/{name}" for name in
         ("notice.php", "rules.php", "rules_school.php", "student.php", "download.php")]
EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "txt", "zip", "rar"}


def canonical(base, href):
    p = urlsplit(urljoin(base, href.strip()))
    if p.scheme not in {"https", "http"} or p.netloc != HOST:
        return None
    name = p.path.rsplit("/", 1)[-1]
    query = dict(parse_qsl(p.query))
    if p.path == f"/web/{name}" and name in LISTS | ARTICLES | {"download_down.php"}:
        allowed = {"type", "id", "page"}
        if query.keys() - allowed:
            return None
        for key, value in query.items():
            if key == "type" and name == "download_down.php" and value == "down":
                continue
            if not value.isdigit() or int(value) > 100000:
                return None
        if name in ARTICLES | {"download_down.php"} and not query.get("id"):
            return None
        if query.get("page") in {"0", "1"}:
            query.pop("page")
        if name == "notice.php" and query.get("type") == "0":
            query.pop("type")
        # Preserve legacy student document URL/ID ordering.
        qs = urlencode([(k, query[k]) for k in ("type", "id", "page") if k in query])
        return urlunsplit(("https", HOST, p.path, qs, ""))
    if (p.path.startswith("/userfiles/") and ".." not in p.path
            and p.path.rsplit(".", 1)[-1].lower() in EXTENSIONS):
        return urlunsplit(("https", HOST, p.path, "", ""))
    return None


def kind(url):
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    return "list" if name in LISTS else "article" if name in ARTICLES else "attachment"


def discover(raw, url):
    soup = BeautifulSoup(raw, "html.parser")
    results = {}
    for a in soup.find_all("a", href=True):
        target = canonical(url, a["href"])
        if not target or target == url:
            continue
        title = a.get_text(" ", strip=True)
        parent = a.find_parent(class_="load_item") or a.find_parent(class_="notice_box")
        date = None
        if parent:
            heading = parent.select_one(".load_top")
            title = heading.get_text(" ", strip=True) if heading else title
            match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", parent.get_text(" ", strip=True))
            date = match[1] if match else None
        item = {"url": target, "title": title, "kind": kind(target), "parent": url}
        if date:
            item["list_date"] = date
        results[target] = item
    return list(results.values())
