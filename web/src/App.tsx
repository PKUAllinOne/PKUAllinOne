import { useEffect, useRef, useState } from 'react'
import Sidebar from './components/Sidebar'
import Welcome from './components/Welcome'
import MessageList from './components/MessageList'
import Composer from './components/Composer'
import AuthPage, { type AuthMode } from './components/AuthPage'
import CategoryPage from './components/CategoryPage'
import { toolActivityTitle } from './components/AgentTrace'
import { IconCap, IconMenu, IconShield } from './components/icons'
import { getMe } from './api/auth'
import { ApiError } from './api/http'
import { createSession, listMessages, listSessions, MESSAGE_PAGE_SIZE } from './api/sessions'
import { streamChat } from './api/chat'
import { getQuotaUsage } from './api/usage'
import { isCurrentGeneration, isCurrentLoad, matchingLocalMessage, messageFromServer, prependOlderMessages, retryQuestion, type LoadGeneration } from './lib/requestState'
import type {
  AgentActivity,
  AgentStatusEvent,
  Attachment,
  AuthResponse,
  Conversation,
  Message,
  QuotaUsage,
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
  const [loading, setLoading] = useState<(LoadGeneration & { older: boolean }) | null>(null)
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [view, setView] = useState<'chat' | 'browse'>('chat')
  const [quota, setQuota] = useState<QuotaUsage | null>(null)
  const [quotaLoading, setQuotaLoading] = useState(false)
  const [quotaError, setQuotaError] = useState('')
  const [notice, setNotice] = useState('')
  const requestRef = useRef<AbortController | null>(null)
  const accountGeneration = useRef(0)
  const loadGeneration = useRef(0)
  const sessionsGeneration = useRef(0)
  const currentIdRef = useRef<string | null>(null)
  const controllers = useRef(new Set<AbortController>())
  const loadController = useRef<AbortController | null>(null)
  const quotaController = useRef<AbortController | null>(null)

  const current = conversations.find((conversation) => conversation.id === currentId) ?? null
  const conversationLoading = loading?.sessionId === currentId && !loading?.older
  const olderLoading = loading?.sessionId === currentId && loading?.older === true
  const serverRunning = !busy && current?.loaded && current.messages.some((message) => !message.done)
  const sendDisabled = sessionsLoading || !!loading || !!serverRunning || (!!currentId && !current?.loaded)

  const beginRequest = () => {
    const controller = new AbortController()
    controllers.current.add(controller)
    return controller
  }

  const cancelLoad = () => {
    loadGeneration.current++
    loadController.current?.abort()
    loadController.current = null
  }

  const invalidateAccount = () => {
    accountGeneration.current++
    sessionsGeneration.current++
    cancelLoad()
    quotaController.current?.abort()
    quotaController.current = null
    for (const controller of controllers.current) controller.abort()
    controllers.current.clear()
    requestRef.current = null
  }

  const selectConversation = (id: string | null) => {
    cancelLoad()
    currentIdRef.current = id
    setLoading(null)
    setCurrentId(id)
  }

  const signOut = (message = '') => {
    invalidateAccount()
    storeAuth(null)
    setAuth(null)
    setBooting(false)
    setConversations([])
    selectConversation(null)
    setBusy(false)
    setSessionsLoading(false)
    setQuota(null)
    setQuotaLoading(false)
    setQuotaError('')
    setView('chat')
    setNotice(message)
    window.history.replaceState(null, '', '#/login')
  }

  const refreshQuota = async (token: string) => {
    quotaController.current?.abort()
    const controller = new AbortController()
    quotaController.current = controller
    setQuotaLoading(true)
    setQuotaError('')
    try {
      const usage = await getQuotaUsage(token, controller.signal)
      if (!controller.signal.aborted) setQuota(usage)
    } catch (error) {
      if (controller.signal.aborted) return
      if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
      else setQuotaError(error instanceof ApiError ? error.message : '额度信息暂不可用')
    } finally {
      if (quotaController.current === controller) {
        quotaController.current = null
        setQuotaLoading(false)
      }
    }
  }

  const refreshSessions = async (token: string) => {
    const account = accountGeneration.current
    const generation = ++sessionsGeneration.current
    const controller = beginRequest()
    const active = () => isCurrentGeneration(account, accountGeneration.current)
      && generation === sessionsGeneration.current && !controller.signal.aborted
    setSessionsLoading(true)
    try {
      const summaries = await listSessions(token, controller.signal)
      if (!active()) return
      setConversations((prev) => !active() ? prev : summaries.map((summary) => {
        const existing = prev.find((conversation) => conversation.id === summary.id)
        return existing
          ? { ...existing, title: summary.title || existing.title, updatedAt: summary.updated_at }
          : conversationFromServer(summary)
      }))
      const previous = currentIdRef.current
      const nextId = previous && summaries.some((item) => item.id === previous)
        ? previous : summaries[0]?.id ?? null
      if (previous !== nextId) selectConversation(nextId)
    } finally {
      controllers.current.delete(controller)
      if (active()) setSessionsLoading(false)
    }
  }

  const loadConversation = async (sessionId: string, options: { force?: boolean; before?: string } = {}) => {
    if (!auth || currentIdRef.current !== sessionId) return
    const target = conversations.find((conversation) => conversation.id === sessionId)
    if (!options.force && !options.before && (!target || target.loaded)) return
    cancelLoad()
    const snapshot: LoadGeneration = {
      account: accountGeneration.current,
      load: loadGeneration.current,
      sessionId,
    }
    const controller = beginRequest()
    loadController.current = controller
    const active = () => !controller.signal.aborted && isCurrentLoad(snapshot, {
      account: accountGeneration.current,
      load: loadGeneration.current,
      sessionId: currentIdRef.current,
    })
    setLoading({ ...snapshot, older: !!options.before })
    if (options.force) {
      setConversations((prev) => !active() ? prev : prev.map((conversation) =>
        conversation.id === sessionId ? { ...conversation, loaded: false } : conversation,
      ))
    }
    try {
      const messages = await listMessages(auth.access_token, sessionId, { before: options.before, signal: controller.signal })
      if (!active()) return
      setConversations((prev) => !active() ? prev : prev.map((conversation) => {
        if (conversation.id !== sessionId) return conversation
        const page = messages.map((server) =>
          messageFromServer(server, matchingLocalMessage(server, conversation.messages)),
        )
        return {
          ...conversation,
          messages: options.before ? prependOlderMessages(page, conversation.messages) : page,
          loaded: true,
          hasOlder: messages.length === MESSAGE_PAGE_SIZE,
          oldestMessageId: messages[0]?.id ?? (options.before ? conversation.oldestMessageId : undefined),
        }
      }))
    } catch (error) {
      if (!active()) return
      if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
      else setNotice(error instanceof ApiError ? error.message : '会话加载失败，请点击重新加载')
    } finally {
      controllers.current.delete(controller)
      if (active()) {
        loadController.current = null
        setLoading((value) => value && isCurrentLoad(value, snapshot) ? null : value)
      }
    }
  }

  useEffect(() => {
    const stored = loadStoredAuth()
    if (!stored) {
      setBooting(false)
      return invalidateAccount
    }
    const account = accountGeneration.current
    const controller = beginRequest()
    const active = () => isCurrentGeneration(account, accountGeneration.current) && !controller.signal.aborted
    void (async () => {
      try {
        const user = await getMe(stored.access_token, controller.signal)
        if (!active()) return
        const nextAuth = { ...stored, user }
        storeAuth(nextAuth)
        setAuth(nextAuth)
        await refreshSessions(nextAuth.access_token)
        await refreshQuota(nextAuth.access_token)
      } catch {
        if (active()) signOut()
      } finally {
        controllers.current.delete(controller)
        if (active()) setBooting(false)
      }
    })()
    return invalidateAccount
  }, [])

  useEffect(() => {
    const onHashChange = () => setAuthMode(currentAuthMode())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    if (auth && currentId) void loadConversation(currentId)
    return cancelLoad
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
    invalidateAccount()
    const account = accountGeneration.current
    storeAuth(result)
    setAuth(result)
    setConversations([])
    selectConversation(null)
    setBusy(false)
    setBooting(false)
    setNotice('')
    window.history.replaceState(null, '', '#/chat')
    void refreshSessions(result.access_token).catch((error) => {
      if (!isCurrentGeneration(account, accountGeneration.current)) return
      if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
      else setNotice(error instanceof ApiError ? error.message : '会话列表加载失败')
    })
    void refreshQuota(result.access_token)
  }

  const ask = async (question: string, attachments: Attachment[] = []) => {
    if (!auth) return
    const q = question.trim()
    if (busy || requestRef.current || loadController.current || sendDisabled || !q || currentIdRef.current !== currentId) return
    const account = accountGeneration.current
    const controller = beginRequest()
    const clientRequestId = crypto.randomUUID?.() ?? newId('request-')
    requestRef.current = controller
    const active = () => isCurrentGeneration(account, accountGeneration.current) && requestRef.current === controller
    const mutateMessage = (convId: string, msgId: string, update: (message: Message) => Message) => {
      if (!active()) return
      setConversations((prev) => !active() ? prev : prev.map((conversation) =>
        conversation.id !== convId ? conversation : {
          ...conversation,
          messages: conversation.messages.map((message) => message.id === msgId ? update(message) : message),
        },
      ))
    }
    const patchMessage = (convId: string, msgId: string, patch: Partial<Message>) => {
      mutateMessage(convId, msgId, (message) => ({ ...message, ...patch }))
    }
    setBusy(true)
    setNotice('')

    let convId = currentId
    try {
      if (!convId) {
        const created = await createSession(auth.access_token, q.length > 36 ? q.slice(0, 36) + '…' : q, controller.signal)
        if (active() && !controller.signal.aborted) {
          convId = created.id
          const conversation: Conversation = { ...conversationFromServer(created), loaded: true }
          setConversations((prev) => !active() ? prev : [conversation, ...prev])
          selectConversation(convId)
          setSidebarOpen(false)
        }
      }
      controller.signal.throwIfAborted()
    } catch (error) {
      if (active()) {
        if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
        else if (!controller.signal.aborted) setNotice(error instanceof ApiError ? error.message : '无法创建会话，请稍后重试')
      }
      controllers.current.delete(controller)
      if (active()) {
        requestRef.current = null
        setBusy(false)
      }
      return
    }
    if (!active() || !convId) {
      controllers.current.delete(controller)
      return
    }

    const userMsg: Message = {
      id: newId('m'),
      role: 'user',
      text: q,
      sources: [],
      attachments,
      activities: [],
      done: true,
      error: false,
    }
    const botMsg: Message = {
      id: newId('m'),
      role: 'bot',
      text: '',
      sources: [],
      attachments: [],
      activities: [],
      done: false,
      error: false,
    }
    setConversations((prev) => !active() ? prev :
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
          onUsage: (usage) => patchMessage(convId!, botMsg.id, { usage }),
          onDone: (event) =>
            mutateMessage(convId!, botMsg.id, (message) => ({
              ...message,
              serverId: event.messageId,
              usage: event.usage ?? message.usage,
              activities: finishRunning(message.activities),
              done: true,
            })),
          onError: (message, code) => {
            streamFailed = true
            if (code === 'quota_exceeded' || code === 'rate_limited') setNotice(message)
            mutateMessage(convId!, botMsg.id, (currentMessage) => ({
              ...currentMessage,
              activities: currentMessage.activities.map((item) =>
                item.state === 'running' ? { ...item, state: 'error' } : item,
              ),
              error: true,
              errorCode: code,
              text: message,
              done: true,
            }))
          },
        },
        controller.signal,
        clientRequestId,
        attachments.filter((attachment) => !attachment.expired && !attachment.uploading && !attachment.localError).map((attachment) => attachment.id),
      )
      if (!streamFailed && !got) patchMessage(convId!, botMsg.id, { text: '（空回复）', done: true })
      else if (!streamFailed) patchMessage(convId!, botMsg.id, { done: true })
    } catch (error) {
      if (!active()) return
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
        const errorCode = error instanceof ApiError ? error.code : undefined
        if (errorCode === 'quota_exceeded' || errorCode === 'rate_limited') {
          setNotice(error instanceof ApiError ? error.message : '请求暂不可用')
        }
        patchMessage(convId!, botMsg.id, {
          error: true,
          errorCode,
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
      controllers.current.delete(controller)
      if (active()) {
        // POST 没有删除旧轮语义；重新提问后以服务端历史为准。
        await loadConversation(convId, { force: true })
        if (active()) {
          try {
            await refreshSessions(auth.access_token)
          } catch (error) {
            if (active()) {
              if (isUnauthorized(error)) signOut('登录状态已失效，请重新登录')
              else setNotice('会话列表同步失败，请稍后重新加载')
            }
          }
          void refreshQuota(auth.access_token)
        }
        if (active()) {
          if (controller.signal.aborted) setNotice('已停止接收回答；服务器可能仍在处理，请重新加载历史确认。')
          requestRef.current = null
          setBusy(false)
        }
      }
    }
  }

  const handleStop = () => requestRef.current?.abort()

  const handleRetry = (messageId: string) => {
    if (busy || requestRef.current || sendDisabled || !current?.loaded) return
    const question = retryQuestion(current.messages, messageId)
    if (question) void ask(question)
  }

  const handleNew = () => {
    if (busy || requestRef.current) return
    setView('chat')
    selectConversation(null)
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
          activeView={view}
          quota={quota}
          quotaLoading={quotaLoading}
          quotaError={quotaError}
          onSelect={(id) => {
            if (!busy && !requestRef.current) {
              setView('chat')
              if (id !== currentIdRef.current) selectConversation(id)
              setSidebarOpen(false)
            }
          }}
          onNew={handleNew}
          onChat={() => {
            if (!busy) setView('chat')
          }}
          onBrowse={() => {
            if (!busy && !requestRef.current) {
              setView('browse')
              setSidebarOpen(false)
            }
          }}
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

        {view === 'browse' && (
          <CategoryPage
            token={auth.access_token}
            onBack={() => setView('chat')}
            onMenu={() => setSidebarOpen(true)}
            onUnauthorized={() => signOut('登录状态已失效，请重新登录')}
          />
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
            {current?.loaded && (
              <div className="flex justify-center gap-3 pt-4 text-[12px] text-maroon">
                {current.hasOlder && (
                  <button disabled={busy || !!loading} onClick={() => void loadConversation(current.id, { before: current.oldestMessageId })}>
                    {olderLoading ? '正在加载更早消息…' : '加载更早消息'}
                  </button>
                )}
                <button disabled={busy || !!loading} onClick={() => void loadConversation(current.id, { force: true })}>
                  重新加载服务器历史
                </button>
              </div>
            )}
            {serverRunning && (
              <p className="pt-3 text-center text-[12px] text-ink-3">服务器仍在处理上一轮，请重新加载历史确认状态后再发送。</p>
            )}
            {conversationLoading ? (
              <div className="flex min-h-[420px] items-center justify-center gap-2 text-[12px] text-ink-3">
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#d8d1cd] border-t-maroon" />
                正在恢复会话…
              </div>
            ) : currentId && !current?.loaded ? (
              <div className="py-16 text-center text-[12px] text-ink-3">
                <p>当前会话尚未加载，发送已禁用。</p>
                <button className="mt-3 text-maroon hover:underline" disabled={busy || sessionsLoading} onClick={() => void loadConversation(currentId, { force: true })}>
                  重新加载会话
                </button>
              </div>
            ) : current && current.messages.length ? (
              <MessageList messages={current.messages} onRetry={handleRetry} retryDisabled={busy || sendDisabled} />
            ) : (
              <Welcome onAsk={ask} />
            )}
          </div>
        </div>

        <Composer key={auth.user.id} token={auth.access_token} busy={busy} disabled={sendDisabled} onSend={ask} onStop={handleStop} />
      </main>
    </div>
  )
}
