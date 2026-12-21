import { useEffect, useRef, useState } from 'react'
import { SourceType, sourceTypeOf, type Attachment, type Message, type Source } from '../types'
import { renderMarkdown } from '../lib/markdown'
import { retryQuestion } from '../lib/requestState'
import { IconBook, IconCap, IconCopy, IconExternal, IconImage, IconRetry, IconShield } from './icons'
import AgentTrace from './AgentTrace'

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

const SOURCE_LABELS: Record<SourceType, string> = {
  official: '官方来源',
  community: '社区讨论',
  personal: '个人来源',
  unknown: '来源性质未知',
}

function SourcesBlock({ sources, idPrefix }: { sources: Source[]; idPrefix: string }) {
  if (!sources.length) return null
  return (
    <div className="mt-5 border-t border-line pt-4">
      <div className="mb-2.5 flex items-center gap-2 text-[11px] font-semibold text-ink-3">
        <IconBook className="h-3.5 w-3.5" />
        引用来源
        <span className="rounded-full bg-[#efebe8] px-1.5 py-0.5 text-[10px] font-medium">{sources.length}</span>
      </div>
      <div className="grid gap-2">
        {sources.map((source, index) => {
          const citationId = source.citation_id || String(index + 1)
          const sourceType = sourceTypeOf(source)
          const official = sourceType === SourceType.Official
          const community = sourceType === SourceType.Community
          const personal = sourceType === SourceType.Personal
          return (
            <a
              key={`${source.url}-${citationId}`}
              id={`${idPrefix}-${citationId}`}
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group scroll-mt-24 rounded-xl border border-[#e6e1de] bg-white px-3.5 py-3 transition-all hover:border-[#d4beb9] hover:shadow-[0_7px_20px_rgba(50,35,32,0.06)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon"
            >
              <div className="flex items-start gap-2.5">
                <span className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg bg-maroon-soft text-[11px] font-bold text-maroon">
                  {citationId}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-start gap-1.5 text-[13px] font-semibold leading-5 text-maroon">
                    <span>{source.title}</span>
                    <IconExternal className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 opacity-70 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />
                  </span>
                  <span className="mt-1 flex flex-wrap items-center gap-1.5">
                    <span className="text-[10.5px] text-ink-3">{hostOf(source.url)}</span>
                    <span
                      className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[9.5px] font-medium ${
                        official ? 'bg-[#edf6f1] text-[#2f6f58]' : 'bg-[#fff3dc] text-[#8a5a13]'
                      }`}
                    >
                      {official && <IconShield className="h-2.5 w-2.5" />}
                      {SOURCE_LABELS[sourceType]}
                    </span>
                  </span>
                  {source.snippet && (
                    <span className="mt-2 block text-[12px] leading-5 text-ink-2">{source.snippet}</span>
                  )}
                  {(!official || source.access_required) && (
                    <span className="mt-2 block border-t border-[#eee9e6] pt-2 text-[10.5px] leading-4 text-ink-3">
                      {community || personal ? '个人经验，非官方依据。' : !official ? '来源性质未确认，请核对原文。' : ''}
                      {!official && source.access_required ? ' ' : ''}
                      {source.access_required ? '访问原文可能需要登录或相应权限。' : ''}
                    </span>
                  )}
                </span>
              </div>
            </a>
          )
        })}
      </div>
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
      title="复制回答"
      className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[11px] text-ink-3 transition-colors hover:bg-[#efebe8] hover:text-ink-2"
    >
      <IconCopy className="h-3.5 w-3.5" />
      {copied ? '已复制' : '复制'}
    </button>
  )
}

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function AttachmentGrid({ attachments }: { attachments: Attachment[] }) {
  if (!attachments.length) return null
  return (
    <div className="mb-2 grid max-w-[360px] grid-cols-2 gap-1.5">
      {attachments.map((attachment) => (
        <div
          key={attachment.id}
          className={`relative overflow-hidden rounded-xl border border-[#ded7d3] bg-[#f3efec] ${
            attachment.expired ? 'opacity-60' : ''
          }`}
        >
          {attachment.previewUrl && !attachment.expired ? (
            <img
              src={attachment.previewUrl}
              alt={attachment.filename ?? '对话图片'}
              className="h-[120px] w-full object-cover"
            />
          ) : (
            <div className="flex h-[92px] flex-col items-center justify-center gap-1.5 text-ink-3">
              <IconImage className="h-5 w-5" />
              <span className="text-[9px]">{attachment.expired ? '图片已过期' : '历史图片附件'}</span>
            </div>
          )}
          <div className="truncate bg-white/92 px-2 py-1 text-[8.5px] text-ink-3">
            {attachment.filename ?? '图片'} · {formatBytes(attachment.size)}
          </div>
        </div>
      ))}
    </div>
  )
}

function MessageRow({ m, onRetry }: { m: Message; onRetry?: () => void }) {
  const isUser = m.role === 'user'
  const sourcePrefix = `src-${m.id}`
  return (
    <div className={`message-enter mb-7 flex gap-3.5 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div
        className={`flex h-8 w-8 flex-shrink-0 items-center justify-center text-[12px] font-semibold shadow-sm ${
          isUser ? 'rounded-full bg-[#e5dfdb] text-[#655c58]' : 'rounded-[10px] bg-maroon text-white'
        }`}
      >
        {isUser ? '我' : <IconCap className="h-[18px] w-[18px]" />}
      </div>
      <div className={`min-w-0 ${isUser ? 'flex max-w-full justify-end' : 'max-w-[calc(100%-46px)] flex-1'}`}>
        <div className={isUser ? 'max-w-full' : ''}>
          {!isUser && (
            <div className="mb-1.5 flex items-center gap-2">
              <span className="text-[12px] font-semibold text-ink">北大百事通</span>
              {m.stopped && <span className="rounded-full bg-[#f0efed] px-2 py-0.5 text-[9.5px] text-ink-3">已停止</span>}
            </div>
          )}
          {m.error ? (
            <div className="rounded-xl border border-[#edd2ce] bg-[#fdf4f2] px-4 py-3.5">
              {m.errorCode === 'quota_exceeded' && (
                <div className="mb-1 text-[10px] font-bold text-[#a14b31]">额度已用尽</div>
              )}
              {m.errorCode === 'rate_limited' && (
                <div className="mb-1 text-[10px] font-bold text-[#9a6a20]">请求过于频繁</div>
              )}
              <div className="text-[13.5px] leading-6 text-[#9b3730]">{m.text || '回答生成失败，请重试'}</div>
              {onRetry && (
                <button
                  onClick={onRetry}
                  className="mt-2.5 inline-flex h-8 items-center gap-1.5 rounded-lg border border-[#e3c4bf] bg-white px-2.5 text-[11.5px] font-medium text-[#8c3a32] transition-colors hover:border-[#c99992] hover:bg-[#fffafa]"
                >
                  <IconRetry className="h-3.5 w-3.5" />
                  重新提问（追加新一轮）
                </button>
              )}
            </div>
          ) : isUser ? (
            <div className="max-w-[430px] rounded-2xl rounded-tr-md border border-[#e5dfdb] bg-[#f3efec] px-3 py-2.5 text-[14px] leading-7 text-ink">
              <AttachmentGrid attachments={m.attachments ?? []} />
              {m.text}
            </div>
          ) : (
            <div className="border-l border-[#e8dfdc] pl-4 text-[14.5px] leading-7 text-ink max-md:pl-3.5">
              {(m.activities.length > 0 || !m.done) && <AgentTrace activities={m.activities} done={m.done} />}
              {m.text ? renderMarkdown(m.text, sourcePrefix) : m.done ? <span>（无回答内容）</span> : m.activities.length === 0 ? <Typing /> : null}
              <SourcesBlock sources={m.sources} idPrefix={sourcePrefix} />
              {m.stopped && (
                <div className="mt-3 flex items-center gap-2 rounded-lg bg-[#f4f2f0] px-3 py-2 text-[11px] text-ink-3">
                  <span>已停止接收；重新提问会追加新一轮，不替换历史。</span>
                  {onRetry && (
                    <button onClick={onRetry} className="ml-auto font-medium text-maroon hover:underline">
                      重新提问
                    </button>
                  )}
                </div>
              )}
              {m.done && m.text && !m.stopped && (
                <div className="mt-2 flex items-center gap-2">
                  <CopyButton text={m.text} />
                  {m.usage && (
                    <span className="text-[9px] text-ink-3">
                      本轮 {m.usage.total_tokens.toLocaleString()} tokens{m.usage.estimated ? '（估算）' : ''}
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default function MessageList({
  messages,
  onRetry,
  retryDisabled = false,
}: {
  messages: Message[]
  onRetry: (messageId: string) => void
  retryDisabled?: boolean
}) {
  const bottomRef = useRef<HTMLDivElement>(null)
  const lastText = messages[messages.length - 1]?.text ?? ''
  const lastId = messages[messages.length - 1]?.id

  // 流式输出时跟随到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [lastText, lastId])

  return (
    <div className="px-0 pb-5 pt-7" aria-live="polite">
      {messages.map((message) => {
        const question = retryDisabled ? null : retryQuestion(messages, message.id)
        return (
          <MessageRow
            key={message.id}
            m={message}
            onRetry={question ? () => onRetry(message.id) : undefined}
          />
        )
      })}
      <div ref={bottomRef} />
    </div>
  )
}
