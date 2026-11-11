import type { ReactNode } from 'react'

// Demo 答案里的 markdown 只用了：**粗体**、`代码`、- 列表、[n] 引用角标。
// 不引入完整 markdown 库；开工后前端岗可按需要换成 react-markdown。
// 文本以字符串交给 React 渲染，天然防 XSS，不需要手写 escape。

const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[\d{1,2}\])/g

function renderInline(text: string, keyPrefix: string, sourcePrefix: string): ReactNode[] {
  return text.split(INLINE_RE).map((part, i) => {
    const key = `${keyPrefix}-${i}`
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={key}>{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code key={key} className="rounded bg-[#f2f3f5] px-1 py-0.5 font-mono text-[13px]">
          {part.slice(1, -1)}
        </code>
      )
    }
    const cite = /^\[(\d{1,2})]$/.exec(part)
    if (cite) {
      const n = cite[1]
      return (
        <a
          key={key}
          href={`#${sourcePrefix}-${n}`}
          title={`跳转到来源 ${n}`}
          className="mx-0.5 inline-flex h-[17px] min-w-[17px] items-center justify-center rounded-[5px] bg-maroon-soft px-1 align-[1px] text-[11px] font-semibold text-maroon hover:underline"
        >
          {n}
        </a>
      )
    }
    return part
  })
}

export function renderMarkdown(text: string, sourcePrefix = 'src'): ReactNode {
  const blocks = text.replace(/\r\n/g, '\n').split(/\n{2,}/)
  return blocks.map((raw, bi) => {
    const block = raw.trim()
    if (!block) return null
    const lines = block.split('\n')
    if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
      return (
        <ul key={bi} className="my-1 list-none pl-0">
          {lines.map((l, li) => (
            <li key={li} className="relative my-1 pl-4 before:absolute before:left-[3px] before:top-[11px] before:h-1 before:w-1 before:rounded-full before:bg-maroon">
              {renderInline(l.replace(/^\s*[-*]\s+/, ''), `${bi}-${li}`, sourcePrefix)}
            </li>
          ))}
        </ul>
      )
    }
    return (
      <p key={bi} className="mb-2.5 last:mb-0">
        {block.split('\n').map((line, li) => (
          <span key={li}>
            {li > 0 && <br />}
            {renderInline(line, `${bi}-${li}`, sourcePrefix)}
          </span>
        ))}
      </p>
    )
  })
}
