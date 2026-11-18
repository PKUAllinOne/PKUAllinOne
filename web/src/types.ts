// 契约④（contracts/openapi.yaml）的前端镜像类型。
// 前端只认识契约④，不依赖 server/ 里的任何内部结构。

export interface Source {
  citation_id?: string
  title: string
  url: string
  snippet: string
  source_type?: string
  access_required?: boolean
}

export type Role = 'user' | 'bot'

export interface Message {
  id: string
  role: Role
  text: string
  sources: Source[]
  activities: AgentActivity[]
  done: boolean
  error: boolean
  stopped?: boolean
}

export interface Conversation {
  id: string
  title: string
  messages: Message[]
}

export type AgentStep = 'thinking' | 'retrieving' | 'reranking' | 'querying' | 'generating'

export interface AgentStatusEvent {
  step: AgentStep
  message?: string
}

export interface AgentThinkingEvent {
  text: string
}

export interface AgentToolCallEvent {
  tool_call_id: string
  name: string
  args?: Record<string, unknown>
}

export interface AgentToolResultEvent {
  tool_call_id: string
  ok: boolean
  summary?: string
  count?: number
}

export interface DoneEvent {
  messageId: string
  sessionId: string
  requestId: string
}

export interface AgentActivity {
  id: string
  kind: 'status' | 'thinking' | 'tool'
  title: string
  detail?: string
  state: 'running' | 'done' | 'error'
  toolName?: string
  count?: number
}

// SSE 事件（event: status | thinking | tool_call | tool_result | token | sources | done | error）
export interface StreamHandlers {
  onStatus: (event: AgentStatusEvent) => void
  onThinking: (event: AgentThinkingEvent) => void
  onToolCall: (event: AgentToolCallEvent) => void
  onToolResult: (event: AgentToolResultEvent) => void
  onToken: (text: string) => void
  onSources: (items: Source[]) => void
  onDone: (event: DoneEvent) => void
  onError: (message: string) => void
}
