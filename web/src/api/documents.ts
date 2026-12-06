import { requestJson } from './http'
import type { SourceType } from '../types'

export interface FacetItem {
  value: string
  count: number
}

export interface DocumentFacets {
  domains: FacetItem[]
  departments: FacetItem[]
  categories: FacetItem[]
}

export interface DocumentSummary {
  doc_id: string
  title: string
  department: string
  category: string
  domain: string
  source_url: string
  snippet: string
  published_at?: string | null
  updated_at?: string | null
  source_type?: SourceType
  access_required?: boolean
}

export interface DocumentDetail extends DocumentSummary {
  content: string
}

export interface DocumentList {
  items: DocumentSummary[]
  total: number
  limit: number
  offset: number
}

export interface DocumentFilters {
  domain?: string
  department?: string
  category?: string
  source_type?: 'official' | 'community'
  q?: string
  sort?: 'published' | 'updated'
  limit?: number
  offset?: number
}

function queryString(filters: DocumentFilters): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return query.toString()
}

export function listDocuments(
  token: string,
  filters: DocumentFilters,
  signal?: AbortSignal,
): Promise<DocumentList> {
  const query = queryString(filters)
  return requestJson<DocumentList>(`/api/documents${query ? `?${query}` : ''}`, { token, signal })
}

export function getDocumentFacets(token: string, signal?: AbortSignal): Promise<DocumentFacets> {
  return requestJson<DocumentFacets>('/api/documents/facets', { token, signal })
}

export function getDocument(token: string, docId: string, signal?: AbortSignal): Promise<DocumentDetail> {
  return requestJson<DocumentDetail>(`/api/documents/${encodeURIComponent(docId)}`, { token, signal })
}
