# 北大百事通前端

基于 React 19、TypeScript、Vite 和 Tailwind CSS 4 的单页问答界面。前端只通过 HTTP/SSE 与后端通信，不直接访问数据库、检索服务或模型 API。

## 快速开始

环境要求：Node.js 18 或更高版本。

```bash
cd web
npm ci
npm run dev
```

开发地址为 `http://127.0.0.1:5173`。Vite 已把 `/api` 代理到 `http://127.0.0.1:8000`，因此需要先在仓库根目录启动后端：

```bash
uv run uvicorn server.api.main:app --port 8000
```

生产构建：

```bash
npm run build
```

构建产物写入 `web/dist/`，由后端静态资源入口提供，访问地址仍然是 `http://127.0.0.1:8000`。

## 后端接口

前端调用账号、会话和聊天三组接口。除注册和登录外，请求统一携带：

```http
Authorization: Bearer <access_token>
```

| 接口 | 用途 |
| --- | --- |
| `POST /api/auth/register` | 创建本地账号 |
| `POST /api/auth/login` | 登录并获取 Bearer Token |
| `GET /api/me` | 校验登录态并恢复当前用户 |
| `GET /api/sessions` | 获取当前用户的会话列表 |
| `POST /api/sessions` | 创建新会话 |
| `GET /api/sessions/{id}/messages?limit=50&before={message_id}` | 每页加载历史消息与来源，`before` 可选 |
| `GET /api/documents` | 分类浏览文档列表，支持域、部门、分类、来源、关键词与分页 |
| `GET /api/documents/facets` | 分类浏览 facet 与文档计数 |
| `GET /api/documents/{doc_id}` | 文档正文详情 |
| `POST /api/attachments` | multipart 上传单张对话图片 |
| `GET /api/me/usage` | 当前用户 token 额度与用量 |
| `POST /api/chat` | SSE 流式问答 |

聊天请求示例：

```json
{
  "session_id": "s-xxx",
  "message": "补退选怎么操作？",
  "attachments": ["attachment-id"],
  "client_request_id": "客户端生成的去重 ID"
}
```

响应为 `text/event-stream`，事件顺序如下：

1. `status`：可选的处理状态，前端可忽略未知阶段。
2. `thinking`：Agent 的显式执行说明，用于展示思考和决策过程。
3. `tool_call` / `tool_result`：工具调用开始与结果摘要，按 `tool_call_id` 配对。
4. `token`：回答文本片段，前端持续追加并渲染。
5. `sources`：引用来源数组，成功回答时出现一次。
6. `usage`：本轮 token 用量，成功结束时出现。
7. `done`：结束事件，包含 `message_id`、`session_id`、`request_id`，并携带 `usage`。
8. `error`：任何阶段失败时以该事件结束。

来源字段以前端类型为准：

```ts
interface Source {
  citation_id?: string
  title: string
  url: string
  snippet: string
  source_type?: 'official' | 'community' | 'personal' | 'unknown'
  access_required?: boolean
}
```

正文中的 `[1]` 会根据 `citation_id="1"` 跳转到当前回答对应的来源卡片。来源锚点按消息 ID 隔离，支持多轮对话。

来源按显式 `source_type` 分类：`official` 才显示官方标识，`community`（包括 Plib）与 `personal` 显示非官方提醒；缺失、无法识别的类型均显示来源性质未知，不根据域名推断官方。兼容旧值 `treehole` 为社区来源。

SSE 支持跨 chunk 的 LF、CRLF、CR 与 UTF-8 字节分片，多行 `data` 按换行连接。只有完整的 `done` 或 `error` 事件才正常终止；未终止 EOF 抛 `stream_interrupted`，畸形 JSON 抛 `invalid_stream`。终止或中止后停止消费并取消、释放 reader。

`streamChat(question, sessionId, token, handlers, signal?, requestId?)` 保留原参数顺序。显式传入的请求 ID 原样提交，省略时生成新 ID；HTTP 409 原样报错，不自动重发。后端的同键重放与冲突处理需由后端实现，前端不伪造幂等结果。

## 前端结构

| 路径 | 职责 |
| --- | --- |
| `src/App.tsx` | 鉴权、服务端会话、请求中止、重试和页面布局 |
| `src/api/chat.ts` | `/api/chat` SSE 请求与事件解析 |
| `src/api/auth.ts` | 登录、注册和当前用户接口 |
| `src/api/sessions.ts` | 会话列表、新建会话和历史消息接口 |
| `src/api/documents.ts` | 分类浏览列表、facets 和文档详情 |
| `src/api/attachments.ts` | 对话图片 multipart 上传 |
| `src/api/usage.ts` | token 额度获取、双窗口归一化和百分比计算 |
| `src/api/http.ts` | 统一 Bearer 请求与 ApiError 解析 |
| `src/components/AuthPage.tsx` | 登录与注册页面 |
| `src/components/CategoryPage.tsx` | 分类浏览、筛选、分页和文档详情 |
| `src/components/QuotaMeter.tsx` | 5 小时与周额度百分比展示 |
| `src/components/Sidebar.tsx` | 新建会话、搜索、历史切换和退出登录 |
| `src/components/Welcome.tsx` | 首页品牌区与推荐问题 |
| `src/components/AgentTrace.tsx` | 思考、工具调用和工具结果的流式时间线 |
| `src/components/MessageList.tsx` | 用户消息、流式回答、错误状态和来源卡片 |
| `src/components/Composer.tsx` | 多行输入、发送、停止和键盘操作 |
| `src/lib/markdown.tsx` | 轻量 Markdown 与引用角标渲染 |
| `src/types.ts` | 前端使用的接口契约镜像类型 |
| `src/index.css` | Tailwind 主题、全局样式和动效 |

项目没有引入路由或全局状态库。`#/login` 与 `#/register` 使用浏览器 Hash 切换，账号 Token 暂存于 `localStorage` 的 `pku-baishitong-auth-v2`；会话、消息和来源以服务端为权威数据源。Token 失效时，前端自动清理登录态并返回登录页。

## 交互约定

- `Enter` 发送，`Shift + Enter` 换行，中文输入法组合输入时不会误发送。
- 未登录时进入登录/注册页，登录后恢复当前账号的会话历史。
- 生成期间发送按钮切换为停止按钮，可中止当前 SSE 请求。
- `thinking`、`tool_call`、`tool_result` 会展示为可收起的 ReAct 执行时间线。
- 输入框支持粘贴图片或选择 JPEG/PNG/GIF/WebP 文件；单条消息最多 8 张，上传成功后才可发送。
- 附件消息显示本地预览和文件信息；历史回填按附件 ID 保留当前会话预览，刷新后只有元数据时显示附件占位卡。
- 附件上传区分 413 `attachment_too_large`（图片过大）和 415 `unsupported_media_type`（格式不支持）并保留后端可读说明。
- 额度面板按 5 小时与周两个窗口显示剩余百分比、已用 token 和重置时间。后端当前若仍只返回旧 `daily_*` 字段，前端会显示不可用提示，不会把日额度伪装成周额度。
- `429 quota_exceeded` 显示“额度已用尽”并刷新双窗口，不提供无意义的立即重试；`429 rate_limited` 单独显示“请求过于频繁”。
- `POST /api/documents*` 或额度端点尚未实现时，分类页和额度组件显示明确的未上线/不可用状态。
- 只允许末轮已结束的失败/停止回答点击“重新提问（追加新一轮）”：使用新请求 ID，保留旧轮，不模拟服务端删除或替换；请求后重新加载服务端历史与会话列表。同步失败时禁用发送，需点击重新加载。
- 历史每页 50 条，通过“加载更早消息”与 `before` 游标前置去重；重新加载服务器历史会回到最新一页，可再次加载更早消息。
- 账号代次、会话加载代次与当前会话 ID 共同阻止旧响应回写；未加载的当前会话不可发送。退出或卸载会取消 SSE 与 JSON 请求。
- 停止只中止接收请求，不保证服务器取消生成；可点击“重新加载服务器历史”核对最终状态。服务端历史中的 `running` 不伪装完成，需重新加载确认结束后才能发送。

离线测试覆盖来源分类、SSE 分片/终止/清理、请求 ID/409、账号和会话代次纯函数、历史分页去重与 signal 传递。真实 UI 的账号切换、快速会话切换、分页滚动、断流/停止和追加重新提问仍需人工验收；离线测试不代表浏览器或后端联调通过。
- 页面适配桌面和移动端；移动端侧栏以抽屉形式展开。
- 动画遵循系统 `prefers-reduced-motion` 设置。

## 开发命令

```bash
npm run dev       # 开发服务器，端口 5173
npm run build     # TypeScript 检查并生成生产构建
npm run test      # node:test + 现有 esbuild 离线回归，不新增依赖
npm run preview   # 预览生产构建
```

修改前端运行时依赖时，必须同步更新 `package.json` 和 `package-lock.json`，并说明现有依赖为什么不能满足需求。
