import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-sm text-[13px] font-medium tracking-wide transition-all duration-200 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-40 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default:
          'border border-gold/40 bg-gold/10 text-gold hover:border-gold/70 hover:bg-gold/20',
        gold: 'border border-gold bg-gold text-primary-foreground hover:bg-gold/90 shadow-gold',
        secondary:
          'border border-border bg-secondary text-secondary-foreground hover:border-foreground/25 hover:bg-secondary/80',
        outline:
          'border border-border bg-transparent text-foreground/90 hover:border-gold/40 hover:text-gold',
        ghost:
          'border border-transparent text-muted-foreground hover:bg-accent/70 hover:text-foreground',
        destructive:
          'border border-cinnabar/50 bg-cinnabar/10 text-cinnabar hover:bg-cinnabar/20',
        cinnabar:
          'border border-cinnabar/60 bg-cinnabar/15 text-[hsl(var(--cinnabar-bright))] hover:bg-cinnabar/25',
      },
      size: {
        default: 'h-9 px-3.5',
        sm: 'h-8 px-2.5 text-xs',
        lg: 'h-10 px-5',
        icon: 'size-9',
        'icon-sm': 'size-8',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button'
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    )
  },
)
Button.displayName = 'Button'

export { Button, buttonVariants }
