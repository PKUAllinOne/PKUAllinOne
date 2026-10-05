// 契约④（contracts/openapi.yaml）的前端镜像类型。
// 前端只认识契约④，不依赖 server/ 里的任何内部结构。

export interface Source {
  title: string
  url: string
  snippet: string
}

export type Role = 'user' | 'bot'

export interface Message {
  id: string
  role: Role
  text: string
  sources: Source[]
  done: boolean
  error: boolean
}

export interface Conversation {
  id: string
  title: string
  messages: Message[]
}

// SSE 事件（event: token | sources | done | error）
export interface StreamHandlers {
  onToken: (text: string) => void
  onSources: (items: Source[]) => void
  onDone: (messageId: string) => void
  onError: (message: string) => void
}
