"""仅解析授权元数据与目录分页，不加载任何页面子资源。"""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit


class MetadataParser(HTMLParser):
    """按已核对的详情容器提取元数据；忽略预览、评论、相关资料。"""
    VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                      "meta", "param", "source", "track", "wbr"})

    def __init__(self):
        super().__init__()
        self.links = {}
        self.title = ""
        self.description = ""
        self.course_name = None
        self.course_url = None
        self.department = None
        self.fields = {}
        self.stack = []
        self.label = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set(attrs.get("class", "").split())
        target = None
        if "material-detail__title" in classes:
            target = "title"
        elif ("prose" in classes and any(
                "material-detail__section" in frame[2] for frame in self.stack)
                and not any("preview" in name or "comment" in name
                            for frame in self.stack for name in frame[2])):
            target = "description"
        elif tag == "dt" and any("material-detail__meta" in f[2] for f in self.stack):
            self.label = ""
            target = "label"
        elif tag == "dd" and any("material-detail__meta" in f[2] for f in self.stack):
            target = "value"
            self.fields[self.label.strip()] = ""
        if tag == "a":
            link = urlsplit(attrs.get("href", ""))
            href = link.path if not link.netloc and not link.scheme else ""
            if re.fullmatch(r"/material/\d+", href):
                self.links.setdefault(href, "")
            elif re.fullmatch(r"/course/[\w-]+", href):
                if self.course_url is None:
                    self.course_url = href
                    self.course_name = ""
                    target = "course"
            elif re.fullmatch(r"/department/\d+", href) and self.department is None:
                self.department = ""
                target = "department"
        if tag not in self.VOID:
            self.stack.append((tag, target, classes))

    def handle_data(self, data):
        if any(frame[0] in {"script", "style"} for frame in self.stack):
            return
        for _, target, _ in reversed(self.stack):
            if target:
                if target == "label":
                    self.label += data
                elif target == "value":
                    self.fields[self.label.strip()] += data
                elif target == "course":
                    self.course_name += data
                elif target == "department":
                    self.department += data
                else:
                    setattr(self, target, getattr(self, target) + data)
                break

    def handle_endtag(self, tag):
        if tag in {"p", "li"} and any(f[1] == "description" for f in self.stack):
            self.description += "\n"
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
