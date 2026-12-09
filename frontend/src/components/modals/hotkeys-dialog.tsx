import { Keyboard } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useSandboxStore } from '@/store/sandbox-store'

const HOTKEY_ITEMS = [
  { keys: ['1'], label: '切换到「宏观日常」时间轴视图' },
  { keys: ['2'], label: '切换到「微观舞台」实时演戏视图' },
  { keys: ['Space'], label: '微观舞台下推演下一轮；自动播放中则安全暂停' },
  { keys: ['I'], label: '微观舞台下聚焦底部「天道事件」输入框' },
  { keys: ['N'], label: '无进行中场景时打开「开启新场景 / 副本」弹窗' },
  { keys: ['H'], label: '打开 / 关闭「使用手册」图文教程' },
  { keys: ['?'], label: '打开 / 关闭本快捷键速查表' },
]

export function HotkeysDialog() {
  const open = useSandboxStore((state) => state.hotkeysOpen)
  const setOpen = useSandboxStore((state) => state.setHotkeysOpen)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 font-display tracking-[0.14em]">
            <Keyboard className="size-4 text-gold" />
            天道导演快捷键
          </DialogTitle>
          <DialogDescription>
            在输入框、文本域或其它弹窗打开时会自动屏蔽，避免误触。
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 py-2">
          {HOTKEY_ITEMS.map((item) => (
            <div
              key={item.label}
              className="flex items-center justify-between gap-3 rounded-sm border border-border/60 bg-white/[0.02] px-3 py-2"
            >
              <span className="text-[12px] text-foreground/85">{item.label}</span>
              <div className="flex shrink-0 items-center gap-1">
                {item.keys.map((key) => (
                  <kbd
                    key={key}
                    className="rounded-[2px] border border-gold/30 bg-ink-800 px-2 py-0.5 font-mono text-[11px] text-gold"
                  >
                    {key}
                  </kbd>
                ))}
              </div>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
