import { SUGGESTIONS } from '../suggestions'
import { IconCap, IconChevron } from './icons'

export default function Welcome({ onAsk }: { onAsk: (q: string) => void }) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-0 pb-10 pt-5">
      <div className="mb-[22px] flex h-16 w-16 items-center justify-center rounded-[18px] bg-maroon text-white shadow-[0_10px_26px_rgba(140,21,21,0.22)]">
        <IconCap className="h-[34px] w-[34px]" />
      </div>
      <h2 className="mb-2 text-[26px] font-bold">你好，北大百事通在此</h2>
      <p className="mb-[30px] text-sm text-ink-2">答案只来自北大教务知识库，每条回答都附可核对的来源</p>
      <div className="flex w-full max-w-[620px] flex-col gap-2.5">
        {SUGGESTIONS.map((q) => (
          <button
            key={q}
            onClick={() => onAsk(q)}
            className="flex items-center gap-2.5 rounded-xl border border-line bg-white px-4 py-[13px] text-left text-sm transition-colors hover:border-maroon hover:bg-maroon-soft"
          >
            <IconChevron className="h-[15px] w-[15px] flex-shrink-0 text-maroon" />
            <span>{q}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
