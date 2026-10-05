import { useEffect, useRef, useState } from 'react'
import type { Message, Source } from '../types'
import { renderMarkdown } from '../lib/markdown'
import { IconBook, IconCap, IconCopy, IconExternal } from './icons'

function Typing() {
  return (
    <div className="flex items-center gap-1.5 text-sm text-ink-3">
      <span>正在检索知识库</span>
      <i className="typing-dot h-1.5 w-1.5 rounded-full bg-[#b9bec7]" />
      <i className="typing-dot h-1.5 w-1.5 rounded-full bg-[#b9bec7]" />
      <i className="typing-dot h-1.5 w-1.5 rounded-full bg-[#b9bec7]" />
    </div>
  )
}

function hostOf(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

function SourcesBlock({ sources }: { sources: Source[] }) {
  if (!sources.length) return null
  return (
    <div className="mt-3 border-t border-line pt-3">
      <div className="mb-2 flex items-center gap-1.5 text-[12.5px] text-ink-3">
        <IconBook className="h-[13px] w-[13px]" />
        参考来源 · {sources.length}
      </div>
      {sources.map((s, i) => (
        <div
          key={s.url}
          id={`src-${i + 1}`}
          className="mb-[7px] flex gap-2.5 rounded-[10px] border border-line bg-[#faf9f8] px-3 py-2.5 scroll-mt-24"
        >
          <span className="flex h-[21px] w-[21px] flex-shrink-0 items-center justify-center rounded-md bg-maroon-soft text-xs font-bold text-maroon">
            {i + 1}
          </span>
          <div className="min-w-0">
            <a
              href={s.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[13.5px] font-semibold text-maroon hover:underline"
            >
              {s.title}
              <IconExternal className="h-3 w-3" />
            </a>
            <div className="text-xs text-ink-3">{hostOf(s.url)}</div>
            {s.snippet && <div className="mt-[3px] text-[12.5px] leading-relaxed text-ink-2">{s.snippet}</div>}
          </div>
        </div>
      ))}
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(text).then(() => {
          setCopied(true)
          setTimeout(() => setCopied(false), 1400)
        })
      }}
      className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-ink-3 hover:bg-[#f2f3f5] hover:text-ink-2"
    >
      <IconCopy className="h-[13px] w-[13px]" />
      {copied ? '已复制' : '复制'}
    </button>
  )
}

function MessageRow({ m }: { m: Message }) {
  const isUser = m.role === 'user'
  return (
    <div className={`mb-[22px] flex gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div
        className={`flex h-[30px] w-[30px] flex-shrink-0 items-center justify-center text-[13px] font-semibold ${
          isUser ? 'rounded-full bg-[#d8dadd] text-[#5f6672]' : 'rounded-[9px] bg-maroon text-white'
        }`}
      >
        {isUser ? '我' : <IconCap className="h-4 w-4" />}
      </div>
      <div className={`min-w-0 ${isUser ? 'flex max-w-full justify-end' : 'max-w-[calc(100%-48px)]'}`}>
        <div className={isUser ? 'max-w-full' : ''}>
          {!isUser && <div className="mb-[5px] text-[12.5px] text-ink-3">北大百事通</div>}
          {m.error ? (
            <div className="rounded-[10px] border border-[#f5d2cf] bg-[#fdf0ef] px-3.5 py-2.5 text-[14.5px] leading-[1.75] text-[#c0392b]">
              {m.text || '回答生成失败，请重试'}
            </div>
          ) : isUser ? (
            <div className="rounded-[14px] rounded-br-[4px] bg-user-bubble px-[15px] py-2.5 text-[14.5px] leading-[1.75]">
              {m.text}
            </div>
          ) : (
            <div className="text-[14.5px] leading-[1.75]">
              {m.text ? renderMarkdown(m.text) : <Typing />}
              <SourcesBlock sources={m.sources} />
              {m.done && m.text && (
                <div className="mt-1 flex">
                  <CopyButton text={m.text} />
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default function MessageList({ messages }: { messages: Message[] }) {
  const bottomRef = useRef<HTMLDivElement>(null)
  const lastText = messages[messages.length - 1]?.text ?? ''

  // 流式输出时跟随到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [lastText, messages.length])

  return (
    <div className="px-0 pb-4 pt-6">
      {messages.map((m) => (
        <MessageRow key={m.id} m={m} />
      ))}
      <div ref={bottomRef} />
    </div>
  )
}
