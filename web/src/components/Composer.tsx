import { useEffect, useRef, useState } from 'react'
import { IconSend, IconShield, IconStop } from './icons'

interface Props {
  busy: boolean
  disabled?: boolean
  onSend: (text: string) => void
  onStop: () => void
}

export default function Composer({ busy, disabled = false, onSend, onStop }: Props) {
  const [value, setValue] = useState('')
  const taRef = useRef<HTMLTextAreaElement>(null)

  // 输入框随内容增高，最高 140px
  useEffect(() => {
    const ta = taRef.current
    if (!ta) return
    ta.style.height = 'auto'
    ta.style.height = Math.min(ta.scrollHeight, 140) + 'px'
  }, [value])

  const send = () => {
    const q = value.trim()
    if (!q || busy || disabled) return
    onSend(q)
    setValue('')
  }

  return (
    <div className="flex-shrink-0 px-6 pb-3 pt-2 max-md:px-4 max-md:pb-[max(12px,env(safe-area-inset-bottom))]">
      <div className="mx-auto max-w-[860px] rounded-[22px] border border-[#ddd9d6] bg-white p-2.5 shadow-[0_12px_40px_rgba(43,32,30,0.09)] transition-all focus-within:border-[#ccaaa5] focus-within:shadow-[0_14px_44px_rgba(82,35,32,0.12)]">
        <textarea
          ref={taRef}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          disabled={disabled}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              send()
            }
          }}
          placeholder="向北大百事通提问…"
          className="block max-h-[140px] min-h-[48px] w-full resize-none bg-transparent px-2.5 pt-2 text-[14.5px] leading-[1.7] text-ink outline-none placeholder:text-[#aaa3a0]"
        />
        <div className="mt-1 flex items-end gap-3 px-1">
          <span className="mb-1 flex items-center gap-1.5 text-[11px] text-ink-3">
            <IconShield className="h-3.5 w-3.5" />
            知识库问答
          </span>
          <span className="mb-1 ml-auto hidden text-[11px] text-ink-3 sm:block">
            <kbd className="rounded border border-line bg-[#faf8f7] px-1.5 py-0.5 text-[10px]">Enter</kbd> 发送
            <span className="px-1.5 text-[#cbc5c2]">·</span>
            <kbd className="rounded border border-line bg-[#faf8f7] px-1.5 py-0.5 text-[10px]">Shift + Enter</kbd>{' '}
            换行
          </span>
          <button
            onClick={busy ? onStop : send}
            disabled={!busy && (disabled || !value.trim())}
            title={busy ? '停止生成' : '发送问题'}
            aria-label={busy ? '停止生成' : '发送问题'}
            className={`ml-auto flex h-10 w-10 items-center justify-center rounded-full text-white transition-all focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon disabled:cursor-not-allowed disabled:bg-[#d8d4d4] ${
              busy
                ? 'bg-ink hover:bg-[#3b3f45]'
                : 'bg-maroon shadow-[0_6px_16px_rgba(140,21,21,0.2)] hover:-translate-y-0.5 hover:bg-maroon-dark'
            }`}
          >
            {busy ? (
              <IconStop className="h-4 w-4" />
            ) : (
              <IconSend className="h-4 w-4" />
            )}
          </button>
        </div>
      </div>
      <div className="pb-1 pt-2 text-center text-[11px] text-ink-3">回答仅供参考，请以原始通知和教务系统信息为准</div>
    </div>
  )
}
