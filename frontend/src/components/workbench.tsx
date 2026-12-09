import { AlertOctagon, Loader2, RotateCcw } from 'lucide-react'
import { useCallback, useState } from 'react'
import { Button } from '@/components/ui/button'
import { DivineConsole } from '@/components/divine-console'
import { InspectorPanel } from '@/components/inspector-panel'
import { LeftPanel } from '@/components/left-panel'
import { MacroTimeline } from '@/components/macro-timeline'
import { MicroStage } from '@/components/micro-stage'
import { TopBar } from '@/components/top-bar'
import { CreateCharacterDialog } from '@/components/modals/create-character-dialog'
import { CreateSceneDialog } from '@/components/modals/create-scene-dialog'
import { EditSceneDialog } from '@/components/modals/edit-scene-dialog'
import { HistoryDialog } from '@/components/modals/history-dialog'
import { HotkeysDialog } from '@/components/modals/hotkeys-dialog'
import { LorebookDialog } from '@/components/modals/lorebook-dialog'
import { NarrativeDialog } from '@/components/modals/narrative-dialog'
import { PromptEditorDialog } from '@/components/modals/prompt-editor-dialog'
import { ProposalsDialog } from '@/components/modals/proposals-dialog'
import { SettleDialog } from '@/components/modals/settle-dialog'
import { TemplateDialog } from '@/components/modals/template-dialog'
import { TimeskipDialog } from '@/components/modals/timeskip-dialog'
import { TutorialDialog } from '@/components/modals/tutorial-dialog'
import { UsageDialog } from '@/components/modals/usage-dialog'
import { WorldConfigDialog } from '@/components/modals/world-config-dialog'
import { WorldWorkbenchDialog } from '@/components/modals/world-workbench-dialog'
import { WriterRoomDialog } from '@/components/modals/writer-room-dialog'
import { useHotkeys } from '@/hooks/use-hotkeys'
import { useSandboxData } from '@/hooks/use-sandbox-data'
import { useStageRunner } from '@/hooks/use-stage-runner'
import { useSandboxStore } from '@/store/sandbox-store'

export function Workbench() {
  const { refresh } = useSandboxData()
  const runner = useStageRunner()
  const [refreshing, setRefreshing] = useState(false)

  const world = useSandboxStore((state) => state.world)
  const activeView = useSandboxStore((state) => state.activeView)
  const loading = useSandboxStore((state) => state.loading)
  const loadError = useSandboxStore((state) => state.loadError)

  const focusInject = useCallback(() => {
    const element = document.getElementById('divine-inject-input')
    if (element instanceof HTMLTextAreaElement) {
      element.focus()
    }
  }, [])

  useHotkeys({
    runTurn: runner.runTurn,
    toggleAutoPlay: runner.toggleAutoPlay,
    focusInject,
  })

  const handleRefresh = async () => {
    setRefreshing(true)
    await refresh()
    setRefreshing(false)
  }

  if (loading && !world) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-6 bg-background">
        <div className="relative flex size-24 items-center justify-center">
          <span className="absolute inset-0 animate-ping rounded-full border border-gold/15" />
          <span className="absolute inset-3 rounded-full border border-gold/25" />
          <span className="seal size-12 text-sm leading-none">天机</span>
        </div>
        <div className="text-center">
          <p className="font-display text-lg tracking-[0.3em] text-gold/70">
            推演天道
          </p>
          <p className="mt-2 flex items-center justify-center gap-2 text-[10px] uppercase tracking-[0.24em] text-muted-foreground/40">
            <Loader2 className="size-3 animate-spin" />
            connecting to local archive
          </p>
        </div>
      </div>
    )
  }

  if (loadError && !world) {
    return (
      <div className="flex h-screen items-center justify-center px-6">
        <div className="w-full max-w-lg rounded-sm border border-cinnabar/30 bg-cinnabar/[0.04] p-6">
          <div className="flex items-center gap-2 text-[hsl(var(--cinnabar-bright))]">
            <AlertOctagon className="size-5" />
            <h1 className="font-display text-lg tracking-[0.12em]">
              天机中断
            </h1>
          </div>
          <pre className="mt-3 whitespace-pre-wrap font-sans text-[12px] leading-relaxed text-muted-foreground/75">
            {loadError}
          </pre>
          <Button
            variant="gold"
            className="mt-5"
            onClick={() => void handleRefresh()}
            disabled={refreshing}
          >
            {refreshing ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RotateCcw className="size-3.5" />
            )}
            重新连接
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <TopBar refreshing={refreshing} onRefresh={() => void handleRefresh()} />

      <div className="flex min-h-0 flex-1">
        <LeftPanel />
        <div className="flex min-w-0 flex-1 flex-col">
          <main className="relative min-h-0 flex-1 overflow-hidden">
            {activeView === 'MACRO' ? (
              <MacroTimeline
                onQuickTimeskip={(days) => {
                  useSandboxStore.getState().openTimeskipDialog(days)
                }}
              />
            ) : (
              <MicroStage
                onRetry={() => {
                  void runner.runTurn()
                }}
                onUndo={() => {
                  void runner.undoLastTurn()
                }}
                onRegenerate={(options) => {
                  void runner.regenerateLastTurn(options)
                }}
                onSuspend={(sceneId) => {
                  void runner.suspendScene(sceneId)
                }}
                onResume={(sceneId) => {
                  void runner.resumeScene(sceneId)
                }}
              />
            )}
          </main>
          <DivineConsole
            runTurn={runner.runTurn}
            toggleAutoPlay={runner.toggleAutoPlay}
            submitInject={runner.submitInject}
            settleScene={runner.settleScene}
            runTimeskip={runner.runTimeskip}
          />
        </div>
        <InspectorPanel />
      </div>

      <CreateCharacterDialog />
      <CreateSceneDialog />
      <EditSceneDialog />
      <SettleDialog />
      <WorldConfigDialog />
      <WriterRoomDialog />
      <UsageDialog />
      <HistoryDialog />
      <LorebookDialog />
      <TemplateDialog />
      <PromptEditorDialog />
      <HotkeysDialog />
      <TimeskipDialog onConfirm={runner.runSimTimeskip} />
      <ProposalsDialog />
      <NarrativeDialog />
      <WorldWorkbenchDialog />
      <TutorialDialog />
    </div>
  )
}
