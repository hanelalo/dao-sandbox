import { Toaster as SonnerToaster } from 'sonner'

export function Toaster() {
  return (
    <SonnerToaster
      theme="dark"
      position="bottom-right"
      toastOptions={{
        classNames: {
          toast:
            'group toast !rounded-sm !border-border !bg-card !text-foreground !shadow-panel !font-sans',
          description: '!text-muted-foreground',
          actionButton: '!bg-gold !text-ink-900',
          cancelButton: '!bg-ink-800 !text-muted-foreground',
          error:
            '!border-cinnabar/50 !bg-[hsl(var(--ink-900))] !text-[hsl(var(--cinnabar-bright))]',
          success: '!border-jade/40 !bg-[hsl(var(--ink-900))] !text-jade',
        },
      }}
    />
  )
}
