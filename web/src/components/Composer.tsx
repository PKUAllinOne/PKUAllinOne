import { useEffect, useRef, useState } from 'react'
import { IconSend } from './icons'

interface Props {
  busy: boolean
  onSend: (text: string) => void
}

export default function Composer({ busy, onSend }: Props) {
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
    if (!q || busy) return
    onSend(q)
    setValue('')
  }

  return (
    <div className="flex-shrink-0 px-6 pb-2.5 pt-1.5 max-md:px-3.5">
      <div className="mx-auto max-w-[820px] rounded-[18px] border border-[#dfe0e4] bg-white px-3.5 pb-2.5 pt-[11px] shadow-[0_2px_14px_rgba(31,35,41,0.06)] transition-shadow focus-within:border-[#c9a3a3] focus-within:shadow-[0_2px_18px_rgba(140,21,21,0.08)]">
        <textarea
          ref={taRef}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              send()
            }
          }}
          placeholder="向北大百事通提问…"
          className="block max-h-[140px] w-full resize-none bg-transparent text-[14.5px] leading-[1.6] outline-none"
        />
        <div className="mt-1.5 flex items-center">
          <span className="text-xs text-ink-3">
            <kbd className="rounded border border-line bg-[#fafafa] px-1 text-[11px] [border-bottom-width:2px]">Enter</kbd>{' '}
            发送，<kbd className="rounded border border-line bg-[#fafafa] px-1 text-[11px]">Shift</kbd>+
            <kbd className="rounded border border-line bg-[#fafafa] px-1 text-[11px]">Enter</kbd> 换行
          </span>
          <button
            onClick={send}
            disabled={busy || !value.trim()}
            title="发送"
            className="ml-auto flex h-[34px] w-[34px] items-center justify-center rounded-full bg-maroon text-white hover:bg-maroon-dark disabled:bg-[#d8d4d4]"
          >
            {busy ? (
              <span className="send-spinner h-[15px] w-[15px] rounded-full border-2 border-white/45 border-t-white" />
            ) : (
              <IconSend className="h-4 w-4" />
            )}
          </button>
        </div>
      </div>
      <div className="pb-2 pt-2 text-center text-xs text-ink-3">本助手回答仅供参考，请仔细甄别</div>
    </div>
  )
}
