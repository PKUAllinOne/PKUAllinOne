export class ApiError extends Error {
  status: number
  code: string
  retryable: boolean
  requestId?: string

  constructor(status: number, code = 'request_failed', message = '请求失败，请稍后重试', retryable = true, requestId?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.retryable = retryable
    this.requestId = requestId
  }
}

export async function errorFromResponse(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as {
      code?: string
      message?: string
      retryable?: boolean
      request_id?: string
    }
    return new ApiError(
      response.status,
      body.code,
      body.message || `请求失败（HTTP ${response.status}）`,
      body.retryable ?? response.status >= 500,
      body.request_id,
    )
  } catch {
    return new ApiError(response.status, 'request_failed', `请求失败（HTTP ${response.status}）`)
  }
}

export async function requestJson<T>(
  path: string,
  options: {
    method?: string
    body?: unknown
    token?: string | null
    signal?: AbortSignal
  } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.token) headers.Authorization = `Bearer ${options.token}`
  const response = await fetch(path, {
    method: options.method ?? 'GET',
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  })
  if (!response.ok) throw await errorFromResponse(response)
  return (await response.json()) as T
}
