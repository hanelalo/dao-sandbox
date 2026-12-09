import {
  BookMarked,
  CalendarClock,
  Check,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-react'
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
import { Label } from '@/components/ui/label'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { useSandboxStore } from '@/store/sandbox-store'
import type { ArcStatus, CommitmentStatus, ThreadStatus } from '@/types/api'

export function NarrativePanelContent() {
  const volumes = useSandboxStore((state) => state.volumes)
  const commitments = useSandboxStore((state) => state.commitments)
  const threads = useSandboxStore((state) => state.threads)
  const characters = useSandboxStore((state) => state.characters)
  const factions = useSandboxStore((state) => state.factions)
  const locations = useSandboxStore((state) => state.locations)
  const facts = useSandboxStore((state) => state.facts)
  const world = useSandboxStore((state) => state.world)
  const hydrate = useSandboxStore((state) => state.hydrate)

  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [volTitle, setVolTitle] = useState('')
  const [volSynopsis, setVolSynopsis] = useState('')
  const [arcVolId, setArcVolId] = useState('')
  const [arcTitle, setArcTitle] = useState('')
  const [arcSynopsis, setArcSynopsis] = useState('')

  const [cmtTitle, setCmtTitle] = useState('')
  const [cmtPartyId, setCmtPartyId] = useState('')
  const [cmtDeadline, setCmtDeadline] = useState('30')
  const [cmtWarnDays, setCmtWarnDays] = useState('7')
  const [cmtStakes, setCmtStakes] = useState('')
  const [cmtLocationId, setCmtLocationId] = useState('')
  const [cmtSecretFactId, setCmtSecretFactId] = useState('')

  const [thrTitle, setThrTitle] = useState('')
  const [thrDesc, setThrDesc] = useState('')
  const [thrArcId, setThrArcId] = useState('')
  const [thrSecretFactId, setThrSecretFactId] = useState('')

  const currentDay = world?.clock.current_day ?? 1
  const reloadAll = async () => {
    hydrate(await api.getWorld())
  }

  const partyName = (id: string) =>
    characters.find((c) => c.id === id)?.immutable_core.name ??
    factions.find((f) => f.id === id)?.name ??
    id

  const handleCreateVolume = async () => {
    if (!volTitle.trim()) return
    setBusyKey('create_vol')
    try {
      await api.createVolume({
        title: volTitle.trim(),
        synopsis: volSynopsis.trim() || null,
      })
      setVolTitle('')
      setVolSynopsis('')
      await reloadAll()
      toast.success('已创建新卷')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '创建卷失败')
    } finally {
      setBusyKey(null)
    }
  }

  const handleCreateArc = async () => {
    const targetVol = arcVolId || volumes[0]?.id
    if (!targetVol || !arcTitle.trim()) return
    setBusyKey('create_arc')
    try {
      await api.createArc(targetVol, {
        title: arcTitle.trim(),
        synopsis: arcSynopsis.trim() || null,
      })
      setArcTitle('')
      setArcSynopsis('')
      await reloadAll()
      toast.success('已创建新弧线')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '创建弧线失败')
    } finally {
      setBusyKey(null)
    }
  }

  const handleCreateCommitment = async () => {
    const party = cmtPartyId || characters[0]?.id
    if (!cmtTitle.trim() || !party || !cmtStakes.trim()) {
      toast.error('请填写约定标题、缔约方与赌注')
      return
    }
    const deadline = Number.parseInt(cmtDeadline, 10)
    const warnDays = Number.parseInt(cmtWarnDays, 10)
    setBusyKey('create_cmt')
    try {
      await api.createCommitment({
        title: cmtTitle.trim(),
        party_ids: [party],
        deadline_day: Number.isFinite(deadline) && deadline >= 1 ? deadline : currentDay + 30,
        warn_days_before: Number.isFinite(warnDays) && warnDays >= 0 ? warnDays : 7,
        stakes: cmtStakes.trim(),
        location_id: cmtLocationId || null,
        secrecy_fact_id: cmtSecretFactId || null,
      })
      setCmtTitle('')
      setCmtStakes('')
      await reloadAll()
      toast.success('已立下世界级约定')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '创建约定失败')
    } finally {
      setBusyKey(null)
    }
  }

  const handleCreateThread = async () => {
    if (!thrTitle.trim()) return
    setBusyKey('create_thr')
    try {
      await api.createThread({
        title: thrTitle.trim(),
        description: thrDesc.trim() || null,
        arc_id: thrArcId || null,
        secrecy_fact_id: thrSecretFactId || null,
      })
      setThrTitle('')
      setThrDesc('')
      await reloadAll()
      toast.success('已埋下伏笔')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '创建伏笔失败')
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <Tabs defaultValue="volumes" className="flex min-h-0 flex-1 flex-col">
      <TabsList className="shrink-0">
        <TabsTrigger value="volumes">卷与弧线 ({volumes.length})</TabsTrigger>
        <TabsTrigger value="commitments">
          世界级约定 ({commitments.length})
        </TabsTrigger>
        <TabsTrigger value="threads">伏笔追踪 ({threads.length})</TabsTrigger>
      </TabsList>

      <TabsContent value="volumes" className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        <div className="grid gap-2 rounded-sm border border-border/70 bg-white/[0.02] p-3 md:grid-cols-[1fr_1fr_auto]">
          <Input
            value={volTitle}
            onChange={(e) => setVolTitle(e.target.value)}
            placeholder="新卷标题（如：第一卷 · 炎域初鸣）"
            className="h-8 text-[11.5px]"
          />
          <Input
            value={volSynopsis}
            onChange={(e) => setVolSynopsis(e.target.value)}
            placeholder="卷纲要（可选）"
            className="h-8 text-[11.5px]"
          />
          <Button
            size="sm"
            variant="gold"
            disabled={busyKey !== null || !volTitle.trim()}
            onClick={() => void handleCreateVolume()}
          >
            <Plus className="size-3.5" />
            新建卷
          </Button>
        </div>

        {volumes.length > 0 ? (
          <div className="grid gap-2 rounded-sm border border-border/70 bg-white/[0.02] p-3 md:grid-cols-[180px_1fr_1fr_auto]">
            <select
              value={arcVolId || volumes[0]?.id || ''}
              onChange={(e) => setArcVolId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              {volumes.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.title}
                </option>
              ))}
            </select>
            <Input
              value={arcTitle}
              onChange={(e) => setArcTitle(e.target.value)}
              placeholder="新弧线标题（如：三年之约）"
              className="h-8 text-[11.5px]"
            />
            <Input
              value={arcSynopsis}
              onChange={(e) => setArcSynopsis(e.target.value)}
              placeholder="弧线概要（可选）"
              className="h-8 text-[11.5px]"
            />
            <Button
              size="sm"
              variant="outline"
              disabled={busyKey !== null || !arcTitle.trim()}
              onClick={() => void handleCreateArc()}
            >
              <Plus className="size-3.5" />
              新建弧线
            </Button>
          </div>
        ) : null}

        {volumes.map((vol) => (
          <div
            key={vol.id}
            className="space-y-2 rounded-sm border border-border/75 bg-white/[0.015] p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-[13px] font-medium text-foreground/90">
                  {vol.title}
                </div>
                {vol.synopsis ? (
                  <p className="text-[11px] text-muted-foreground/65">
                    {vol.synopsis}
                  </p>
                ) : null}
              </div>
              <div className="flex items-center gap-1.5">
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 text-[10.5px]"
                  disabled={busyKey !== null}
                  onClick={async () => {
                    setBusyKey(`sum_vol_${vol.id}`)
                    try {
                      await api.summarizeVolume(vol.id)
                      await reloadAll()
                      toast.success('已刷新卷摘要')
                    } catch (e) {
                      toast.error(e instanceof Error ? e.message : '生成摘要失败')
                    } finally {
                      setBusyKey(null)
                    }
                  }}
                >
                  <Sparkles className="size-3" />
                  卷摘要
                </Button>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  disabled={busyKey !== null}
                  onClick={async () => {
                    setBusyKey(`del_vol_${vol.id}`)
                    try {
                      await api.deleteVolume(vol.id)
                      await reloadAll()
                      toast.success('已删除卷')
                    } finally {
                      setBusyKey(null)
                    }
                  }}
                >
                  <Trash2 className="size-3.5 text-muted-foreground/60" />
                </Button>
              </div>
            </div>

            <div className="space-y-1.5 pl-3">
              {vol.arcs.map((arc) => (
                <div
                  key={arc.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/60 bg-ink-900/40 px-2.5 py-2"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[12px] text-foreground/90">
                        {arc.title}
                      </span>
                      <Badge variant="secondary" className="text-[9.5px]">
                        {arc.scene_ids.length} 场
                      </Badge>
                    </div>
                    {arc.synopsis ? (
                      <p className="text-[10.5px] text-muted-foreground/60">
                        {arc.synopsis}
                      </p>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <select
                      value={arc.status}
                      onChange={async (e) => {
                        await api.updateArc(arc.id, {
                          status: e.target.value as ArcStatus,
                        })
                        await reloadAll()
                      }}
                      className="h-7 rounded-sm border border-input bg-ink-800 px-1.5 text-[10.5px]"
                    >
                      <option value="planned">计划中</option>
                      <option value="active">推进中</option>
                      <option value="closed">已收束</option>
                    </select>
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 text-[10.5px]"
                      disabled={busyKey !== null}
                      onClick={async () => {
                        setBusyKey(`sum_arc_${arc.id}`)
                        try {
                          await api.summarizeArc(arc.id)
                          await reloadAll()
                          toast.success('已生成弧线摘要')
                        } finally {
                          setBusyKey(null)
                        }
                      }}
                    >
                      {busyKey === `sum_arc_${arc.id}` ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <Sparkles className="size-3" />
                      )}
                      摘要
                    </Button>
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      onClick={async () => {
                        await api.deleteArc(arc.id)
                        await reloadAll()
                      }}
                    >
                      <Trash2 className="size-3 text-muted-foreground/60" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </TabsContent>

      <TabsContent value="commitments" className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        <div className="space-y-2 rounded-sm border border-border/70 bg-white/[0.02] p-3">
          <div className="grid gap-2 md:grid-cols-3">
            <Input
              value={cmtTitle}
              onChange={(e) => setCmtTitle(e.target.value)}
              placeholder="约定标题（如：三年之约）"
              className="h-8 text-[11.5px]"
            />
            <select
              value={cmtPartyId || characters[0]?.id || ''}
              onChange={(e) => setCmtPartyId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              {characters.map((c) => (
                <option key={c.id} value={c.id}>
                  角色：{c.immutable_core.name}
                </option>
              ))}
              {factions.map((f) => (
                <option key={f.id} value={f.id}>
                  势力：{f.name}
                </option>
              ))}
            </select>
            <div className="flex items-center gap-1.5">
              <Label className="shrink-0 text-[10.5px]">到期日</Label>
              <Input
                value={cmtDeadline}
                onChange={(e) => setCmtDeadline(e.target.value)}
                inputMode="numeric"
                className="h-8 w-20 text-[11px]"
              />
              <Label className="shrink-0 text-[10.5px]">提前预警</Label>
              <Input
                value={cmtWarnDays}
                onChange={(e) => setCmtWarnDays(e.target.value)}
                inputMode="numeric"
                className="h-8 w-16 text-[11px]"
              />
            </div>
          </div>
          <div className="grid gap-2 md:grid-cols-[1fr_160px_160px_auto]">
            <Input
              value={cmtStakes}
              onChange={(e) => setCmtStakes(e.target.value)}
              placeholder="赌注与后果"
              className="h-8 text-[11.5px]"
            />
            <select
              value={cmtLocationId}
              onChange={(e) => setCmtLocationId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              <option value="">地点不限</option>
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                </option>
              ))}
            </select>
            <select
              value={cmtSecretFactId}
              onChange={(e) => setCmtSecretFactId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              <option value="">公开约定</option>
              {facts.map((fact) => (
                <option key={fact.id} value={fact.id}>
                  绑定秘密：{fact.content.slice(0, 14)}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              variant="gold"
              disabled={busyKey !== null}
              onClick={() => void handleCreateCommitment()}
            >
              <Plus className="size-3.5" />
              立约
            </Button>
          </div>
        </div>

        {commitments.map((cmt) => {
          const daysLeft = cmt.deadline_day - currentDay
          return (
            <div
              key={cmt.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/75 bg-white/[0.015] p-3"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <CalendarClock className="size-3.5 text-gold/75" />
                  <span className="text-[12.5px] font-medium text-foreground/90">
                    {cmt.title}
                  </span>
                  <Badge
                    variant={
                      cmt.status === 'pending' && daysLeft <= cmt.warn_days_before
                        ? 'cinnabar'
                        : 'secondary'
                    }
                    className="text-[9.5px]"
                  >
                    第 {cmt.deadline_day} 天（
                    {daysLeft >= 0 ? `余 ${daysLeft} 天` : `逾期 ${-daysLeft} 天`}
                    ）
                  </Badge>
                </div>
                <p className="mt-1 text-[11px] text-muted-foreground/75">
                  缔约方：{cmt.party_ids.map(partyName).join('、')} · 赌注：{cmt.stakes}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                <select
                  value={cmt.status}
                  onChange={async (e) => {
                    await api.updateCommitment(cmt.id, {
                      status: e.target.value as CommitmentStatus,
                    })
                    await reloadAll()
                  }}
                  className="h-7 rounded-sm border border-input bg-ink-800 px-1.5 text-[10.5px]"
                >
                  <option value="pending">待履约</option>
                  <option value="fulfilled">已履约</option>
                  <option value="broken">已违约</option>
                  <option value="expired">已过期</option>
                </select>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  onClick={async () => {
                    await api.deleteCommitment(cmt.id)
                    await reloadAll()
                  }}
                >
                  <Trash2 className="size-3.5 text-muted-foreground/60" />
                </Button>
              </div>
            </div>
          )
        })}
      </TabsContent>

      <TabsContent value="threads" className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        <div className="space-y-2 rounded-sm border border-border/70 bg-white/[0.02] p-3">
          <div className="grid gap-2 md:grid-cols-[1fr_180px_180px_auto]">
            <Input
              value={thrTitle}
              onChange={(e) => setThrTitle(e.target.value)}
              placeholder="伏笔标题（如：古玉中残魂异动）"
              className="h-8 text-[11.5px]"
            />
            <select
              value={thrArcId}
              onChange={(e) => setThrArcId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              <option value="">不限弧线</option>
              {volumes.flatMap((v) =>
                v.arcs.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title}
                  </option>
                )),
              )}
            </select>
            <select
              value={thrSecretFactId}
              onChange={(e) => setThrSecretFactId(e.target.value)}
              className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
            >
              <option value="">无关联秘密</option>
              {facts.map((fact) => (
                <option key={fact.id} value={fact.id}>
                  {fact.content.slice(0, 14)}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              variant="gold"
              disabled={busyKey !== null || !thrTitle.trim()}
              onClick={() => void handleCreateThread()}
            >
              <Plus className="size-3.5" />
              埋下伏笔
            </Button>
          </div>
          <Textarea
            value={thrDesc}
            onChange={(e) => setThrDesc(e.target.value)}
            placeholder="伏笔说明与预期回收方向（可选）"
            rows={2}
            className="text-[11px]"
          />
        </div>

        {threads.map((thr) => (
          <div
            key={thr.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/75 bg-white/[0.015] p-3"
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <BookMarked className="size-3.5 text-gold/75" />
                <span className="text-[12.5px] font-medium text-foreground/90">
                  {thr.title}
                </span>
                <Badge variant="outline" className="text-[9.5px]">
                  线索 {thr.hint_event_ids.length}
                </Badge>
              </div>
              {thr.description ? (
                <p className="mt-1 text-[11px] text-muted-foreground/70">
                  {thr.description}
                </p>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              <select
                value={thr.status}
                onChange={async (e) => {
                  try {
                    await api.updateThread(thr.id, {
                      status: e.target.value as ThreadStatus,
                    })
                    await reloadAll()
                  } catch (err) {
                    toast.error(err instanceof Error ? err.message : '更新状态失败')
                  }
                }}
                className="h-7 rounded-sm border border-input bg-ink-800 px-1.5 text-[10.5px]"
              >
                <option value="planted">已埋下</option>
                <option value="hinted">已推进</option>
                <option value="paid_off">已回收</option>
                <option value="dropped">已舍弃</option>
              </select>
              {thr.status !== 'paid_off' ? (
                <Button
                  size="sm"
                  variant="outline"
                  className="h-7 text-[10px]"
                  onClick={async () => {
                    await api.updateThread(thr.id, { status: 'paid_off' })
                    await reloadAll()
                    toast.success(`伏笔「${thr.title}」已回收`)
                  }}
                >
                  <Check className="size-3" />
                  标记回收
                </Button>
              ) : null}
              <Button
                size="icon-sm"
                variant="ghost"
                onClick={async () => {
                  await api.deleteThread(thr.id)
                  await reloadAll()
                }}
              >
                <Trash2 className="size-3.5 text-muted-foreground/60" />
              </Button>
            </div>
          </div>
        ))}
      </TabsContent>
    </Tabs>
  )
}

export function NarrativeDialog() {
  const open = useSandboxStore((state) => state.narrativeOpen)
  const setOpen = useSandboxStore((state) => state.setNarrativeOpen)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="flex max-h-[88vh] max-w-4xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <BookMarked className="size-4 text-gold" />
            叙事脉络 · 卷 / 弧线 / 约定 / 伏笔
          </DialogTitle>
          <DialogDescription>
            管理长篇故事的卷与弧线结构、世界级倒计时约定与伏笔生命周期。
          </DialogDescription>
        </DialogHeader>
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <NarrativePanelContent />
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
