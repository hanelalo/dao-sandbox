import { Check, Inbox, Loader2, Trash2, X } from 'lucide-react'
import { useState } from 'react'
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
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useSandboxStore } from '@/store/sandbox-store'
import type { Proposal, ProposalKind, ProposalStatus } from '@/types/api'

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
  const setProposals = useSandboxStore((state) => state.setProposals)
  const upsertProposal = useSandboxStore((state) => state.upsertProposal)
  const hydrate = useSandboxStore((state) => state.hydrate)
  const powerSystem = useSandboxStore((state) => state.powerSystem)

  const [statusFilter, setStatusFilter] = useState<'all' | ProposalStatus>(
    'pending',
  )
  const [kindFilter, setKindFilter] = useState<'all' | ProposalKind>('all')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [breakthroughTiers, setBreakthroughTiers] = useState<
    Record<string, string>
  >({})

  const filtered = proposals.filter((item) => {
    if (statusFilter !== 'all' && item.status !== statusFilter) return false
    if (kindFilter !== 'all' && item.kind !== kindFilter) return false
    return true
  })

  const refreshWorld = async () => {
    const overview = await api.getWorld()
    hydrate(overview)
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

  const pendingCount = proposals.filter((p) => p.status === 'pending').length

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[86vh] max-w-3xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <Inbox className="size-4 text-gold" />
            天道提案队列（待审批 {pendingCount}）
          </DialogTitle>
          <DialogDescription>
            来自世界模拟、规则护栏与场景结算的所有高影响变更均在此汇总，确认后原子落盘并记入事件库。
          </DialogDescription>
        </DialogHeader>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2.5">
          <div className="flex items-center gap-1">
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

        <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
          {filtered.length === 0 ? (
            <div className="py-12 text-center text-[12px] text-muted-foreground/55">
              当前筛选条件下暂无提案记录
            </div>
          ) : (
            filtered.map((prop) => {
              const isBusy = busyId === prop.id
              const needsManualTier =
                prop.status === 'pending' &&
                prop.kind === 'breakthrough' &&
                !prop.payload.target_realm_id &&
                !prop.payload.new_tier
              return (
                <div
                  key={prop.id}
                  className="rounded-sm border border-border/75 bg-white/[0.02] p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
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

        <DialogFooter className="shrink-0 border-t border-border/60 pt-3">
          <Button variant="outline" onClick={() => setOpen(false)}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
