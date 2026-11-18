import type { AgentActivity, AgentToolCallEvent } from '../types'
import { IconBook, IconChevron, IconSearch, IconShield } from './icons'

const TOOL_TITLES: Record<string, string> = {
  search: '搜索知识库',
  query_table: '查询结构化资料',
  search_experience: '检索社区经验',
}

export function toolActivityTitle(tool: AgentToolCallEvent, running: boolean): string {
  const target = TOOL_TITLES[tool.name] ?? `调用 ${tool.name}`
  if (!running) return target.replace(/^搜索/, '已完成搜索').replace(/^查询/, '已完成查询').replace(/^检索/, '已完成检索')
  return `正在${target}`
}

function ActivityIcon({ activity }: { activity: AgentActivity }) {
  if (activity.kind === 'tool') return <IconBook className="h-3.5 w-3.5" />
  if (activity.kind === 'status') return <IconSearch className="h-3.5 w-3.5" />
  return <IconShield className="h-3.5 w-3.5" />
}

export default function AgentTrace({
  activities,
  done,
}: {
  activities: AgentActivity[]
  done: boolean
}) {
  const running = [...activities].reverse().find((item) => item.state === 'running')
  const latest = activities[activities.length - 1]
  const title = running?.title ?? (done ? `Agent 已完成 ${activities.length} 个步骤` : 'Agent 正在处理')

  return (
    <details className="agent-trace group mb-4" open={!done}>
      <summary className="flex cursor-pointer list-none items-center gap-2.5 rounded-xl border border-[#e7e0dd] bg-white/75 px-3 py-2.5 text-[11.5px] transition-colors hover:border-[#d8c5c1]">
        <span className={`relative flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-full ${running ? 'bg-maroon text-white' : 'bg-[#e8f1ed] text-[#2e6b58]'}`}>
          {running && <span className="absolute inset-0 animate-ping rounded-full bg-maroon/20" />}
          <span className="relative">
            <ActivityIcon activity={running ?? latest ?? { kind: 'status' } as AgentActivity} />
          </span>
        </span>
        <span className="min-w-0 flex-1 truncate font-medium text-ink-2">{title}</span>
        <span className="rounded-full border border-[#ded6d2] bg-[#faf8f6] px-2 py-0.5 text-[9px] font-semibold text-ink-3">ReAct</span>
        <IconChevron className="h-3.5 w-3.5 text-ink-3 transition-transform group-open:rotate-90" />
      </summary>
      <div className="agent-timeline mt-2 space-y-0.5 pl-2">
        {activities.map((activity, index) => (
          <div key={activity.id} className="relative flex gap-2.5 pb-2.5 pl-4 last:pb-0">
            {index < activities.length - 1 && <span className="absolute bottom-0 left-[5px] top-3 w-px bg-[#e4ddd9]" />}
            <span
              className={`absolute left-0 top-2 h-[7px] w-[7px] rounded-full ${
                activity.state === 'running'
                  ? 'bg-maroon ring-4 ring-maroon/10'
                  : activity.state === 'error'
                    ? 'bg-[#b94a40]'
                    : 'bg-[#5f8b78]'
              }`}
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="text-[11.5px] font-medium text-ink">{activity.title}</span>
                {typeof activity.count === 'number' && (
                  <span className="rounded bg-[#edf5f1] px-1.5 py-0.5 text-[9px] text-[#2e6b58]">{activity.count} 条</span>
                )}
                {activity.state === 'running' && <span className="typing-pulse text-[9px] text-maroon">处理中</span>}
              </div>
              {activity.detail && (
                <p className="mt-0.5 line-clamp-3 text-[10.5px] leading-[1.55] text-ink-3">{activity.detail}</p>
              )}
            </div>
          </div>
        ))}
      </div>
    </details>
  )
}
