import { percentageRemaining, percentageUsed, quotaWindows } from '../api/usage'
import type { QuotaUsage, QuotaWindowUsage } from '../types'
import { IconCalendar, IconClock } from './icons'

function resetLabel(value?: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return `${date.getMonth() + 1}/${date.getDate()} ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')} 重置`
}

function toneForRemaining(percent: number): string {
  if (percent <= 10) return 'bg-[#b54338]'
  if (percent <= 30) return 'bg-[#b47d26]'
  return 'bg-[#2f7d61]'
}

function QuotaRow({
  label,
  window,
  icon,
}: {
  label: string
  window: QuotaWindowUsage | null
  icon: React.ReactNode
}) {
  const remaining = percentageRemaining(window)
  const used = percentageUsed(window)
  return (
    <div>
      <div className="flex items-center gap-2">
        <span className="text-ink-3">{icon}</span>
        <span className="text-[10.5px] font-medium text-ink-2">{label}</span>
        <span className="ml-auto text-[11px] font-bold text-ink">
          {remaining === null ? '--%' : `剩余 ${remaining}%`}
        </span>
      </div>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[#e6e0dc]">
        <div
          className={`h-full rounded-full transition-[width] duration-500 ${remaining === null ? 'bg-[#cfc7c3]' : toneForRemaining(remaining)}`}
          style={{ width: `${remaining ?? 0}%` }}
        />
      </div>
      <div className="mt-1 flex items-center justify-between text-[8.5px] text-ink-3">
        <span>
          {window
            ? `已用 ${window.used_tokens.toLocaleString()} / ${window.limit_tokens.toLocaleString()} tokens（${used}%）`
            : '等待额度数据'}
        </span>
        <span>{resetLabel(window?.resets_at)}</span>
      </div>
    </div>
  )
}

export default function QuotaMeter({
  usage,
  loading,
  error,
}: {
  usage: QuotaUsage | null
  loading: boolean
  error?: string
}) {
  const windows = quotaWindows(usage)
  const legacyOnly = !!usage && !windows.five_hour && !windows.weekly && usage.daily_limit_tokens !== undefined

  return (
    <div className="mx-3 mb-3 rounded-xl border border-[#e4ddd8] bg-white/75 p-3">
      <div className="mb-2.5 flex items-center">
        <span className="text-[10px] font-semibold text-ink-2">用量额度</span>
        <span className="ml-auto rounded-full bg-[#f0ece9] px-1.5 py-0.5 text-[8.5px] font-semibold uppercase text-ink-3">
          {usage?.plan ?? 'free'}
        </span>
      </div>
      <div className="space-y-3">
        <QuotaRow label="5 小时限额" window={windows.five_hour} icon={<IconClock className="h-3.5 w-3.5" />} />
        <QuotaRow label="周限额" window={windows.weekly} icon={<IconCalendar className="h-3.5 w-3.5" />} />
      </div>
      {(loading || error || legacyOnly) && (
        <p className={`mt-2.5 text-[8.5px] leading-4 ${error ? 'text-[#a1453d]' : 'text-ink-3'}`}>
          {loading
            ? '正在同步额度…'
            : error
              ? error
              : '后端当前仅提供单日额度，双窗口额度上线后会自动切换。'}
        </p>
      )}
    </div>
  )
}
