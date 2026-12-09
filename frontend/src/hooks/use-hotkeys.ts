import { useEffect } from 'react'
import {
  getSandboxState,
  isRuntimeBusy,
  selectSceneRuntime,
  useSandboxStore,
} from '@/store/sandbox-store'

interface UseHotkeysOptions {
  runTurn: () => Promise<void>
  toggleAutoPlay: () => void
  focusInject: () => void
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return true
  if (target.isContentEditable) return true
  return target.closest('[contenteditable="true"]') !== null
}

function isAnyModalOpen(): boolean {
  const state = getSandboxState()
  return (
    state.createSceneOpen ||
    state.editSceneOpen ||
    state.createCharOpen ||
    state.settleData !== null ||
    state.writerOpen ||
    state.worldConfigOpen ||
    state.historyOpen ||
    state.usageOpen ||
    state.lorebookOpen ||
    state.templateOpen ||
    state.promptEditorOpen ||
    state.hotkeysOpen ||
    state.tutorialOpen ||
    state.narrativeOpen ||
    state.workbenchOpen ||
    state.proposalsOpen ||
    state.timeskipDialogOpen
  )
}

export function useHotkeys({
  runTurn,
  toggleAutoPlay,
  focusInject,
}: UseHotkeysOptions): void {
  const setActiveView = useSandboxStore((state) => state.setActiveView)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)
  const setHotkeysOpen = useSandboxStore((state) => state.setHotkeysOpen)
  const setTutorialOpen = useSandboxStore((state) => state.setTutorialOpen)

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) {
        return
      }
      if (isEditableElement(event.target)) return

      const state = getSandboxState()
      const isHelpKey = event.key === '?' || (event.key === '/' && event.shiftKey)
      if (isHelpKey) {
        event.preventDefault()
        if (!isAnyModalOpen() || state.hotkeysOpen) {
          setHotkeysOpen(!state.hotkeysOpen)
        }
        return
      }

      if (event.key === 'h' || event.key === 'H') {
        if (!isAnyModalOpen() || state.tutorialOpen) {
          event.preventDefault()
          setTutorialOpen(!state.tutorialOpen)
        }
        return
      }

      if (isAnyModalOpen()) return

      if (event.key === '1') {
        event.preventDefault()
        setActiveView('MACRO')
        return
      }
      if (event.key === '2') {
        event.preventDefault()
        setActiveView('MICRO')
        return
      }

      const currentRt = selectSceneRuntime(state, state.currentSceneId)
      const busy = state.isTimeskipping || isRuntimeBusy(currentRt)
      const activeScene = state.scenes.find(
        (scene) =>
          scene.scene_id === state.currentSceneId && scene.status === 'ACTIVE',
      )

      if (event.code === 'Space' || event.key === ' ') {
        if (state.activeView !== 'MICRO' || !activeScene) return
        event.preventDefault()
        if (currentRt.isAutoPlaying) {
          toggleAutoPlay()
        } else if (!busy) {
          void runTurn()
        }
        return
      }

      if (event.key === 'i' || event.key === 'I') {
        if (state.activeView !== 'MICRO' || !activeScene) return
        event.preventDefault()
        focusInject()
        return
      }

      if (event.key === 'n' || event.key === 'N') {
        if (state.isTimeskipping) {
          return
        }
        event.preventDefault()
        openCreateScene()
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [focusInject, openCreateScene, runTurn, setActiveView, setHotkeysOpen, setTutorialOpen, toggleAutoPlay])
}
