import { ArrowDown, ArrowRight, ZoomIn } from 'lucide-react'
import { Fragment, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

type AlertVariant = 'NOTE' | 'TIP' | 'IMPORTANT' | 'WARNING' | 'CAUTION'

type Block =
  | { type: 'heading'; level: 1 | 2 | 3 | 4; text: string }
  | { type: 'hr' }
  | { type: 'code'; lang: string; content: string }
  | { type: 'image'; alt: string; src: string }
  | { type: 'table'; headers: string[]; alignments: Array<'left' | 'center' | 'right'>; rows: string[][] }
  | { type: 'alert'; variant: AlertVariant; lines: string[] }
  | { type: 'blockquote'; lines: string[] }
  | { type: 'ul'; items: string[] }
  | { type: 'ol'; items: string[] }
  | { type: 'paragraph'; text: string }

interface MarkdownReaderProps {
  markdown: string
  className?: string
  resolveImageSrc?: (src: string) => string
  onImageClick?: (src: string, alt: string) => void
  onLinkClick?: (href: string) => void
}

const HEADING_RE = /^(#{1,4})\s+(.+)$/
const HR_RE = /^\s*(?:[-*_]\s*){3,}$/
const UL_RE = /^\s*[-*+]\s+(.+)$/
const OL_RE = /^\s*\d+[.)]\s+(.+)$/
const QUOTE_RE = /^\s*>\s?(.*)$/
const FENCE_RE = /^```\s*([A-Za-z0-9_-]*)\s*$/
const IMAGE_LINE_RE = /^!\[([^\]]*)\]\(([^)\s]+)\)\s*$/
const ALERT_HEAD_RE = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/
const TABLE_SEP_RE = /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$/

const ALERT_STYLES: Record<
  AlertVariant,
  { label: string; border: string; bg: string; badge: string }
> = {
  NOTE: {
    label: '说明',
    border: 'border-sky-600/40 dark:border-sky-400/50',
    bg: 'bg-sky-600/[0.07] dark:bg-sky-500/[0.08]',
    badge: 'text-sky-700 dark:text-sky-300',
  },
  TIP: {
    label: '提示',
    border: 'border-jade/60',
    bg: 'bg-jade/[0.06]',
    badge: 'text-jade',
  },
  IMPORTANT: {
    label: '重要',
    border: 'border-gold/65',
    bg: 'bg-gold/[0.07]',
    badge: 'text-gold',
  },
  WARNING: {
    label: '注意',
    border: 'border-amber-600/45 dark:border-amber-400/60',
    bg: 'bg-amber-600/[0.08] dark:bg-amber-500/[0.08]',
    badge: 'text-amber-800 dark:text-amber-300',
  },
  CAUTION: {
    label: '警告',
    border: 'border-cinnabar/70',
    bg: 'bg-cinnabar/[0.08]',
    badge: 'text-[hsl(var(--cinnabar-bright))]',
  },
}

/**
 * 零重型依赖安全 Markdown 阅读器（ADR-V16-05）：
 * 纯 React 节点渲染，绝不使用 dangerouslySetInnerHTML，杜绝 XSS 风险。
 */
export function MarkdownReader({
  markdown,
  className,
  resolveImageSrc,
  onImageClick,
  onLinkClick,
}: MarkdownReaderProps) {
  const blocks = parseBlocks(markdown)

  return (
    <article
      className={cn(
        'space-y-4 text-[14.5px] leading-[1.95] text-foreground/88',
        className,
      )}
    >
      {blocks.map((block, index) => {
        switch (block.type) {
          case 'heading': {
            if (block.level === 1) {
              return (
                <h1
                  key={index}
                  className="border-b border-border/50 pb-2.5 pt-1 font-display text-2xl tracking-[0.08em] text-foreground"
                >
                  {renderInline(block.text, `h1-${index}`, onLinkClick)}
                </h1>
              )
            }
            if (block.level === 2) {
              return (
                <h2
                  key={index}
                  className="pt-2 font-display text-lg tracking-[0.06em] text-gold/90"
                >
                  {renderInline(block.text, `h2-${index}`, onLinkClick)}
                </h2>
              )
            }
            if (block.level === 3) {
              return (
                <h3
                  key={index}
                  className="pt-1 font-display text-[15.5px] tracking-[0.05em] text-foreground/95"
                >
                  {renderInline(block.text, `h3-${index}`, onLinkClick)}
                </h3>
              )
            }
            return (
              <h4
                key={index}
                className="pt-0.5 text-[14px] font-semibold tracking-wide text-gold/80"
              >
                {renderInline(block.text, `h4-${index}`, onLinkClick)}
              </h4>
            )
          }
          case 'hr':
            return (
              <hr
                key={index}
                className="my-5 border-0 border-t border-border/60"
              />
            )
          case 'code': {
            if (block.lang.toLowerCase() === 'mermaid') {
              const flow = parseMermaidFlow(block.content)
              if (flow) {
                return (
                  <div
                    key={index}
                    className="rounded-sm border border-gold/25 bg-ink-950/60 p-3.5"
                  >
                    <div className="mb-2.5 flex items-center justify-between text-[10px] uppercase tracking-[0.2em] text-gold/65">
                      <span>流程图 · {flow.direction === 'LR' ? '横向链路' : '推演逻辑'}</span>
                    </div>
                    <div
                      className={cn(
                        'flex flex-wrap items-center gap-2',
                        flow.direction === 'TB' || flow.direction === 'TD'
                          ? 'flex-col items-stretch'
                          : 'flex-row',
                      )}
                    >
                      {flow.edges.map((edge, eIdx) => {
                        const vertical =
                          flow.direction === 'TB' || flow.direction === 'TD'
                        return (
                          <div
                            key={eIdx}
                            className={cn(
                              'flex items-center gap-2 rounded-sm border border-border/60 bg-ink-900/75 px-3 py-2 text-[12px]',
                              vertical ? 'justify-between' : 'flex-wrap',
                            )}
                          >
                            <span className="font-medium text-foreground/90">
                              {renderMultilineLabel(edge.from)}
                            </span>
                            <span className="flex items-center gap-1 text-[11px] text-gold/85">
                              {vertical ? (
                                <ArrowDown className="size-3.5 shrink-0" />
                              ) : (
                                <ArrowRight className="size-3.5 shrink-0" />
                              )}
                              {edge.label ? (
                                <span className="rounded-[2px] border border-gold/25 bg-gold/10 px-1.5 py-0.5 text-[10.5px]">
                                  {edge.label}
                                </span>
                              ) : null}
                            </span>
                            <span className="font-medium text-gold/95">
                              {renderMultilineLabel(edge.to)}
                            </span>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )
              }
            }
            return (
              <pre
                key={index}
                className="overflow-x-auto rounded-sm border border-border/70 bg-ink-950/75 p-3 font-mono text-[12px] leading-relaxed text-foreground/85"
              >
                <code>{block.content}</code>
              </pre>
            )
          }
          case 'image': {
            const resolvedSrc = resolveImageSrc
              ? resolveImageSrc(block.src)
              : block.src
            return (
              <figure
                key={index}
                className="my-3 overflow-hidden rounded-sm border border-gold/25 bg-ink-950/70"
              >
                <button
                  type="button"
                  onClick={() => onImageClick?.(resolvedSrc, block.alt)}
                  className={cn(
                    'group relative block w-full overflow-hidden text-left',
                    onImageClick ? 'cursor-zoom-in' : 'cursor-default',
                  )}
                  title={onImageClick ? '点击放大查看截图' : undefined}
                >
                  <img
                    src={resolvedSrc}
                    alt={block.alt}
                    loading="lazy"
                    className="h-auto w-full object-contain transition-transform duration-200 group-hover:scale-[1.005]"
                  />
                  {onImageClick ? (
                    <span className="pointer-events-none absolute right-2.5 top-2.5 inline-flex items-center gap-1 rounded-sm border border-gold/30 bg-ink-950/85 px-2 py-0.5 text-[10.5px] text-gold opacity-0 transition-opacity group-hover:opacity-100">
                      <ZoomIn className="size-3" />
                      放大
                    </span>
                  ) : null}
                </button>
                {block.alt ? (
                  <figcaption className="border-t border-border/50 px-3 py-1.5 text-center text-[11.5px] text-muted-foreground">
                    {block.alt}
                  </figcaption>
                ) : null}
              </figure>
            )
          }
          case 'table':
            return (
              <div
                key={index}
                className="overflow-x-auto rounded-sm border border-border/70 bg-ink-950/45"
              >
                <table className="w-full border-collapse text-left text-[12.5px] leading-relaxed">
                  <thead>
                    <tr className="border-b border-border/80 bg-ink-900/80 text-gold/90">
                      {block.headers.map((header, hIdx) => (
                        <th
                          key={hIdx}
                          className={cn(
                            'whitespace-nowrap px-3 py-2 font-medium',
                            block.alignments[hIdx] === 'center' && 'text-center',
                            block.alignments[hIdx] === 'right' && 'text-right',
                          )}
                        >
                          {renderInline(header, `th-${index}-${hIdx}`, onLinkClick)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rIdx) => (
                      <tr
                        key={rIdx}
                        className="border-b border-border/45 last:border-b-0 hover:bg-muted/60"
                      >
                        {block.headers.map((_, cIdx) => (
                          <td
                            key={cIdx}
                            className={cn(
                              'px-3 py-2 align-top text-foreground/85',
                              block.alignments[cIdx] === 'center' && 'text-center',
                              block.alignments[cIdx] === 'right' && 'text-right',
                            )}
                          >
                            {renderInline(
                              row[cIdx] ?? '',
                              `td-${index}-${rIdx}-${cIdx}`,
                              onLinkClick,
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          case 'alert': {
            const style = ALERT_STYLES[block.variant]
            return (
              <div
                key={index}
                className={cn(
                  'rounded-sm border-l-2 px-3.5 py-2.5 text-[13px] leading-relaxed text-foreground/85',
                  style.border,
                  style.bg,
                )}
              >
                <div
                  className={cn(
                    'mb-1 text-[11px] font-semibold uppercase tracking-[0.18em]',
                    style.badge,
                  )}
                >
                  {style.label}
                </div>
                <div className="space-y-1">
                  {block.lines.map((line, lineIdx) => (
                    <p key={lineIdx}>
                      {renderInline(line, `al-${index}-${lineIdx}`, onLinkClick)}
                    </p>
                  ))}
                </div>
              </div>
            )
          }
          case 'blockquote':
            return (
              <blockquote
                key={index}
                className="border-l-2 border-gold/45 bg-gold/[0.04] py-1.5 pl-3.5 pr-2 text-[13.5px] italic leading-relaxed text-foreground/75"
              >
                {block.lines.map((line, lineIdx) => (
                  <p key={lineIdx}>
                    {renderInline(line, `bq-${index}-${lineIdx}`, onLinkClick)}
                  </p>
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
                  <li key={itemIdx}>
                    {renderInline(item, `ul-${index}-${itemIdx}`, onLinkClick)}
                  </li>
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
                  <li key={itemIdx}>
                    {renderInline(item, `ol-${index}-${itemIdx}`, onLinkClick)}
                  </li>
                ))}
              </ol>
            )
          case 'paragraph':
            return (
              <p key={index} className="whitespace-pre-wrap indent-[0em]">
                {renderInline(block.text, `p-${index}`, onLinkClick)}
              </p>
            )
        }
      })}
    </article>
  )
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((cell) => cell.trim())
}

function parseTableAlignments(
  sepLine: string,
): Array<'left' | 'center' | 'right'> {
  return splitTableRow(sepLine).map((cell) => {
    const left = cell.startsWith(':')
    const right = cell.endsWith(':')
    if (left && right) return 'center'
    if (right) return 'right'
    return 'left'
  })
}

function isTableStart(lines: string[], idx: number): boolean {
  const headerLine = lines[idx] ?? ''
  const sepLine = lines[idx + 1] ?? ''
  if (!headerLine.includes('|') || !sepLine) return false
  return TABLE_SEP_RE.test(sepLine)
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

    const imageMatch = IMAGE_LINE_RE.exec(line.trim())
    if (imageMatch) {
      blocks.push({
        type: 'image',
        alt: (imageMatch[1] ?? '').trim(),
        src: (imageMatch[2] ?? '').trim(),
      })
      i += 1
      continue
    }

    const headingMatch = HEADING_RE.exec(line.trim())
    if (headingMatch) {
      const level = Math.min(4, headingMatch[1]?.length ?? 1) as 1 | 2 | 3 | 4
      blocks.push({ type: 'heading', level, text: (headingMatch[2] ?? '').trim() })
      i += 1
      continue
    }

    if (HR_RE.test(line)) {
      blocks.push({ type: 'hr' })
      i += 1
      continue
    }

    if (isTableStart(lines, i)) {
      const headers = splitTableRow(lines[i] ?? '')
      const alignments = parseTableAlignments(lines[i + 1] ?? '')
      const rows: string[][] = []
      i += 2
      while (i < lines.length) {
        const rowLine = lines[i] ?? ''
        if (!rowLine.trim() || !rowLine.includes('|')) break
        rows.push(splitTableRow(rowLine))
        i += 1
      }
      blocks.push({ type: 'table', headers, alignments, rows })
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
      const firstLine = (quoteLines[0] ?? '').trim()
      const alertMatch = ALERT_HEAD_RE.exec(firstLine)
      if (alertMatch) {
        const variant = alertMatch[1] as AlertVariant
        const restFirst = (alertMatch[2] ?? '').trim()
        const bodyLines = restFirst
          ? [restFirst, ...quoteLines.slice(1)]
          : quoteLines.slice(1)
        blocks.push({
          type: 'alert',
          variant,
          lines: bodyLines.filter((l, idx) => l.length > 0 || idx > 0),
        })
      } else {
        blocks.push({ type: 'blockquote', lines: quoteLines })
      }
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
        IMAGE_LINE_RE.test(next.trim()) ||
        HEADING_RE.test(next.trim()) ||
        HR_RE.test(next) ||
        isTableStart(lines, i) ||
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

function parseMermaidFlow(content: string): {
  direction: 'LR' | 'TD' | 'TB'
  edges: Array<{ from: string; label?: string; to: string }>
} | null {
  const lines = content
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)
  const header = lines[0] ?? ''
  const dirMatch = /^(?:flowchart|graph)\s+(LR|TD|TB)\b/i.exec(header)
  if (!dirMatch) return null
  const direction = dirMatch[1].toUpperCase() as 'LR' | 'TD' | 'TB'

  const labels = new Map<string, string>()
  const edges: Array<{ from: string; label?: string; to: string }> = []

  const extractEndpoint = (rawToken: string): string => {
    const token = rawToken.trim()
    const nodeMatch = /^([A-Za-z0-9_]+)\s*(?:\["([^"]+)"\]|\["?([^"\]]+)"?\]|\{"([^"]+)"\}|\{([^}]+)\}|\("([^"]+)"\)|\(([^)]+)\))?$/.exec(
      token,
    )
    if (!nodeMatch) return token
    const id = nodeMatch[1]
    const label =
      nodeMatch[2] ??
      nodeMatch[3] ??
      nodeMatch[4] ??
      nodeMatch[5] ??
      nodeMatch[6] ??
      nodeMatch[7]
    if (label) {
      labels.set(id, label)
      return label
    }
    return labels.get(id) ?? id
  }

  for (const line of lines.slice(1)) {
    const edgeMatch =
      /^(.+?)\s*(?:-->|--\s*"([^"]+)"\s*-->|-->\|"([^"]+)"\||-->\|([^|]+)\|)\s*(.+)$/.exec(
        line,
      )
    if (!edgeMatch) continue
    const fromLabel = extractEndpoint(edgeMatch[1] ?? '')
    const edgeLabel = (edgeMatch[2] ?? edgeMatch[3] ?? edgeMatch[4] ?? '').trim()
    const toLabel = extractEndpoint(edgeMatch[5] ?? '')
    edges.push({
      from: fromLabel,
      label: edgeLabel || undefined,
      to: toLabel,
    })
  }

  return edges.length > 0 ? { direction, edges } : null
}

function renderMultilineLabel(text: string): ReactNode {
  const parts = text.split(/<br\s*\/?>/i)
  if (parts.length === 1) return text
  return parts.map((part, idx) => (
    <Fragment key={idx}>
      {idx > 0 ? <br /> : null}
      {part}
    </Fragment>
  ))
}

const INLINE_TOKEN_RE =
  /(\[[^\]\n]+?\]\([^)\s\n]+?\)|<br\s*\/?>|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|\*[^*\n]+?\*|~~[^~\n]+?~~|`[^`\n]+?`)/gi

function renderInline(
  text: string,
  keyPrefix: string,
  onLinkClick?: (href: string) => void,
): ReactNode[] {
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
    if (/^<br\s*\/?>$/i.test(token)) {
      nodes.push(<br key={key} />)
    } else if (token.startsWith('[')) {
      const linkMatch = /^\[([^\]\n]+)\]\(([^)\s\n]+)\)$/.exec(token)
      if (linkMatch) {
        const label = linkMatch[1]
        const href = linkMatch[2]
        const isRelativeDoc =
          href.startsWith('./') || href.endsWith('.md')
        const isHttp =
          href.startsWith('http://') || href.startsWith('https://')
        if (isRelativeDoc && onLinkClick) {
          nodes.push(
            <button
              key={key}
              type="button"
              onClick={() => onLinkClick(href)}
              className="inline font-medium text-gold underline decoration-gold/40 underline-offset-4 transition-colors hover:text-gold/80 hover:decoration-gold"
            >
              {label}
            </button>,
          )
        } else if (isHttp) {
          nodes.push(
            <a
              key={key}
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-gold underline decoration-gold/40 underline-offset-4 transition-colors hover:text-gold/80"
            >
              {label}
            </a>,
          )
        } else {
          nodes.push(label)
        }
      } else {
        nodes.push(token)
      }
    } else if (token.startsWith('***') && token.endsWith('***')) {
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
        <del key={key} className="text-muted-foreground/85 line-through">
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
