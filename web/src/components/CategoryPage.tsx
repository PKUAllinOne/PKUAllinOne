import { useEffect, useMemo, useState } from 'react'
import {
  getDocument,
  getDocumentFacets,
  listDocuments,
  type DocumentDetail,
  type DocumentFacets,
  type DocumentFilters,
  type DocumentSummary,
  type FacetItem,
} from '../api/documents'
import { ApiError } from '../api/http'
import { SourceType, sourceTypeOf } from '../types'
import {
  IconArrowLeft,
  IconBook,
  IconExternal,
  IconMenu,
  IconSearch,
  IconX,
} from './icons'

const PAGE_SIZE = 12

function facetLabel(value: string): string {
  const labels: Record<string, string> = {
    'jiaowu-web': '教务信息',
    course: '课程信息',
    treehole: '社区经验',
    official: '官方资料',
    community: '社区讨论',
  }
  return labels[value] ?? value
}

function formatDate(value?: string | null): string {
  if (!value) return '时间未标注'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '时间未标注'
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function FacetGroup({
  title,
  items,
  selected,
  onSelect,
}: {
  title: string
  items: FacetItem[]
  selected?: string
  onSelect: (value?: string) => void
}) {
  if (!items.length) return null
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between px-1">
        <span className="text-[10px] font-semibold text-ink-3">{title}</span>
        {selected && (
          <button onClick={() => onSelect(undefined)} className="text-[9px] text-maroon hover:underline">
            清除
          </button>
        )}
      </div>
      <div className="space-y-0.5">
        <button
          onClick={() => onSelect(undefined)}
          className={`flex w-full items-center rounded-lg px-2.5 py-1.5 text-left text-[11px] transition-colors ${
            !selected ? 'bg-maroon-soft font-semibold text-maroon' : 'text-ink-2 hover:bg-white'
          }`}
        >
          全部
        </button>
        {items.map((item) => (
          <button
            key={item.value}
            onClick={() => onSelect(item.value)}
            className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[11px] transition-colors ${
              selected === item.value ? 'bg-maroon-soft font-semibold text-maroon' : 'text-ink-2 hover:bg-white'
            }`}
          >
            <span className="min-w-0 flex-1 truncate">{facetLabel(item.value)}</span>
            <span className="text-[9px] text-ink-3">{item.count}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

function DocumentCard({ document, onOpen }: { document: DocumentSummary; onOpen: () => void }) {
  const sourceType = sourceTypeOf({
    title: document.title,
    url: document.source_url,
    snippet: document.snippet,
    source_type: document.source_type,
  })
  const official = sourceType === SourceType.Official
  const community = sourceType === SourceType.Community
  return (
    <button
      onClick={onOpen}
      data-document-id={document.doc_id}
      className="group flex min-h-[210px] flex-col rounded-xl border border-[#e4dfdc] bg-white p-4 text-left shadow-[0_3px_14px_rgba(43,32,30,0.035)] transition-all hover:-translate-y-0.5 hover:border-[#d2b9b4] hover:shadow-[0_10px_26px_rgba(43,32,30,0.075)]"
    >
      <div className="flex items-center gap-2">
        <span
          className={`rounded-md px-2 py-1 text-[9px] font-semibold ${
            official ? 'bg-[#edf6f1] text-[#2f6f58]' : community ? 'bg-[#fff3dc] text-[#8a5a13]' : 'bg-[#f1ece8] text-ink-3'
          }`}
        >
          {official ? '官方资料' : community ? '社区讨论' : '来源待确认'}
        </span>
        <span className="truncate text-[9px] text-ink-3">{facetLabel(document.domain)}</span>
        <IconExternal className="ml-auto h-3.5 w-3.5 text-[#b7ada8] transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-maroon" />
      </div>
      <h3 className="mt-3 line-clamp-2 text-[14.5px] font-semibold leading-6 text-ink">{document.title}</h3>
      <p className="mt-2 line-clamp-3 flex-1 text-[11px] leading-5 text-ink-2">{document.snippet || '暂无摘要，打开详情查看原文。'}</p>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-[#efebe8] pt-2.5 text-[9px] text-ink-3">
        <span>{document.department || '部门未标注'}</span>
        <span>{document.category || '未分类'}</span>
        <span className="ml-auto">{formatDate(document.published_at)}</span>
      </div>
    </button>
  )
}

function DetailPanel({ detail, onClose }: { detail: DocumentDetail; onClose: () => void }) {
  const sourceType = sourceTypeOf({
    title: detail.title,
    url: detail.source_url,
    snippet: detail.snippet,
    source_type: detail.source_type,
  })
  const official = sourceType === SourceType.Official
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#171313]/35 backdrop-blur-[2px]" onClick={onClose}>
      <article
        className="nice-scroll h-full w-full max-w-[720px] overflow-y-auto bg-[#fffdfc] shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-center border-b border-line bg-[#fffdfc]/95 px-6 py-4 backdrop-blur">
          <span
            className={`rounded-md px-2 py-1 text-[9.5px] font-semibold ${
              official ? 'bg-[#edf6f1] text-[#2f6f58]' : 'bg-[#fff3dc] text-[#8a5a13]'
            }`}
          >
            {official ? '官方资料' : '非官方资料'}
          </span>
          <button onClick={onClose} title="关闭详情" className="ml-auto flex h-9 w-9 items-center justify-center rounded-lg text-ink-3 hover:bg-[#f2eeeb] hover:text-ink">
            <IconX className="h-4 w-4" />
          </button>
        </div>
        <div className="px-7 pb-12 pt-7 max-md:px-5">
          <h2 className="font-display text-[26px] font-bold leading-[1.4] text-ink">{detail.title}</h2>
          <div className="mt-3 flex flex-wrap gap-2 text-[10px] text-ink-3">
            <span>{detail.department || '部门未标注'}</span>
            <span>·</span>
            <span>{detail.category || '未分类'}</span>
            <span>·</span>
            <span>{formatDate(detail.published_at)}</span>
          </div>
          {(detail.access_required || !official) && (
            <div className="mt-5 rounded-xl border border-[#eadcc8] bg-[#fff8ec] px-4 py-3 text-[11px] leading-5 text-[#7c5a20]">
              {!official ? '该资料属于社区或未确认来源，仅作为经验参考。' : '访问原文可能需要校园登录或其他权限。'}
            </div>
          )}
          <div className="mt-7 whitespace-pre-wrap text-[13.5px] leading-8 text-ink">{detail.content}</div>
          <a
            href={detail.source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-8 inline-flex h-10 items-center gap-2 rounded-lg bg-maroon px-4 text-[11.5px] font-semibold text-white hover:bg-maroon-dark"
          >
            打开原始来源
            <IconExternal className="h-3.5 w-3.5" />
          </a>
        </div>
      </article>
    </div>
  )
}

export default function CategoryPage({
  token,
  onBack,
  onMenu,
  onUnauthorized,
}: {
  token: string
  onBack: () => void
  onMenu: () => void
  onUnauthorized: () => void
}) {
  const [facets, setFacets] = useState<DocumentFacets | null>(null)
  const [items, setItems] = useState<DocumentSummary[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [detail, setDetail] = useState<DocumentDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState<DocumentFilters>({
    sort: 'published',
    limit: PAGE_SIZE,
    offset: 0,
  })

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search.trim())
      setFilters((current) => ({ ...current, q: search.trim() || undefined, offset: 0 }))
    }, 320)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    const controller = new AbortController()
    void getDocumentFacets(token, controller.signal)
      .then(setFacets)
      .catch((reason) => {
        if (controller.signal.aborted) return
        if (reason instanceof ApiError && reason.status === 401) onUnauthorized()
        else if (!(reason instanceof ApiError && reason.status === 404)) {
          setError(reason instanceof ApiError ? reason.message : '分类维度加载失败')
        }
      })
    return () => controller.abort()
  }, [token])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    void listDocuments(token, filters, controller.signal)
      .then((result) => {
        setItems(result.items)
        setTotal(result.total)
      })
      .catch((reason) => {
        if (controller.signal.aborted) return
        if (reason instanceof ApiError && reason.status === 401) onUnauthorized()
        else if (reason instanceof ApiError && reason.status === 404) {
          setItems([])
          setTotal(0)
          setError('分类浏览接口尚未上线，当前页面已按最新契约完成。')
        } else {
          setError(reason instanceof ApiError ? reason.message : '知识库文档加载失败')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [token, filters])

  const activeFilters = useMemo(
    () => [filters.domain, filters.department, filters.category, filters.source_type, query].filter(Boolean).length,
    [filters, query],
  )

  const setFilter = (patch: Partial<DocumentFilters>) => {
    setFilters((current) => ({ ...current, ...patch, offset: 0 }))
  }

  const openDocument = async (docId: string) => {
    setDetailLoading(true)
    setError('')
    try {
      setDetail(await getDocument(token, docId))
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) onUnauthorized()
      else setError(reason instanceof ApiError ? reason.message : '文档详情加载失败')
    } finally {
      setDetailLoading(false)
    }
  }

  return (
    <section className="absolute inset-0 z-10 flex flex-col overflow-hidden bg-[#fbfaf9]">
      <header className="flex h-16 flex-shrink-0 items-center gap-3 border-b border-line bg-white/92 px-4 backdrop-blur md:px-6">
        <button onClick={onMenu} title="展开侧栏" className="flex h-9 w-9 items-center justify-center rounded-lg text-ink-2 hover:bg-[#f3efed] md:hidden">
          <IconMenu className="h-[18px] w-[18px]" />
        </button>
        <button data-action="back-chat" onClick={onBack} className="flex h-9 items-center gap-1.5 rounded-lg px-2 text-[11.5px] font-medium text-ink-2 hover:bg-[#f3efed] hover:text-maroon">
          <IconArrowLeft className="h-4 w-4" />
          返回问答
        </button>
        <span className="h-4 w-px bg-line" />
        <span className="text-[12.5px] font-semibold text-ink">分类浏览</span>
        <span className="ml-auto rounded-full border border-[#eadfdd] bg-[#fbf7f6] px-3 py-1.5 text-[10px] text-ink-2">
          {total} 份公开资料
        </span>
      </header>

      <div className="nice-scroll flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[1180px] px-6 pb-12 pt-8 max-md:px-4">
          <div className="flex flex-col items-start justify-between gap-3 md:flex-row md:items-end">
            <div>
              <span className="text-[10px] font-semibold text-maroon">PKU KNOWLEDGE LIBRARY</span>
              <h1 className="font-display mt-2 text-[29px] font-bold text-ink max-md:text-[25px]">从知识库出发，按主题查找</h1>
              <p className="mt-2 text-[12px] leading-5 text-ink-2">浏览教务通知、课程资料和社区经验。官方依据与非官方内容会明确区分。</p>
            </div>
            <div className="flex w-full max-w-[430px] items-center gap-2 rounded-xl border border-[#ddd7d2] bg-white px-3.5 shadow-sm focus-within:border-[#cba5a0] focus-within:ring-4 focus-within:ring-maroon/5">
              <IconSearch className="h-4 w-4 flex-shrink-0 text-ink-3" />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="搜索标题关键词"
                className="h-11 min-w-0 flex-1 bg-transparent text-[12px] text-ink outline-none placeholder:text-[#aaa29e]"
              />
              {query && <button onClick={() => setSearch('')} title="清除搜索" className="text-ink-3 hover:text-maroon"><IconX className="h-3.5 w-3.5" /></button>}
            </div>
          </div>

          <div className="mt-7 flex gap-2 overflow-x-auto pb-2 lg:hidden">
            {facets?.domains.map((facet) => (
              <button
                key={facet.value}
                onClick={() => setFilter({ domain: filters.domain === facet.value ? undefined : facet.value })}
                className={`whitespace-nowrap rounded-full border px-3 py-1.5 text-[10.5px] ${
                  filters.domain === facet.value ? 'border-maroon bg-maroon text-white' : 'border-line bg-white text-ink-2'
                }`}
              >
                {facetLabel(facet.value)} · {facet.count}
              </button>
            ))}
          </div>

          <div className="mt-4 grid gap-6 lg:grid-cols-[210px_minmax(0,1fr)]">
            <aside className="hidden lg:block">
              <div className="sticky top-5 rounded-xl border border-[#e4ddd9] bg-[#f7f3f0] p-3.5">
                <div className="mb-3 flex items-center gap-2">
                  <IconBook className="h-4 w-4 text-maroon" />
                  <span className="text-[11px] font-semibold text-ink">筛选资料</span>
                  {activeFilters > 0 && <span className="ml-auto rounded-full bg-maroon-soft px-1.5 text-[9px] text-maroon">{activeFilters}</span>}
                </div>
                <div className="space-y-4">
                  <FacetGroup title="信息域" items={facets?.domains ?? []} selected={filters.domain} onSelect={(value) => setFilter({ domain: value })} />
                  <FacetGroup title="发布部门" items={facets?.departments ?? []} selected={filters.department} onSelect={(value) => setFilter({ department: value })} />
                  <FacetGroup title="内容分类" items={facets?.categories ?? []} selected={filters.category} onSelect={(value) => setFilter({ category: value })} />
                </div>
              </div>
            </aside>

            <div>
              <div className="mb-4 flex flex-wrap items-center gap-2">
                {([
                  [undefined, '全部来源'],
                  ['official', '官方资料'],
                  ['community', '社区经验'],
                ] as const).map(([value, label]) => (
                  <button
                    key={label}
                    onClick={() => setFilter({ source_type: value })}
                    className={`rounded-lg px-3 py-1.5 text-[10.5px] transition-colors ${
                      filters.source_type === value ? 'bg-[#292322] text-white' : 'bg-[#f0ece9] text-ink-2 hover:bg-white'
                    }`}
                  >
                    {label}
                  </button>
                ))}
                <select
                  value={filters.sort ?? 'published'}
                  onChange={(event) => setFilter({ sort: event.target.value as 'published' | 'updated' })}
                  className="ml-auto h-8 rounded-lg border border-line bg-white px-2 text-[10.5px] text-ink-2 outline-none"
                >
                  <option value="published">按发布时间</option>
                  <option value="updated">按更新时间</option>
                </select>
              </div>

              {error && (
                <div className="mb-4 rounded-xl border border-[#eadcc8] bg-[#fff8ec] px-4 py-3 text-[11px] leading-5 text-[#7c5a20]">{error}</div>
              )}
              {loading ? (
                <div className="grid gap-3 md:grid-cols-2">
                  {Array.from({ length: 4 }).map((_, index) => <div key={index} className="h-[210px] animate-pulse rounded-xl bg-[#eee9e5]" />)}
                </div>
              ) : items.length ? (
                <>
                  <div className="grid gap-3 md:grid-cols-2">
                    {items.map((document) => <DocumentCard key={document.doc_id} document={document} onOpen={() => void openDocument(document.doc_id)} />)}
                  </div>
                  <div className="mt-5 flex items-center justify-center gap-3 text-[10.5px] text-ink-3">
                    <button
                      disabled={(filters.offset ?? 0) === 0}
                      onClick={() => setFilters((current) => ({ ...current, offset: Math.max(0, (current.offset ?? 0) - PAGE_SIZE) }))}
                      className="rounded-lg border border-line bg-white px-3 py-1.5 disabled:opacity-40"
                    >
                      上一页
                    </button>
                    <span>{Math.floor((filters.offset ?? 0) / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
                    <button
                      disabled={(filters.offset ?? 0) + PAGE_SIZE >= total}
                      onClick={() => setFilters((current) => ({ ...current, offset: (current.offset ?? 0) + PAGE_SIZE }))}
                      className="rounded-lg border border-line bg-white px-3 py-1.5 disabled:opacity-40"
                    >
                      下一页
                    </button>
                  </div>
                </>
              ) : !error ? (
                <div className="rounded-xl border border-dashed border-[#ddd6d2] bg-white/60 px-6 py-20 text-center">
                  <IconBook className="mx-auto h-7 w-7 text-[#b9afa9]" />
                  <p className="mt-3 text-[12px] font-medium text-ink-2">没有匹配的资料</p>
                  <button onClick={() => { setSearch(''); setFilters({ sort: 'published', limit: PAGE_SIZE, offset: 0 }) }} className="mt-2 text-[10.5px] text-maroon hover:underline">清除筛选</button>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </div>

      {detailLoading && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-[#171313]/25">
          <span className="rounded-full bg-white px-4 py-2 text-[11px] text-ink-2 shadow-lg">正在加载原文…</span>
        </div>
      )}
      {detail && <DetailPanel detail={detail} onClose={() => setDetail(null)} />}
    </section>
  )
}
