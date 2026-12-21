import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { webcrypto } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

if (!globalThis.crypto) globalThis.crypto = webcrypto

async function loadModule(path) {
  const result = await build({
    entryPoints: [fileURLToPath(new URL(path, import.meta.url))],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'esm',
    target: 'node18',
  })
  return import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString('base64')}`)
}

const { sourceTypeOf, SourceType } = await loadModule('../src/types.ts')
const { streamChat } = await loadModule('../src/api/chat.ts')
const { isCurrentGeneration, isCurrentLoad, matchingLocalMessage, messageFromServer, retryQuestion, prependOlderMessages } = await loadModule('../src/lib/requestState.ts')
const { listMessages, listSessions, createSession } = await loadModule('../src/api/sessions.ts')
const { getMe, login, register } = await loadModule('../src/api/auth.ts')
const { listDocuments, getDocumentFacets, getDocument } = await loadModule('../src/api/documents.ts')
const { uploadAttachment } = await loadModule('../src/api/attachments.ts')
const { percentageRemaining, percentageUsed, quotaWindows } = await loadModule('../src/api/usage.ts')
const { SUGGESTIONS } = await loadModule('../src/suggestions.ts')
const encoder = new TextEncoder()

// 所有 fetch 都必须由用例打桩，漏打桩直接失败，不访问网络。
beforeEach((t) => {
  t.mock.method(globalThis, 'fetch', async () => { throw new Error('离线测试禁止网络访问') })
})

function handlers(overrides = {}) {
  const events = []
  const callbacks = Object.fromEntries([
    'onStatus', 'onThinking', 'onToolCall', 'onToolResult', 'onToken', 'onSources', 'onDone', 'onError',
    'onUsage',
  ].map((name) => [name, (value) => events.push([name, value])]))
  return { events, callbacks: { ...callbacks, ...overrides } }
}

function sse(name, payload, newline = '\n') {
  return `event: ${name}${newline}data: ${JSON.stringify(payload)}${newline}${newline}`
}

function mockStream(t, chunks, { close = true } = {}) {
  let index = 0
  let cancelled = false
  let request
  let pulls = 0
  const body = new ReadableStream({
    pull(controller) {
      pulls++
      if (index < chunks.length) {
        const chunk = chunks[index++]
        controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk)
      } else if (close) controller.close()
    },
    cancel() { cancelled = true },
  }, { highWaterMark: 0 })
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    request = { url, options }
    return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
  })
  return { body, get cancelled() { return cancelled }, get pulls() { return pulls }, get request() { return request } }
}

const message = (id, role = 'bot', extra = {}) => ({
  id, role, text: id, done: true, error: false, sources: [], activities: [], ...extra,
})

test('来源枚举：Plib community 不标官方，缺失或未知值默认未知', () => {
  assert.deepEqual(Object.values(SourceType), ['official', 'community', 'personal', 'unknown'])
  for (const [raw, expected] of [
    ['official', 'official'], ['community', 'community'], ['personal', 'personal'],
    [' COMMUNITY ', 'community'], ['treehole', 'community'], ['unknown', 'unknown'],
    [undefined, 'unknown'], [null, 'unknown'], ['', 'unknown'], ['plib', 'unknown'],
    ['not-official', 'unknown'], ['unrecognized-treehole', 'unknown'], [42, 'unknown'],
  ]) {
    assert.equal(sourceTypeOf({ title: 'Plib', url: 'https://example.invalid/plib', source_type: raw }), expected)
  }
  assert.equal(sourceTypeOf({ url: 'https://treehole.example.invalid/' }), 'unknown')
})

for (const newline of ['\n', '\r\n', '\r']) {
  test(`SSE ${JSON.stringify(newline)}：每个字节边界切块，包括 CRLF 和 UTF-8 中文`, async (t) => {
    const bytes = encoder.encode(sse('token', { text: '北大汉字' }, newline) + sse('done', { message_id: 'm' }, newline))
    for (let cut = 1; cut < bytes.length; cut++) {
      const stream = mockStream(t, [bytes.slice(0, cut), bytes.slice(cut)], { close: false })
      const { events, callbacks } = handlers()
      await streamChat('测试', 's', 'offline-token', callbacks)
      assert.deepEqual(events.map(([name]) => name), ['onToken', 'onDone'], `切块位置 ${cut}`)
      assert.equal(events[0][1], '北大汉字')
      assert.equal(events[1][1].messageId, 'm')
      assert.equal(stream.cancelled, true)
      assert.equal(stream.body.locked, false)
    }
  })
}

test('SSE 单字节多块、空块与混合 LF/CRLF/CR 的持续边界状态', async (t) => {
  const bytes = encoder.encode(sse('token', { text: '北' }, '\r\n') + sse('token', { text: '大' }, '\r') + sse('done', {}, '\n'))
  const stream = mockStream(t, [...bytes].flatMap((byte) => [new Uint8Array(), Uint8Array.of(byte)]), { close: false })
  const { events, callbacks } = handlers()
  await streamChat('测试', 's', 'offline-token', callbacks)
  assert.deepEqual(events.map(([name]) => name), ['onToken', 'onToken', 'onDone'])
  assert.equal(events[0][1] + events[1][1], '北大')
  assert.equal(stream.cancelled, true)
  assert.equal(stream.body.locked, false)
})

test('SSE 多行 data 用换行连接，不拼成另一个有效 JSON', async (t) => {
  // 若错误地直接连接，会把 1 和 2 拼成 12 并误调用 onDone。
  const stream = mockStream(t, ['event: done\ndata: {"number": 1\ndata: 2}\n\n'], { close: false })
  const { events, callbacks } = handlers()
  await assert.rejects(streamChat('测试', 's', 'offline-token', callbacks), { code: 'invalid_stream' })
  assert.deepEqual(events, [])
  assert.equal(stream.cancelled, true)
  assert.equal(stream.body.locked, false)
})

test('SSE 有效多行 data、注释、未知非 JSON 事件与 BOM', async (t) => {
  mockStream(t, ['\uFEFF: 心跳\r', '\nevent: future\r\ndata: 非 JSON\r\n\r\nevent: token\r\ndata: {\r\ndata: "text": "你好"\r\ndata: }\r\n\r\n', sse('done', {})])
  const { events, callbacks } = handlers()
  await streamChat('测试', 's', 'offline-token', callbacks)
  assert.deepEqual(events.map(([name]) => name), ['onToken', 'onDone'])
  assert.equal(events[0][1], '你好')
})

test('SSE data 只去掉一个可选空格，不 trimStart 合并非法 JSON', async (t) => {
  mockStream(t, ['event: token\ndata: {"text": "x", "number": 1\ndata:\t2}\n\n', sse('done', {})])
  await assert.rejects(streamChat('测试', 's', 'offline-token', handlers().callbacks), { code: 'invalid_stream' })
})

for (const [name, tail] of [
  ['空 EOF', ''],
  ['token 后 EOF', sse('token', { text: '部分回答' })],
  ['done 没有空行分隔', 'event: done\ndata: {}\n'],
  ['done 没有行终止', 'event: done\ndata: {}'],
  ['error 没有空行分隔', 'event: error\ndata: {"message":"失败"}\n'],
]) {
  test(`SSE ${name} 必须报明确中断，不 resolve`, async (t) => {
    const stream = mockStream(t, [tail])
    const { events, callbacks } = handlers()
    await assert.rejects(streamChat('测试', 's', 'offline-token', callbacks), (error) => {
      assert.equal(error.code, 'stream_interrupted')
      assert.match(error.message, /未收到 done 或 error/)
      return true
    })
    assert.equal(events.some(([event]) => ['onDone', 'onError'].includes(event)), false)
    assert.equal(stream.body.locked, false)
  })
}

for (const terminal of ['error', 'done']) {
  test(`SSE ${terminal} 后立即停止，同块后续事件及下一块均不消费`, async (t) => {
    const stream = mockStream(t, [
      sse(terminal, { message: '失败', message_id: 'm' }) + sse('token', { text: '不应出现' }) + 'event: token\ndata: broken\n\n',
      sse('token', { text: '下一块也不应出现' }),
    ], { close: false })
    const { events, callbacks } = handlers()
    await streamChat('测试', 's', 'offline-token', callbacks)
    assert.deepEqual(events.map(([name]) => name), [terminal === 'done' ? 'onDone' : 'onError'])
    assert.equal(stream.pulls, 1)
    assert.equal(stream.cancelled, true)
    assert.equal(stream.body.locked, false)
  })
}

test('SSE 过程事件完整转发，sources 保留 community 与访问权限', async (t) => {
  const source = { title: 'Plib', url: 'https://example.invalid/plib', source_type: 'community', access_required: true }
  mockStream(t, [[
    sse('status', { step: 'retrieving' }), sse('thinking', { text: '搜索' }),
    sse('tool_call', { tool_call_id: 't', name: 'search', args: { query: '测试' } }),
    sse('tool_result', { tool_call_id: 't', ok: true, count: 1 }),
    sse('sources', { items: [source] }), sse('done', { session_id: 's', request_id: 'r' }),
  ].join('')])
  const { events, callbacks } = handlers()
  await streamChat('测试', 's', 'offline-token', callbacks)
  assert.deepEqual(events.map(([name]) => name), ['onStatus', 'onThinking', 'onToolCall', 'onToolResult', 'onSources', 'onDone'])
  assert.deepEqual(events[4][1], [source])
  assert.deepEqual(events[5][1], { messageId: '', sessionId: 's', requestId: 'r' })
})

test('SSE error 把后端错误码传给调用方', async (t) => {
  mockStream(t, [sse('error', { code: 'quota_exceeded', message: '额度已用尽', retryable: false })])
  let received
  const { callbacks } = handlers({
    onError: (message, code) => { received = { message, code } },
  })
  await streamChat('测试', 's', 'offline-token', callbacks)
  assert.deepEqual(received, { message: '额度已用尽', code: 'quota_exceeded' })
})

test('SSE usage 事件与 done 中的 usage 都能传递计费 token', async (t) => {
  const usage = { prompt_tokens: 12, completion_tokens: 8, total_tokens: 20, estimated: false }
  mockStream(t, [
    sse('token', { text: '回答' }),
    sse('sources', { items: [] }),
    sse('usage', usage),
    sse('done', { message_id: 'm', usage }),
  ])
  const { events, callbacks } = handlers()
  await streamChat('测试', 's', 'offline-token', callbacks)
  assert.deepEqual(events.map(([name]) => name), ['onToken', 'onSources', 'onUsage', 'onDone'])
  assert.deepEqual(events[2][1], usage)
  assert.deepEqual(events[3][1].usage, usage)
})

test('SSE 调用 handler 抛错时也清理 reader', async (t) => {
  const stream = mockStream(t, [sse('token', { text: 'x' })], { close: false })
  const callbacks = handlers({ onToken: () => { throw new Error('handler 失败') } }).callbacks
  await assert.rejects(streamChat('测试', 's', 'offline-token', callbacks), /handler 失败/)
  assert.equal(stream.cancelled, true)
  assert.equal(stream.body.locked, false)
})

test('SSE abort 中止等待中的 reader，并释放锁', async (t) => {
  const controller = new AbortController()
  const stream = mockStream(t, [], { close: false })
  const { events, callbacks } = handlers()
  const pending = streamChat('测试', 's', 'offline-token', callbacks, controller.signal)
  await Promise.resolve()
  controller.abort()
  await assert.rejects(pending, { name: 'AbortError' })
  assert.deepEqual(events, [])
  assert.equal(stream.cancelled, true)
  assert.equal(stream.body.locked, false)
})

test('SSE handler 中 abort，不再发送同块其他事件', async (t) => {
  const controller = new AbortController()
  const stream = mockStream(t, [sse('token', { text: 'x' }) + sse('done', {})], { close: false })
  const { events, callbacks } = handlers({ onToken: () => controller.abort() })
  await assert.rejects(streamChat('测试', 's', 'offline-token', callbacks, controller.signal), { name: 'AbortError' })
  assert.deepEqual(events, [])
  assert.equal(stream.cancelled, true)
  assert.equal(stream.body.locked, false)
})

test('SSE 可选 requestId 原样传递，旧签名自动生成不同请求 ID', async (t) => {
  const bodies = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/chat')
    bodies.push(JSON.parse(options.body))
    return new Response(sse('done', {}))
  })
  await streamChat('相同问题', 's', 'offline-token', handlers().callbacks, undefined, 'fixed-request')
  await streamChat('相同问题', 's', 'offline-token', handlers().callbacks)
  await streamChat('相同问题', 's', 'offline-token', handlers().callbacks)
  assert.equal(bodies[0].client_request_id, 'fixed-request')
  assert.equal(bodies[0].message, '相同问题')
  assert.equal(bodies[0].session_id, 's')
  assert.ok(bodies[1].client_request_id)
  assert.notEqual(bodies[1].client_request_id, bodies[2].client_request_id)
})

test('聊天请求把附件 ID 作为 attachments 数组发送', async (t) => {
  let body
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/chat')
    body = JSON.parse(options.body)
    return new Response(sse('done', {}))
  })
  await streamChat('分析图片', 's', 'offline-token', handlers().callbacks, undefined, 'request-with-image', ['a-1'])
  assert.deepEqual(body.attachments, ['a-1'])
})

for (const [status, code, message] of [
  [413, 'attachment_too_large', '图片附件超过大小上限'],
  [415, 'unsupported_media_type', '图片附件只支持 JPEG / PNG / GIF / WebP'],
]) {
  test(`附件上传 HTTP ${status} 保留 ${code} 错误码与文案`, async (t) => {
    t.mock.method(globalThis, 'fetch', async () => Response.json({ code, message, retryable: false }, { status }))
    await assert.rejects(
      uploadAttachment('offline-token', new File(['x'], 'bad.bin', { type: 'application/octet-stream' })),
      { status, code, message },
    )
  })
}

for (const code of ['turn_running', 'request_conflict']) {
  test(`SSE HTTP 409 ${code} 原样上抛，不自动重试或伪造 done`, async (t) => {
    let calls = 0
    t.mock.method(globalThis, 'fetch', async () => {
      calls++
      return Response.json({ code, message: '请求冲突', retryable: false }, { status: 409 })
    })
    const { events, callbacks } = handlers()
    await assert.rejects(streamChat('测试', 's', 'offline-token', callbacks), { status: 409, code, retryable: false })
    assert.equal(calls, 1)
    assert.deepEqual(events, [])
  })
}

test('账号代次：退出或切换后旧成功、旧错误和旧 finally 均不得回写', async () => {
  let generation = 1
  const captured = generation
  let resolve
  const oldResponse = new Promise((done) => { resolve = done })
  const writes = []
  const pending = (async () => {
    try {
      await oldResponse
      if (isCurrentGeneration(captured, generation)) writes.push('旧会话')
      throw new Error('旧 401')
    } catch {
      if (isCurrentGeneration(captured, generation)) writes.push('退出新账号')
    } finally {
      if (isCurrentGeneration(captured, generation)) writes.push('清除新 busy')
    }
  })()
  generation++
  writes.push('新账号')
  resolve()
  await pending
  assert.deepEqual(writes, ['新账号'])
  assert.equal(isCurrentGeneration(generation, generation), true)
})

test('会话加载代次：A→B、A→B→A、同会话重载与换账号均拒绝旧响应', () => {
  const first = { account: 1, load: 1, sessionId: 'A' }
  assert.equal(isCurrentLoad(first, { ...first }), true)
  for (const current of [
    { account: 1, load: 2, sessionId: 'B' },
    { account: 1, load: 3, sessionId: 'A' },
    { account: 1, load: 2, sessionId: 'A' },
    { account: 2, load: 1, sessionId: 'A' },
    { account: 1, load: 1, sessionId: null },
  ]) assert.equal(isCurrentLoad(first, current), false)
})

test('旧会话 finally 不清除当前会话的 loading', async () => {
  const old = { account: 1, load: 1, sessionId: 'A' }
  const current = { account: 1, load: 2, sessionId: 'B' }
  let loading = current
  await Promise.resolve()
  if (isCurrentLoad(old, current)) loading = null
  assert.equal(loading, current)
})

test('服务端 running 历史不伪装完成，failed/cancelled 保留真实终态', () => {
  const server = { id: 'b', role: 'assistant', content: '', sources: [] }
  const running = messageFromServer({ ...server, status: 'running' })
  assert.equal(running.done, false)
  assert.equal(running.error, false)
  assert.equal(retryQuestion([message('u', 'user'), running], 'b'), null)
  const failed = messageFromServer({ ...server, status: 'failed' })
  assert.equal(failed.done, true)
  assert.equal(failed.error, true)
  const cancelled = messageFromServer({ ...server, status: 'cancelled' })
  assert.equal(cancelled.stopped, true)
  assert.equal(cancelled.done, true)
  assert.equal(messageFromServer({ ...server, status: 'completed' }).done, true)
})

test('同步服务器历史保持服务器内容/状态为准，保留已匹配消息的执行轨迹', () => {
  const activities = [{ id: 't', kind: 'tool', state: 'done', title: '搜索' }]
  const usage = { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, estimated: false }
  const local = message('local', 'bot', { text: '本地临时内容', error: true, activities })
  const synced = messageFromServer({ id: 'server', role: 'assistant', content: '服务器答案', status: 'completed', sources: [], usage }, local)
  assert.equal(synced.id, 'server')
  assert.equal(synced.text, '服务器答案')
  assert.equal(synced.error, false)
  assert.deepEqual(synced.usage, usage)
  assert.deepEqual(synced.activities, activities)
  assert.equal(local.error, true)
})

test('用户消息同步按附件 ID 匹配，保留本会话图片预览', () => {
  const local = message('local-user', 'user', {
    attachments: [{ id: 'att-1', mime: 'image/png', size: 10, created_at: 'x', expires_at: 'y', expired: false, previewUrl: 'blob:preview' }],
  })
  const server = {
    id: 'server-user', role: 'user', content: '看图', sources: [], status: 'completed', created_at: 'x',
    attachments: [{ id: 'att-1', mime: 'image/png', size: 10, created_at: 'x', expires_at: 'y', expired: false }],
  }
  assert.equal(matchingLocalMessage(server, [local])?.id, 'local-user')
  const synced = messageFromServer(server, local)
  assert.equal(synced.attachments[0].previewUrl, 'blob:preview')
})

test('只允许末轮已结束失败或停止后重新提问；不修改、删除旧轮', () => {
  const history = [message('u1', 'user'), message('b1', 'bot', { error: true }), message('u2', 'user'), message('b2', 'bot', { error: true })]
  const original = structuredClone(history)
  assert.equal(retryQuestion(history, 'b1'), null)
  assert.equal(retryQuestion(history, 'b2'), 'u2')
  assert.deepEqual(history, original)
  assert.equal(retryQuestion([message('u', 'user'), message('b', 'bot')], 'b'), null)
  assert.equal(retryQuestion([message('u', 'user'), message('b', 'bot', { error: true, done: false })], 'b'), null)
  assert.equal(retryQuestion([message('u', 'user'), message('b', 'bot', { stopped: true })], 'b'), 'u')
  assert.equal(retryQuestion([message('b', 'bot', { error: true })], 'b'), null)
  assert.equal(retryQuestion([message('u', 'user'), message('b', 'bot', { error: true, errorCode: 'quota_exceeded' })], 'b'), null)
})

test('历史向前分页按 ID 去重前置，不破坏末轮及原数组', () => {
  const current = [message('m3'), message('m4')]
  const older = [message('m1'), message('m2'), message('m3')]
  const snapshot = structuredClone([older, current])
  assert.deepEqual(prependOlderMessages(older, current).map((item) => item.id), ['m1', 'm2', 'm3', 'm4'])
  assert.deepEqual(prependOlderMessages([], current), current)
  assert.deepEqual([older, current], snapshot)
})

test('双额度窗口：优先五小时与周窗口，百分比取整并限制在 0–100', () => {
  const five = { limit_tokens: 1000, used_tokens: 320, remaining_tokens: 680, resets_at: '2026-12-06T15:00:00+08:00' }
  const week = { limit_tokens: 5000, used_tokens: 3900, remaining_tokens: 1100, resets_at: '2026-12-12T00:00:00+08:00' }
  assert.deepEqual(quotaWindows({ plan: 'free', five_hour: five, weekly: week }), { five_hour: five, weekly: week })
  assert.equal(percentageUsed(five), 32)
  assert.equal(percentageUsed(week), 78)
  assert.equal(percentageUsed({ ...five, used_tokens: 2000 }), 100)
  assert.equal(percentageUsed({ ...five, used_tokens: -1 }), 0)
  assert.equal(percentageUsed(null), null)
  assert.equal(percentageRemaining(five), 68)
  assert.equal(percentageRemaining(week), 22)
  assert.equal(percentageRemaining(null), null)
})

test('旧单日额度不会被伪装成五小时或周额度', () => {
  assert.deepEqual(quotaWindows({
    plan: 'free',
    daily_limit_tokens: 1000,
    used_tokens: 300,
    remaining_tokens: 700,
    resets_at: '2026-12-07T00:00:00+08:00',
  }), { five_hour: null, weekly: null })
})

test('分类浏览 API 正确编码筛选、facets 与文档详情路径', async (t) => {
  const requests = []
  t.mock.method(globalThis, 'fetch', async (url) => {
    requests.push(url)
    if (url.startsWith('/api/documents/facets')) return Response.json({ domains: [], departments: [], categories: [] })
    if (url.startsWith('/api/documents/')) return Response.json({ doc_id: 'a/b', title: '详情' })
    return Response.json({ items: [], total: 0, limit: 12, offset: 0 })
  })
  await listDocuments('offline-token', {
    domain: 'jiaowu-web', department: '教务部', category: '选课',
    source_type: 'official', q: '补退选', sort: 'published', limit: 12, offset: 24,
  })
  await getDocumentFacets('offline-token')
  await getDocument('offline-token', 'a/b')
  assert.match(requests[0], /^\/api\/documents\?/)
  assert.match(requests[0], /domain=jiaowu-web/)
  assert.match(requests[0], /q=%E8%A1%A5%E9%80%80%E9%80%89/)
  assert.match(requests[0], /offset=24/)
  assert.equal(requests[1], '/api/documents/facets')
  assert.equal(requests[2], '/api/documents/a%2Fb')
})

test('JSON 接口 signal 传递；messages 带 before/limit 与安全编码', async (t) => {
  const controller = new AbortController()
  const requests = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.signal, controller.signal)
    requests.push({ url, options })
    return Response.json({ items: [] })
  })
  await listSessions('offline-token', controller.signal)
  await createSession('offline-token', '标题', controller.signal)
  await listMessages('offline-token', 'a/b', { before: 'm&1', limit: 20, signal: controller.signal })
  await listMessages('offline-token', 's', { signal: controller.signal })
  await getMe('offline-token', controller.signal)
  await login('离线账号', 'offline-password', controller.signal)
  await register('离线账号', 'offline-password', controller.signal)
  assert.equal(requests[2].url, '/api/sessions/a%2Fb/messages?limit=20&before=m%261')
  assert.equal(requests[3].url, '/api/sessions/s/messages?limit=50')
  assert.equal(requests[1].options.method, 'POST')
  assert.deepEqual(JSON.parse(requests[1].options.body), { title: '标题' })
})

test('JSON 请求 abort 实际透传并拒绝，不返回伪造成功结果', async (t) => {
  const controller = new AbortController()
  t.mock.method(globalThis, 'fetch', (url, options) => new Promise((resolve, reject) => {
    assert.equal(options.signal, controller.signal)
    options.signal.addEventListener('abort', () => reject(options.signal.reason), { once: true })
  }))
  const pending = listMessages('offline-token', 's', { signal: controller.signal })
  controller.abort()
  await assert.rejects(pending, { name: 'AbortError' })
})

test('首页示例覆盖教务与课程两域且无内部点名表述', () => {
  assert.equal(SUGGESTIONS.length, 6)
  const questions = SUGGESTIONS.map((item) => item.question)
  assert.equal(new Set(questions).size, questions.length)
  for (const item of SUGGESTIONS) {
    assert.ok(item.category.trim() && item.question.trim() && item.description.trim())
    assert.doesNotMatch(item.question, /Plib|样本|收录|修订|选课办法|学生手册|课程号|00\d{6}/)
  }
})
