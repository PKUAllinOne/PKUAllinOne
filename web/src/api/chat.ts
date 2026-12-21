import type { AgentStatusEvent, Source, StreamHandlers, TokenUsage } from '../types'
import { ApiError, errorFromResponse } from './http'

export async function streamChat(
  question: string,
  sessionId: string | null,
  token: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
  requestId?: string,
  attachmentIds: string[] = [],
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
      attachments: attachmentIds,
      client_request_id: requestId ?? (crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`),
    }),
    signal,
  })
  if (!res.ok) throw await errorFromResponse(res)
  if (!res.body) throw new ApiError(200, 'stream_interrupted', '回答中断：服务未返回事件流，请重新提问。')

  const reader = res.body.getReader()
  const onAbort = () => { void reader.cancel().catch(() => undefined) }
  signal?.addEventListener('abort', onAbort, { once: true })
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let skipLF = false
  let event = 'message'
  let data: string[] = []
  let terminated = false
  const knownEvents = new Set(['status', 'thinking', 'tool_call', 'tool_result', 'token', 'sources', 'usage', 'done', 'error'])

  const dispatch = () => {
    const name = event
    const raw = data.join('\n')
    event = 'message'
    data = []
    if (!raw || !knownEvents.has(name)) return
    let payload: Record<string, unknown>
    try {
      const value: unknown = JSON.parse(raw)
      if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error()
      payload = value as Record<string, unknown>
    } catch {
      throw new ApiError(200, 'invalid_stream', '服务返回了无法解析的流式事件，请重新提问。')
    }
    if (name === 'status' && typeof payload.step === 'string') {
      handlers.onStatus({
        step: payload.step as AgentStatusEvent['step'],
        message: typeof payload.message === 'string' ? payload.message : undefined,
      })
    } else if (name === 'thinking' && typeof payload.text === 'string') {
      handlers.onThinking({ text: payload.text })
    } else if (name === 'tool_call' && typeof payload.tool_call_id === 'string') {
      handlers.onToolCall({
        tool_call_id: payload.tool_call_id,
        name: typeof payload.name === 'string' ? payload.name : 'tool',
        args: typeof payload.args === 'object' && payload.args ? (payload.args as Record<string, unknown>) : undefined,
      })
    } else if (name === 'tool_result' && typeof payload.tool_call_id === 'string') {
      handlers.onToolResult({
        tool_call_id: payload.tool_call_id,
        ok: payload.ok !== false,
        summary: typeof payload.summary === 'string' ? payload.summary : undefined,
        count: typeof payload.count === 'number' ? payload.count : undefined,
      })
    } else if (name === 'token' && typeof payload.text === 'string') {
      handlers.onToken(payload.text)
    } else if (name === 'sources' && Array.isArray(payload.items)) {
      handlers.onSources(payload.items as Source[])
    } else if (name === 'usage') {
      const usage = parseUsage(payload)
      if (usage) handlers.onUsage(usage)
    } else if (name === 'done') {
      terminated = true
      const usage = parseUsage(payload.usage)
      const done = {
        messageId: String(payload.message_id ?? ''),
        sessionId: String(payload.session_id ?? ''),
        requestId: String(payload.request_id ?? ''),
      }
      handlers.onDone(usage ? { ...done, usage } : done)
    } else if (name === 'error') {
      terminated = true
      handlers.onError(
        String(payload.message ?? '回答生成失败，请重新提问'),
        typeof payload.code === 'string' ? payload.code : undefined,
      )
    }
  }

  const consumeLines = () => {
    if (skipLF && buffer.length) {
      if (buffer.startsWith('\n')) buffer = buffer.slice(1)
      skipLF = false
    }
    let start = 0
    for (let i = 0; i < buffer.length && !terminated; i++) {
      signal?.throwIfAborted()
      const char = buffer[i]
      if (char !== '\n' && char !== '\r') continue
      const line = buffer.slice(start, i)
      // CR 本身立即结束行；若下一块以 LF 开头，只跳过这一个 LF。
      if (char === '\r') {
        if (buffer[i + 1] === '\n') i++
        else if (i === buffer.length - 1) skipLF = true
      }
      start = i + 1
      if (!line) {
        dispatch()
      } else if (!line.startsWith(':')) {
        const colon = line.indexOf(':')
        const field = colon < 0 ? line : line.slice(0, colon)
        let value = colon < 0 ? '' : line.slice(colon + 1)
        if (value.startsWith(' ')) value = value.slice(1)
        if (field === 'event') event = value
        else if (field === 'data') data.push(value)
      }
    }
    buffer = buffer.slice(start)
  }

  try {
    while (!terminated) {
      signal?.throwIfAborted()
      const { done, value } = await reader.read()
      signal?.throwIfAborted()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      consumeLines()
      if (done) break
    }
    if (!terminated) {
      throw new ApiError(200, 'stream_interrupted', '回答中断：未收到 done 或 error 结束事件，请重新提问。')
    }
  } finally {
    signal?.removeEventListener('abort', onAbort)
    try {
      await reader.cancel()
    } catch {
      // 网络已经断开时仍需释放 reader 锁。
    } finally {
      reader.releaseLock()
    }
  }
}

function parseUsage(value: unknown): TokenUsage | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const usage = value as Record<string, unknown>
  if (
    typeof usage.prompt_tokens !== 'number'
    || typeof usage.completion_tokens !== 'number'
    || typeof usage.total_tokens !== 'number'
  ) return undefined
  return {
    prompt_tokens: usage.prompt_tokens,
    completion_tokens: usage.completion_tokens,
    total_tokens: usage.total_tokens,
    estimated: usage.estimated === true,
  }
}
