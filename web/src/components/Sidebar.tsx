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
    <aside className="flex h-full w-[264px] flex-shrink-0 flex-col border-r border-line bg-side">
      {/* 品牌区 */}
      <div className="flex items-center gap-2.5 px-3.5 pb-3 pt-4">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <span className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-[9px] bg-maroon text-white">
            <IconCap className="h-[19px] w-[19px]" />
          </span>
          <span className="whitespace-nowrap text-[15px] font-bold">北大百事通</span>
        </div>
        <button
          onClick={onClose}
          title="收起侧栏"
          className="flex h-[30px] w-[30px] items-center justify-center rounded-lg text-ink-2 hover:bg-[#ececee] hover:text-ink"
        >
          <IconSide className="h-[17px] w-[17px]" />
        </button>
      </div>

      {/* 新对话 */}
      <button
        onClick={onNew}
        disabled={busy}
        className="mx-3 mb-3 mt-1 flex items-center justify-center gap-1.5 rounded-[10px] bg-maroon px-3.5 py-2.5 text-[14px] font-semibold text-white hover:bg-maroon-dark disabled:opacity-50"
      >
        <IconPlus className="h-[15px] w-[15px]" />
        新对话
      </button>

      {/* 搜索 */}
      <div className="relative mx-3 mb-2.5">
        <IconSearch className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
        <input
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="搜索对话"
          className="w-full rounded-[9px] bg-[#eeeef0] py-2 pl-8 pr-2.5 text-[13px] outline-none focus:bg-white focus:ring-1 focus:ring-maroon"
        />
      </div>

      <div className="px-4 pb-1.5 pt-1 text-xs text-ink-3">对话历史</div>

      {/* 历史列表 */}
      <div className="nice-scroll flex-1 overflow-y-auto px-2 pb-2">
        {list.length === 0 ? (
          <div className="px-3.5 py-2 text-[12.5px] text-ink-3">
            {keyword ? '没有匹配的对话' : '还没有对话，从下方开始提问吧'}
          </div>
        ) : (
          list.map((c) => (
            <div
              key={c.id}
              onClick={() => onSelect(c.id)}
              className={`group mb-0.5 flex cursor-pointer items-center gap-1.5 rounded-[9px] px-2.5 py-2.5 text-[13.5px] ${
                c.id === currentId ? 'bg-[#e7e8eb] font-semibold text-ink' : 'text-ink-2 hover:bg-[#eeeef0]'
              }`}
            >
              <span className="flex-1 overflow-hidden text-ellipsis whitespace-nowrap">{c.title}</span>
              <button
                title="删除"
                onClick={(e) => {
                  e.stopPropagation()
                  onDelete(c.id)
                }}
                className="invisible rounded-md px-1 text-sm leading-none text-ink-3 hover:bg-[#e2e3e6] hover:text-maroon group-hover:visible"
              >
                ×
              </button>
            </div>
          ))
        )}
      </div>

      {/* 底部用户 */}
      <div className="flex items-center gap-2.5 border-t border-line px-4 py-3 text-[13.5px] text-ink-2">
        <span className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-[#d8dadd]">
          <IconUser className="h-[15px] w-[15px]" />
        </span>
        演示用户
      </div>
    </aside>
  )
}
