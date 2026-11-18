import { useEffect, useRef, useState } from 'react'
import Sidebar from './components/Sidebar'
import Welcome from './components/Welcome'
import MessageList from './components/MessageList'
import Composer from './components/Composer'
import { IconMenu, IconShield } from './components/icons'
import { toolActivityTitle } from './components/AgentTrace'
import { streamChat } from './api/chat'
import type { AgentActivity, AgentStatusEvent, Conversation, Message } from './types'

const STORE_KEY = 'pku-baishitong-history-v1'

function loadConversations(): Conversation[] {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY) ?? '[]') as Conversation[]
  } catch {
    return []
  }
}

function newId(prefix: string): string {
  return prefix + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
}

const STEP_TITLES: Record<AgentStatusEvent['step'], string> = {
  thinking: '正在理解问题',
  retrieving: '正在搜索知识库',
  reranking: '正在整理检索结果',
  querying: '正在查询结构化资料',
  generating: '正在组织回答',
}

function finishRunning(activities: AgentActivity[]): AgentActivity[] {
  return activities.map((item) => (item.state === 'running' ? { ...item, state: 'done' } : item))
}

export default function App() {
  const [conversations, setConversations] = useState<Conversation[]>(loadConversations)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const requestRef = useRef<AbortController | null>(null)

  // 会话历史只存浏览器本地（多轮持久化是后端后置端点，前端不碰契约外接口）
  useEffect(() => {
    localStorage.setItem(STORE_KEY, JSON.stringify(conversations))
  }, [conversations])

  const current = conversations.find((c) => c.id === currentId) ?? null

  const mutateMessage = (convId: string, msgId: string, update: (message: Message) => Message) => {
    setConversations((prev) =>
      prev.map((c) =>
        c.id !== convId
          ? c
          : { ...c, messages: c.messages.map((m) => (m.id === msgId ? update(m) : m)) },
      ),
    )
  }

  const patchMessage = (convId: string, msgId: string, patch: Partial<Message>) => {
    mutateMessage(convId, msgId, (message) => ({ ...message, ...patch }))
  }

  const ask = async (question: string) => {
    const q = question.trim()
    if (busy || !q) return
    const controller = new AbortController()
    requestRef.current = controller
    setBusy(true)

    // 首轮提问即创建会话（标题取首问前 20 字）
    let convId = currentId
    if (!convId || !conversations.some((c) => c.id === convId)) {
      convId = newId('c')
      const conv: Conversation = {
        id: convId,
        title: q.length > 20 ? q.slice(0, 20) + '…' : q,
        messages: [],
      }
      setConversations((prev) => [conv, ...prev])
      setCurrentId(convId)
      setSidebarOpen(false)
    }

    const userMsg: Message = {
      id: newId('m'),
      role: 'user',
      text: q,
      sources: [],
      activities: [],
      done: true,
      error: false,
    }
    const botMsg: Message = {
      id: newId('m'),
      role: 'bot',
      text: '',
      sources: [],
      activities: [],
      done: false,
      error: false,
    }
    setConversations((prev) =>
      prev.map((c) => (c.id === convId ? { ...c, messages: [...c.messages, userMsg, botMsg] } : c)),
    )

    let got = ''
    let streamFailed = false
    try {
      await streamChat(q, {
        onStatus: (event) =>
          mutateMessage(convId!, botMsg.id, (message) => ({
            ...message,
            activities: [
              ...finishRunning(message.activities),
              {
                id: newId('status-'),
                kind: 'status',
                title: event.message || STEP_TITLES[event.step],
                state: 'running',
              },
            ],
          })),
        onThinking: ({ text }) =>
          mutateMessage(convId!, botMsg.id, (message) => {
            const activities = [...message.activities]
            const last = activities[activities.length - 1]
            if (last?.kind === 'thinking' && last.state === 'running') {
              activities[activities.length - 1] = {
                ...last,
                detail: `${last.detail ?? ''}${text}`,
              }
            } else {
              activities.push({
                id: newId('thinking-'),
                kind: 'thinking',
                title: '梳理下一步',
                detail: text,
                state: 'running',
              })
            }
            return { ...message, activities: finishRunning(activities.slice(0, -1)).concat(activities.slice(-1)) }
          }),
        onToolCall: (event) =>
          mutateMessage(convId!, botMsg.id, (message) => ({
            ...message,
            activities: [
              ...finishRunning(message.activities),
              {
                id: `tool-${event.tool_call_id}`,
                kind: 'tool',
                title: toolActivityTitle(event, true),
                detail: typeof event.args?.query === 'string' ? `“${event.args.query}”` : undefined,
                state: 'running',
                toolName: event.name,
              },
            ],
          })),
        onToolResult: (event) =>
          mutateMessage(convId!, botMsg.id, (message) => ({
            ...message,
            activities: message.activities.map((item) =>
              item.id === `tool-${event.tool_call_id}`
                ? {
                    ...item,
                    title: toolActivityTitle(
                      { tool_call_id: event.tool_call_id, name: item.toolName ?? 'tool' },
                      false,
                    ),
                    detail: event.summary,
                    count: event.count,
                    state: event.ok ? 'done' : 'error',
                  }
                : item,
            ),
          })),
        onToken: (t) => {
          got += t
          patchMessage(convId!, botMsg.id, { text: got })
        },
        onSources: (items) => patchMessage(convId!, botMsg.id, { sources: items }),
        onDone: () =>
          mutateMessage(convId!, botMsg.id, (message) => ({
            ...message,
            activities: finishRunning(message.activities),
            done: true,
          })),
        onError: (msg) => {
          streamFailed = true
          mutateMessage(convId!, botMsg.id, (message) => ({
            ...message,
            activities: message.activities.map((item) =>
              item.state === 'running' ? { ...item, state: 'error' } : item,
            ),
            error: true,
            text: msg,
            done: true,
          }))
        },
      }, controller.signal)
      if (!streamFailed && !got) {
        patchMessage(convId!, botMsg.id, { text: '（空回复）', done: true })
      } else if (!streamFailed) {
        patchMessage(convId!, botMsg.id, { done: true })
      }
    } catch {
      if (controller.signal.aborted) {
        patchMessage(convId!, botMsg.id, {
          error: false,
          stopped: true,
          text: got || '已停止生成。',
          done: true,
        })
      } else {
        // 断网 / 后端崩溃 / 超时的兜底（契约④：绝不允许白屏或卡死）
        patchMessage(convId!, botMsg.id, {
          error: true,
          text: got ? got + '\n\n回答中断，请重试。' : '连接失败，请稍后重试。',
          done: true,
        })
      }
    } finally {
      if (requestRef.current === controller) requestRef.current = null
      setBusy(false)
    }
  }

  const handleStop = () => {
    requestRef.current?.abort()
  }

  const handleRetry = (question: string) => {
    if (busy || !currentId) return
    setConversations((prev) =>
      prev.map((conversation) => {
        if (conversation.id !== currentId) return conversation
        const messages = [...conversation.messages]
        while (messages.length && messages[messages.length - 1].role !== 'user') messages.pop()
        if (messages.length) messages.pop()
        return { ...conversation, messages }
      }),
    )
    void ask(question)
  }

  const handleNew = () => {
    if (busy) return
    setCurrentId(null)
    setSidebarOpen(false)
  }

  const handleDelete = (id: string) => {
    if (busy) return
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (currentId === id) setCurrentId(null)
  }

  return (
    <div className="flex h-full overflow-hidden bg-[#fbfaf9]">
      {/* 移动端遮罩 */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-20 bg-[#171313]/30 backdrop-blur-[2px] md:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <div
        className={`fixed inset-y-0 left-0 z-30 shadow-2xl md:static md:flex md:shadow-none ${
          sidebarOpen ? 'flex' : 'hidden'
        }`}
      >
        <Sidebar
          conversations={conversations}
          currentId={currentId}
          busy={busy}
          onSelect={(id) => {
            if (!busy) {
              setCurrentId(id)
              setSidebarOpen(false)
            }
          }}
          onNew={handleNew}
          onDelete={handleDelete}
          onClose={() => setSidebarOpen(false)}
        />
      </div>

      <main className="workspace-canvas flex h-full min-w-0 flex-1 flex-col">
        {/* 顶栏 */}
        <header className="flex h-16 flex-shrink-0 items-center gap-3 border-b border-line/90 bg-white/90 px-4 backdrop-blur-sm md:px-6">
          <button
            onClick={() => setSidebarOpen(true)}
            title="展开侧栏"
            className="flex h-9 w-9 items-center justify-center rounded-lg text-ink-2 transition-colors hover:bg-[#f3efed] hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon md:hidden"
          >
            <IconMenu className="h-[18px] w-[18px]" />
          </button>
          <div className="flex min-w-0 items-center gap-2 md:hidden">
            <span className="h-2 w-2 rounded-full bg-maroon" />
            <span className="truncate text-sm font-semibold text-ink">北大百事通</span>
          </div>
          <div className="hidden min-w-0 items-center gap-3 md:flex">
            <span className="flex items-center gap-2 text-[13px] font-medium text-ink-2">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full rounded-full bg-[#2f7d61]/25" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-[#2f7d61]" />
              </span>
              知识库在线
            </span>
            <span className="h-4 w-px bg-line" />
            <span className="truncate text-[13px] text-ink-3">{current?.title ?? '新对话'}</span>
          </div>
          <div className="ml-auto flex items-center gap-2 rounded-full border border-[#eadfdd] bg-[#fbf7f6] px-3 py-1.5 text-[12px] text-ink-2">
            <IconShield className="h-3.5 w-3.5 text-maroon" />
            <span className="hidden sm:inline">答案可溯源 · 教务知识库</span>
            <span className="sm:hidden">可溯源</span>
          </div>
        </header>

        {/* 消息区 */}
        <div className="nice-scroll flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[860px] px-6 max-md:px-4">
            {current && current.messages.length ? (
              <MessageList messages={current.messages} onRetry={handleRetry} />
            ) : (
              <Welcome onAsk={ask} />
            )}
          </div>
        </div>

        <Composer busy={busy} onSend={ask} onStop={handleStop} />
      </main>
    </div>
  )
}
