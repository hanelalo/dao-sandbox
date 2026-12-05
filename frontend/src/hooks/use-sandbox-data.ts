import { useCallback, useEffect } from 'react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { useSandboxStore } from '@/store/sandbox-store'

const BOOT_HINT =
  '无法连接 FastAPI 后端。请先在 backend/ 下运行：uvicorn app.main:app --reload --port 9000'

export function useSandboxData() {
  const hydrate = useSandboxStore((state) => state.hydrate)
  const setLoadError = useSandboxStore((state) => state.setLoadError)
  const setLoading = useSandboxStore((state) => state.setLoading)

  const refresh = useCallback(async () => {
    try {
      const overview = await api.getWorld()
      hydrate(overview)
    } catch (error) {
      setLoadError(
        error instanceof Error ? `${error.message}\n${BOOT_HINT}` : BOOT_HINT,
      )
      if (useSandboxStore.getState().world) {
        toast.error(
          error instanceof Error ? `刷新存档失败：${error.message}` : '刷新存档失败',
        )
      }
    }
  }, [hydrate, setLoadError])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api
      .getWorld()
      .then((overview) => {
        if (!cancelled) hydrate(overview)
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setLoadError(
          error instanceof Error
            ? `${error.message}\n${BOOT_HINT}`
            : BOOT_HINT,
        )
      })
    return () => {
      cancelled = true
    }
  }, [hydrate, setLoadError, setLoading])

  return { refresh }
}
