import { Check, CheckCheck, Inbox, Loader2, Swords, Trash2, X, XCircle } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  InboxHookItem,
  Proposal,
  ProposalKind,
  ProposalStatus,
} from '@/types/api'

const KIND_LABELS: Record<ProposalKind, string> = {
  death: '角色死亡',
  item_transfer: '物品易主',
  breakthrough: '境界突破',
  faction_relation: '势力外交',
  faction_membership: '势力成员',
  publicize_fact: '事实公开',
  evolution: '质变蜕变',
}

export function ProposalsDialog() {
  const open = useSandboxStore((state) => state.proposalsOpen)
  const setOpen = useSandboxStore((state) => state.setProposalsOpen)
  const proposals = useSandboxStore((state) => state.proposals)
  const timeline = useSandboxStore((state) => state.timeline)
  const characters = useSandboxStore((state) => state.characters)
  const setProposals = useSandboxStore((state) => state.setProposals)
  const upsertProposal = useSandboxStore((state) => state.upsertProposal)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const powerSystem = useSandboxStore((state) => state.powerSystem)
  const openCreateScene = useSandboxStore((state) => state.openCreateScene)

  const [tab, setTab] = useState<'proposals' | 'hooks'>('proposals')
  const [statusFilter, setStatusFilter] = useState<'all' | ProposalStatus>(
    'pending',
  )
  const [kindFilter, setKindFilter] = useState<'all' | ProposalKind>('all')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [batchBusy, setBatchBusy] = useState(false)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [breakthroughTiers, setBreakthroughTiers] = useState<
    Record<string, string>
  >({})
  const [inboxHooks, setInboxHooks] = useState<InboxHookItem[]>([])
  const [loadingInbox, setLoadingInbox] = useState(false)

  useEffect(() => {
    if (!open) return
    setSelectedIds([])
    let active = true
    setLoadingInbox(true)
    void api
      .getInbox()
      .then((res) => {
        if (!active) return
        setInboxHooks(res.hooks)
        if (res.pending_proposals.length > 0) {
          const existingIds = new Set(res.pending_proposals.map((p) => p.id))
          const nonPending = proposals.filter((p) => !existingIds.has(p.id))
          setProposals([...res.pending_proposals, ...nonPending])
        }
      })
      .catch(() => {
        if (!active) return
        const fallback: InboxHookItem[] = []
        for (const entry of timeline) {
          for (const hook of entry.conflict_hooks ?? []) {
            fallback.push({
              entry_id: entry.id,
              entry_day: entry.end_day,
              hook,
            })
          }
        }
        setInboxHooks(fallback.reverse())
      })
      .finally(() => {
        if (active) setLoadingInbox(false)
      })
    return () => {
      active = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const filtered = useMemo(
    () =>
      proposals.filter((item) => {
        if (statusFilter !== 'all' && item.status !== statusFilter) return false
        if (kindFilter !== 'all' && item.kind !== kindFilter) return false
        return true
      }),
    [proposals, statusFilter, kindFilter],
  )

  const selectablePending = useMemo(
    () => filtered.filter((item) => item.status === 'pending'),
    [filtered],
  )

  const charNameMap = useMemo(
    () => new Map(characters.map((c) => [c.id, c.immutable_core.name])),
    [characters],
  )

  const pendingCount = proposals.filter(
    (item) => item.status === 'pending',
  ).length

  const refreshWorld = async () => {
    const overview = await api.getWorld()
    hydrate(overview)
  }

  const toggleSelect = (proposalId: string) => {
    setSelectedIds((prev) =>
      prev.includes(proposalId)
        ? prev.filter((id) => id !== proposalId)
        : [...prev, proposalId],
    )
  }

  const toggleSelectAllPending = () => {
    const visibleIds = selectablePending.map((p) => p.id)
    if (visibleIds.length === 0) return
    const allSelected = visibleIds.every((id) => selectedIds.includes(id))
    if (allSelected) {
      setSelectedIds((prev) => prev.filter((id) => !visibleIds.includes(id)))
    } else {
      setSelectedIds(Array.from(new Set([...selectedIds, ...visibleIds])))
    }
  }

  const handleResolve = async (
    proposal: Proposal,
    decision: 'accept' | 'reject',
  ) => {
    setBusyId(proposal.id)
    try {
      let overridePayload: Record<string, unknown> | null = null
      if (decision === 'accept' && proposal.kind === 'breakthrough') {
        const manualTier = (breakthroughTiers[proposal.id] ?? '').trim()
        if (manualTier) {
          overridePayload = { new_tier: manualTier }
        }
      }
      const res = await api.resolveProposal(proposal.id, {
        decision,
        override_payload: overridePayload,
      })
      upsertProposal(res.proposal)
      setSelectedIds((prev) => prev.filter((id) => id !== proposal.id))
      await refreshWorld()
      toast.success(
        decision === 'accept'
          ? `已采纳提案：${proposal.title}`
          : `已驳回提案：${proposal.title}`,
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '审批提案失败')
    } finally {
      setBusyId(null)
    }
  }

  const handleBatchResolve = async (decision: 'accept' | 'reject') => {
    const targetIds = selectedIds.filter((id) =>
      proposals.some((p) => p.id === id && p.status === 'pending'),
    )
    if (targetIds.length === 0) {
      toast.error('请先勾选待审批提案')
      return
    }
    setBatchBusy(true)
    try {
      const items = targetIds.map((id) => {
        const prop = proposals.find((p) => p.id === id)
        let overridePayload: Record<string, unknown> | null = null
        if (
          decision === 'accept' &&
          prop?.kind === 'breakthrough' &&
          (breakthroughTiers[id] ?? '').trim()
        ) {
          overridePayload = {
            new_tier: (breakthroughTiers[id] ?? '').trim(),
          }
        }
        return {
          proposal_id: id,
          decision,
          override_payload: overridePayload,
        }
      })
      const res = await api.batchResolveProposals({ items })
      await refreshWorld()
      setSelectedIds([])
      if (res.failed.length > 0) {
        toast.warning(
          `批量处理完成：成功 ${res.resolved_ids.length} 项，失败 ${res.failed.length} 项（${res.failed[0]?.error ?? ''}）`,
        )
      } else {
        toast.success(
          `已批量${decision === 'accept' ? '采纳' : '驳回'} ${res.resolved_ids.length} 项提案`,
        )
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '批量审批失败')
    } finally {
      setBatchBusy(false)
    }
  }

  const handleDelete = async (proposal: Proposal) => {
    setBusyId(proposal.id)
    try {
      await api.deleteProposal(proposal.id, false)
      setProposals(proposals.filter((item) => item.id !== proposal.id))
      toast.success('已清理历史提案')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除提案失败')
    } finally {
      setBusyId(null)
    }
  }

  const handleLaunchHookScene = (item: InboxHookItem) => {
    const { hook } = item
    setOpen(false)
    openCreateScene({
      arc_id: hook.arc_id ?? undefined,
      participants: hook.participant_ids,
      location: hook.location_name,
      location_id: hook.location_id ?? undefined,
      initial_conflict: hook.initial_conflict,
      hidden_truth: hook.suggested_hidden_truth ?? undefined,
    })
  }

  const selectedPendingCount = selectedIds.filter((id) =>
    proposals.some((p) => p.id === id && p.status === 'pending'),
  ).length

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[86vh] max-w-3xl flex-col overflow-hidden">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Inbox className="size-4 text-gold" />
            天道收件箱（待审批 {pendingCount} · 冲突钩子 {inboxHooks.length}）
          </DialogTitle>
          <DialogDescription>
            汇总世界模拟、规则护栏与场景结算的高影响提案（支持多选批量审批）与世界演算冲突钩子，一键预填开台。
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(v) => setTab(v as 'proposals' | 'hooks')}
          className="flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          <TabsList className="w-fit shrink-0">
            <TabsTrigger value="proposals">
              待审提案 ({pendingCount})
            </TabsTrigger>
            <TabsTrigger value="hooks">
              冲突钩子 ({inboxHooks.length})
            </TabsTrigger>
          </TabsList>

          <TabsContent
            value="proposals"
            className="mt-3 flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden"
          >
            <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2.5">
              <div className="flex flex-wrap items-center gap-1">
                {(['pending', 'accepted', 'rejected', 'all'] as const).map(
                  (st) => (
                    <button
                      key={st}
                      type="button"
                      onClick={() => setStatusFilter(st)}
                      className={cn(
                        'rounded-sm border px-2.5 py-1 text-[11px] transition-colors',
                        statusFilter === st
                          ? 'border-gold/50 bg-gold/10 text-gold'
                          : 'border-border/60 text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {st === 'pending'
                        ? `待审批 (${pendingCount})`
                        : st === 'accepted'
                          ? '已采纳'
                          : st === 'rejected'
                            ? '已驳回'
                            : '全部'}
                    </button>
                  ),
                )}
              </div>
              <select
                value={kindFilter}
                onChange={(e) =>
                  setKindFilter(e.target.value as 'all' | ProposalKind)
                }
                className="h-7 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
              >
                <option value="all">全部类型</option>
                {Object.entries(KIND_LABELS).map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </select>
            </div>

            {selectablePending.length > 0 ? (
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-sm border border-border/60 bg-white/[0.02] px-2.5 py-1.5">
                <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-6 px-2 text-[11px]"
                    onClick={toggleSelectAllPending}
                  >
                    {selectablePending.every((p) => selectedIds.includes(p.id))
                      ? '取消全选待审'
                      : `全选待审 (${selectablePending.length})`}
                  </Button>
                  <span>已选 {selectedPendingCount} 项</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-6 px-2 text-[11px]"
                    disabled={batchBusy || selectedPendingCount === 0}
                    onClick={() => void handleBatchResolve('reject')}
                  >
                    <XCircle className="size-3" />
                    批量驳回
                  </Button>
                  <Button
                    type="button"
                    variant="gold"
                    size="sm"
                    className="h-6 px-2 text-[11px]"
                    disabled={batchBusy || selectedPendingCount === 0}
                    onClick={() => void handleBatchResolve('accept')}
                  >
                    {batchBusy ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <CheckCheck className="size-3" />
                    )}
                    批量采纳 ({selectedPendingCount})
                  </Button>
                </div>
              </div>
            ) : null}

            <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
              {filtered.length === 0 ? (
                <div className="py-12 text-center text-[12px] text-muted-foreground/55">
                  当前筛选条件下暂无提案记录
                </div>
              ) : (
                filtered.map((prop) => {
                  const isBusy = busyId === prop.id || batchBusy
                  const checked = selectedIds.includes(prop.id)
                  const needsManualTier =
                    prop.status === 'pending' &&
                    prop.kind === 'breakthrough' &&
                    !prop.payload.target_realm_id &&
                    !prop.payload.new_tier
                  return (
                    <div
                      key={prop.id}
                      className={cn(
                        'rounded-sm border bg-white/[0.02] p-3',
                        checked ? 'border-gold/50 bg-gold/[0.04]' : 'border-border/75',
                      )}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        {prop.status === 'pending' ? (
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleSelect(prop.id)}
                            aria-label={`选择提案 ${prop.title}`}
                            className="size-3.5 accent-gold"
                          />
                        ) : null}
                        <Badge variant="default" className="text-[10px]">
                          {KIND_LABELS[prop.kind] ?? prop.kind}
                        </Badge>
                        <Badge variant="secondary" className="text-[9.5px]">
                          {prop.source}
                        </Badge>
                        <span className="font-mono text-[10px] text-muted-foreground/50">
                          第 {prop.created_day} 天 · {prop.id}
                        </span>
                        <span
                          className={cn(
                            'ml-auto text-[10px] font-medium',
                            prop.status === 'pending'
                              ? 'text-gold'
                              : prop.status === 'accepted'
                                ? 'text-jade'
                                : 'text-muted-foreground/50',
                          )}
                        >
                          {prop.status === 'pending'
                            ? '待审批'
                            : prop.status === 'accepted'
                              ? `已采纳（第 ${prop.resolved_day ?? '—'} 天）`
                              : `已驳回（第 ${prop.resolved_day ?? '—'} 天）`}
                        </span>
                      </div>

                      <div className="mt-1.5 text-[13px] font-medium text-foreground/90">
                        {prop.title}
                      </div>
                      <p className="mt-0.5 text-[11.5px] leading-relaxed text-muted-foreground/80">
                        {prop.summary}
                      </p>
                      {prop.reason ? (
                        <p className="mt-1 text-[10.5px] text-muted-foreground/60">
                          缘由：{prop.reason}
                        </p>
                      ) : null}

                      {needsManualTier ? (
                        <div className="mt-2 flex items-center gap-2">
                          <Input
                            value={breakthroughTiers[prop.id] ?? ''}
                            onChange={(e) =>
                              setBreakthroughTiers({
                                ...breakthroughTiers,
                                [prop.id]: e.target.value,
                              })
                            }
                            placeholder={
                              powerSystem
                                ? '输入突破后的新境界名（须不同于当前）'
                                : '填写突破后的新境界名'
                            }
                            className="h-7 flex-1 text-[11px]"
                          />
                        </div>
                      ) : null}

                      <div className="mt-2.5 flex items-center justify-end gap-2">
                        {prop.status === 'pending' ? (
                          <>
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => void handleResolve(prop, 'reject')}
                            >
                              <X className="size-3.5" />
                              驳回
                            </Button>
                            <Button
                              variant="gold"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => void handleResolve(prop, 'accept')}
                            >
                              {isBusy ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Check className="size-3.5" />
                              )}
                              采纳生效
                            </Button>
                          </>
                        ) : (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => void handleDelete(prop)}
                            className="text-muted-foreground/60 hover:text-cinnabar"
                          >
                            <Trash2 className="size-3" />
                            清理
                          </Button>
                        )}
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          </TabsContent>

          <TabsContent
            value="hooks"
            className="mt-3 min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1"
          >
            {loadingInbox ? (
              <div className="flex items-center justify-center gap-2 py-12 text-[12px] text-muted-foreground">
                <Loader2 className="size-4 animate-spin" />
                正在加载冲突钩子...
              </div>
            ) : inboxHooks.length === 0 ? (
              <div className="py-12 text-center text-[12px] text-muted-foreground/55">
                暂无尚未开台的冲突钩子，快进世界模拟或创建近期约定后将在此汇聚。
              </div>
            ) : (
              inboxHooks.map((item) => {
                const { hook } = item
                return (
                  <div
                    key={`${item.entry_id}-${hook.id}`}
                    className="rounded-sm border border-border/75 bg-white/[0.02] p-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge
                        variant={hook.priority >= 4 ? 'cinnabar' : 'default'}
                        className="text-[10px]"
                      >
                        优先级 {hook.priority}
                      </Badge>
                      <Badge variant="outline" className="text-[10px]">
                        {hook.kind}
                      </Badge>
                      <span className="font-mono text-[10px] text-muted-foreground/60">
                        第 {hook.created_day} 天 · {hook.location_name || '未定地点'}
                      </span>
                    </div>
                    <div className="mt-1.5 text-[13px] font-medium text-foreground/90">
                      {hook.title}
                    </div>
                    <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground/80">
                      {hook.initial_conflict}
                    </p>
                    {hook.participant_ids.length > 0 ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {hook.participant_ids.map((cid) => (
                          <Badge key={cid} variant="secondary" className="text-[10px]">
                            {charNameMap.get(cid) ?? cid}
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                    <div className="mt-2.5 flex justify-end">
                      <Button
                        type="button"
                        variant="gold"
                        size="sm"
                        onClick={() => handleLaunchHookScene(item)}
                      >
                        <Swords className="size-3.5" />
                        预填开台
                      </Button>
                    </div>
                  </div>
                )
              })
            )}
          </TabsContent>
        </Tabs>

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button variant="outline" onClick={() => setOpen(false)}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
