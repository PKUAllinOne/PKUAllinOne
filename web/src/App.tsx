import { useEffect, useState } from 'react'
import Sidebar from './components/Sidebar'
import Welcome from './components/Welcome'
import MessageList from './components/MessageList'
import Composer from './components/Composer'
import { IconMenu } from './components/icons'
import { streamChat } from './api/chat'
import type { Conversation, Message } from './types'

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

export default function App() {
  const [conversations, setConversations] = useState<Conversation[]>(loadConversations)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)

  // 会话历史只存浏览器本地（多轮持久化是后端后置端点，前端不碰契约外接口）
  useEffect(() => {
    localStorage.setItem(STORE_KEY, JSON.stringify(conversations))
  }, [conversations])

  const current = conversations.find((c) => c.id === currentId) ?? null

  const patchMessage = (convId: string, msgId: string, patch: Partial<Message>) => {
    setConversations((prev) =>
      prev.map((c) =>
        c.id !== convId
          ? c
          : { ...c, messages: c.messages.map((m) => (m.id === msgId ? { ...m, ...patch } : m)) },
      ),
    )
  }

  const ask = async (question: string) => {
    const q = question.trim()
    if (busy || !q) return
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

    const userMsg: Message = { id: newId('m'), role: 'user', text: q, sources: [], done: true, error: false }
    const botMsg: Message = { id: newId('m'), role: 'bot', text: '', sources: [], done: false, error: false }
    setConversations((prev) =>
      prev.map((c) => (c.id === convId ? { ...c, messages: [...c.messages, userMsg, botMsg] } : c)),
    )

    let got = ''
    try {
      await streamChat(q, {
        onToken: (t) => {
          got += t
          patchMessage(convId!, botMsg.id, { text: got })
        },
        onSources: (items) => patchMessage(convId!, botMsg.id, { sources: items }),
        onDone: () => patchMessage(convId!, botMsg.id, { done: true }),
        onError: (msg) =>
          patchMessage(convId!, botMsg.id, { error: true, text: msg, done: true }),
      })
      if (!got) {
        patchMessage(convId!, botMsg.id, { text: '（空回复）', done: true })
      } else {
        patchMessage(convId!, botMsg.id, { done: true })
      }
    } catch {
      // 断网 / 后端崩溃 / 超时的兜底（契约④：绝不允许白屏或卡死）
      patchMessage(convId!, botMsg.id, {
        error: true,
        text: got ? got + '\n（连接中断，请重试）' : '连接失败，请稍后重试。',
        done: true,
      })
    } finally {
      setBusy(false)
    }
  }

  const handleNew = () => {
    if (busy) return
    setCurrentId(null)
    setSidebarOpen(false)
  }

  const handleDelete = (id: string) => {
    setConversations((prev) => prev.filter((c) => c.id !== id))
    if (currentId === id) setCurrentId(null)
  }

  return (
    <div className="flex h-full overflow-hidden bg-white">
      {/* 移动端遮罩 */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-20 bg-black/30 md:hidden" onClick={() => setSidebarOpen(false)} />
      )}

      <div
        className={`fixed inset-y-0 left-0 z-30 md:static md:flex ${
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

      <main className="flex h-full min-w-0 flex-1 flex-col">
        {/* 顶栏 */}
        <header className="flex h-[52px] flex-shrink-0 items-center gap-2.5 border-b border-line px-[22px]">
          <button
            onClick={() => setSidebarOpen(true)}
            title="展开侧栏"
            className="flex h-[30px] w-[30px] items-center justify-center rounded-lg text-ink-2 hover:bg-[#ececee] hover:text-ink md:hidden"
          >
            <IconMenu className="h-[18px] w-[18px]" />
          </button>
          <div className="ml-auto flex items-center gap-1.5 rounded-full bg-maroon-soft px-[11px] py-[5px] text-[12.5px] text-ink-2">
            <span className="h-1.5 w-1.5 rounded-full bg-maroon" />
            答案只来自知识库 · 教务部通知
          </div>
        </header>

        {/* 消息区 */}
        <div className="nice-scroll flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[820px] px-6 max-md:px-3.5">
            {current && current.messages.length ? <MessageList messages={current.messages} /> : <Welcome onAsk={ask} />}
          </div>
        </div>

        <Composer busy={busy} onSend={ask} />
      </main>
    </div>
  )
}
