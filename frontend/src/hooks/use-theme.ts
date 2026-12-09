import { useCallback, useEffect, useSyncExternalStore } from 'react'
import {
  DEFAULT_THEME,
  THEME_STORAGE_KEY,
  type ThemeMode,
  applyThemeToDom,
  readStoredTheme,
} from '@/lib/theme'

let currentTheme: ThemeMode = DEFAULT_THEME
const listeners = new Set<() => void>()

function emitChange() {
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function getSnapshot(): ThemeMode {
  return currentTheme
}

function getServerSnapshot(): ThemeMode {
  return DEFAULT_THEME
}

function setThemeInternal(next: ThemeMode) {
  currentTheme = next
  applyThemeToDom(next)
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next)
    } catch {
      // 忽略本地存储被禁用时的异常
    }
  }
  emitChange()
}

export function useTheme() {
  const theme = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)

  useEffect(() => {
    const stored = readStoredTheme()
    if (stored !== currentTheme) {
      currentTheme = stored
      emitChange()
    }
    applyThemeToDom(stored)

    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY) return
      const next: ThemeMode = event.newValue === 'dark' ? 'dark' : DEFAULT_THEME
      if (next !== currentTheme) {
        currentTheme = next
        applyThemeToDom(next)
        emitChange()
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const setTheme = useCallback((mode: ThemeMode) => {
    setThemeInternal(mode)
  }, [])

  const toggleTheme = useCallback(() => {
    setThemeInternal(currentTheme === 'dark' ? 'light' : 'dark')
  }, [])

  return { theme, setTheme, toggleTheme }
}
