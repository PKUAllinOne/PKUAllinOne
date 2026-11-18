import { requestJson } from './http'
import type { ServerMessage, SessionSummary } from '../types'

export async function listSessions(token: string): Promise<SessionSummary[]> {
  const result = await requestJson<{ items: SessionSummary[] }>('/api/sessions', { token })
  return result.items
}

export async function createSession(token: string, title: string): Promise<SessionSummary> {
  return requestJson<SessionSummary>('/api/sessions', {
    method: 'POST',
    token,
    body: { title },
  })
}

export async function listMessages(token: string, sessionId: string): Promise<ServerMessage[]> {
  const result = await requestJson<{ items: ServerMessage[] }>(
    `/api/sessions/${encodeURIComponent(sessionId)}/messages`,
    { token },
  )
  return result.items
}
