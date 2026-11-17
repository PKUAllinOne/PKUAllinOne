"""本地 Cookie 只从环境读取；不实现账号密码登录或验证码处理。"""
import math
import os
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class StopCollection(RuntimeError):
    """需要用户处理，禁止自动重试。"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.base = os.environ["PLIB_BASE_URL"].rstrip("/")
        self.cookie = os.environ["PLIB_COOKIE"]
        self.interval = float(os.environ.get("PLIB_INTERVAL_SECONDS", "21"))
        if (urlsplit(self.base).scheme != "https" or not math.isfinite(self.interval)
                or self.interval < 20
                or not self.cookie or "\n" in self.cookie or "\r" in self.cookie):
            raise ValueError("需要 HTTPS、本地 Cookie，且请求间隔不得低于 20 秒")
        self.opener = build_opener(NoRedirect())
        self.last = time.monotonic()  # 启动时也等待，减少重启后连续请求

    def get(self, url):
        parsed = urlsplit(url)
        listing = urlsplit(os.environ.get("PLIB_LIST_URL", ""))
        query = parse_qs(parsed.query, keep_blank_values=True)
        paged_listing = (
            parsed.path == listing.path and query.get("sort") == ["newest"]
            and query.get("view") == ["all"]
            and set(query) <= {"sort", "view", "page"}
            and len(query.get("page", [])) == 1
            and query["page"][0].isdigit() and int(query["page"][0]) >= 1
        )
        if (parsed.netloc != urlsplit(self.base).netloc or parsed.scheme != "https"
                or parsed.username or parsed.password
                or not (url == os.environ.get("PLIB_LIST_URL")
                        or paged_listing
                        or re.fullmatch(r"/material/\d+", parsed.path) and not parsed.query)):
            raise StopCollection("URL 不在允许的采集范围")
        if any(word in parsed.path.lower() for word in ("download", "preview", "static")):
            raise StopCollection("禁止访问下载、预览和静态资源")
        time.sleep(max(0, self.interval - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        try:
            request = Request(url, headers={"Cookie": self.cookie,
                              "User-Agent": "PKUAllinOne-metadata/0.1"})
            with self.opener.open(request, timeout=30) as response:
                if response.headers.get_content_type() != "text/html":
                    raise StopCollection("响应不是 HTML，已停止")
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise StopCollection("页面超出大小上限")
                html = raw.decode("utf-8")
        except HTTPError as exc:
            raise StopCollection(f"HTTP {exc.code}，已停止；请在浏览器检查登录和验证") from None
        if any(marker in html for marker in ("请输入密码", "图形验证", "已在其他设备登录")):
            raise StopCollection("需要登录或验证，已停止")
        return html
