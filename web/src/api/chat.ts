import type {
  AgentStatusEvent,
  Source,
  StreamHandlers,
} from '../types'
import { errorFromResponse } from './http'

/**
 * POST /api/chat，消费契约④的 SSE 事件流：
 *   status/thinking/tool_call/tool_result 过程事件 → token → sources → done
 *   任何失败以 error 事件收尾；网络层错误由调用方兜底展示（契约④：不允许白屏）。
 */
export async function streamChat(
  question: string,
  sessionId: string | null,
  token: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      session_id: sessionId,
      message: question,
      client_request_id: crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,
    }),
    signal,
  })
  if (!res.ok || !res.body) {
    throw await errorFromResponse(res)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatch = (rawEvent: string) => {
    let event = 'message'
    let data = ''
    for (const line of rawEvent.replace(/\r/g, '').split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data += line.slice(5).trimStart()
    }
    if (!data) return
    let payload: Record<string, unknown>
    try {
      payload = JSON.parse(data) as Record<string, unknown>
    } catch {
      handlers.onError('服务返回了无法解析的流式事件')
      return
    }
    if (event === 'status' && typeof payload.step === 'string') {
      handlers.onStatus({
        step: payload.step as AgentStatusEvent['step'],
        message: typeof payload.message === 'string' ? payload.message : undefined,
      })
    } else if (event === 'thinking' && typeof payload.text === 'string') {
      handlers.onThinking({ text: payload.text })
    } else if (event === 'tool_call' && typeof payload.tool_call_id === 'string') {
      handlers.onToolCall({
        tool_call_id: payload.tool_call_id,
        name: typeof payload.name === 'string' ? payload.name : 'tool',
        args: typeof payload.args === 'object' && payload.args ? (payload.args as Record<string, unknown>) : undefined,
      })
    } else if (event === 'tool_result' && typeof payload.tool_call_id === 'string') {
      handlers.onToolResult({
        tool_call_id: payload.tool_call_id,
        ok: payload.ok !== false,
        summary: typeof payload.summary === 'string' ? payload.summary : undefined,
        count: typeof payload.count === 'number' ? payload.count : undefined,
      })
    } else if (event === 'token' && typeof payload.text === 'string') {
      handlers.onToken(payload.text)
    } else if (event === 'sources' && Array.isArray(payload.items)) {
      handlers.onSources(payload.items as Source[])
    } else if (event === 'done') {
      handlers.onDone({
        messageId: String(payload.message_id ?? ''),
        sessionId: String(payload.session_id ?? ''),
        requestId: String(payload.request_id ?? ''),
      })
    } else if (event === 'error') {
      handlers.onError(String(payload.message ?? '回答生成失败，请重试'))
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      dispatch(raw)
    }
  }
  buffer += decoder.decode()
  if (buffer.trim()) dispatch(buffer)
}
