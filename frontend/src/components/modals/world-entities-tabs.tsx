import {
  ArrowDown,
  ArrowUp,
  Eye,
  Gem,
  Globe,
  KeyRound,
  Landmark,
  Loader2,
  MapPin,
  Plus,
  Save,
  Swords,
  Trash2,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { TabsContent } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { useSandboxStore } from '@/store/sandbox-store'
import type {
  Fact,
  ItemKind,
  LocationKind,
  PowerSystem,
  Realm,
  Secrecy,
} from '@/types/api'

const LOCATION_KINDS: Array<{ value: LocationKind; label: string }> = [
  { value: 'continent', label: '大陆' },
  { value: 'region', label: '大域' },
  { value: 'nation', label: '帝国/州' },
  { value: 'city', label: '城池' },
  { value: 'site', label: '据点/秘境' },
  { value: 'building', label: '建筑' },
  { value: 'realm_space', label: '异度空间' },
]

const ITEM_KINDS: Array<{ value: ItemKind; label: string }> = [
  { value: 'flame', label: '异火/神火' },
  { value: 'technique', label: '功法' },
  { value: 'skill', label: '斗技/神通' },
  { value: 'pill', label: '丹药' },
  { value: 'artifact', label: '法宝/神兵' },
  { value: 'material', label: '天材地宝' },
  { value: 'treasure', label: '重宝' },
  { value: 'other', label: '杂项' },
]

export function PowerSystemTab() {
  const powerSystem = useSandboxStore((state) => state.powerSystem)
  const setPowerSystem = useSandboxStore((state) => state.setPowerSystem)
  const setCharacters = useSandboxStore((state) => state.setCharacters)
  const dismissMigrationNotes = useSandboxStore(
    (state) => state.dismissMigrationNotes,
  )

  const [name, setName] = useState('')
  const [crossRule, setCrossRule] = useState('')
  const [realms, setRealms] = useState<Realm[]>([])
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setName(powerSystem?.name ?? '修炼境界体系')
    setCrossRule(
      powerSystem?.cross_realm_rule ??
        '高阶境界天然压制低阶，越阶而战须借助秘法或异宝且代价极大。',
    )
    setRealms(
      powerSystem?.realms.map((r) => ({
        ...r,
        stages: [...r.stages],
      })) ?? [
        {
          id: 'realm_001',
          name: '初入局',
          order: 0,
          stages: [],
          breakthrough_rule: null,
        },
      ],
    )
  }, [powerSystem])

  const addRealm = () => {
    const nextOrder =
      realms.length > 0 ? realms[realms.length - 1].order + 1 : 0
    const slug = `realm_${Date.now().toString(36).slice(-5)}`
    setRealms([
      ...realms,
      {
        id: slug,
        name: `第${realms.length + 1}境`,
        order: nextOrder,
        stages: [],
        breakthrough_rule: null,
      },
    ])
  }

  const moveRealm = (index: number, delta: -1 | 1) => {
    const target = index + delta
    if (target < 0 || target >= realms.length) return
    const copy = [...realms]
    const [item] = copy.splice(index, 1)
    copy.splice(target, 0, item)
    setRealms(copy.map((r, idx) => ({ ...r, order: idx })))
  }

  const save = async () => {
    if (!name.trim() || !crossRule.trim() || realms.length === 0) {
      toast.error('体系名称、越阶规则与至少一个境界均不能为空')
      return
    }
    const normalized: PowerSystem = {
      name: name.trim(),
      cross_realm_rule: crossRule.trim(),
      realms: realms.map((r, idx) => ({
        id: r.id.trim(),
        name: r.name.trim(),
        order: idx,
        stages: r.stages,
        breakthrough_rule: r.breakthrough_rule?.trim() || null,
      })),
    }
    setSaving(true)
    try {
      const saved = await api.putPowerSystem(normalized)
      setPowerSystem(saved)
      const page = await api.listCharactersPage({ limit: 200 })
      setCharacters(page.items)
      dismissMigrationNotes()
      toast.success('境界体系已更新并同步角色展示名')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '境界体系保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <TabsContent value="power_system" className="space-y-4">
      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="ps-name">力量体系名称</Label>
          <Input
            id="ps-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="ps-cross">越阶战斗规则</Label>
          <Input
            id="ps-cross"
            value={crossRule}
            onChange={(e) => setCrossRule(e.target.value)}
          />
        </div>
      </div>

      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
          <Swords className="size-3" />
          有序境界阶梯（从弱到强）
        </span>
        <Button variant="ghost" size="sm" onClick={addRealm}>
          <Plus className="size-3" />
          添加境界
        </Button>
      </div>

      <div className="space-y-2">
        {realms.map((realm, idx) => (
          <div
            key={realm.id}
            className="grid gap-2 rounded-sm border border-border/60 p-2.5 md:grid-cols-[110px_minmax(0,1fr)_minmax(0,1.2fr)_auto]"
          >
            <Input
              value={realm.id}
              onChange={(e) =>
                setRealms(
                  realms.map((r, i) =>
                    i === idx ? { ...r, id: e.target.value } : r,
                  ),
                )
              }
              className="h-8 font-mono text-[11px]"
              placeholder="realm_01"
            />
            <Input
              value={realm.name}
              onChange={(e) =>
                setRealms(
                  realms.map((r, i) =>
                    i === idx ? { ...r, name: e.target.value } : r,
                  ),
                )
              }
              className="h-8 text-[11.5px]"
              placeholder="境界名"
            />
            <Input
              value={realm.stages.map((s) => s.name).join('、')}
              onChange={(e) => {
                const stages = e.target.value
                  .split(/[、,，]/)
                  .map((s) => s.trim())
                  .filter(Boolean)
                  .map((s) => ({ name: s }))
                setRealms(
                  realms.map((r, i) => (i === idx ? { ...r, stages } : r)),
                )
              }}
              className="h-8 text-[11px]"
              placeholder="子星级（顿号分隔，可空）"
            />
            <div className="flex items-center gap-1">
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={idx === 0}
                onClick={() => moveRealm(idx, -1)}
                title="上移（降低位阶）"
              >
                <ArrowUp className="size-3" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={idx === realms.length - 1}
                onClick={() => moveRealm(idx, 1)}
                title="下移（提高位阶）"
              >
                <ArrowDown className="size-3" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={realms.length <= 1}
                onClick={() => setRealms(realms.filter((_, i) => i !== idx))}
              >
                <Trash2 className="size-3 text-muted-foreground/60" />
              </Button>
            </div>
          </div>
        ))}
      </div>

      <div className="flex justify-end">
        <Button
          variant="gold"
          size="sm"
          disabled={saving}
          onClick={() => void save()}
        >
          {saving ? (
            <Loader2 className="size-3 animate-spin" />
          ) : (
            <Save className="size-3" />
          )}
          保存境界体系
        </Button>
      </div>
    </TabsContent>
  )
}
export function LocationsTab() {
  const locations = useSandboxStore((state) => state.locations)
  const setLocations = useSandboxStore((state) => state.setLocations)
  const factions = useSandboxStore((state) => state.factions)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<LocationKind>('site')
  const [parentId, setParentId] = useState<string>('')
  const [controlledBy, setControlledBy] = useState<string>('')
  const [description, setDescription] = useState('')
  const [migrateTarget, setMigrateTarget] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)

  const create = async () => {
    if (!name.trim() || !description.trim()) {
      toast.error('地点名称与描述不能为空')
      return
    }
    setBusy(true)
    try {
      const created = await api.createLocation({
        name: name.trim(),
        kind,
        parent_id: parentId || null,
        controlled_by: controlledBy || null,
        description: description.trim(),
      })
      setLocations([...locations, created])
      setName('')
      setDescription('')
      toast.success(`已新增地点「${created.name}」`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '新增地点失败')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (locId: string) => {
    setBusy(true)
    try {
      await api.deleteLocation(locId, migrateTarget[locId] || null)
      const next = await api.listLocations()
      setLocations(next)
      toast.success('地点已删除并完成引用迁移')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除地点失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <TabsContent value="locations" className="space-y-4">
      <div className="space-y-2 rounded-sm border border-border/60 bg-white/[0.015] p-3">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
          <MapPin className="size-3" />
          新建地点节点
        </div>
        <div className="grid gap-2 md:grid-cols-4">
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="地点名称"
            className="h-8 text-[11.5px]"
          />
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as LocationKind)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            {LOCATION_KINDS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <select
            value={parentId}
            onChange={(e) => setParentId(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            <option value="">顶级（无父地点）</option>
            {locations.map((loc) => (
              <option key={loc.id} value={loc.id}>
                隶属：{loc.name}
              </option>
            ))}
          </select>
          <select
            value={controlledBy}
            onChange={(e) => setControlledBy(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            <option value="">无控制势力</option>
            {factions.map((fac) => (
              <option key={fac.id} value={fac.id}>
                控制：{fac.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex gap-2">
          <Input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="地点公开风貌描述（禁止含未公开秘密）"
            className="h-8 flex-1 text-[11.5px]"
          />
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void create()}
          >
            <Plus className="size-3" />
            新增地点
          </Button>
        </div>
      </div>

      <div className="space-y-1.5">
        {locations.map((loc) => {
          const parentName = loc.parent_id
            ? (locations.find((item) => item.id === loc.parent_id)?.name ??
              loc.parent_id)
            : null
          const others = locations.filter((item) => item.id !== loc.id)
          return (
            <div
              key={loc.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/60 px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-[12px] font-medium text-foreground/90">
                    {loc.name}
                  </span>
                  <Badge variant="secondary" className="text-[9px]">
                    {LOCATION_KINDS.find((k) => k.value === loc.kind)?.label ??
                      loc.kind}
                  </Badge>
                  {parentName ? (
                    <span className="text-[10px] text-muted-foreground/60">
                      ‹ {parentName}
                    </span>
                  ) : null}
                  <span className="font-mono text-[9.5px] text-muted-foreground/40">
                    {loc.id}
                  </span>
                </div>
                <p className="mt-0.5 truncate text-[10.5px] text-muted-foreground/65">
                  {loc.description}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                {others.length > 0 ? (
                  <select
                    value={migrateTarget[loc.id] ?? ''}
                    onChange={(e) =>
                      setMigrateTarget({
                        ...migrateTarget,
                        [loc.id]: e.target.value,
                      })
                    }
                    className="h-7 max-w-[130px] rounded-sm border border-input bg-ink-800 px-1.5 text-[10px]"
                    title="若该地点有引用，删除前选择迁移目标"
                  >
                    <option value="">直接删/无迁移</option>
                    {others.map((o) => (
                      <option key={o.id} value={o.id}>
                        迁移至 {o.name}
                      </option>
                    ))}
                  </select>
                ) : null}
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={busy}
                  onClick={() => void remove(loc.id)}
                  title="删除地点"
                >
                  <Trash2 className="size-3 text-muted-foreground/70 hover:text-cinnabar" />
                </Button>
              </div>
            </div>
          )
        })}
      </div>
    </TabsContent>
  )
}

export function FactionsEntityTab() {
  const factions = useSandboxStore((state) => state.factions)
  const setFactions = useSandboxStore((state) => state.setFactions)
  const locations = useSandboxStore((state) => state.locations)
  const [name, setName] = useState('')
  const [hqId, setHqId] = useState('')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)

  const create = async () => {
    if (!name.trim() || !description.trim()) {
      toast.error('势力名称与描述不能为空')
      return
    }
    setBusy(true)
    try {
      const created = await api.createFaction({
        name: name.trim(),
        description: description.trim(),
        hq_location_id: hqId || null,
      })
      setFactions([...factions, created])
      setName('')
      setDescription('')
      toast.success(`已创建势力「${created.name}」`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '创建势力失败')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (facId: string) => {
    setBusy(true)
    try {
      await api.deleteFaction(facId)
      setFactions(factions.filter((f) => f.id !== facId))
      toast.success('势力已移除并清理引用')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除势力失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <TabsContent value="factions_entity" className="space-y-4">
      <div className="space-y-2 rounded-sm border border-border/60 bg-white/[0.015] p-3">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
          <Landmark className="size-3" />
          新增势力实体
        </div>
        <div className="grid gap-2 md:grid-cols-2">
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="势力名称（如：青云宗）"
            className="h-8 text-[11.5px]"
          />
          <select
            value={hqId}
            onChange={(e) => setHqId(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            <option value="">暂不指定山门/总部</option>
            {locations.map((loc) => (
              <option key={loc.id} value={loc.id}>
                总部：{loc.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex gap-2">
          <Textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="势力定位、实力与公开立场"
            className="min-h-[48px] flex-1 text-[11.5px]"
          />
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void create()}
            className="self-end"
          >
            <Plus className="size-3" />
            新增势力
          </Button>
        </div>
      </div>

      <div className="space-y-1.5">
        {factions.map((fac) => (
          <div
            key={fac.id}
            className="flex items-start justify-between gap-2 rounded-sm border border-border/60 px-3 py-2"
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="text-[12px] font-medium text-foreground/90">
                  {fac.name}
                </span>
                <Badge variant="secondary" className="text-[9px]">
                  {fac.members.length} 成员
                </Badge>
                <span className="font-mono text-[9.5px] text-muted-foreground/40">
                  {fac.id}
                </span>
              </div>
              <p className="mt-0.5 text-[10.5px] text-muted-foreground/65">
                {fac.description}
              </p>
            </div>
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={busy}
              onClick={() => void remove(fac.id)}
            >
              <Trash2 className="size-3 text-muted-foreground/70 hover:text-cinnabar" />
            </Button>
          </div>
        ))}
      </div>
    </TabsContent>
  )
}

export function ItemsTab() {
  const items = useSandboxStore((state) => state.items)
  const setItems = useSandboxStore((state) => state.setItems)
  const characters = useSandboxStore((state) => state.characters)
  const setCharacters = useSandboxStore((state) => state.setCharacters)
  const locations = useSandboxStore((state) => state.locations)

  const [name, setName] = useState('')
  const [kind, setKind] = useState<ItemKind>('artifact')
  const [grade, setGrade] = useState('')
  const [unique, setUnique] = useState(false)
  const [holderId, setHolderId] = useState('')
  const [locationId, setLocationId] = useState('')
  const [desc, setDesc] = useState('')
  const [transferTarget, setTransferTarget] = useState<Record<string, string>>(
    {},
  )
  const [busy, setBusy] = useState(false)

  const create = async () => {
    if (!name.trim() || !desc.trim()) {
      toast.error('物品名称与公开描述不能为空')
      return
    }
    if (holderId && locationId) {
      toast.error('持有者与所在地点不能同时指定')
      return
    }
    setBusy(true)
    try {
      const created = await api.createItem({
        name: name.trim(),
        kind,
        grade: grade.trim() || null,
        unique,
        holder_character_id: holderId || null,
        location_id: holderId ? null : locationId || null,
        public_description: desc.trim(),
      })
      setItems([...items, created])
      const page = await api.listCharactersPage({ limit: 200 })
      setCharacters(page.items)
      setName('')
      setGrade('')
      setDesc('')
      toast.success(`已录入关键物品「${created.name}」`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '创建物品失败')
    } finally {
      setBusy(false)
    }
  }

  const transfer = async (itemId: string) => {
    const nextHolder = transferTarget[itemId]
    if (nextHolder === undefined) return
    if (
      !window.confirm(
        `确认手动变更该关键物品的归属为「${
          nextHolder
            ? (characters.find((c) => c.id === nextHolder)?.immutable_core
                .name ?? nextHolder)
            : '无主'
        }」？此操作会记录进时光机。`,
      )
    ) {
      return
    }
    setBusy(true)
    try {
      const updated = await api.patchItem(itemId, {
        holder_character_id: nextHolder || null,
        location_id: null,
        confirm_transfer: true,
      })
      setItems(items.map((i) => (i.id === itemId ? updated : i)))
      const page = await api.listCharactersPage({ limit: 200 })
      setCharacters(page.items)
      toast.success('物品归属已变更并写入时光机')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '物品易主失败')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (itemId: string) => {
    setBusy(true)
    try {
      await api.deleteItem(itemId)
      setItems(items.filter((i) => i.id !== itemId))
      toast.success('物品已删除')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除物品失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <TabsContent value="items" className="space-y-4">
      <div className="space-y-2 rounded-sm border border-border/60 bg-white/[0.015] p-3">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
          <Gem className="size-3" />
          新增关键物品实体
        </div>
        <div className="grid gap-2 md:grid-cols-4">
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="物品名（如：青莲地心火）"
            className="h-8 text-[11.5px]"
          />
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as ItemKind)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            {ITEM_KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
          <Input
            value={grade}
            onChange={(e) => setGrade(e.target.value)}
            placeholder="品阶（可选，如：地阶低级）"
            className="h-8 text-[11px]"
          />
          <label className="flex items-center gap-2 text-[11px] text-muted-foreground">
            <input
              type="checkbox"
              checked={unique}
              onChange={(e) => setUnique(e.target.checked)}
              className="accent-[hsl(var(--gold))]"
            />
            全世界唯一
          </label>
        </div>
        <div className="grid gap-2 md:grid-cols-2">
          <select
            value={holderId}
            onChange={(e) => {
              setHolderId(e.target.value)
              if (e.target.value) setLocationId('')
            }}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px]"
          >
            <option value="">无持有者</option>
            {characters.map((c) => (
              <option key={c.id} value={c.id}>
                持有者：{c.immutable_core.name}
              </option>
            ))}
          </select>
          <select
            value={locationId}
            disabled={Boolean(holderId)}
            onChange={(e) => setLocationId(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11px] disabled:opacity-40"
          >
            <option value="">未绑定所在地</option>
            {locations.map((loc) => (
              <option key={loc.id} value={loc.id}>
                所在地：{loc.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex gap-2">
          <Input
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
            placeholder="物品公开描述（禁止含未公开秘密）"
            className="h-8 flex-1 text-[11.5px]"
          />
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void create()}
          >
            <Plus className="size-3" />
            新增物品
          </Button>
        </div>
      </div>

      <div className="space-y-1.5">
        {items.map((item) => {
          const holderName = item.holder_character_id
            ? (characters.find((c) => c.id === item.holder_character_id)
                ?.immutable_core.name ?? item.holder_character_id)
            : null
          return (
            <div
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-border/60 px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[12px] font-medium text-foreground/90">
                    {item.name}
                  </span>
                  {item.unique ? (
                    <Badge variant="cinnabar" className="text-[9px]">
                      唯一
                    </Badge>
                  ) : null}
                  {item.grade ? (
                    <Badge variant="secondary" className="text-[9px]">
                      {item.grade}
                    </Badge>
                  ) : null}
                  <span className="text-[10px] text-gold/75">
                    {holderName ? `持有：${holderName}` : '无持有者'}
                  </span>
                </div>
                <p className="mt-0.5 truncate text-[10.5px] text-muted-foreground/65">
                  {item.public_description}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                <select
                  value={
                    transferTarget[item.id] ?? item.holder_character_id ?? ''
                  }
                  onChange={(e) =>
                    setTransferTarget({
                      ...transferTarget,
                      [item.id]: e.target.value,
                    })
                  }
                  className="h-7 max-w-[120px] rounded-sm border border-input bg-ink-800 px-1.5 text-[10px]"
                >
                  <option value="">无主</option>
                  {characters.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.immutable_core.name}
                    </option>
                  ))}
                </select>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => void transfer(item.id)}
                  className="h-7 px-2 text-[10px]"
                >
                  易主
                </Button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={busy}
                  onClick={() => void remove(item.id)}
                >
                  <Trash2 className="size-3 text-muted-foreground/70 hover:text-cinnabar" />
                </Button>
              </div>
            </div>
          )
        })}
      </div>
    </TabsContent>
  )
}

const SECRECY_LABELS: Record<Secrecy, { label: string; variant: 'cinnabar' | 'outline' | 'jade' }> = {
  secret: { label: '绝密', variant: 'cinnabar' },
  restricted: { label: '限知', variant: 'outline' },
  public: { label: '公开', variant: 'jade' },
}

export function FactsTab() {
  const facts = useSandboxStore((state) => state.facts)
  const setFacts = useSandboxStore((state) => state.setFacts)
  const characters = useSandboxStore((state) => state.characters)
  const locations = useSandboxStore((state) => state.locations)
  const factions = useSandboxStore((state) => state.factions)
  const items = useSandboxStore((state) => state.items)
  const mergeCharacters = useSandboxStore((state) => state.mergeCharacters)

  const [filter, setFilter] = useState<'all' | Secrecy>('all')
  const [content, setContent] = useState('')
  const [subjectId, setSubjectId] = useState('')
  const [keywordsText, setKeywordsText] = useState('')
  const [critical, setCritical] = useState(false)
  const [identityTargetId, setIdentityTargetId] = useState('')
  const [revealCharId, setRevealCharId] = useState<Record<string, string>>({})
  const [revealFactionId, setRevealFactionId] = useState<Record<string, string>>({})
  const [publicizePreview, setPublicizePreview] = useState<{
    factId: string
    summary: string
  } | null>(null)
  const [busy, setBusy] = useState(false)

  const entityOptions = [
    ...characters.map((c) => ({ id: c.id, label: `角色 · ${c.immutable_core.name}` })),
    ...locations.map((l) => ({ id: l.id, label: `地点 · ${l.name}` })),
    ...factions.map((f) => ({ id: f.id, label: `势力 · ${f.name}` })),
    ...items.map((i) => ({ id: i.id, label: `物品 · ${i.name}` })),
  ]

  const entityLabel = (id: string) =>
    entityOptions.find((e) => e.id === id)?.label ?? id

  const createFact = async () => {
    const trimmed = content.trim()
    const targetSubject = subjectId || entityOptions[0]?.id || ''
    if (!trimmed) {
      toast.error('事实正文不能为空')
      return
    }
    if (!targetSubject) {
      toast.error('请至少关联一个世界实体')
      return
    }
    setBusy(true)
    try {
      const created = await api.createFact({
        content: trimmed,
        subject_ids: [targetSubject],
        secrecy: 'secret',
        keywords: keywordsText
          .split(/[\n,，、]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        critical,
        identity_target_character_id: identityTargetId || null,
      })
      setFacts([...facts, created])
      setContent('')
      setKeywordsText('')
      setCritical(false)
      setIdentityTargetId('')
      toast.success('已登记秘密事实')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '创建事实失败')
    } finally {
      setBusy(false)
    }
  }

  const revealTo = async (fact: Fact) => {
    const charId = revealCharId[fact.id] ?? ''
    const facId = revealFactionId[fact.id] ?? ''
    if (!charId && !facId) {
      toast.error('请先选择要揭示给的角色或势力')
      return
    }
    setBusy(true)
    try {
      const updated = await api.revealFact(fact.id, {
        character_ids: charId ? [charId] : [],
        faction_ids: facId ? [facId] : [],
      })
      setFacts(facts.map((f) => (f.id === updated.id ? updated : f)))
      const world = await api.getWorld()
      mergeCharacters(world.characters)
      toast.success('已扩散该事实的知晓范围')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '揭示事实失败')
    } finally {
      setBusy(false)
    }
  }

  const requestPublicize = async (factId: string) => {
    setBusy(true)
    try {
      const res = await api.publicizeFact(factId, false)
      setPublicizePreview({ factId, summary: res.summary })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '请求公开化预览失败')
    } finally {
      setBusy(false)
    }
  }

  const confirmPublicize = async (factId: string) => {
    setBusy(true)
    try {
      const res = await api.publicizeFact(factId, true)
      setFacts(facts.map((f) => (f.id === res.fact.id ? res.fact : f)))
      if (res.updated_characters.length > 0) {
        const world = await api.getWorld()
        mergeCharacters(world.characters)
      }
      setPublicizePreview(null)
      toast.success('事实已公开化，不再作为隔离禁词')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '公开化失败')
    } finally {
      setBusy(false)
    }
  }

  const removeFact = async (factId: string) => {
    setBusy(true)
    try {
      await api.deleteFact(factId)
      setFacts(facts.filter((f) => f.id !== factId))
      toast.success('事实已删除')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除失败')
    } finally {
      setBusy(false)
    }
  }

  const visibleFacts =
    filter === 'all' ? facts : facts.filter((f) => f.secrecy === filter)

  return (
    <TabsContent value="facts" className="space-y-4">
      <div className="space-y-2 rounded-sm border border-border/70 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.2em] text-gold/75">
            <KeyRound className="size-3" />
            事实账本 · 新建秘密条目
          </div>
          <label className="flex items-center gap-1.5 text-[10.5px] text-muted-foreground">
            <input
              type="checkbox"
              checked={critical}
              onChange={(e) => setCritical(e.target.checked)}
            />
            全局关键禁词（critical）
          </label>
        </div>

        <Textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="客观事实正文（例：岩枭就是萧炎；戒指中沉睡着药尘残魂）"
          className="min-h-[60px] text-[11.5px]"
        />

        <div className="grid gap-2 md:grid-cols-3">
          <select
            value={subjectId}
            onChange={(e) => setSubjectId(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11.5px]"
          >
            <option value="">主关联实体（默认首个）</option>
            {entityOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
          <select
            value={identityTargetId}
            onChange={(e) => setIdentityTargetId(e.target.value)}
            className="h-8 rounded-sm border border-input bg-ink-800 px-2 text-[11.5px]"
          >
            <option value="">身份识破目标（可选）</option>
            {characters.map((c) => (
              <option key={c.id} value={c.id}>
                识破真身：{c.immutable_core.name}
              </option>
            ))}
          </select>
          <Input
            value={keywordsText}
            onChange={(e) => setKeywordsText(e.target.value)}
            placeholder="禁词关键词（逗号分隔）"
            className="h-8 text-[11.5px]"
          />
        </div>

        <div className="flex justify-end">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void createFact()}
          >
            <Plus className="size-3" />
            新增事实
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {(
          [
            { key: 'all', label: `全部 (${facts.length})` },
            {
              key: 'secret',
              label: `绝密 (${facts.filter((f) => f.secrecy === 'secret').length})`,
            },
            {
              key: 'restricted',
              label: `限知 (${facts.filter((f) => f.secrecy === 'restricted').length})`,
            },
            {
              key: 'public',
              label: `公开 (${facts.filter((f) => f.secrecy === 'public').length})`,
            },
          ] as const
        ).map((tab) => (
          <Button
            key={tab.key}
            variant={filter === tab.key ? 'gold' : 'outline'}
            size="sm"
            className="h-7 px-2.5 text-[10.5px]"
            onClick={() => setFilter(tab.key)}
          >
            {tab.label}
          </Button>
        ))}
      </div>

      <div className="space-y-2">
        {visibleFacts.length === 0 ? (
          <p className="rounded-sm border border-dashed border-border/60 px-3 py-4 text-center text-[11px] text-muted-foreground/55">
            当前分类暂无事实记录。
          </p>
        ) : (
          visibleFacts.map((fact) => {
            const meta = SECRECY_LABELS[fact.secrecy]
            const isPreviewing = publicizePreview?.factId === fact.id
            return (
              <div
                key={fact.id}
                className="space-y-2 rounded-sm border border-border/60 px-3 py-2.5"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant={meta.variant} className="text-[9px]">
                        {meta.label}
                      </Badge>
                      {fact.critical ? (
                        <Badge variant="cinnabar" className="text-[9px]">
                          critical
                        </Badge>
                      ) : null}
                      {fact.identity_target_character_id ? (
                        <Badge variant="secondary" className="text-[9px]">
                          身份识破：
                          {characters.find(
                            (c) => c.id === fact.identity_target_character_id,
                          )?.immutable_core.name ??
                            fact.identity_target_character_id}
                        </Badge>
                      ) : null}
                      <span className="font-mono text-[9px] text-muted-foreground/55">
                        {fact.id}
                      </span>
                    </div>
                    <p className="text-[12px] text-foreground/90">
                      {fact.content}
                    </p>
                    <p className="text-[10px] text-muted-foreground/65">
                      关联：{fact.subject_ids.map(entityLabel).join('、')}
                      {fact.keywords.length > 0
                        ? ` ｜ 禁词：${fact.keywords.join('、')}`
                        : ''}
                    </p>
                    {fact.known_by.length > 0 ||
                    fact.known_by_factions.length > 0 ? (
                      <p className="text-[10px] text-gold/80">
                        <Eye className="mr-1 inline size-2.5" />
                        知晓者：
                        {[
                          ...fact.known_by.map(
                            (cid) =>
                              characters.find((c) => c.id === cid)?.immutable_core
                                .name ?? cid,
                          ),
                          ...fact.known_by_factions.map(
                            (fid) =>
                              factions.find((f) => f.id === fid)?.name ?? fid,
                          ),
                        ].join('、')}
                      </p>
                    ) : null}
                  </div>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    disabled={busy}
                    onClick={() => void removeFact(fact.id)}
                  >
                    <Trash2 className="size-3 text-muted-foreground/70 hover:text-cinnabar" />
                  </Button>
                </div>

                {fact.secrecy !== 'public' ? (
                  <div className="flex flex-wrap items-center gap-1.5 border-t border-border/40 pt-2">
                    <select
                      value={revealCharId[fact.id] ?? ''}
                      onChange={(e) =>
                        setRevealCharId({
                          ...revealCharId,
                          [fact.id]: e.target.value,
                        })
                      }
                      className="h-7 max-w-[140px] rounded-sm border border-input bg-ink-800 px-1.5 text-[10px]"
                    >
                      <option value="">揭示给角色…</option>
                      {characters.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.immutable_core.name}
                        </option>
                      ))}
                    </select>
                    <select
                      value={revealFactionId[fact.id] ?? ''}
                      onChange={(e) =>
                        setRevealFactionId({
                          ...revealFactionId,
                          [fact.id]: e.target.value,
                        })
                      }
                      className="h-7 max-w-[140px] rounded-sm border border-input bg-ink-800 px-1.5 text-[10px]"
                    >
                      <option value="">揭示给势力…</option>
                      {factions.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.name}
                        </option>
                      ))}
                    </select>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={() => void revealTo(fact)}
                      className="h-7 px-2 text-[10px]"
                    >
                      扩散知晓
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={() => void requestPublicize(fact.id)}
                      className="ml-auto h-7 px-2 text-[10px] text-emerald-300"
                    >
                      <Globe className="mr-1 size-2.5" />
                      公开化
                    </Button>
                  </div>
                ) : null}

                {isPreviewing ? (
                  <div className="rounded-sm border border-gold/40 bg-gold/[0.06] p-2 text-[10.5px]">
                    <p className="text-foreground/90">
                      {publicizePreview.summary}
                    </p>
                    <div className="mt-1.5 flex items-center gap-2">
                      <Button
                        variant="gold"
                        size="sm"
                        disabled={busy}
                        onClick={() => void confirmPublicize(fact.id)}
                        className="h-6 px-2 text-[10px]"
                      >
                        确认公开化
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy}
                        onClick={() => setPublicizePreview(null)}
                        className="h-6 px-2 text-[10px]"
                      >
                        取消
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            )
          })
        )}
      </div>
    </TabsContent>
  )
}
