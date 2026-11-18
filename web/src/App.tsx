import { useEffect, useRef, useState } from 'react'
import Sidebar from './components/Sidebar'
import Welcome from './components/Welcome'
import MessageList from './components/MessageList'
import Composer from './components/Composer'
import AuthPage, { type AuthMode } from './components/AuthPage'
import { toolActivityTitle } from './components/AgentTrace'
import { IconCap, IconMenu, IconShield } from './components/icons'
import { getMe } from './api/auth'
import { ApiError } from './api/http'
import { createSession, listMessages, listSessions } from './api/sessions'
import { streamChat } from './api/chat'
import type {
  AgentActivity,
  AgentStatusEvent,
  AuthResponse,
  Conversation,
  Message,
  ServerMessage,
  SessionSummary,
} from './types'

const AUTH_KEY = 'pku-baishitong-auth-v2'

function newId(prefix: string): string {
  return prefix + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
}

function loadStoredAuth(): AuthResponse | null {
  try {
    return JSON.parse(localStorage.getItem(AUTH_KEY) ?? 'null') as AuthResponse | null
  } catch {
    return null
  }
}

function storeAuth(auth: AuthResponse | null): void {
  if (auth) localStorage.setItem(AUTH_KEY, JSON.stringify(auth))
  else localStorage.removeItem(AUTH_KEY)
}

function currentAuthMode(): AuthMode {
  return window.location.hash.includes('register') ? 'register' : 'login'
}

function messageFromServer(message: ServerMessage): Message {
  return {
    id: message.id,
    role: message.role === 'assistant' ? 'bot' : 'user',
    text: message.content,
    sources: message.sources ?? [],
    activities: [],
    done: true,
    error: message.status === 'failed',
    stopped: message.status === 'cancelled',
  }
}

function conversationFromServer(session: SessionSummary): Conversation {
  return {
    id: session.id,
    title: session.title || '新对话',
    messages: [],
    loaded: false,
    updatedAt: session.updated_at,
  }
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

function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401
}

export default function App() {
  const [auth, setAuth] = useState<AuthResponse | null>(loadStoredAuth)
  const [booting, setBooting] = useState(() => loadStoredAuth() !== null)
  const [authMode, setAuthMode] = useState<AuthMode>(currentAuthMode)
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [conversationLoading, setConversationLoading] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const requestRef = useRef<AbortController | null>(null)

  const current = conversations.find((conversation) => conversation.id === currentId) ?? null

  const mutateMessage = (convId: string, msgId: string, update: (message: Message) => Message) => {
    setConversations((prev) =>
      prev.map((conversation) =>
        conversation.id !== convId
          ? conversation
          : {
              ...conversation,
              messages: conversation.messages.map((message) =>
                message.id === msgId ? update(message) : message,
              ),
            },
      ),
    )
  }

  const patchMessage = (convId: string, msgId: string, patch: Partial<Message>) => {
    mutateMessage(convId, msgId, (message) => ({ ...message, ...patch }))
  }

  const signOut = (message = '') => {
    requestRef.current?.abort()
    storeAuth(null)
    setAuth(null)
    setConversations([])
    setCurrentId(null)
    setBusy(false)
    setConversationLoading(false)
    setNotice(message)
    window.history.replaceState(null, '', '#/login')
  }

  const refreshSessions = async (token: string, preferredId?: string) => {
    const summaries = await listSessions(token)
    setConversations((prev) =>
      summaries.map((summary) => {
        const existing = prev.find((conversation) => conversation.id === summary.id)
        return existing
          ? { ...existing, title: summary.title || existing.title, updatedAt: summary.updated_at }
          : conversationFromServer(summary)
      }),
    )
    setCurrentId((previous) => {
      if (preferredId && summaries.some((item) => item.id === preferredId)) return preferredId
      if (previous && summaries.some((item) => item.id === previous)) return previous
      return summaries[0]?.id ?? null
    })
  }

  const loadConversation = async (sessionId: string) => {
    if (!auth) return
    const target = conversations.find((conversation) => conversation.id === sessionId)
    if (!target || target.loaded) return
    setConversationLoading(true)
    try {
      const messages = await listMessages(auth.access_token, sessionId)
      setConversations((prev) =>
        prev.map((conversation) =>
          conversation.id === sessionId
            ? { ...conversation, messages: messages.map(messageFromServer), loaded: true }
            : conversation,
        ),
      )
    } catch (error) {
      if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
      else setNotice(error instanceof ApiError ? error.message : '会话加载失败，请稍后重试')
    } finally {
      setConversationLoading(false)
    }
  }

  useEffect(() => {
    const stored = loadStoredAuth()
    if (!stored) {
      setBooting(false)
      return
    }
    let active = true
    void (async () => {
      try {
        const user = await getMe(stored.access_token)
        if (!active) return
        const nextAuth = { ...stored, user }
        storeAuth(nextAuth)
        setAuth(nextAuth)
        await refreshSessions(nextAuth.access_token)
      } catch {
        if (active) signOut()
      } finally {
        if (active) setBooting(false)
      }
    })()
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const onHashChange = () => setAuthMode(currentAuthMode())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    if (auth && currentId) void loadConversation(currentId)
  }, [auth, currentId])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 4200)
    return () => window.clearTimeout(timer)
  }, [notice])

  const changeAuthMode = (mode: AuthMode) => {
    setAuthMode(mode)
    window.history.replaceState(null, '', `#/${mode}`)
  }

  const handleAuthenticated = (result: AuthResponse) => {
    storeAuth(result)
    setAuth(result)
    setBooting(false)
    setNotice('')
    window.history.replaceState(null, '', '#/chat')
    void refreshSessions(result.access_token).catch((error) => {
      setNotice(error instanceof ApiError ? error.message : '会话列表加载失败')
    })
  }

  const ask = async (question: string) => {
    if (!auth) return
    const q = question.trim()
    if (busy || !q) return
    const controller = new AbortController()
    requestRef.current = controller
    setBusy(true)
    setNotice('')

    let convId = currentId
    try {
      if (!convId || !conversations.some((conversation) => conversation.id === convId)) {
        const created = await createSession(auth.access_token, q.length > 36 ? q.slice(0, 36) + '…' : q)
        convId = created.id
        const conversation: Conversation = {
          ...conversationFromServer(created),
          loaded: true,
        }
        setConversations((prev) => [conversation, ...prev])
        setCurrentId(convId)
        setSidebarOpen(false)
      }
    } catch (error) {
      if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
      else setNotice(error instanceof ApiError ? error.message : '无法创建会话，请稍后重试')
      setBusy(false)
      return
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
      prev.map((conversation) =>
        conversation.id === convId
          ? { ...conversation, messages: [...conversation.messages, userMsg, botMsg] }
          : conversation,
      ),
    )

    let got = ''
    let streamFailed = false
    try {
      await streamChat(
        q,
        convId,
        auth.access_token,
        {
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
                activities[activities.length - 1] = { ...last, detail: `${last.detail ?? ''}${text}` }
              } else {
                activities.push({
                  id: newId('thinking-'),
                  kind: 'thinking',
                  title: '梳理下一步',
                  detail: text,
                  state: 'running',
                })
              }
              return {
                ...message,
                activities: finishRunning(activities.slice(0, -1)).concat(activities.slice(-1)),
              }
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
          onToken: (text) => {
            got += text
            patchMessage(convId!, botMsg.id, { text: got })
          },
          onSources: (items) => patchMessage(convId!, botMsg.id, { sources: items }),
          onDone: () =>
            mutateMessage(convId!, botMsg.id, (message) => ({
              ...message,
              activities: finishRunning(message.activities),
              done: true,
            })),
          onError: (message) => {
            streamFailed = true
            mutateMessage(convId!, botMsg.id, (currentMessage) => ({
              ...currentMessage,
              activities: currentMessage.activities.map((item) =>
                item.state === 'running' ? { ...item, state: 'error' } : item,
              ),
              error: true,
              text: message,
              done: true,
            }))
          },
        },
        controller.signal,
      )
      if (!streamFailed && !got) patchMessage(convId!, botMsg.id, { text: '（空回复）', done: true })
      else if (!streamFailed) patchMessage(convId!, botMsg.id, { done: true })
    } catch (error) {
      if (controller.signal.aborted) {
        patchMessage(convId!, botMsg.id, {
          error: false,
          stopped: true,
          text: got || '已停止生成。',
          done: true,
        })
      } else if (isUnauthorized(error)) {
        signOut('登录状态已失效，请重新登录')
      } else {
        patchMessage(convId!, botMsg.id, {
          error: true,
          text:
            error instanceof ApiError
              ? error.message
              : got
                ? got + '\n\n回答中断，请重试。'
                : '连接失败，请稍后重试。',
          done: true,
        })
      }
    } finally {
      if (requestRef.current === controller) requestRef.current = null
      setBusy(false)
      if (auth) void refreshSessions(auth.access_token, convId ?? undefined).catch(() => undefined)
    }
  }

  const handleStop = () => requestRef.current?.abort()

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

  if (booting) {
    return (
      <div className="flex h-full items-center justify-center bg-[#f7f3ef]">
        <div className="text-center">
          <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-maroon text-white shadow-[0_12px_28px_rgba(140,21,21,0.2)]">
            <IconCap className="h-7 w-7" />
          </span>
          <span className="mt-4 block text-[12px] text-ink-2">正在恢复登录状态…</span>
        </div>
      </div>
    )
  }

  if (!auth) {
    return <AuthPage mode={authMode} onModeChange={changeAuthMode} onAuthenticated={handleAuthenticated} />
  }

  return (
    <div className="flex h-full overflow-hidden bg-[#fbfaf9]">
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
          account={auth.user.account}
          onSelect={(id) => {
            if (!busy) {
              setCurrentId(id)
              setSidebarOpen(false)
            }
          }}
          onNew={handleNew}
          onLogout={() => signOut()}
          onClose={() => setSidebarOpen(false)}
        />
      </div>

      <main className="workspace-canvas relative flex h-full min-w-0 flex-1 flex-col">
        {notice && (
          <div className="absolute left-1/2 top-[74px] z-20 -translate-x-1/2 rounded-full border border-[#e5d1cd] bg-white/95 px-4 py-2 text-[11.5px] text-[#8e3d35] shadow-lg">
            {notice}
          </div>
        )}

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
              服务在线
            </span>
            <span className="h-4 w-px bg-line" />
            <span className="truncate text-[13px] text-ink-3">{current?.title ?? '新对话'}</span>
          </div>
          <div className="ml-auto flex items-center gap-2 rounded-full border border-[#eadfdd] bg-[#fbf7f6] px-3 py-1.5 text-[12px] text-ink-2">
            <IconShield className="h-3.5 w-3.5 text-maroon" />
            <span className="hidden sm:inline">答案可溯源 · 过程可见</span>
            <span className="sm:hidden">可溯源</span>
          </div>
        </header>

        <div className="nice-scroll flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[860px] px-6 max-md:px-4">
            {conversationLoading ? (
              <div className="flex min-h-[420px] items-center justify-center gap-2 text-[12px] text-ink-3">
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#d8d1cd] border-t-maroon" />
                正在恢复会话…
              </div>
            ) : current && current.messages.length ? (
              <MessageList messages={current.messages} onRetry={handleRetry} />
            ) : (
              <Welcome onAsk={ask} />
            )}
          </div>
        </div>

        <Composer busy={busy} disabled={conversationLoading} onSend={ask} onStop={handleStop} />
      </main>
    </div>
  )
}
