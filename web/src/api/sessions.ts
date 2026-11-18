import { requestJson } from './http'
import type { ServerMessage, SessionSummary } from '../types'

export const MESSAGE_PAGE_SIZE = 50

export async function listSessions(token: string, signal?: AbortSignal): Promise<SessionSummary[]> {
  const result = await requestJson<{ items: SessionSummary[] }>('/api/sessions', { token, signal })
  return result.items
}

export async function createSession(token: string, title: string, signal?: AbortSignal): Promise<SessionSummary> {
  return requestJson<SessionSummary>('/api/sessions', {
    method: 'POST',
    token,
    signal,
    body: { title },
  })
}

export async function listMessages(
  token: string,
  sessionId: string,
  options: { before?: string; limit?: number; signal?: AbortSignal } = {},
): Promise<ServerMessage[]> {
  const query = new URLSearchParams({ limit: String(options.limit ?? MESSAGE_PAGE_SIZE) })
  if (options.before) query.set('before', options.before)
  const result = await requestJson<{ items: ServerMessage[] }>(
    `/api/sessions/${encodeURIComponent(sessionId)}/messages?${query}`,
    { token, signal: options.signal },
  )
  return result.items
}
