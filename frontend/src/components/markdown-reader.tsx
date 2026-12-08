import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

type Block =
  | { type: 'heading'; level: 1 | 2 | 3; text: string }
  | { type: 'hr' }
  | { type: 'code'; lang: string; content: string }
  | { type: 'blockquote'; lines: string[] }
  | { type: 'ul'; items: string[] }
  | { type: 'ol'; items: string[] }
  | { type: 'paragraph'; text: string }

const HEADING_RE = /^(#{1,3})\s+(.+)$/
const HR_RE = /^\s*(?:[-*_]\s*){3,}$/
const UL_RE = /^\s*[-*+]\s+(.+)$/
const OL_RE = /^\s*\d+[.)]\s+(.+)$/
const QUOTE_RE = /^\s*>\s?(.*)$/
const FENCE_RE = /^```\s*([A-Za-z0-9_-]*)\s*$/

/**
 * 零重型依赖安全 Markdown 阅读器（ADR-V16-05）：
 * 纯 React 节点渲染，绝不使用 dangerouslySetInnerHTML，杜绝 XSS 风险。
 */
export function MarkdownReader({
  markdown,
  className,
}: {
  markdown: string
  className?: string
}) {
  const blocks = parseBlocks(markdown)

  return (
    <article className={cn('space-y-4 text-[14.5px] leading-[1.95] text-foreground/88', className)}>
      {blocks.map((block, index) => {
        switch (block.type) {
          case 'heading': {
            if (block.level === 1) {
              return (
                <h1
                  key={index}
                  className="border-b border-border/50 pb-2.5 pt-1 font-display text-2xl tracking-[0.08em] text-foreground"
                >
                  {renderInline(block.text, `h1-${index}`)}
                </h1>
              )
            }
            if (block.level === 2) {
              return (
                <h2
                  key={index}
                  className="pt-2 font-display text-lg tracking-[0.06em] text-gold/90"
                >
                  {renderInline(block.text, `h2-${index}`)}
                </h2>
              )
            }
            return (
              <h3
                key={index}
                className="pt-1 font-display text-[15px] tracking-[0.05em] text-foreground/95"
              >
                {renderInline(block.text, `h3-${index}`)}
              </h3>
            )
          }
          case 'hr':
            return (
              <hr
                key={index}
                className="my-5 border-0 border-t border-border/60"
              />
            )
          case 'code':
            return (
              <pre
                key={index}
                className="overflow-x-auto rounded-sm border border-border/70 bg-ink-950/75 p-3 font-mono text-[12px] leading-relaxed text-foreground/85"
              >
                <code>{block.content}</code>
              </pre>
            )
          case 'blockquote':
            return (
              <blockquote
                key={index}
                className="border-l-2 border-gold/45 bg-gold/[0.04] py-1.5 pl-3.5 pr-2 text-[13.5px] italic leading-relaxed text-foreground/75"
              >
                {block.lines.map((line, lineIdx) => (
                  <p key={lineIdx}>{renderInline(line, `bq-${index}-${lineIdx}`)}</p>
                ))}
              </blockquote>
            )
          case 'ul':
            return (
              <ul
                key={index}
                className="list-disc space-y-1.5 pl-6 text-foreground/85 marker:text-gold/60"
              >
                {block.items.map((item, itemIdx) => (
                  <li key={itemIdx}>{renderInline(item, `ul-${index}-${itemIdx}`)}</li>
                ))}
              </ul>
            )
          case 'ol':
            return (
              <ol
                key={index}
                className="list-decimal space-y-1.5 pl-6 text-foreground/85 marker:text-gold/60"
              >
                {block.items.map((item, itemIdx) => (
                  <li key={itemIdx}>{renderInline(item, `ol-${index}-${itemIdx}`)}</li>
                ))}
              </ol>
            )
          case 'paragraph':
            return (
              <p key={index} className="whitespace-pre-wrap indent-[0em]">
                {renderInline(block.text, `p-${index}`)}
              </p>
            )
        }
      })}
    </article>
  )
}

function parseBlocks(raw: string): Block[] {
  const lines = raw.replace(/\r\n/g, '\n').split('\n')
  const blocks: Block[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i] ?? ''
    if (!line.trim()) {
      i += 1
      continue
    }

    const fenceMatch = FENCE_RE.exec(line.trim())
    if (fenceMatch) {
      const lang = fenceMatch[1] ?? ''
      const codeLines: string[] = []
      i += 1
      while (i < lines.length && !(lines[i] ?? '').trim().startsWith('```')) {
        codeLines.push(lines[i] ?? '')
        i += 1
      }
      if (i < lines.length) i += 1
      blocks.push({ type: 'code', lang, content: codeLines.join('\n') })
      continue
    }

    const headingMatch = HEADING_RE.exec(line.trim())
    if (headingMatch) {
      const level = Math.min(3, headingMatch[1]?.length ?? 1) as 1 | 2 | 3
      blocks.push({ type: 'heading', level, text: (headingMatch[2] ?? '').trim() })
      i += 1
      continue
    }

    if (HR_RE.test(line)) {
      blocks.push({ type: 'hr' })
      i += 1
      continue
    }

    if (QUOTE_RE.test(line)) {
      const quoteLines: string[] = []
      while (i < lines.length) {
        const match = QUOTE_RE.exec(lines[i] ?? '')
        if (!match) break
        quoteLines.push(match[1] ?? '')
        i += 1
      }
      blocks.push({ type: 'blockquote', lines: quoteLines })
      continue
    }

    if (UL_RE.test(line)) {
      const items: string[] = []
      while (i < lines.length) {
        const match = UL_RE.exec(lines[i] ?? '')
        if (!match) break
        items.push(match[1] ?? '')
        i += 1
      }
      blocks.push({ type: 'ul', items })
      continue
    }

    if (OL_RE.test(line)) {
      const items: string[] = []
      while (i < lines.length) {
        const match = OL_RE.exec(lines[i] ?? '')
        if (!match) break
        items.push(match[1] ?? '')
        i += 1
      }
      blocks.push({ type: 'ol', items })
      continue
    }

    const paraLines: string[] = []
    while (i < lines.length) {
      const next = lines[i] ?? ''
      if (
        !next.trim() ||
        FENCE_RE.test(next.trim()) ||
        HEADING_RE.test(next.trim()) ||
        HR_RE.test(next) ||
        QUOTE_RE.test(next) ||
        UL_RE.test(next) ||
        OL_RE.test(next)
      ) {
        break
      }
      paraLines.push(next)
      i += 1
    }
    blocks.push({ type: 'paragraph', text: paraLines.join('\n') })
  }

  return blocks
}

const INLINE_TOKEN_RE =
  /(\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|\*[^*\n]+?\*|~~[^~\n]+?~~|`[^`\n]+?`)/g

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  let matchIndex = 0

  for (const match of text.matchAll(INLINE_TOKEN_RE)) {
    const start = match.index ?? 0
    if (start > lastIndex) {
      nodes.push(text.slice(lastIndex, start))
    }
    const token = match[0]
    const key = `${keyPrefix}-${matchIndex++}`
    if (token.startsWith('***') && token.endsWith('***')) {
      nodes.push(
        <strong key={key} className="font-semibold italic text-foreground">
          {token.slice(3, -3)}
        </strong>,
      )
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(
        <strong key={key} className="font-semibold text-foreground">
          {token.slice(2, -2)}
        </strong>,
      )
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(
        <em key={key} className="italic text-foreground/90">
          {token.slice(1, -1)}
        </em>,
      )
    } else if (token.startsWith('~~') && token.endsWith('~~')) {
      nodes.push(
        <del key={key} className="text-muted-foreground/55 line-through">
          {token.slice(2, -2)}
        </del>,
      )
    } else if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code
          key={key}
          className="rounded-[2px] border border-border/60 bg-ink-950/70 px-1 py-0.5 font-mono text-[12px] text-gold/85"
        >
          {token.slice(1, -1)}
        </code>,
      )
    } else {
      nodes.push(token)
    }
    lastIndex = start + token.length
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex))
  }
  return nodes
}
