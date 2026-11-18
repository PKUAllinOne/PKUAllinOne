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

前端当前只调用一个接口：

```http
POST /api/chat
Content-Type: application/json
```

```json
{
  "session_id": "demo",
  "message": "补退选怎么操作？"
}
```

响应为 `text/event-stream`，事件顺序如下：

1. `status`：可选的处理状态，前端可忽略未知阶段。
2. `thinking`：Agent 的显式执行说明，用于展示思考和决策过程。
3. `tool_call` / `tool_result`：工具调用开始与结果摘要，按 `tool_call_id` 配对。
4. `token`：回答文本片段，前端持续追加并渲染。
5. `sources`：引用来源数组，成功回答时出现一次。
6. `done`：结束事件，包含 `message_id`、`session_id`、`request_id`。
7. `error`：任何阶段失败时以该事件结束。

来源字段以前端类型为准：

```ts
interface Source {
  citation_id?: string
  title: string
  url: string
  snippet: string
  source_type?: string
  access_required?: boolean
}
```

正文中的 `[1]` 会根据 `citation_id="1"` 跳转到当前回答对应的来源卡片。来源锚点按消息 ID 隔离，支持多轮对话。

## 前端结构

| 路径 | 职责 |
| --- | --- |
| `src/App.tsx` | 会话状态、本地历史、请求中止、重试和页面布局 |
| `src/api/chat.ts` | `/api/chat` SSE 请求与事件解析 |
| `src/components/Sidebar.tsx` | 新建会话、搜索、历史切换和删除 |
| `src/components/Welcome.tsx` | 首页品牌区与推荐问题 |
| `src/components/AgentTrace.tsx` | 思考、工具调用和工具结果的流式时间线 |
| `src/components/MessageList.tsx` | 用户消息、流式回答、错误状态和来源卡片 |
| `src/components/Composer.tsx` | 多行输入、发送、停止和键盘操作 |
| `src/lib/markdown.tsx` | 轻量 Markdown 与引用角标渲染 |
| `src/types.ts` | 前端使用的接口契约镜像类型 |
| `src/index.css` | Tailwind 主题、全局样式和动效 |

项目没有使用路由或全局状态库。会话历史暂存于浏览器 `localStorage`，键名为 `pku-baishitong-history-v1`。登录、服务端会话持久化和用户级历史属于后续接口，当前前端不会调用契约外端点。

## 交互约定

- `Enter` 发送，`Shift + Enter` 换行，中文输入法组合输入时不会误发送。
- 生成期间发送按钮切换为停止按钮，可中止当前 SSE 请求。
- 请求失败或主动停止后，可以针对最后一条用户问题重新生成。
- 页面适配桌面和移动端；移动端侧栏以抽屉形式展开。
- 动画遵循系统 `prefers-reduced-motion` 设置。

## 开发命令

```bash
npm run dev       # 开发服务器，端口 5173
npm run build     # TypeScript 检查并生成生产构建
npm run preview   # 预览生产构建
```

修改前端运行时依赖时，必须同步更新 `package.json` 和 `package-lock.json`，并说明现有依赖为什么不能满足需求。
