# 树洞本地登录（PR 1）

提供 login / whoami / logout，支持账号密码、短信及手机令牌验证。
本 PR 不含搜索、帖子、评论或 Agent 集成，后续单独提交。

## 环境与配置

需要稳定 Python 3.12+ 和 uv，在仓库根目录运行 `uv sync --python 3.12`。
复制 `deploy/.env.example` 为 `.env`；已有 `.env` 时只追加模板中的 TREEHOLE_ 配置，
不要覆盖原有 key。密码和验证码在终端输入，不写入配置。
会话文件必须在仓库外，默认由模板指定 `~/.pkuallinone/treehole.session`。

Windows PowerShell 建议显式使用项目虚拟环境，避免 `(base)` 指向 Anaconda：

```powershell
.\.venv\Scripts\python.exe -m crawler.treehole login
.\.venv\Scripts\python.exe -m crawler.treehole whoami
.\.venv\Scripts\python.exe -m crawler.treehole logout
```

密码输入不回显；短信发送需输入 y 确认。登录后 whoami 应显示“登录态有效”。
关闭终端重新打开再运行 whoami，检查会话复用；logout 后 whoami 应提示无本地会话。
logout 只删除本地会话，不撤销服务端会话。失效后重新 login，不自动重发短信。
whoami 只报告状态，不返回用户身份。

Windows 使用当前用户 DPAPI 加密保存 token；其他系统以 0600 权限保存。
会话文件、密码和验证码不要提交或转发。仅限本人本地验证，不是网页多用户授权方案。
不复制现有虚拟环境给同学，应由各自 uv sync 创建；项目内 .python-runtime 是本机
兼容性修复目录，已忽略，不属于运行必需品。

## 测试与交接

`uv run pytest`、`uv run ruff check .`；测试使用合成认证响应，不调用真实服务。
Windows 也可用 `.\.venv\Scripts\python.exe -m pytest` 和
`.\.venv\Scripts\python.exe -m ruff check .`。
客户端位于 client.py，不依赖 server 或 pipeline，未增加依赖、未改契约。
协议参考 https://github.com/SunVapor/pku_treehole_search_skill ，独立实现。
调用方可以使用 Client.login / status；不要记录认证响应、token 或带 token 的 URL。
