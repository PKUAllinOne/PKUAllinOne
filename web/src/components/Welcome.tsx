import { SUGGESTIONS } from '../suggestions'
import { IconCap, IconChevron, IconShield } from './icons'

export default function Welcome({ onAsk }: { onAsk: (q: string) => void }) {
  return (
    <section className="flex min-h-full flex-col justify-center pb-8 pt-6 max-md:pb-6 max-md:pt-5">
      <div className="mx-auto w-full max-w-[780px]">
        <div className="welcome-enter flex flex-col items-center text-center">
          <div className="relative mb-5">
            <span className="absolute inset-0 translate-x-1.5 translate-y-1.5 rotate-6 rounded-[22px] border border-[#dfc8c3] bg-[#fff8f6]" />
            <div className="relative flex h-[70px] w-[70px] items-center justify-center rounded-[20px] bg-maroon text-white shadow-[0_16px_36px_rgba(94,20,20,0.24)]">
              <IconCap className="h-8 w-8" />
            </div>
          </div>
          <div className="flex items-center gap-2.5">
            <span className="h-px w-7 bg-[#d7b9b5]" />
            <span className="text-[11px] font-semibold text-maroon">北大校园知识问答</span>
            <span className="h-px w-7 bg-[#d7b9b5]" />
          </div>
          <h1 className="font-display mt-3 text-[34px] leading-[1.3] font-bold text-[#241f1e] max-md:text-[27px]">
            有问题，直接问
          </h1>
          <p className="mt-2 max-w-[540px] text-[13.5px] leading-6 text-ink-2 max-md:text-[13px]">
            从北大教务通知与课程资料目录寻找答案，每条关键结论都附可核对的原文来源。
          </p>
        </div>

        <div className="welcome-enter mt-6">
          <div className="mb-2.5 flex items-end justify-between px-0.5">
            <div>
              <span className="block text-[12px] font-semibold text-ink">从这里开始</span>
              <span className="mt-0.5 block text-[10.5px] text-ink-3">选择一个校园常见问题试试</span>
            </div>
            <span className="text-[10px] font-medium text-[#a69d99]">{SUGGESTIONS.length} 个示例</span>
          </div>

          <div className="grid grid-cols-3 gap-3 max-md:grid-cols-1 max-md:gap-2.5">
            {SUGGESTIONS.map((item, index) => (
              <button
                key={item.question}
                onClick={() => onAsk(item.question)}
                className="group relative flex min-h-[126px] flex-col overflow-hidden rounded-xl border border-[#e4dfdc] bg-white p-3.5 text-left shadow-[0_5px_18px_rgba(44,31,29,0.045)] transition-all hover:-translate-y-1 hover:border-[#d4b9b4] hover:shadow-[0_14px_30px_rgba(72,38,34,0.09)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon max-md:min-h-[96px] max-md:p-3.5"
              >
                <span className="absolute inset-x-0 top-0 h-[2px] origin-left scale-x-0 bg-maroon transition-transform group-hover:scale-x-100" />
                <span className="flex w-full items-start justify-between">
                  <span className="font-display text-[18px] leading-none text-[#d1b2ad]">{String(index + 1).padStart(2, '0')}</span>
                  <span className="flex h-6 w-6 items-center justify-center rounded-full border border-[#ede8e5] text-[#b2a8a4] transition-all group-hover:border-maroon group-hover:bg-maroon group-hover:text-white">
                    <IconChevron className="h-3 w-3" />
                  </span>
                </span>
                <span className="mt-3 text-[10px] font-semibold text-maroon max-md:mt-2.5">{item.category}</span>
                <span className="mt-1 block text-[13.5px] font-semibold leading-5 text-ink">{item.question}</span>
                <span className="mt-1.5 hidden text-[11px] leading-[17px] text-ink-3 md:block">{item.description}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="welcome-enter mt-4 flex items-center justify-center gap-3 text-[10px] text-ink-3">
          <span className="flex items-center gap-1.5">
            <IconShield className="h-3 w-3 text-[#527362]" />
            来源可核对
          </span>
          <span className="h-3 w-px bg-[#d9d3d0]" />
          <span>教务通知优先</span>
          <span className="h-3 w-px bg-[#d9d3d0]" />
          <span>无依据会拒答</span>
        </div>
      </div>
    </section>
  )
}
