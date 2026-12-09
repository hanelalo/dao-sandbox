import { Toaster as SonnerToaster } from 'sonner'
import { useTheme } from '@/hooks/use-theme'

export function Toaster() {
  const { theme } = useTheme()

  return (
    <SonnerToaster
      theme={theme}
      position="bottom-right"
      toastOptions={{
        classNames: {
          toast:
            'group toast !rounded-sm !border-border !bg-card !text-foreground !shadow-panel !font-sans',
          description: '!text-muted-foreground',
          actionButton: '!bg-gold !text-primary-foreground',
          cancelButton: '!bg-muted !text-muted-foreground',
          error:
            '!border-cinnabar/50 !bg-card !text-[hsl(var(--cinnabar-bright))]',
          success: '!border-jade/45 !bg-card !text-jade',
        },
      }}
    />
  )
}
