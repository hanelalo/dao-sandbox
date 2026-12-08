import {
  AlertTriangle,
  Check,
  GitBranch,
  GitCommitHorizontal,
  GitFork,
  History,
  Loader2,
  Plus,
  RotateCcw,
  Save,
  Trash2,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { api } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  CommitDiffResult,
  CommitInfo,
  HistoryOverview,
} from '@/types/api'

type ConfirmAction =
  | { kind: 'restore'; sha: string; label: string }
  | { kind: 'switch'; branch: string }
  | { kind: 'delete'; branch: string }

const OPERATION_LABELS: Record<string, string> = {
  initial: '初始基线',
  create_scene: '建场',
  patch_scene: '场内改局',
  inject: '天道注入',
  undo_turn: '撤回轮次',
  regenerate_turn: '重骰轮次',
  settle: '喊卡结算',
  timeskip: '宏观快进',
  create_character: '新建角色',
  delete_character: '删除角色',
  reset_world: '重置世界',
  pre_reset: '重置前快照',
  update_presets: '更新预设',
  manual: '手动检查点',
  write_chapter: '生成章节',
  edit_chapter: '精修章节',
  delete_chapter: '删除章节',
  pre_activate: '激活前快照',
  activate: '激活模板',
  pre_restore: '回滚前快照',
  restore: '回滚',
  branch: '分支',
  unknown: '未知',
}

export function HistoryDialog() {
  const open = useSandboxStore((state) => state.historyOpen)
  const setOpen = useSandboxStore((state) => state.setHistoryOpen)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const isGenerating = useSandboxStore((state) => state.isGenerating)
  const isSettling = useSandboxStore((state) => state.isSettling)
  const isInjecting = useSandboxStore((state) => state.isInjecting)
  const isUndoing = useSandboxStore((state) => state.isUndoing)
  const isTimeskipping = useSandboxStore((state) => state.isTimeskipping)
  const busy =
    isGenerating || isSettling || isInjecting || isUndoing || isTimeskipping

  const [overview, setOverview] = useState<HistoryOverview | null>(null)
  const [selectedSha, setSelectedSha] = useState<string | null>(null)
  const [diff, setDiff] = useState<CommitDiffResult | null>(null)
  const [branchName, setBranchName] = useState('')
  const [loading, setLoading] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<ConfirmAction | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const next = await api.getHistory()
      setOverview(next)
      setSelectedSha((current) => {
        if (current && next.commits.some((item) => item.sha === current)) {
          return current
        }
        return next.commits[0]?.sha ?? null
      })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '读取历史失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!open) return
    setConfirm(null)
    setBranchName('')
    void load()
  }, [open, load])

  useEffect(() => {
    if (!open || !selectedSha) {
      setDiff(null)
      return
    }
    let cancelled = false
    api
      .commitDiff(selectedSha)
      .then((result) => {
        if (!cancelled) setDiff(result)
      })
      .catch(() => {
        if (!cancelled) setDiff(null)
      })
    return () => {
      cancelled = true
    }
  }, [open, selectedSha])

  const refreshWorld = async () => {
    const world = await api.getWorld()
    hydrate(world)
  }

  const run = async (task: () => Promise<void>, success: string) => {
    if (busy) return
    setWorking(true)
    setError(null)
    try {
      await task()
      await refreshWorld()
      await load()
      toast.success(success)
      setConfirm(null)
    } catch (reason) {
      const message =
        reason instanceof Error ? reason.message : '时光机操作失败'
      setError(message)
      toast.error(message)
    } finally {
      setWorking(false)
    }
  }

  const commit = overview?.commits.find((item) => item.sha === selectedSha)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[90vh] max-w-5xl flex-col gap-3 overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <span className="seal size-7 text-[10px] leading-none">史</span>
            时光机
          </DialogTitle>
          <DialogDescription>
            故事状态由独立数据仓库 `backend/data/.git` 管理。回滚只写故事文件，不触碰 Prompt、模板、usage 或导出物。
          </DialogDescription>
        </DialogHeader>

        {overview && !overview.git_available ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            <AlertTriangle className="mr-1 inline size-3" />
            Git 不可用，时光机已降级；其他功能不受影响。
          </div>
        ) : null}

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Badge variant="secondary" className="normal-case tracking-normal">
            <GitBranch className="size-2.5" />
            {overview?.current_branch ?? '—'}
          </Badge>
          {overview?.dirty ? (
            <Badge variant="cinnabar" className="normal-case tracking-normal">
              <AlertTriangle className="size-2.5" />
              有未提交变更（{overview.dirty_files.length}）
            </Badge>
          ) : (
            <Badge variant="jade" className="normal-case tracking-normal">
              <Check className="size-2.5" />
              工作区干净
            </Badge>
          )}
          <div className="ml-auto flex items-center gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={() =>
                void run(
                  async () => {
                    await api.manualCommit()
                  },
                  '已保存检查点',
                )
              }
              disabled={busy || working || !overview?.git_available}
            >
              <Save className="size-3" />
              保存当前进度
            </Button>
            <Button variant="ghost" size="icon-sm" onClick={() => void load()}>
              <History className={cn('size-3.5', loading && 'animate-pulse')} />
            </Button>
          </div>
        </div>

        {error ? (
          <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.07] px-3 py-2 text-[11px] text-[hsl(var(--cinnabar-bright))]">
            {error}
          </div>
        ) : null}

        {confirm ? (
          <ConfirmPanel
            action={confirm}
            busy={working}
            onCancel={() => setConfirm(null)}
            onConfirm={() => {
              if (confirm.kind === 'restore') {
                void run(
                  async () => {
                    await api.restoreCommit(confirm.sha)
                  },
                  '已回滚到所选提交',
                )
              } else if (confirm.kind === 'switch') {
                void run(
                  async () => {
                    await api.switchBranch(confirm.branch)
                  },
                  `已切换到分支 ${confirm.branch}`,
                )
              } else {
                void run(
                  async () => {
                    await api.deleteBranch(confirm.branch, true)
                  },
                  `已删除分支 ${confirm.branch}`,
                )
              }
            }}
          />
        ) : null}

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 md:grid-cols-[230px_1fr_260px]">
          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex items-center justify-between">
              <span className="text-[9px] uppercase tracking-[0.22em] text-muted-foreground/45">
                Branches
              </span>
            </div>
            <div className="space-y-1 overflow-y-auto rounded-sm border border-border/60 p-1">
              {(overview?.branches ?? []).map((branch) => (
                <div
                  key={branch.name}
                  className={cn(
                    'rounded-[2px] border px-2 py-1.5',
                    branch.is_current
                      ? 'border-gold/40 bg-gold/[0.06]'
                      : 'border-transparent',
                  )}
                >
                  <div className="flex items-center gap-1.5">
                    <GitBranch className="size-3 text-gold/60" />
                    <span className="min-w-0 flex-1 truncate text-[11.5px] text-foreground/85">
                      {branch.name}
                    </span>
                    <span className="font-mono text-[9px] text-muted-foreground/40">
                      {branch.short_sha}
                    </span>
                  </div>
                  {!branch.is_current ? (
                    <div className="mt-1 flex gap-1">
                      <button
                        type="button"
                        disabled={busy || working}
                        onClick={() =>
                          setConfirm({ kind: 'switch', branch: branch.name })
                        }
                        className="text-[9.5px] text-gold/70 hover:text-gold disabled:opacity-40"
                      >
                        切换到此分支
                      </button>
                      <span className="text-gold/20">·</span>
                      <button
                        type="button"
                        disabled={busy || working}
                        onClick={() =>
                          setConfirm({ kind: 'delete', branch: branch.name })
                        }
                        className="text-[9.5px] text-cinnabar/70 hover:text-cinnabar disabled:opacity-40"
                      >
                        删除
                      </button>
                    </div>
                  ) : (
                    <div className="mt-1 text-[9px] uppercase tracking-[0.18em] text-gold/50">
                      当前 HEAD
                    </div>
                  )}
                </div>
              ))}
            </div>
            <Separator className="bg-border/50" />
            <div className="space-y-1.5">
              <Input
                value={branchName}
                onChange={(event) => setBranchName(event.target.value)}
                placeholder="新分支名"
                className="h-8 font-mono text-[11px]"
              />
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                disabled={
                  busy ||
                  working ||
                  !selectedSha ||
                  !branchName.trim()
                }
                onClick={() =>
                  void run(
                    async () => {
                      if (!selectedSha) return
                      await api.createBranch(branchName.trim(), selectedSha)
                      setBranchName('')
                    },
                    '已从所选提交创建分支',
                  )
                }
              >
                <Plus className="size-3" />
                从此提交开分支
              </Button>
            </div>
          </div>

          <div className="flex min-h-0 flex-col">
            <div className="mb-1 flex items-center justify-between">
              <span className="text-[9px] uppercase tracking-[0.22em] text-muted-foreground/45">
                Commits
              </span>
              <span className="text-[9px] text-muted-foreground/35">
                {overview?.commits.length ?? 0} 条
              </span>
            </div>
            <div className="min-h-0 flex-1 space-y-1 overflow-y-auto rounded-sm border border-border/60 p-1">
              {(overview?.commits ?? []).map((item) => (
                <CommitRow
                  key={item.sha}
                  commit={item}
                  selected={item.sha === selectedSha}
                  onSelect={() => setSelectedSha(item.sha)}
                />
              ))}
              {overview && overview.commits.length === 0 ? (
                <p className="px-3 py-6 text-center text-[11px] text-muted-foreground/45">
                  暂无提交。
                </p>
              ) : null}
            </div>
          </div>

          <div className="flex min-h-0 flex-col">
            <span className="mb-1 text-[9px] uppercase tracking-[0.22em] text-muted-foreground/45">
              Detail
            </span>
            <div className="min-h-0 flex-1 overflow-y-auto rounded-sm border border-border/60 p-3">
              {commit ? (
                <div className="space-y-3">
                  <div>
                    <div className="font-display text-[13px] tracking-wide text-foreground/90">
                      {commit.summary || commit.operation}
                    </div>
                    <div className="mt-1 font-mono text-[9.5px] text-muted-foreground/45">
                      {commit.sha}
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5 text-[10px]">
                    <Field label="操作" value={commit.operation} />
                    <Field
                      label="天数"
                      value={commit.day === null ? '—' : String(commit.day)}
                    />
                    <Field label="场景" value={commit.scene_id ?? '—'} />
                    <Field
                      label="时间"
                      value={formatDate(commit.committed_at)}
                    />
                    <Field
                      label="schema"
                      value={commit.schema_version ?? '—'}
                    />
                    <Field
                      label="prompt_rev"
                      value={commit.prompt_rev ?? '—'}
                    />
                  </div>
                  <Separator className="bg-border/50" />
                  <div className="space-y-1">
                    <div className="text-[9px] uppercase tracking-[0.2em] text-muted-foreground/40">
                      Changed files
                    </div>
                    {diff && diff.files.length > 0 ? (
                      diff.files.map((file) => (
                        <div
                          key={file.path}
                          className="flex items-center gap-1.5 text-[10px]"
                        >
                          <span className="w-4 font-mono text-gold/60">
                            {file.status}
                          </span>
                          <span className="min-w-0 flex-1 truncate text-muted-foreground/70">
                            {file.path}
                          </span>
                          <span className="font-mono text-[9px] text-jade/60">
                            +{file.additions ?? 0}
                          </span>
                          <span className="font-mono text-[9px] text-cinnabar/60">
                            -{file.deletions ?? 0}
                          </span>
                        </div>
                      ))
                    ) : (
                      <p className="text-[10px] text-muted-foreground/40">
                        无文件变更或无法读取 diff。
                      </p>
                    )}
                  </div>
                  <Button
                    variant="gold"
                    size="sm"
                    className="w-full"
                    disabled={busy || working}
                    onClick={() =>
                      setConfirm({
                        kind: 'restore',
                        sha: commit.sha,
                        label: commit.summary || commit.short_sha,
                      })
                    }
                  >
                    <RotateCcw className="size-3" />
                    回滚到此
                  </Button>
                  <p className="text-[9px] leading-relaxed text-muted-foreground/40">
                    回滚会先自动提交当前状态，再通过事务写入故事树；失败自动回滚。Prompt 覆盖不会被改动。
                  </p>
                </div>
              ) : (
                <p className="py-6 text-center text-[11px] text-muted-foreground/45">
                  选择一个提交查看详情。
                </p>
              )}
            </div>
          </div>
        </div>

        {busy ? (
          <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground/50">
            <Loader2 className="size-3 animate-spin" />
            推演 / 结算 / 注入 / 快进进行中，时光机写操作已暂停
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

function CommitRow({
  commit,
  selected,
  onSelect,
}: {
  commit: CommitInfo
  selected: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        'flex w-full items-start gap-2 rounded-[2px] border px-2 py-1.5 text-left transition-colors',
        selected
          ? 'border-gold/40 bg-gold/[0.06]'
          : 'border-transparent hover:border-border/70',
      )}
    >
      <GitCommitHorizontal className="mt-0.5 size-3.5 shrink-0 text-gold/55" />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span className="font-mono text-[9.5px] text-gold/70">
            {commit.short_sha}
          </span>
          <Badge
            variant="secondary"
            className="px-1 py-0 text-[8px] normal-case tracking-normal"
          >
            {OPERATION_LABELS[commit.operation] ?? commit.operation}
          </Badge>
          {commit.day !== null ? (
            <span className="font-mono text-[9px] text-muted-foreground/40">
              d{commit.day}
            </span>
          ) : null}
        </span>
        <span className="mt-0.5 block truncate text-[11px] text-foreground/80">
          {commit.summary || '（无摘要）'}
        </span>
        <span className="mt-0.5 block text-[9px] text-muted-foreground/35">
          {formatDate(commit.committed_at)}
        </span>
      </span>
    </button>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <div className="text-[8.5px] uppercase tracking-[0.16em] text-muted-foreground/35">
        {label}
      </div>
      <div className="truncate font-mono text-[10px] text-muted-foreground/70">
        {value}
      </div>
    </div>
  )
}

function ConfirmPanel({
  action,
  busy,
  onCancel,
  onConfirm,
}: {
  action: ConfirmAction
  busy: boolean
  onCancel: () => void
  onConfirm: () => void
}) {
  const title =
    action.kind === 'restore'
      ? `回滚到 ${action.label}？`
      : action.kind === 'switch'
        ? `切换到分支 ${action.branch}？`
        : `删除分支 ${action.branch}？`
  const body =
    action.kind === 'restore'
      ? '将覆盖当前世界、角色、场景、时间轴与 Lorebook；系统会先自动提交当前状态，失败会自动回滚。'
      : action.kind === 'switch'
        ? '将用目标分支 HEAD 的故事树覆盖当前存档；系统会先提交当前分支状态。'
        : '未合并的分支会被强制删除；该操作不可撤销。'
  return (
    <div className="rounded-sm border border-cinnabar/40 bg-cinnabar/[0.06] px-3 py-2.5">
      <div className="flex items-center gap-1.5 text-[12px] text-[hsl(var(--cinnabar-bright))]">
        <GitFork className="size-3.5" />
        {title}
      </div>
      <p className="mt-1 text-[10.5px] leading-relaxed text-muted-foreground/65">
        {body}
      </p>
      <div className="mt-2 flex items-center gap-2">
        <Button
          variant="destructive"
          size="sm"
          disabled={busy}
          onClick={onConfirm}
        >
          {busy ? (
            <Loader2 className="size-3 animate-spin" />
          ) : action.kind === 'delete' ? (
            <Trash2 className="size-3" />
          ) : (
            <RotateCcw className="size-3" />
          )}
          确认执行
        </Button>
        <Button variant="ghost" size="sm" onClick={onCancel} disabled={busy}>
          取消
        </Button>
      </div>
    </div>
  )
}
