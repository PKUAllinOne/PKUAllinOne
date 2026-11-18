import { requestJson } from './http'
import type { AuthResponse, User } from '../types'

export function login(account: string, password: string): Promise<AuthResponse> {
  return requestJson<AuthResponse>('/api/auth/login', {
    method: 'POST',
    body: { account, password },
  })
}

export function register(account: string, password: string): Promise<AuthResponse> {
  return requestJson<AuthResponse>('/api/auth/register', {
    method: 'POST',
    body: { account, password },
  })
}

export function getMe(token: string): Promise<User> {
  return requestJson<User>('/api/me', { token })
}
