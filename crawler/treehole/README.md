# 树洞本地登录（PR 1）

> **本期不启用，代码保留。**
>
> 北大树洞《管理规范》第六条明确禁止使用爬虫等工具复制、存储树洞信息，也禁止账号出借；其内容多为可定位到具体个人的表达，且原帖可被作者删除、已删除内容无法同步下架。基于这些理由，**本阶段不采集树洞数据，本目录的客户端不接入主链路**。
>
> 这里保留的是"用户本人本地授权、内存模式不落盘"的客户端实现，本身不违规，**取得平台明确授权后可直接复用**。依据与决策过程见 [docs/roles/01-契约-数据获取与清洗.md](../../docs/roles/01-契约-数据获取与清洗.md) §4 与 [docs/roles/00-总览.md](../../docs/roles/00-总览.md) §四。
>
> 下面的说明是它作为一个独立本地工具时的用法，与项目主链路无关。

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

## 关键词搜索

```powershell
.\.venv\Scripts\python.exe -m crawler.treehole search "校园网" --limit 5
.\.venv\Scripts\python.exe -m crawler.treehole search "校园网" --limit 5 --page 2
```

复用已保存的会话，先检查登录状态，再按关键词单页搜索。limit 范围为 1–20。
输出 JSON，包括关键词、页码、总数和原始结果 items；没有结果时 items 为空数组。
不在本地截断服务返回的正文，但搜索接口自身未必返回完整讨论串。
当前不自动落盘真实帖子，终端输出同样属于受限资料，不应直接提交 Git。

## 正文与评论（请求内存模式）

```powershell
# 将 123456 替换成搜索结果里的真实 pid
.\.venv\Scripts\python.exe -m crawler.treehole post 123456
.\.venv\Scripts\python.exe -m crawler.treehole comments 123456 --max-comments 40
.\.venv\Scripts\python.exe -m crawler.treehole thread 123456 --max-comments 40
# 一次搜索并读取最多 3 个讨论串
.\.venv\Scripts\python.exe -m crawler.treehole collect "校园网" --limit 3 --max-comments 40
```

正文不做本地截断；评论按时间升序、固定每页 20 条读取，cid 去重。
每串默认最多 40 条评论，允许指定 1–200 条。输出 `complete=false` 表示未取得全部评论，
`reason=limit` 为数量上限，`fetch_failed` 为中途请求失败，`page_limit` 为页数上限。
失败或缺失不能解释为没有人提出反对意见。帖子删除或不可访问时不复用旧内容。

`threads.search_threads(client, keyword, limit, max_comments)` 是后续适配入口，返回
局部 dict/list；采集代码不写文件、数据库、向量库，也不设置跨请求缓存。
CLI 为验证而打印 JSON；终端滚屏及重定向仍可能保留文字，不能等同于安全销毁。
Python 不保证立即擦除内存；请求结束释放引用是生命周期管理，不是物理内存清零。

目标流程为：本次用户会话认证 → 关键词搜索 → 读取有限讨论串 → Agent 综合并标明
社区经验、时间、分歧和采样不完整性 → 返回结论和最少必要来源 → 释放原文引用。
当前尚未接入 Agent，也未调用 LLM。接入时由 retrieval 提供适配入口，不能让 agent
直接依赖 crawler；共享网络能力需要按领地约定另行整理。服务不能复用开发者本地 token
作为所有用户身份，必须使用当前用户自己的树洞授权。

要实现“返回后不保存原文”，还需确保 Agent 的状态检查点、对话历史、HTTP 日志、
错误报告、LLM 追踪均不记录抓取正文或评论。不使用持久化 checkpointer。
发送给外部 LLM 还涉及其服务端留存，单靠本地内存模式不能保证外部零留存。
最终答案可能概括原文；若答案进入聊天历史，它仍然会保留摘要，需要明确产品保留策略。
