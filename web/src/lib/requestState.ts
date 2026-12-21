import type { Message, ServerMessage } from '../types'

export function messageFromServer(message: ServerMessage, local?: Message): Message {
  return {
    id: message.id,
    role: message.role === 'assistant' ? 'bot' : 'user',
    text: message.content,
    sources: message.sources ?? [],
    attachments: (message.attachments ?? []).map((attachment) => ({
      ...attachment,
      previewUrl: local?.attachments?.find((item) => item.id === attachment.id)?.previewUrl,
    })),
    usage: message.usage,
    activities: local?.activities ?? [],
    done: message.status !== 'running',
    error: message.status === 'failed',
    stopped: message.status === 'cancelled',
  }
}

export function isCurrentGeneration(captured: number, current: number): boolean {
  return captured === current
}

export interface LoadGeneration {
  account: number
  load: number
  sessionId: string | null
}

export function isCurrentLoad(captured: LoadGeneration, current: LoadGeneration): boolean {
  return isCurrentGeneration(captured.account, current.account)
    && captured.load === current.load
    && captured.sessionId === current.sessionId
}

export function retryQuestion(messages: Message[], messageId: string): string | null {
  const last = messages.at(-1)
  const user = messages.at(-2)
  return last?.id === messageId && last.role === 'bot' && last.done
    && last.errorCode !== 'quota_exceeded'
    && (last.error || last.stopped) && user?.role === 'user'
    ? user.text : null
}

export function matchingLocalMessage(server: ServerMessage, messages: Message[]): Message | undefined {
  return messages.find((local) => {
    if (local.id === server.id || local.serverId === server.id) return true
    if (server.role !== 'user' || local.role !== 'user') return false
    const serverIds = server.attachments?.map((attachment) => attachment.id) ?? []
    return serverIds.length > 0 && serverIds.every((id) =>
      local.attachments?.some((attachment) => attachment.id === id),
    )
  })
}

export function prependOlderMessages(older: Message[], current: Message[]): Message[] {
  const ids = new Set(current.map((message) => message.id))
  return [...older.filter((message) => !ids.has(message.id)), ...current]
}
