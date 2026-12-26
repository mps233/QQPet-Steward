import { useState } from 'react'
import type { Data } from '../api'
import { assetUrl } from '../lib/connection'
import { resolveOpts } from '../lib/settings-schema'
import { Switch } from './form'
import {
  IconBolt,
  IconBook,
  IconDrop,
  IconTicket,
  IconTreeNode,
  OutdoorProgressBar,
  OutdoorShell,
  OutdoorStepper,
  outdoorAsset,
} from './OutdoorShell'

type StrategyKey = '最高单位金币' | '最高工分效率' | '最高单次金币' | '固定时长'

const STRATEGIES: StrategyKey[] = ['最高单位金币', '最高工分效率', '最高单次金币', '固定时长']
const FIXED_DURATIONS = ['10分钟', '45分钟', '2小时', '4小时'] as const
const REFRESH_MODES = ['仅无目标时长', '低品质免费刷新', '免费+刷新券刷橙红', '关闭'] as const
const REFRESH_SHORT: Record<string, string> = {
  仅无目标时长: '无目标免费刷',
  低品质免费刷新: '低品质免费刷',
  '免费+刷新券刷橙红': '券刷橙红',
  关闭: '不刷新',
}
const HIRE_WAIT_ACTIONS = ['不做任何事情', '去冒险', '继续打工'] as const
const EMPLOYED_ACTIONS = [
  '立刻召回',
  '让利雇主（不召回）',
  '等到25/75（小于45min）',
  '等到25/75',
] as const

const boolOf = (ed: Record<string, unknown>, k: string): boolean => !!ed[k]
const numOf = (ed: Record<string, unknown>, k: string, fb: number): number => {
  const n = typeof ed[k] === 'number' ? (ed[k] as number) : Number(ed[k])
  return Number.isFinite(n) ? n : fb
}
const strOf = (ed: Record<string, unknown>, k: string, fb = ''): string => {
  const v = ed[k]
  return v === null || v === undefined || v === '' ? fb : String(v)
}

export function WorkConfigPage({
  data,
  onSave,
  onBack,
  onOpenSchool,
  onOpenPlan,
}: {
  data: Data
  onSave: (u: Record<string, unknown>) => Promise<void>
  onBack: () => void
  onOpenSchool: () => void
  onOpenPlan: () => void
}) {
  const ed = data.editable ?? {}
  const td = data.today_duration

  const workEnabled = boolOf(ed, 'work_enabled')
  const workLocation = strOf(ed, 'work_location', '云朵梦舍')
  const workDuration = strOf(ed, 'work_duration', '最高单位金币')
  const refreshMode = strOf(ed, 'work_refresh_mode', '低品质免费刷新')
  const workQuota = numOf(ed, 'work_quota_hours', 8)
  const itemsEnabled = boolOf(ed, 'items_enabled')
  const itemsWork = numOf(ed, 'items_work_per_day', 5)
  const hourglassEnabled = boolOf(ed, 'items_hourglass_enabled')
  const hourglassThreshold = numOf(ed, 'items_hourglass_threshold', 80)
  const claimAd = boolOf(ed, 'claim_ad_bonus')

  const hireName = strOf(ed, 'hire_name', '')
  const hireWait = boolOf(ed, 'hire_wait')
  const hireWaitAction = strOf(ed, 'hire_wait_action', '去冒险')
  const hireDailyHours = numOf(ed, 'hire_daily_hours', 4)

  const employedEnabled = boolOf(ed, 'employed_enabled')
  const employedAction = strOf(ed, 'employed_action', '立刻召回')
  const employedInterval = numOf(ed, 'employed_interval', 300)

  const locations = resolveOpts(['@work_locations'], ed)
  const friendCandidates = Array.isArray(data.friends) ? data.friends : []

  const activeStrategy: StrategyKey = (FIXED_DURATIONS as readonly string[]).includes(workDuration)
    ? '固定时长'
    : workDuration === '最高工分效率' || workDuration === '最高单次金币'
      ? workDuration
      : '最高单位金币'

  const [hireModalOpen, setHireModalOpen] = useState(false)
  const [hireDraft, setHireDraft] = useState<string | null>(null)

  const commitHireName = (raw: string) => {
    setHireDraft(null)
    const next = raw.trim()
    if (next !== hireName) void onSave({ hire_name: next })
  }

  const cycleRefreshMode = () => {
    const idx = REFRESH_MODES.indexOf(refreshMode as (typeof REFRESH_MODES)[number])
    const next = REFRESH_MODES[(idx + 1) % REFRESH_MODES.length]
    void onSave({ work_refresh_mode: next })
  }

  const workMin = td?.work_min ?? 0
  const quotaMin = Math.max(60, workQuota * 60)
  const effPct = td?.eff_pct ?? 100

  return (
    <OutdoorShell
      variant="work"
      onBack={onBack}
      topRightButtons={[
        { title: '切换到学习设置', icon: <IconBook />, onClick: onOpenSchool },
        { title: '职业树', icon: <IconTreeNode />, onClick: onOpenPlan },
      ]}
      headerPlaque={
        <div className="oc-sign-overlay">
          <div className="oc-sign-cap-slot">
            <span className="oc-sign-cap-text">职业小镇</span>
          </div>
          <div className="oc-sign-title-slot">
            <h1 className="oc-sign-title">{workLocation}</h1>
          </div>
          <div className="oc-sign-stars-slot" aria-label="五星好评">
            <span>★</span>
            <span>★</span>
            <span>★</span>
            <span>★</span>
            <span>★</span>
          </div>
          <div className="oc-sign-bar-slot">
            <OutdoorProgressBar
              value={workMin}
              max={quotaMin}
              label={`今日打工 ${workMin}/${quotaMin} 分`}
            />
          </div>
        </div>
      }
      sheetContent={
        <div className="oc-paper-flow">
          <div className="oc-sheet-bar">
            <div className="oc-sheet-heading">
              <span>打工设置</span>
              <span className="oc-info-dot" title="修改后自动保存，下一轮打工生效">!</span>
            </div>
            <div className="oc-refresh-group">
              <button
                type="button"
                className="oc-ticket-pill"
                title="点击切换委托刷新策略"
                onClick={cycleRefreshMode}
              >
                <IconTicket />
                <span>{REFRESH_SHORT[refreshMode] || refreshMode}</span>
              </button>
              <button
                type="button"
                className="oc-refresh-btn"
                title="切换刷新模式"
                aria-label="切换刷新模式"
                onClick={cycleRefreshMode}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                  <path d="M21 3v6h-6" />
                </svg>
              </button>
            </div>
          </div>

          {/* 1. 选卡策略 & 地点 */}
          <div className="oc-sec">
            <div className="oc-sec-head">
              <span className="oc-sec-title">选卡策略与地点</span>
              <span className="oc-sec-note">优先高品质委托</span>
            </div>
            <div className="oc-seg-grid cols-2" role="group" aria-label="打工选卡策略">
              {STRATEGIES.map((s) => (
                <button
                  key={s}
                  type="button"
                  className={'oc-seg-btn' + (activeStrategy === s ? ' on' : '')}
                  onClick={() => {
                    const target = s === '固定时长'
                      ? ((FIXED_DURATIONS as readonly string[]).includes(workDuration) ? workDuration : '45分钟')
                      : s
                    void onSave({ work_duration: target })
                  }}
                >
                  {s}
                </button>
              ))}
            </div>
            {activeStrategy === '固定时长' && (
              <div className="oc-seg-grid cols-4" role="group" aria-label="固定时长档位">
                {FIXED_DURATIONS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    className={'oc-seg-btn' + (workDuration === d ? ' on' : '')}
                    onClick={() => void onSave({ work_duration: d })}
                  >
                    {d}
                  </button>
                ))}
              </div>
            )}
            <div className="oc-field-row">
              <span className="oc-field-label">打工地点</span>
              <select
                className="oc-select"
                value={workLocation}
                onChange={(e) => void onSave({ work_location: e.target.value })}
              >
                {(locations.length ? locations : [workLocation]).map((loc) => (
                  <option key={loc} value={loc}>{loc}</option>
                ))}
              </select>
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">委托刷新策略</span>
                <span className="oc-field-tip">绝不花钻买券，免费优先</span>
              </div>
              <select
                className="oc-select"
                value={refreshMode}
                onChange={(e) => void onSave({ work_refresh_mode: e.target.value })}
              >
                {REFRESH_MODES.map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
          </div>

          {/* 2. 配额、道具与被雇佣 */}
          <div className="oc-sec">
            <div className="oc-sec-head">
              <span className="oc-sec-title">配额、道具与托管</span>
              <span className="oc-sec-note">点右下「雇佣+」选好友</span>
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">今日打工配额</span>
                <span className="oc-field-tip">0 不打，24 近似不限</span>
              </div>
              <OutdoorStepper
                value={workQuota}
                min={0}
                max={24}
                step={1}
                suffix="h"
                ariaLabel="今日打工配额"
                onCommit={(v) => void onSave({ work_quota_hours: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">每天打工用道具</span>
                <span className="oc-field-tip">0 不用，-1 = 用完为止</span>
              </div>
              <OutdoorStepper
                value={itemsWork}
                min={-1}
                max={99}
                step={1}
                ariaLabel="每天打工用道具数"
                onCommit={(v) => void onSave({ items_work_per_day: v })}
              />
            </div>
            <div className="oc-field-row">
              <div className="oc-field-main">
                <span className="oc-field-label">被雇佣自动托管</span>
                <span className="oc-field-tip">新版取消分摊，双方最高加成</span>
              </div>
              <Switch
                on={employedEnabled}
                onToggle={() => void onSave({ employed_enabled: !employedEnabled })}
              />
            </div>
            {employedEnabled && (
              <>
                <div className="oc-field-row oc-field-row--sub">
                  <span className="oc-field-label">处理方式</span>
                  <select
                    className="oc-select"
                    value={employedAction}
                    onChange={(e) => void onSave({ employed_action: e.target.value })}
                  >
                    {EMPLOYED_ACTIONS.map((a) => (
                      <option key={a} value={a}>{a}</option>
                    ))}
                  </select>
                </div>
                <div className="oc-field-row oc-field-row--sub">
                  <span className="oc-field-label">检查间隔</span>
                  <OutdoorStepper
                    value={employedInterval}
                    min={30}
                    max={3600}
                    step={30}
                    suffix="秒"
                    ariaLabel="被雇佣检查间隔"
                    onCommit={(v) => void onSave({ employed_interval: v })}
                  />
                </div>
              </>
            )}
          </div>
        </div>
      }
      /* 底部固定短卡片（1:1 保持官方高度与内部排版，绝不扩展） */
      petAvatarUrl={data.pet_avatar}
      detailTitle={activeStrategy === '固定时长' ? `固定 ${workDuration}` : activeStrategy}
      detailSub={REFRESH_SHORT[refreshMode] || refreshMode}
      detailMeta={
        <>
          <span className="oc-meta-item">
            <img src={assetUrl('/qp-icons/official/cap_coin.png')} alt="" />
            配额{workQuota}h
          </span>
          <span className="oc-meta-item">
            <IconBolt />
            道具{itemsWork}
          </span>
          <span className="oc-meta-item">
            <IconDrop />
            效{effPct}%
          </span>
        </>
      }
      detailHireSlot={
        <button
          type="button"
          className={'oc-hire-slot' + (hireName ? ' active' : '')}
          title="点击选择或设置优先雇佣的好友"
          onClick={() => setHireModalOpen(true)}
        >
          <span className="oc-hire-avatar">
            {hireName ? hireName.slice(0, 4) : '自动挑人'}
          </span>
          <span className="oc-hire-ribbon">雇佣+</span>
        </button>
      }
      trayStatusText={effPct < 100 ? '疲劳' : workEnabled ? '效率' : '停用'}
      trayStatusWarn={effPct < 100 || !workEnabled}
      trayTiles={[
        {
          title: '结算看广告领金币',
          tone: 'gold',
          iconSrc: assetUrl('/qp-icons/official/cap_coin.png'),
          value: claimAd ? '广告' : '关',
          active: claimAd,
          onClick: () => void onSave({ claim_ad_bonus: !claimAd }),
        },
        {
          title: '学习/打工道具开关',
          tone: 'peach',
          iconSrc: outdoorAsset('/qp-icons/official/boba_tea.png'),
          value: itemsEnabled ? (itemsWork < 0 ? '全用' : `+${itemsWork}`) : '关',
          active: itemsEnabled,
          onClick: () => void onSave({ items_enabled: !itemsEnabled }),
        },
        {
          title: '晨光沙漏自动加速',
          tone: 'sky',
          iconSrc: outdoorAsset('/qp-icons/official/morning_hourglass.png'),
          value: hourglassEnabled ? `${hourglassThreshold}` : '关',
          active: hourglassEnabled,
          onClick: () => void onSave({ items_hourglass_enabled: !hourglassEnabled }),
        },
      ]}
      ctaLabel={workEnabled ? '打工已开' : '开启打工'}
      ctaOff={!workEnabled}
      onCtaClick={() => void onSave({ work_enabled: !workEnabled })}
      /* 点「雇佣+」弹出居中浮层（绝不撑高底部短卡片） */
      modal={
        hireModalOpen ? (
          <div className="oc-modal-mask" onClick={() => setHireModalOpen(false)}>
            <div className="oc-modal" onClick={(e) => e.stopPropagation()}>
              <div className="oc-modal-head">
                <h3>雇佣好友设置</h3>
                <button
                  type="button"
                  className="oc-modal-close"
                  aria-label="关闭"
                  onClick={() => setHireModalOpen(false)}
                >
                  ×
                </button>
              </div>

              {friendCandidates.length > 0 && (
                <div className="oc-friend-chips" role="group" aria-label="快捷选择好友">
                  <button
                    type="button"
                    className={'oc-friend-chip' + (!hireName ? ' on' : '')}
                    onClick={() => void onSave({ hire_name: '' })}
                  >
                    自动挑最高
                  </button>
                  {friendCandidates.slice(0, 8).map((f) => (
                    <button
                      key={f}
                      type="button"
                      className={'oc-friend-chip' + (hireName === f ? ' on' : '')}
                      onClick={() => void onSave({ hire_name: f })}
                    >
                      {f}
                    </button>
                  ))}
                </div>
              )}

              <div className="oc-modal-list">
                <div className="oc-field-row">
                  <div className="oc-field-main">
                    <span className="oc-field-label">优先雇佣好友</span>
                    <span className="oc-field-tip">留空 = 面板自动挑收益最高</span>
                  </div>
                  <input
                    className="oc-input oc-input--text"
                    type="text"
                    placeholder="宠物名或主人名"
                    value={hireDraft !== null ? hireDraft : hireName}
                    onFocus={() => setHireDraft(hireName)}
                    onChange={(e) => setHireDraft(e.target.value)}
                    onBlur={(e) => commitHireName(e.target.value)}
                  />
                </div>
                <div className="oc-field-row">
                  <div className="oc-field-main">
                    <span className="oc-field-label">等 TA 空闲再雇</span>
                    <span className="oc-field-tip">关 = 忙时换收益最高的人</span>
                  </div>
                  <Switch on={hireWait} onToggle={() => void onSave({ hire_wait: !hireWait })} />
                </div>
                {hireWait && (
                  <div className="oc-field-row">
                    <span className="oc-field-label">等空闲时去干嘛</span>
                    <select
                      className="oc-select"
                      value={hireWaitAction}
                      onChange={(e) => void onSave({ hire_wait_action: e.target.value })}
                    >
                      {HIRE_WAIT_ACTIONS.map((a) => (
                        <option key={a} value={a}>{a}</option>
                      ))}
                    </select>
                  </div>
                )}
                <div className="oc-field-row">
                  <div className="oc-field-main">
                    <span className="oc-field-label">每日被雇上限</span>
                    <span className="oc-field-tip">0 = 不限；满上限自动换人</span>
                  </div>
                  <OutdoorStepper
                    value={hireDailyHours}
                    min={0}
                    max={24}
                    step={1}
                    suffix="h"
                    ariaLabel="每人每天被雇上限"
                    onCommit={(v) => void onSave({ hire_daily_hours: v })}
                  />
                </div>
              </div>
            </div>
          </div>
        ) : null
      }
    />
  )
}
