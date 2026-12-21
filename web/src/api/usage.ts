import { requestJson } from './http'
import type { QuotaUsage, QuotaWindowUsage } from '../types'

export type QuotaWindowMap = Record<'five_hour' | 'weekly', QuotaWindowUsage | null>

export async function getQuotaUsage(token: string, signal?: AbortSignal): Promise<QuotaUsage> {
  return requestJson<QuotaUsage>('/api/me/usage', { token, signal })
}

export function quotaWindows(usage: QuotaUsage | null): QuotaWindowMap {
  if (!usage) return { five_hour: null, weekly: null }
  if (usage.five_hour || usage.weekly) {
    return {
      five_hour: usage.five_hour ?? null,
      weekly: usage.weekly ?? null,
    }
  }
  return { five_hour: null, weekly: null }
}

export function percentageUsed(window: QuotaWindowUsage | null): number | null {
  if (!window || window.limit_tokens <= 0) return null
  return Math.max(0, Math.min(100, Math.round((window.used_tokens / window.limit_tokens) * 100)))
}

export function percentageRemaining(window: QuotaWindowUsage | null): number | null {
  const used = percentageUsed(window)
  return used === null ? null : 100 - used
}
