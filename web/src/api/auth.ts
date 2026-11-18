import { requestJson } from './http'
import type { AuthResponse, User } from '../types'

export function login(account: string, password: string, signal?: AbortSignal): Promise<AuthResponse> {
  return requestJson<AuthResponse>('/api/auth/login', {
    method: 'POST',
    signal,
    body: { account, password },
  })
}

export function register(account: string, password: string, signal?: AbortSignal): Promise<AuthResponse> {
  return requestJson<AuthResponse>('/api/auth/register', {
    method: 'POST',
    signal,
    body: { account, password },
  })
}

export function getMe(token: string, signal?: AbortSignal): Promise<User> {
  return requestJson<User>('/api/me', { token, signal })
}
