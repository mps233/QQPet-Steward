import { useCallback, useEffect, useRef, useState } from 'react'
import {
  changeAccessKey,
  createPairingTicket,
  enableAdbTcpip,
  fetchDevices,
  revokeDevice,
  type AccessInfo,
  type DeviceRecord,
  type PairingTicket,
} from '../api'
import { assetUrl, readConnection } from '../lib/connection'
import {
  GROUPS,
  LEGACY_GROUP_ALIASES,
  MENU,
  resolveOpts,
  type FieldDef,
} from '../lib/settings-schema'
import { useWhatsNew } from '../lib/useWhatsNew'
import { NewChip, NewTag } from './NewChip'
import { Switch } from './form'
import { NavHead } from './NavHead'
import { RemoteUpdate } from './RemoteUpdate'
import { PairingPreview, RemoteSettingsPanel } from './ConnectionGate'

const strOf = (ed: Record<string, unknown>, k: string): string => {
  const v = ed[k]
  return v === null || v === undefined ? '' : String(v)
}
const boolOf = (ed: Record<string, unknown>, k: string): boolean => !!ed[k]
const numOf = (ed: Record<string, unknown>, k: string, fallback: number): number => {
  const n = typeof ed[k] === 'number' ? (ed[k] as number) : Number(ed[k])
  return Number.isFinite(n) ? n : fallback
}
const pad2 = (n: number) => String(n).padStart(2, '0')
const clock = () => {
  const d = new Date()
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}

/** 顶部状态条：与通知页同一套（自动保存 / 保存失败） */
function SetBand({ error = '', savedAt = '', text = '修改会自动保存' }: {
  error?: string
  savedAt?: string
  text?: string
}) {
  const err = !!error
  return (
    <div className={'set-status' + (err ? ' err' : '')} role={err ? 'alert' : 'status'} aria-live="polite">
      <i className={'set-status-dot' + (err ? ' err' : '')} aria-hidden="true" />
      <span>{error || (savedAt ? `已自动保存 · ${savedAt}` : text)}</span>
    </div>
  )
}

/** 凭据输入（`kind: 'secret'`）：**只写不回显**。
 *
 *  后端 `editable_snapshot()` 对凭据只下发 `<key>_set`（bool），原值永不出后端，
 *  所以这里没有"当前值"可回填 —— 输入框始终是空的，`draft` 只来自用户输入：
 *  **留空 = 保持不变**（失焦不保存）、输入非空 = 失焦保存替换、
 *  「清除凭据」= 保存空串（唯一明确的删除入口）。 */
function SecretControl({
  label,
  tip,
  field,
  configured,
  disabled,
  onSave,
}: {
  label: string
  tip?: string
  field: string
  /** 后端 `editable[<field>_set]` */
  configured: boolean
  /** 依赖的开关没开（`enabledWhen`）时置灰 */
  disabled: boolean
  onSave: (u: Record<string, unknown>) => Promise<void>
}) {
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  /** 保存串行化：点「清除」时输入框会先 blur、blur 里若已有一份草稿也会触发保存，
   *  两次保存并发的话，清空可能被"保存草稿"抢先写回去（点了清除却没清掉）。
   *  排队执行 → 后点的「清除」一定是最后一次写。 */
  const queue = useRef<Promise<void>>(Promise.resolve())
  const save = (value: string) => {
    const v = value.trim()   // Token 末尾的空格会让鉴权 401，且界面上完全看不出来
    queue.current = queue.current.then(async () => {
      setSaving(true)
      try {
        await onSave({ [field]: v })
        // 原文不会回显：保存成功后清空输入框；清除操作无论有没有草稿都清空
        setDraft((cur) => (v === '' || cur.trim() === v ? '' : cur))
      } catch {
        // 失败原因由 SettingsPage 的保存状态条显示；草稿保留，用户可以直接重试
      } finally {
        setSaving(false)
      }
    })
    return queue.current
  }
  const id = `set-${field}`
  return (
    <div className="set-field">
      <div className="set-field-head">
        <label className="set-label" htmlFor={id}>{label}</label>
        <span className={'set-chip' + (configured ? ' ok' : '')}>
          {configured ? '已配置' : '未配置'}
        </span>
      </div>
      <input
        id={id}
        className="set-input"
        type="password"
        value={draft}
        disabled={disabled || saving}
        autoComplete="new-password"
        placeholder={configured ? '留空保持不变，输入新值替换' : '输入后失焦即保存'}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => { if (draft.trim()) void save(draft) }}
        onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }}
      />
      <div className="set-field-foot">
        {tip ? <p className="set-hint">{tip}</p> : <span />}
        {configured && (
          <button
            className="set-clear"
            type="button"
            disabled={disabled || saving}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => void save('')}
          >
            清除凭据
          </button>
        )}
      </div>
    </div>
  )
}

/** 单个字段的控件（按 kind 分派）。**改动即保存**，与旧版一致。 */
function Field({ f, editable, friends, onSave, on, onToggle, pending }: {
  f: FieldDef
  editable: Record<string, unknown>
  friends: string[]
  onSave: (u: Record<string, unknown>) => Promise<void>
  /** 开关的**乐观值**（保存是异步的，拿服务端值会让开关"点一下弹回去"） */
  on: (k: string) => boolean
  onToggle: (k: string) => void
  /** 正在保存的开关键：保存期间禁用，避免连点两下把值写反 */
  pending: string[]
}) {
  const [local, setLocal] = useState<string>(() => strOf(editable, f.key))
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pickerQuery, setPickerQuery] = useState('')
  const serverVal = strOf(editable, f.key)
  /** 依赖的开关没开 → 本项置灰不可改（如"等他空闲时"依赖"等TA空闲"）。
   *  **判断也走乐观值**：刚把开关点开的那一瞬间下面几项就该解禁，不用等下一轮轮询。 */
  const locked = !!f.enabledWhen && !on(f.enabledWhen)
  const id = `set-${f.key}`

  // 后端数据回来时同步（例如别处改了同一项）。
  // **不能每次轮询都无脑覆盖**：`/api/data` 每 6 秒给一个全新的 editable 对象，
  // 按其身份做依赖会把正在输入框里打的字用服务端旧值冲掉。
  // 只有"服务端值真的变了"才覆盖本地草稿。
  const lastServer = useRef(serverVal)
  useEffect(() => {
    if (lastServer.current === serverVal) return
    lastServer.current = serverVal
    setLocal(serverVal)
  }, [serverVal])

  if (f.kind === 'bool') {
    return (
      <div className="set-row">
        <div className="set-row-main">
          <span className="set-row-label">{f.label}</span>
          {f.tip ? <span className="set-row-desc">{f.tip}</span> : null}
        </div>
        <Switch
          on={on(f.key)}
          title={f.tip}
          disabled={locked || pending.includes(f.key)}
          onToggle={() => onToggle(f.key)}
        />
      </div>
    )
  }

  if (f.kind === 'secret') {
    return (
      <SecretControl
        label={f.label}
        tip={f.tip}
        field={f.key}
        configured={boolOf(editable, `${f.key}_set`)}
        disabled={locked}
        onSave={onSave}
      />
    )
  }

  if (f.kind === 'select') {
    const opts = resolveOpts(f.opts, editable)
    return (
      <div className="set-field">
        <div className="set-field-head">
          <label className="set-label" htmlFor={id}>{f.label}</label>
        </div>
        <select
          id={id}
          className="set-select"
          value={local}
          disabled={locked}
          onChange={(e) => {
            setLocal(e.target.value)
            void onSave({ [f.key]: e.target.value })
          }}
        >
          {opts.map((o) => (
            <option key={o} value={o}>
              {f.optLabels?.[o] ?? o}
            </option>
          ))}
        </select>
        {f.tip ? <p className="set-hint">{f.tip}</p> : null}
      </div>
    )
  }

  if (f.kind === 'int') {
    return (
      <div className="set-row">
        <div className="set-row-main">
          <label className="set-row-label" htmlFor={id}>{f.label}</label>
          {f.tip ? <span className="set-row-desc">{f.tip}</span> : null}
        </div>
        <span className="set-numwrap">
          <input
            id={id}
            className="set-num"
            type="number"
            value={local}
            disabled={locked}
            placeholder={f.placeholder}
            onChange={(e) => setLocal(e.target.value)}
            onBlur={() => {
              if (local !== serverVal) void onSave({ [f.key]: local })
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
            }}
          />
          {f.unit ? <span className="set-unit">{f.unit}</span> : null}
        </span>
      </div>
    )
  }

  // text（支持可选快捷选择 presets，如「我的电脑」+ 好友缓存搜索选择）
  const presetItems: string[] = []
  if (f.presets?.length) {
    const seen = new Set<string>()
    for (const raw of f.presets) {
      const items = raw === '@friends' ? friends : [raw]
      for (const item of items) {
        const s = item.trim()
        if (s && !seen.has(s)) {
          seen.add(s)
          presetItems.push(s)
        }
      }
    }
  }
  const hasPresets = presetItems.length > 0
  const quickLimit = 8
  const trimmedLocal = local.trim()
  const quickChips: string[] = []
  if (hasPresets) {
    const base = presetItems.slice(0, quickLimit)
    const first = base[0]
    if (first !== undefined && trimmedLocal && presetItems.includes(trimmedLocal) && !base.includes(trimmedLocal)) {
      quickChips.push(first, trimmedLocal, ...base.slice(1, quickLimit - 1))
    } else {
      quickChips.push(...base)
    }
  }
  const hasMorePresets = presetItems.length > quickChips.length
  const qLow = pickerQuery.trim().toLowerCase()
  const filteredPresets = pickerOpen
    ? (qLow
      ? presetItems.filter((item) => item.toLowerCase().includes(qLow))
      : presetItems)
    : []
  const shownPickerItems = filteredPresets.slice(0, 60)

  const pickPreset = (val: string) => {
    setLocal(val)
    setPickerOpen(false)
    setPickerQuery('')
    if (val !== serverVal) void onSave({ [f.key]: val })
  }

  return (
    <div className="set-field">
      <div className="set-field-head">
        <label className="set-label" htmlFor={id}>{f.label}</label>
        {hasPresets && trimmedLocal ? (
          <button
            className="set-clear"
            type="button"
            disabled={locked}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => pickPreset('')}
          >
            清空
          </button>
        ) : null}
      </div>
      <input
        id={id}
        className="set-input"
        type="text"
        value={local}
        disabled={locked}
        placeholder={f.placeholder}
        onChange={(e) => setLocal(e.target.value)}
        onBlur={() => {
          const next = local.trim()
          if (next !== serverVal) void onSave({ [f.key]: next })
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
        }}
      />
      {hasPresets ? (
        <div className={'set-presets' + (locked ? ' locked' : '')} role="group" aria-label={`快捷选择${f.label}`}>
          {quickChips.map((item) => (
            <button
              key={item}
              type="button"
              className={'set-preset-chip' + (trimmedLocal === item ? ' on' : '')}
              disabled={locked}
              onClick={() => pickPreset(item)}
            >
              {item}
            </button>
          ))}
          {hasMorePresets ? (
            <button
              type="button"
              className={'set-preset-chip more' + (pickerOpen ? ' on' : '')}
              disabled={locked}
              onClick={() => {
                setPickerOpen((open) => !open)
                setPickerQuery('')
              }}
            >
              {pickerOpen ? '收起 ▴' : `更多好友 (${presetItems.length}) ▾`}
            </button>
          ) : null}
        </div>
      ) : null}
      {hasPresets && pickerOpen && !locked ? (
        <div className="set-picker">
          <input
            className="set-picker-search"
            type="text"
            value={pickerQuery}
            placeholder={`搜索 ${presetItems.length} 位联系人…`}
            onChange={(e) => setPickerQuery(e.target.value)}
          />
          <div className="set-picker-list" role="listbox" aria-label={f.label}>
            {shownPickerItems.length ? (
              shownPickerItems.map((item) => (
                <button
                  key={item}
                  type="button"
                  role="option"
                  aria-selected={trimmedLocal === item}
                  className={'set-picker-item' + (trimmedLocal === item ? ' on' : '')}
                  onClick={() => pickPreset(item)}
                >
                  <span>{item}</span>
                  {trimmedLocal === item ? <span className="set-picker-check">✓</span> : null}
                </button>
              ))
            ) : (
              <div className="set-picker-empty">没有匹配的好友，可直接在上方输入框手输备注或群聊名</div>
            )}
            {filteredPresets.length > shownPickerItems.length ? (
              <div className="set-picker-empty">
                仅展示前 {shownPickerItems.length} 项（共 {filteredPresets.length} 项），输入关键词可精确筛选
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
      {f.tip ? <p className="set-hint">{f.tip}</p> : null}
    </div>
  )
}

/** 无线调试一键固定 5555 端口：避免断网/切换 Wi-Fi 后系统随机换端口或关闭无线调试。 */
function AdbWirelessCard({ editable }: { editable: Record<string, unknown> }) {
  const serial = strOf(editable, 'adb_serial').trim()
  const isFixed5555 = serial.endsWith(':5555') && !serial.startsWith('127.')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [isErr, setIsErr] = useState(false)

  const handlePin = async () => {
    if (busy) return
    setBusy(true)
    setMsg('')
    setIsErr(false)
    try {
      const r = await enableAdbTcpip(serial, 5555)
      setIsErr(!r.ok)
      setMsg(r.msg || (r.ok ? '已固定为 5555 端口' : '固定失败'))
    } catch (e) {
      setIsErr(true)
      setMsg(String(e instanceof Error ? e.message : e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="set-field">
      <div className="set-field-head">
        <span className="set-label">无线端口防掉线</span>
        {isFixed5555 ? <span className="set-chip ok">已固定 5555</span> : null}
      </div>
      <p className="set-hint">
        当前通过无线调试或 USB 连上手机后，点下方按钮切换到固定 5555 端口（无需数据线），断网或切 Wi-Fi 后端口不再变化（手机重启后需重新点一次）。
      </p>
      <button
        className="set-primary"
        type="button"
        disabled={busy}
        onClick={() => void handlePin()}
      >
        {busy ? '正在切换到 5555…' : isFixed5555 ? '重新固定 5555 端口' : '一键固定 5555 端口'}
      </button>
      {msg ? (
        <p className={'set-msg' + (isErr ? ' err' : '')} role={isErr ? 'alert' : 'status'} aria-live="polite">
          {msg}
        </p>
      ) : null}
    </div>
  )
}

/** 收益档说明（只读）：数字来自 editable，不写死。 */
function EfficiencyTable({ editable }: { editable: Record<string, unknown> }) {
  const tier1 = numOf(editable, 'efficiency_tier1_hours', 8)
  const stop = numOf(editable, 'stop_total_hours', 0)
  return (
    <div className="set-explain">
      <table className="set-mintbl">
        <thead>
          <tr><th>什么时候</th><th>会发生什么</th></tr>
        </thead>
        <tbody>
          <tr><td>没到 {tier1} 小时</td><td>正常收益</td></tr>
          <tr><td>满 {tier1} 小时</td><td>收益降到 25%（只提示，不自动停）</td></tr>
          <tr>
            <td>{stop > 0 ? `满 ${stop} 小时` : '不设停止点'}</td>
            <td>{stop > 0 ? '学习、打工两项都停，之后只跑冒险' : '一直按每日配额运行'}</td>
          </tr>
          <tr><td>次日 0 点</td><td>时长清零，恢复</td></tr>
        </tbody>
      </table>
    </div>
  )
}

/** 访问码卡片：把自动生成的长随机串换成自己好记的口令。
 *
 *  两个必须点：① 成功后后端会**换发新 Cookie**（会话是访问码的 HMAC），
 *  当前浏览器不会掉线、但其它已登录设备会被踢回验证页 —— 界面要提前说明；
 *  ② 访问码只写不回显，所以这里只有"新码 + 确认"两个框，没有"当前码"。
 *  长度下限由后端给（`access.min_length`），不写死在前端。 */
function AccessKeyPanel({ access }: { access?: AccessInfo }) {
  const minLength = access?.min_length && access.min_length > 0 ? access.min_length : 8
  const [value, setValue] = useState('')
  const [again, setAgain] = useState('')
  const [state, setState] = useState<'idle' | 'saving' | 'done'>('idle')
  const [error, setError] = useState('')
  const mismatch = again.length > 0 && value !== again
  const tooShort = value.length > 0 && value.length < minLength
  const canSubmit = value.length >= minLength && value === again && state !== 'saving'

  const submit = async () => {
    if (!canSubmit) return
    setState('saving')
    setError('')
    try {
      await changeAccessKey(value)
      setValue('')
      setAgain('')
      setState('done')
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
      setState('idle')
    }
  }

  const message = error
    || (tooShort ? `访问码至少 ${minLength} 位`
      : mismatch ? '两次输入不一致'
        : state === 'done' ? '已更新：当前浏览器已换用新码，其它设备需要重新验证。'
          : '留空不会修改。访问码只写入、不回显。')

  return (
    <>
      <section className="set-sec">
        <h3>当前访问码</h3>
        <div className="set-card">
          <div className="set-row">
            <div className="set-row-main">
              <span className="set-row-label">访问码</span>
              <span className="set-row-desc">当前浏览器已通过验证，其它设备需要各自的会话。</span>
            </div>
            <span className={'set-chip' + (access?.custom ? ' ok' : '')}>
              {access?.custom ? '已自定义' : '自动生成'}
            </span>
          </div>
          <p className="set-footnote">
            忘了访问码就去电脑上看 <b>runs/dashboard_access.token</b>；嫌难记可以在下面换掉。
          </p>
        </div>
      </section>

      <section className="set-sec">
        <h3>修改访问码</h3>
        <div className="set-card">
          <div className="set-field">
            <div className="set-field-head">
              <label className="set-label" htmlFor="set-new-access-key">新访问码</label>
            </div>
            <input
              id="set-new-access-key"
              className="set-input"
              type="password"
              autoComplete="new-password"
              value={value}
              placeholder={`至少 ${minLength} 位，建议用一句你记得住的话`}
              onChange={(e) => { setValue(e.target.value); setState('idle'); setError('') }}
              onKeyDown={(e) => { if (e.key === 'Enter') void submit() }}
            />
          </div>
          <div className="set-field">
            <div className="set-field-head">
              <label className="set-label" htmlFor="set-confirm-access-key">再输一遍</label>
            </div>
            <input
              id="set-confirm-access-key"
              className="set-input"
              type="password"
              autoComplete="new-password"
              value={again}
              placeholder="与上面保持一致"
              onChange={(e) => { setAgain(e.target.value); setState('idle'); setError('') }}
              onKeyDown={(e) => { if (e.key === 'Enter') void submit() }}
            />
          </div>
          <button className="set-primary" type="button" disabled={!canSubmit} onClick={() => void submit()}>
            {state === 'saving' ? '保存中…' : '保存新访问码'}
          </button>
          <p className={'set-msg' + (error ? ' err' : state === 'done' ? '' : ' sub')} role={error ? 'alert' : 'status'} aria-live="polite">
            {message}
          </p>
        </div>
      </section>

      <section className="set-sec">
        <h3>说明</h3>
        <div className="set-card">
          <div className="set-note">
            <b>生效范围</b>
            <span>访问码换掉后，所有旧会话立即失效（当前这台浏览器会自动换成新会话）。</span>
          </div>
          <div className="set-note">
            <b>安全</b>
            <span>只在本机/可信内网使用；登录失败会限流，但短口令仍不如长口令安全，别做公网端口映射。</span>
          </div>
        </div>
      </section>
    </>
  )
}

const whenText = (iso: string | null | undefined): string => {
  if (!iso) return '从未连接'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

/** Pair this computer's dashboard with an Android remote-control client.
 *
 *  The ticket is one-time and short-lived. The QR is rendered locally from the
 *  same payload as the copyable link, so no third-party QR service sees a
 *  credential. Revoking a device is immediate for subsequent requests. */
function RemotePanel() {
  const [ticket, setTicket] = useState<PairingTicket | null>(null)
  const [devices, setDevices] = useState<DeviceRecord[]>([])
  const [state, setState] = useState<'idle' | 'loading' | 'ready'>('idle')
  const [error, setError] = useState('')

  const loadDevices = useCallback(async () => {
    try {
      const r = await fetchDevices()
      setDevices(r.devices || [])
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    }
  }, [])

  useEffect(() => { void loadDevices() }, [loadDevices])

  const create = async () => {
    setState('loading')
    setError('')
    try {
      setTicket(await createPairingTicket())
      setState('ready')
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
      setState('idle')
    }
  }

  const revoke = async (id: string) => {
    try {
      await revokeDevice(id)
      setDevices((items) => items.filter((d) => d.id !== id))
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    }
  }

  return (
    <>
      <section className="set-sec">
        <h3>手机遥控</h3>
        <div className="set-card">
          <div className="set-row">
            <div className="set-row-main">
              <span className="set-row-label">配对一台新设备</span>
              <span className="set-row-desc">
                生成一次性二维码。手机只负责遥控，托管电脑仍需保持开机和联网。
              </span>
            </div>
            <button className="set-primary set-inline" type="button" disabled={state === 'loading'} onClick={() => void create()}>
              {state === 'loading' ? '生成中…' : ticket ? '重新生成' : '生成二维码'}
            </button>
          </div>
          {ticket ? (
            <>
              <PairingPreview
                payload={ticket.deep_link || ticket.qr_payload}
                qrUrl={ticket.qr_image}
              />
              <p className="set-hint" style={{ margin: '0 16px 12px' }}>
                5 分钟内有效，只能使用一次。配对完成后即可在「已配对设备」中撤销。
              </p>
            </>
          ) : null}
        </div>
      </section>

      <section className="set-sec">
        <h3>已配对设备</h3>
        <div className="set-card">
          {devices.length ? devices.map((d) => (
            <div className="set-row" key={d.id}>
              <div className="set-row-main">
                <span className="set-row-label">{d.name || '未命名设备'}</span>
                <span className="set-row-desc">{d.platform || '—'} · 最近连接 {whenText(d.last_seen)}</span>
              </div>
              <button className="set-clear" type="button" onClick={() => void revoke(d.id)}>
                撤销
              </button>
            </div>
          )) : (
            <div className="set-connline">
              <span>还没有已配对设备</span>
            </div>
          )}
        </div>
      </section>

      <section className="set-sec">
        <h3>连接规则</h3>
        <div className="set-card">
          <div className="set-note">
            <b>适用范围</b>
            <span>Android 端只连接运行在这台电脑上的托管服务；不要把它当成独立的 OCR 设备。</span>
          </div>
          <div className="set-note">
            <b>安全</b>
            <span>仅用于可信内网或私有网络。浏览器 Cookie 不会跨域复用；手机使用的是单独的设备令牌。</span>
          </div>
          <div className="set-note">
            <b>离线</b>
            <span>托管电脑离线时，手机仍会保留上次页面数据，但启动、修改与实时画面会失败。</span>
          </div>
        </div>
      </section>

      {error ? <div className="connerror" role="alert">{error}</div> : null}
    </>
  )
}

function HostRemotePanel() {
  return <RemotePanel />
}

/** TG 机器人的**只读状态**（后端 `editable_snapshot()` 里那三个 `tgbot_*` 状态位）。 */
function TgbotStatus({ editable }: { editable: Record<string, unknown> }) {
  const has = (k: string) => k in editable
  const running = has('tgbot_running') ? boolOf(editable, 'tgbot_running') : null
  const err = strOf(editable, 'tgbot_last_error')
  const allowed = typeof editable.tgbot_allowed_count === 'number'
    ? (editable.tgbot_allowed_count as number) : null
  return (
    <>
      <div className="set-row">
        <div className="set-row-main">
          <span className="set-row-label">运行状态</span>
          <span className="set-row-desc">后台长轮询线程是否真的起来了（没配 Token、或开关没开时都不会起）</span>
        </div>
        <span className={'set-chip' + (running ? ' ok' : '')}>
          {running === null ? '—' : running ? '轮询中' : '未运行'}
        </span>
      </div>
      <div className="set-row">
        <div className="set-row-main">
          <span className="set-row-label">可操作会话</span>
          <span className="set-row-desc">按白名单算出来的会话数（allowed_chats 为空时来自通知里的 telegram_chat_id）</span>
        </div>
        <span className="set-chip">{allowed === null ? '—' : `${allowed} 个`}</span>
      </div>
      {err ? (
        <div className="set-field">
          <div className="set-field-head">
            <span className="set-label">最近错误</span>
          </div>
          <p className="set-hint set-hint-err">{err}</p>
        </div>
      ) : null}
    </>
  )
}

/** 设置页：一级菜单（3 个分区 / 8 个二级页）→ 二级表单。
 *
 *  **grp 由 App 从 URL 派生后传进来**（不再在这里自持 state + replaceState）：
 *  二级必须是历史栈里的**真一层**，侧滑返回才能退回一级菜单 —— 早先用
 *  replaceState 改写当前条目，栈里只有"总览→设置"两条，右滑一下就直接回总览
 *  （用户实报）。返回按钮同样走 `onBackSub()`（history.back()），与手势同一条路。
 *
 *  视觉与通知页同一套：白卡分节、顶部自动保存状态条、字段标签在上/输入整行，
 *  行内直接写说明（手机上没有 hover）。 */
export function SettingsPage({
  editable,
  friends = [],
  access,
  version,
  onSave,
  onExit,
  grp,
  onOpen,
  onBackSub,
  onOnboarding,
  onOpenOutdoor,
}: {
  editable: Record<string, unknown>
  /** 好友名单缓存（分享对象等字段的快捷选择候选） */
  friends?: string[]
  /** 访问权限状态（设置 → 仪表盘访问码 用） */
  access?: AccessInfo
  /** 应用版本（只读）。手机端没有 App 壳的更新入口，只能在这里看版本号 */
  version?: string
  onSave: (u: Record<string, unknown>) => Promise<void>
  onExit: () => void
  /** 当前二级分组（null = 一级菜单列表） */
  grp: string | null
  onOpen: (id: string) => void
  onBackSub: () => void
  onOnboarding?: () => void
  onOpenOutdoor?: (target: 'school' | 'work' | 'adventure') => void
}) {
  /** 开关的乐观值 + 保存锁（与 NotifyPage 同一套写法）：保存是异步的，
   *  等下一轮 `/api/data` 回来才算数的话，开关会"点一下弹回去"。
   *  `locks` 在保存期间挡住连点，保存结束就放行；`optimistic` 只保留
   *  「仍在保存」或「与服务端值不一致」的项，服务端追上来自动消解。 */
  const [optimistic, setOptimistic] = useState<Record<string, boolean>>({})
  const [pending, setPending] = useState<string[]>([])
  const [savedAt, setSavedAt] = useState('')
  const [saveError, setSaveError] = useState('')
  const locks = useRef(new Set<string>())
  useEffect(() => {
    setOptimistic((current) => Object.fromEntries(Object.entries(current)
      .filter(([key, value]) => locks.current.has(key) || boolOf(editable, key) !== value)))
  }, [editable, pending])

  /** 所有字段保存都走这里：保留 App 的 toast，同时把成功时间/失败原因写进状态条 */
  const save = useCallback((updates: Record<string, unknown>) => {
    setSaveError('')
    return onSave(updates).then(() => {
      setSavedAt(clock())
    }).catch((e: unknown) => {
      setSaveError(`保存失败：${String(e)}`)
      throw e
    })
  }, [onSave])

  const on = (k: string) => optimistic[k] ?? boolOf(editable, k)
  const onToggle = (k: string) => {
    if (locks.current.has(k)) return
    locks.current.add(k)
    setPending([...locks.current])
    const next = !on(k)
    setOptimistic((s) => ({ ...s, [k]: next }))
    // save 失败时会 rethrow（并已在状态条显示原因）：这里把它撤掉，
    // 让开关回落到服务端值，而不是停在"看起来改了其实没写进去"的假状态。
    void save({ [k]: next }).catch(() => {
      setOptimistic((s) => {
        const copy = { ...s }
        delete copy[k]
        return copy
      })
    }).finally(() => {
      locks.current.delete(k)
      setPending([...locks.current])
    })
  }

  // 「新功能 NEW」标记：注册表见 lib/whats-new.ts（版本号来自 /api/data 的 app.version）
  const wn = useWhatsNew(version)

  const gid = grp ? (GROUPS[grp] ? grp : LEGACY_GROUP_ALIASES[grp] ?? null) : null
  const g = gid ? GROUPS[gid] ?? null : null

  if (!g) {
    return (
      <>
        <NavHead title="设置" onBack={onExit} />
        <div className="set-page" id="setMenu">
          {onOnboarding ? (
            <section className="set-sec">
              <h3>使用帮助</h3>
              <div className="set-card">
                <button className="set-menu-row" type="button" onClick={onOnboarding}>
                  <span className="set-menu-main">
                    <span className="set-menu-label">新手引导</span>
                    <span className="set-menu-desc">连接设备、确认游戏主页、选择托管任务</span>
                  </span>
                  <span className="set-menu-chev" aria-hidden="true">›</span>
                </button>
              </div>
            </section>
          ) : null}
          {MENU.map(({ section, items }) => {
            const rows = items.filter((it) => GROUPS[it.id])
            if (!rows.length) return null
            return (
              <section className="set-sec" key={section}>
                <h3>{section}</h3>
                <div className="set-card">
                  {rows.map((it) => {
                    // 分组里有没读的新功能就亮 NEW。这里用不可点的 NewTag：本行本身是
                    // <button>，再嵌 button 不合法；点进分组后分节标题上的 NEW 才是"已读"入口
                    const fresh = wn.inGroup(it.id)
                    return (
                      <button
                        className="set-menu-row"
                        type="button"
                        key={it.id}
                        onClick={() => {
                          if ((it.id === 'school' || it.id === 'work' || it.id === 'adventure') && onOpenOutdoor) {
                            for (const entry of fresh) wn.dismiss(entry)
                            onOpenOutdoor(it.id)
                            return
                          }
                          onOpen(it.id)
                        }}
                      >
                        <span className="set-menu-main">
                          <span className="set-menu-label">
                            {it.title}
                            {fresh.length ? <NewTag title={fresh.map((e) => e.title).join('；')} /> : null}
                          </span>
                          <span className="set-menu-desc">{GROUPS[it.id]?.desc}</span>
                        </span>
                        <span className="set-menu-chev" aria-hidden="true">›</span>
                      </button>
                    )
                  })}
                </div>
              </section>
            )
          })}
          <section className="set-sec">
            <h3>版本与更新</h3>
            <div className="set-card">
              <RemoteUpdate fallbackVersion={version} />
            </div>
          </section>
        </div>
      </>
    )
  }

  return (
    <>
      <div className="navhead">
        <button className="backbtn" title="返回设置列表" onClick={onBackSub}>
          <img src={assetUrl('/qp-icons/official/off_l1_back.png')} alt="" />
        </button>
        <span className="navtitle">{g.title}</span>
      </div>
      <div className="set-page" id="setForm">
        <SetBand
          error={saveError}
          savedAt={savedAt}
          text={g.id === 'access' ? '访问码只写入、不回显'
            : g.id === 'remote' && readConnection().server ? '手机端连接设置'
              : '修改会自动保存'}
        />
        {g.id === 'access' ? (
          <AccessKeyPanel access={access} />
        ) : g.id === 'remote' ? (
          readConnection().server ? null : <HostRemotePanel />
        ) : (
          g.sections.map((sec) => {
            // 分节标题旁的 NEW：点一下 = 已读，菜单行与任务列表上的标记一起消失
            const fresh = wn.inSection(g.id, sec.title)
            return (
              <section className="set-sec" key={sec.title}>
                <h3>
                  {sec.title}
                  {fresh.length ? (
                    <NewChip
                      title={fresh.map((e) => e.title).join('；')}
                      onDismiss={() => fresh.forEach((e) => wn.dismiss(e))}
                    />
                  ) : null}
                </h3>
                <div className="set-card">
                  {sec.fields.map((f) => (
                    <Field key={f.key} f={f} editable={editable} friends={friends} onSave={save}
                      on={on} onToggle={onToggle} pending={pending} />
                  ))}
                  {sec.extra === 'efficiency' ? <EfficiencyTable editable={editable} /> : null}
                  {sec.extra === 'tgbot-status' ? <TgbotStatus editable={editable} /> : null}
                  {sec.extra === 'adb-wireless' ? <AdbWirelessCard editable={editable} /> : null}
                  {sec.notes?.map((n) => (
                    <div className="set-note" key={n.t}>
                      <b>{n.t}</b>
                      <span>{n.b}</span>
                    </div>
                  ))}
                </div>
              </section>
            )
          })
        )}
      </div>
      {g.id === 'remote' && readConnection().server ? <RemoteSettingsPanel /> : null}
    </>
  )
}
