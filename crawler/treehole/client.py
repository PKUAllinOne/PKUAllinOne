"""独立实现认证协议；参考 SunVapor/pku_treehole_search_skill。"""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


class LoginError(RuntimeError):
    """可向用户显示、不含认证响应的错误。"""


class Client:
    def __init__(self, opener=None):
        self.base = os.environ["TREEHOLE_BASE_URL"].rstrip("/")
        self.iaaa = os.environ["TREEHOLE_IAAA_URL"]
        self.appid = os.environ["TREEHOLE_APP_ID"]
        self.timeout = float(os.environ["TREEHOLE_TIMEOUT"])
        if self.timeout <= 0 or any(
            urlparse(url).scheme != "https" for url in (self.base, self.iaaa)
        ):
            raise LoginError("配置无效：接口必须使用 HTTPS，超时必须大于零。")
        self.opener = opener or build_opener(HTTPCookieProcessor())
        self.token = None

    def request(self, url, data=None, redirect=False):
        headers = {"User-Agent": "PKUAllinOne-treehole/0.1"}
        if self.token and urlparse(url).netloc == urlparse(self.base).netloc:
            headers["Authorization"] = f"Bearer {self.token}"
        payload = urlencode(data).encode() if data is not None else None
        try:
            with self.opener.open(Request(url, data=payload, headers=headers),
                                  timeout=self.timeout) as response:
                if redirect:
                    return response.url
                return json.load(response)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise LoginError("认证失效或访问被拒绝，请重新登录。") from None
            raise LoginError(f"服务请求失败（HTTP {exc.code}）。") from None
        except (URLError, TimeoutError, OSError):
            raise LoginError("网络请求失败，请检查网络后重试。") from None
        except (ValueError, TypeError):
            raise LoginError("服务返回格式异常，请稍后重试。") from None

    def status(self):
        return self.request(self.base + "/api/mail/un_read")

    def search(self, keyword, page=1, limit=5):
        if not keyword.strip() or page < 1 or not 1 <= limit <= 20:
            raise LoginError("关键词不能为空，page 必须大于零，limit 必须为 1–20。")
        result = self.request(self.base + "/chapi/api/v3/hole/list_comments?" + urlencode({
            "keyword": keyword.strip(), "page": page, "limit": limit, "comment_limit": 0,
        }))
        if not isinstance(result, dict) or result.get("code") != 20000:
            raise LoginError("搜索未成功，请先用 whoami 检查会话，或稍后重试。")
        data = result.get("data")
        if (not isinstance(data, dict) or not isinstance(data.get("list"), list)
                or any(not isinstance(row, dict) for row in data["list"])):
            raise LoginError("搜索响应格式异常。")
        return {"keyword": keyword.strip(), "page": page, "limit": limit,
                "total": data.get("total"), "items": data["list"]}

    def login(self, username, password, ask=input):
        result = self.request(self.iaaa, {
            "appid": self.appid, "userName": username, "password": password,
            "randCode": "", "smsCode": "", "otpCode": "",
            "redirUrl": self.base + "/cas_iaaa_login?" + urlencode({
                "uuid": uuid4().hex[:12], "plat": "web"}),
        })
        if result.get("success") not in (True, "true") or not result.get("token"):
            raise LoginError("账号密码认证失败，请检查输入。")
        target = self.request(self.base + "/cas_iaaa_login?" + urlencode({
            "uuid": uuid4().hex[:12], "plat": "web", "token": result["token"],
        }), redirect=True)
        self.token = parse_qs(urlparse(target).query).get("token", [None])[0]
        if not self.token:
            raise LoginError("SSO 未返回会话，请重新登录。")
        for _ in range(3):
            probe = self.status()
            if probe.get("success") is True:
                return self.token
            message = probe.get("message", "")
            if message == "请手机短信验证":
                if ask("发送短信验证码？[y/N] ").strip().lower() != "y":
                    raise LoginError("已取消短信验证。")
                sent = self.request(self.base + "/api/jwt_send_msg", {})
                if sent.get("success") is not True:
                    raise LoginError("短信发送失败，请稍后重试。")
                code = ask("短信验证码：").strip()
                endpoint, field = "/api/jwt_msg_verify", "valid_code"
            elif message == "请进行令牌验证":
                code = ask("手机令牌验证码：").strip()
                endpoint, field = "/api/login_iaaa_check_token", "code"
            else:
                raise LoginError("登录未完成，服务要求的验证方式暂不支持。")
            verified = self.request(self.base + endpoint, {field: code})
            token = verified.get("token") or (verified.get("data") or {}).get("token")
            if verified.get("success") is not True or not token:
                raise LoginError("验证码验证失败，请重新登录。")
            self.token = token
        raise LoginError("验证后仍未确认登录，请稍后重试。")


def session_path():
    path = Path(os.environ["TREEHOLE_SESSION_FILE"]).expanduser().resolve()
    root = Path(__file__).resolve().parents[2]
    if path.is_relative_to(root):
        raise LoginError("会话文件必须放在仓库外。")
    return path


def protect(token, encrypt):
    """Windows 使用当前用户 DPAPI，不把明文 token 写入磁盘。"""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(token)
    source = Blob(len(token), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    output = Blob()
    ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    ctypes.windll.kernel32.LocalFree.restype = ctypes.c_void_p
    function = (ctypes.windll.crypt32.CryptProtectData if encrypt
                else ctypes.windll.crypt32.CryptUnprotectData)
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise LoginError("Windows 会话加解密失败，请重新登录。")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.windll.kernel32.LocalFree(output.data)


def save_session(path, token):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = protect(token.encode(), True) if os.name == "nt" else token.encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)


def load_session(path):
    if not path.exists():
        return None
    payload = path.read_bytes()
    return (protect(payload, False) if os.name == "nt" else payload).decode()
