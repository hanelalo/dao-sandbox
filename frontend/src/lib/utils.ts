import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs))
}

/** 把逗号 / 顿号 / 换行分隔的文本解析成去重后的短语数组。 */
export function splitPhrases(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/[\n,，、]/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  )
}

export function joinPhrases(items: string[]): string {
  return items.join('、')
}
