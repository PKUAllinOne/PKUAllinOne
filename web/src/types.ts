// 契约④（contracts/openapi.yaml）的前端镜像类型。
// 前端只认识契约④，不依赖 server/ 里的任何内部结构。

export const SourceType = {
  Official: 'official',
  Community: 'community',
  Personal: 'personal',
  Unknown: 'unknown',
} as const

export type SourceType = (typeof SourceType)[keyof typeof SourceType]

export function sourceTypeOf(source: Source): SourceType {
  const value = source.source_type
  switch (typeof value === 'string' ? value.trim().toLowerCase() : '') {
    case 'official': return SourceType.Official
    case 'community':
    case 'treehole': return SourceType.Community
    case 'personal': return SourceType.Personal
    default: return SourceType.Unknown
  }
}

export interface Source {
  citation_id?: string
  title: string
  url: string
  snippet: string
  source_type?: SourceType
  access_required?: boolean
}

export interface User {
  id: string
  account: string
}

export interface AuthResponse {
  access_token: string
  token_type: 'bearer'
  user: User
}

export interface SessionSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ServerMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: Source[]
  attachments?: Attachment[]
  usage?: TokenUsage
  status: 'completed' | 'failed' | 'cancelled' | 'running'
  created_at: string
}

export interface Attachment {
  id: string
  filename?: string
  mime: 'image/jpeg' | 'image/png' | 'image/gif' | 'image/webp'
  size: number
  created_at: string
  expires_at: string
  expired: boolean
  previewUrl?: string
  uploading?: boolean
  localError?: string
  localErrorCode?: string
}

export interface TokenUsage {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  estimated: boolean
}

export type QuotaWindowKey = 'five_hour' | 'weekly'

export interface QuotaWindowUsage {
  limit_tokens: number
  used_tokens: number
  remaining_tokens: number
  resets_at: string
}

export interface QuotaUsage {
  plan: 'free' | string
  five_hour?: QuotaWindowUsage
  weekly?: QuotaWindowUsage
  daily_limit_tokens?: number
  used_tokens?: number
  remaining_tokens?: number
  resets_at?: string
}

export type Role = 'user' | 'bot'

export interface Message {
  id: string
  serverId?: string
  role: Role
  text: string
  sources: Source[]
  attachments?: Attachment[]
  usage?: TokenUsage
  activities: AgentActivity[]
  done: boolean
  error: boolean
  errorCode?: string
  stopped?: boolean
}

export interface Conversation {
  id: string
  title: string
  messages: Message[]
  loaded?: boolean
  hasOlder?: boolean
  oldestMessageId?: string
  updatedAt?: string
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
  usage?: TokenUsage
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
  onUsage: (usage: TokenUsage) => void
  onDone: (event: DoneEvent) => void
  onError: (message: string, code?: string) => void
}
