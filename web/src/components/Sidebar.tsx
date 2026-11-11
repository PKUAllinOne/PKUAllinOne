import { useState } from 'react'
import type { Conversation } from '../types'
import { IconCap, IconPlus, IconSearch, IconSide, IconUser } from './icons'

interface Props {
  conversations: Conversation[]
  currentId: string | null
  busy: boolean
  onSelect: (id: string) => void
  onNew: () => void
  onDelete: (id: string) => void
  onClose: () => void
}

export default function Sidebar({ conversations, currentId, busy, onSelect, onNew, onDelete, onClose }: Props) {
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
              <button
                title="删除"
                onClick={(e) => {
                  e.stopPropagation()
                  onDelete(c.id)
                }}
                disabled={busy}
                className="mr-1.5 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-lg text-[15px] leading-none text-ink-3 opacity-0 transition-colors hover:bg-maroon-soft hover:text-maroon focus:opacity-100 disabled:cursor-not-allowed group-hover:opacity-100"
              >
                ×
              </button>
            </div>
          ))
        )}
      </div>

      {/* 底部用户 */}
      <div className="flex items-center gap-3 border-t border-line px-4 py-4">
        <span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-[#e2dedb] text-[12px] font-semibold text-[#625a56]">
          <IconUser className="h-4 w-4" />
        </span>
        <span className="min-w-0">
          <span className="block text-[13px] font-medium text-ink">演示用户</span>
          <span className="mt-0.5 block text-[10.5px] text-ink-3">会话保存在本机</span>
        </span>
      </div>
    </aside>
  )
}
