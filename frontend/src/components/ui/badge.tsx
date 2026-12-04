import { cva, type VariantProps } from 'class-variance-authority'
import type * as React from 'react'
import { cn } from '@/lib/utils'

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[10px] font-medium tracking-[0.14em] uppercase',
  {
    variants: {
      variant: {
        default: 'border-gold/35 bg-gold/10 text-gold',
        secondary: 'border-border bg-white/[0.04] text-muted-foreground',
        jade: 'border-jade/40 bg-jade/10 text-jade',
        cinnabar: 'border-cinnabar/45 bg-cinnabar/10 text-[hsl(var(--cinnabar-bright))]',
        outline: 'border-border text-foreground/70',
        ghost: 'border-transparent text-muted-foreground',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  )
}

export { Badge, badgeVariants }
