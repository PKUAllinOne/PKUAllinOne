// 线性图标（stroke=currentColor，尺寸由 className 控制）
const base = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
}

export const IconCap = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="M22 10 12 5 2 10l10 5 10-5Z" />
    <path d="M6 12v5c0 1.7 2.7 3 6 3s6-1.3 6-3v-5" />
    <path d="M22 10v6" />
  </svg>
)

export const IconPlus = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base} strokeWidth={2.2}>
    <path d="M12 5v14M5 12h14" />
  </svg>
)

export const IconSearch = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-3.2-3.2" />
  </svg>
)

export const IconSide = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <rect x="3" y="3" width="18" height="18" rx="2" />
    <path d="M9 3v18" />
  </svg>
)

export const IconMenu = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="M4 6h16M4 12h16M4 18h16" />
  </svg>
)

export const IconUser = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21c0-4 3.6-6 8-6s8 2 8 6" />
  </svg>
)

export const IconChevron = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="m9 18 6-6-6-6" />
  </svg>
)

export const IconSend = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="m22 2-7 20-4-9-9-4Z" />
    <path d="M22 2 11 13" />
  </svg>
)

export const IconExternal = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base} strokeWidth={2.2}>
    <path d="M7 17 17 7M8 7h9v9" />
  </svg>
)

export const IconBook = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
    <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z" />
  </svg>
)

export const IconCopy = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15V5a2 2 0 0 1 2-2h10" />
  </svg>
)

export const IconStop = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none" />
  </svg>
)

export const IconRetry = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="M20 7v5h-5" />
    <path d="M4 17v-5h5" />
    <path d="M6.1 8.2A7 7 0 0 1 18.7 7L20 12" />
    <path d="M17.9 15.8A7 7 0 0 1 5.3 17L4 12" />
  </svg>
)

export const IconShield = ({ className = '' }: { className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} {...base}>
    <path d="M12 3 20 6v5c0 5-3.4 8.7-8 10-4.6-1.3-8-5-8-10V6l8-3Z" />
    <path d="m8.5 12 2.2 2.2 4.8-5" />
  </svg>
)
