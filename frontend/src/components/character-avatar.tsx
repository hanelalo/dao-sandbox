import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { AccentColor, Character } from '@/types/api'

export interface AccentPalette {
  id: AccentColor
  label: string
  swatch: string
  border: string
  bg: string
  text: string
  bar: string
  ring: string
}

export const ACCENT_COLOR_OPTIONS: AccentPalette[] = [
  {
    id: 'gold',
    label: '鎏金',
    swatch: 'bg-amber-400',
    border: 'border-amber-400/55',
    bg: 'bg-amber-500/12',
    text: 'text-amber-300',
    bar: 'bg-amber-400/75',
    ring: 'ring-amber-400/35',
  },
  {
    id: 'jade',
    label: '翠玉',
    swatch: 'bg-emerald-400',
    border: 'border-emerald-400/55',
    bg: 'bg-emerald-500/12',
    text: 'text-emerald-300',
    bar: 'bg-emerald-400/75',
    ring: 'ring-emerald-400/35',
  },
  {
    id: 'cinnabar',
    label: '朱砂',
    swatch: 'bg-rose-400',
    border: 'border-rose-400/55',
    bg: 'bg-rose-500/12',
    text: 'text-rose-300',
    bar: 'bg-rose-400/75',
    ring: 'ring-rose-400/35',
  },
  {
    id: 'indigo',
    label: '靛蓝',
    swatch: 'bg-indigo-400',
    border: 'border-indigo-400/55',
    bg: 'bg-indigo-500/12',
    text: 'text-indigo-300',
    bar: 'bg-indigo-400/75',
    ring: 'ring-indigo-400/35',
  },
  {
    id: 'amber',
    label: '琥珀',
    swatch: 'bg-orange-400',
    border: 'border-orange-400/55',
    bg: 'bg-orange-500/12',
    text: 'text-orange-300',
    bar: 'bg-orange-400/75',
    ring: 'ring-orange-400/35',
  },
  {
    id: 'plum',
    label: '梅紫',
    swatch: 'bg-purple-400',
    border: 'border-purple-400/55',
    bg: 'bg-purple-500/12',
    text: 'text-purple-300',
    bar: 'bg-purple-400/75',
    ring: 'ring-purple-400/35',
  },
  {
    id: 'slate',
    label: '墨青',
    swatch: 'bg-slate-400',
    border: 'border-slate-400/55',
    bg: 'bg-slate-500/15',
    text: 'text-slate-200',
    bar: 'bg-slate-400/75',
    ring: 'ring-slate-400/35',
  },
  {
    id: 'teal',
    label: '碧青',
    swatch: 'bg-cyan-400',
    border: 'border-cyan-400/55',
    bg: 'bg-cyan-500/12',
    text: 'text-cyan-300',
    bar: 'bg-cyan-400/75',
    ring: 'ring-cyan-400/35',
  },
]

const PALETTE_BY_ID: Record<AccentColor, AccentPalette> = Object.fromEntries(
  ACCENT_COLOR_OPTIONS.map((item) => [item.id, item]),
) as Record<AccentColor, AccentPalette>

function hashCharacterId(characterId: string): number {
  let hash = 2166136261
  for (let index = 0; index < characterId.length; index += 1) {
    hash ^= characterId.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

export function resolveAccentColor(
  character: Pick<Character, 'id' | 'visual'>,
): AccentColor {
  const explicit = character.visual?.accent_color
  if (explicit && explicit in PALETTE_BY_ID) return explicit
  const index = hashCharacterId(character.id) % ACCENT_COLOR_OPTIONS.length
  return ACCENT_COLOR_OPTIONS[index].id
}

export function getAccentPalette(color: AccentColor): AccentPalette {
  return PALETTE_BY_ID[color] ?? ACCENT_COLOR_OPTIONS[0]
}

export function resolveSealText(
  character: Pick<Character, 'immutable_core' | 'visual'>,
): string {
  const custom = character.visual?.seal_text?.trim()
  if (custom) return custom
  const name = character.immutable_core.name.trim()
  return name.slice(0, 1) || '人'
}

const SIZE_CLASSES = {
  xs: 'size-5 text-[10px]',
  sm: 'size-7 text-[12px]',
  md: 'size-9 text-[14px]',
  lg: 'size-12 text-[17px]',
} as const

interface CharacterAvatarProps {
  character?: Character | null
  fallbackName?: string
  fallbackId?: string
  size?: keyof typeof SIZE_CLASSES
  className?: string
}

export function CharacterAvatar({
  character,
  fallbackName = '人',
  fallbackId = 'char_unknown',
  size = 'sm',
  className,
}: CharacterAvatarProps) {
  const avatarVersion = useSandboxStore((state) =>
    character ? (state.avatarVersions[character.id] ?? 0) : 0,
  )
  const [imgFailed, setImgFailed] = useState(false)

  const avatarFile = character?.visual?.avatar_file ?? null
  const avatarUrl = character
    ? api.characterAvatarUrl(character.id, avatarFile, avatarVersion)
    : null

  useEffect(() => {
    setImgFailed(false)
  }, [avatarUrl])

  const accent = resolveAccentColor(
    character ?? { id: fallbackId, visual: null },
  )
  const palette = getAccentPalette(accent)
  const sealText = character
    ? resolveSealText(character)
    : fallbackName.trim().slice(0, 1) || '人'

  if (avatarUrl && !imgFailed) {
    return (
      <img
        src={avatarUrl}
        alt={character?.immutable_core.name ?? fallbackName}
        onError={() => setImgFailed(true)}
        className={cn(
          'shrink-0 rounded-sm border object-cover',
          palette.border,
          SIZE_CLASSES[size],
          className,
        )}
      />
    )
  }

  return (
    <span
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center rounded-sm border font-display font-medium leading-none tracking-tight',
        palette.border,
        palette.bg,
        palette.text,
        SIZE_CLASSES[size],
        sealText.length > 1 && size === 'xs' && 'text-[8px]',
        sealText.length > 1 && size === 'sm' && 'text-[10px]',
        className,
      )}
      aria-hidden="true"
    >
      {sealText}
    </span>
  )
}
