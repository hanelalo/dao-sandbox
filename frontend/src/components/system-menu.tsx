import {
  BookOpen,
  BookOpenText,
  ChevronDown,
  Coins,
  FileCode2,
  Globe,
  History,
  Layers,
  Settings2,
  ScrollText,
} from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'

interface MenuItem {
  label: string
  hint: string
  icon: typeof ScrollText
  action: () => void
}

export function SystemMenu() {
  const open = useSandboxStore((state) => state.systemMenuOpen)
  const setOpen = useSandboxStore((state) => state.setSystemMenuOpen)
  const setWorldConfigOpen = useSandboxStore(
    (state) => state.setWorldConfigOpen,
  )
  const setLorebookOpen = useSandboxStore((state) => state.setLorebookOpen)
  const setHistoryOpen = useSandboxStore((state) => state.setHistoryOpen)
  const setUsageOpen = useSandboxStore((state) => state.setUsageOpen)
  const setTemplateOpen = useSandboxStore((state) => state.setTemplateOpen)
  const setPromptEditorOpen = useSandboxStore(
    (state) => state.setPromptEditorOpen,
  )
  const setWorkbenchOpen = useSandboxStore((state) => state.setWorkbenchOpen)
  const openTutorial = useSandboxStore((state) => state.openTutorial)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open, setOpen])

  const items: MenuItem[] = [
    {
      label: '世界设定',
      hint: '基调 / 规则 / 传闻',
      icon: ScrollText,
      action: () => setWorldConfigOpen(true),
    },
    {
      label: '世界观词条',
      hint: 'Lorebook 关键词注入',
      icon: BookOpen,
      action: () => setLorebookOpen(true),
    },
    {
      label: '时光机',
      hint: '回滚 / 平行分支',
      icon: History,
      action: () => setHistoryOpen(true),
    },
    {
      label: '消耗与成本',
      hint: 'Token / 缓存命中 / 费用',
      icon: Coins,
      action: () => setUsageOpen(true),
    },
    {
      label: '剧本管理',
      hint: '保存 / 导入 / 激活模板',
      icon: Layers,
      action: () => setTemplateOpen(true),
    },
    {
      label: '大世界工作台',
      hint: '全局索引 / 舆图 / AI 设定导入',
      icon: Globe,
      action: () => setWorkbenchOpen(true),
    },
    {
      label: 'Prompt 热更新',
      hint: '不改代码微调模板',
      icon: FileCode2,
      action: () => setPromptEditorOpen(true),
    },
    {
      label: '使用手册',
      hint: '从入门到精通图文指南',
      icon: BookOpenText,
      action: () => openTutorial(),
    },
  ]

  return (
    <div ref={containerRef} className="relative">
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen(!open)}
        className={cn('gap-1.5', open && 'border-gold/50 text-gold')}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <Settings2 className="size-3.5" />
        <span className="hidden sm:inline">系统</span>
        <ChevronDown
          className={cn('size-3 transition-transform', open && 'rotate-180')}
        />
      </Button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 top-[calc(100%+8px)] z-50 w-64 overflow-hidden rounded-sm border border-border bg-popover shadow-panel"
        >
          <div className="border-b border-border/60 px-3 py-2 text-[9px] uppercase tracking-[0.26em] text-muted-foreground/85">
            System
          </div>
          <div className="p-1">
            {items.map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.label}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false)
                    item.action()
                  }}
                  className="flex w-full items-start gap-2.5 rounded-[2px] px-2.5 py-2 text-left transition-colors hover:bg-gold/10"
                >
                  <Icon className="mt-0.5 size-3.5 text-gold/70" />
                  <span className="min-w-0">
                    <span className="block text-[12.5px] text-foreground/90">
                      {item.label}
                    </span>
                    <span className="block text-[9.5px] tracking-wide text-muted-foreground/85">
                      {item.hint}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
        </div>
      ) : null}
    </div>
  )
}
