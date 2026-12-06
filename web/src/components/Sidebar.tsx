import { useState } from 'react'
import type { Conversation, QuotaUsage } from '../types'
import { IconCap, IconGrid, IconLogout, IconPlus, IconSearch, IconSide, IconUser } from './icons'
import QuotaMeter from './QuotaMeter'

interface Props {
  conversations: Conversation[]
  currentId: string | null
  busy: boolean
  account: string
  activeView: 'chat' | 'browse'
  quota: QuotaUsage | null
  quotaLoading: boolean
  quotaError?: string
  onSelect: (id: string) => void
  onNew: () => void
  onChat: () => void
  onBrowse: () => void
  onLogout: () => void
  onClose: () => void
}

export default function Sidebar({
  conversations,
  currentId,
  busy,
  account,
  activeView,
  quota,
  quotaLoading,
  quotaError,
  onSelect,
  onNew,
  onChat,
  onBrowse,
  onLogout,
  onClose,
}: Props) {
  const [keyword, setKeyword] = useState('')
  const list = conversations.filter((c) => !keyword.trim() || c.title.includes(keyword.trim()))

  return (
    <aside className="flex h-full w-[280px] flex-shrink-0 flex-col border-r border-line bg-[#f7f4f2]">
      {/* 品牌区 */}
      <div className="flex items-center gap-3 px-4 pb-4 pt-5">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl bg-maroon text-white shadow-[0_7px_18px_rgba(140,21,21,0.2)]">
            <IconCap className="h-5 w-5" />
          </span>
          <span className="min-w-0">
            <span className="block whitespace-nowrap text-[16px] font-bold text-ink">北大百事通</span>
            <span className="mt-0.5 block whitespace-nowrap text-[11px] text-ink-3">校园知识问答助手</span>
          </span>
        </div>
        <button
          onClick={onClose}
          title="收起侧栏"
          className="flex h-9 w-9 items-center justify-center rounded-lg text-ink-2 transition-colors hover:bg-white hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon md:hidden"
        >
          <IconSide className="h-[17px] w-[17px]" />
        </button>
      </div>

      {/* 新对话 */}
      <button
        onClick={onNew}
        disabled={busy}
        className="mx-4 mb-3 flex h-11 items-center justify-center gap-2 rounded-xl bg-maroon px-4 text-[14px] font-semibold text-white shadow-[0_7px_18px_rgba(140,21,21,0.16)] transition-colors hover:bg-maroon-dark disabled:cursor-not-allowed disabled:opacity-50"
      >
        <IconPlus className="h-4 w-4" />
        新对话
      </button>

      <div className="mx-4 mb-3 grid grid-cols-2 rounded-xl border border-[#e4ddd8] bg-[#eee9e6] p-1">
        <button
          onClick={onChat}
          disabled={busy}
          className={`h-8 rounded-lg text-[10.5px] font-semibold transition-colors ${
            activeView === 'chat' ? 'bg-white text-ink shadow-sm' : 'text-ink-3'
          } disabled:opacity-45`}
        >
          问答
        </button>
        <button
          onClick={onBrowse}
          data-view="browse"
          disabled={busy}
          className={`flex h-8 items-center justify-center gap-1.5 rounded-lg text-[10.5px] font-semibold transition-colors ${
            activeView === 'browse' ? 'bg-white text-maroon shadow-sm' : 'text-ink-3'
          } disabled:opacity-45`}
        >
          <IconGrid className="h-3.5 w-3.5" />
          分类浏览
        </button>
      </div>

      {/* 搜索 */}
      <div className="relative mx-4 mb-4">
        <IconSearch className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
        <input
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="搜索对话"
          className="h-10 w-full rounded-xl border border-transparent bg-white/80 py-2 pl-9 pr-3 text-[13px] text-ink outline-none transition-colors placeholder:text-ink-3 hover:border-line focus:border-[#d8c3c0] focus:bg-white focus:ring-2 focus:ring-maroon/10"
        />
      </div>

      <div className="flex items-center justify-between px-5 pb-2">
        <span className="text-[11px] font-semibold text-ink-3">对话历史</span>
        <span className="rounded-full bg-white/80 px-2 py-0.5 text-[10px] text-ink-3">{conversations.length}</span>
      </div>

      {/* 历史列表 */}
      <div className="nice-scroll flex-1 overflow-y-auto px-2.5 pb-3">
        {list.length === 0 ? (
          <div className="mx-2 rounded-xl border border-dashed border-[#ddd6d2] px-4 py-5 text-center text-[12px] leading-5 text-ink-3">
            <span className="block">{keyword ? '没有匹配的对话' : '还没有对话记录'}</span>
            {!keyword && <span className="mt-0.5 block text-[11px]">从下方输入框开始提问</span>}
          </div>
        ) : (
          list.map((c) => (
            <div
              key={c.id}
              className={`group relative mb-1 flex items-center rounded-xl transition-colors ${
                c.id === currentId ? 'bg-white shadow-[0_2px_10px_rgba(44,32,30,0.05)]' : 'hover:bg-white/65'
              }`}
            >
              {c.id === currentId && <span className="absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-maroon" />}
              <button
                onClick={() => onSelect(c.id)}
                disabled={busy}
                className={`flex min-w-0 flex-1 items-center gap-2 py-2.5 pl-3.5 pr-1 text-left text-[13px] disabled:cursor-not-allowed ${
                  c.id === currentId ? 'font-semibold text-ink' : 'text-ink-2'
                }`}
              >
                <span className={`h-1.5 w-1.5 flex-shrink-0 rounded-full ${c.id === currentId ? 'bg-maroon' : 'bg-[#c7c1bd]'}`} />
                <span className="overflow-hidden text-ellipsis whitespace-nowrap">{c.title}</span>
              </button>
            </div>
          ))
        )}
      </div>

      <QuotaMeter usage={quota} loading={quotaLoading} error={quotaError} />

      {/* 底部用户 */}
      <div className="flex items-center gap-3 border-t border-line px-4 py-4">
        <span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-[#e2dedb] text-[12px] font-semibold text-[#625a56]">
          <IconUser className="h-4 w-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium text-ink">{account}</span>
          <span className="mt-0.5 block text-[10.5px] text-ink-3">会话已安全保存</span>
        </span>
        <button
          onClick={onLogout}
          title="退出登录"
          className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg text-ink-3 transition-colors hover:bg-white hover:text-maroon"
        >
          <IconLogout className="h-4 w-4" />
        </button>
      </div>
    </aside>
  )
}
