import type { Source, StreamHandlers } from '../types'

/**
 * POST /api/chat，消费契约④的 SSE 事件流：
 *   token（逐段文本）→ sources（结构化来源）→ done
 *   任何失败以 error 事件收尾；网络层错误由调用方兜底展示（契约④：不允许白屏）。
 */
export async function streamChat(
  question: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: 'demo', message: question }),
    signal,
  })
  if (!res.ok || !res.body) {
    throw new Error(`HTTP ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatch = (rawEvent: string) => {
    let event = 'message'
    let data = ''
    for (const line of rawEvent.split('\n')) {
      if (line.startsWith('event: ')) event = line.slice(7).trim()
      else if (line.startsWith('data: ')) data += line.slice(6)
    }
    if (!data) return
    const payload = JSON.parse(data) as Record<string, unknown>
    if (event === 'token' && typeof payload.text === 'string') {
      handlers.onToken(payload.text)
    } else if (event === 'sources' && Array.isArray(payload.items)) {
      handlers.onSources(payload.items as Source[])
    } else if (event === 'done') {
      handlers.onDone(String(payload.message_id ?? ''))
    } else if (event === 'error') {
      handlers.onError(String(payload.message ?? '回答生成失败，请重试'))
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      dispatch(raw)
    }
  }
}
