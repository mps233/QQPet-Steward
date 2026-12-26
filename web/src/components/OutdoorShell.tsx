import { useState, type ReactNode } from 'react'
import { assetUrl } from '../lib/connection'

/** 实景头图与裁切后 3D 道具图的版本号（覆盖同名图片后 +1 破除 max-age=3600 缓存） */
export const OUTDOOR_ASSET_VER = 3

export const outdoorAsset = (path: string) =>
  assetUrl(`${path}?v=${OUTDOOR_ASSET_VER}`)

/* ---- 统一暖棕矢量图标集（对齐官方单色暖棕线/面画风，杜绝系统彩色 Emoji 混搭） ---- */

export function IconBook() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M5 4.5A2.5 2.5 0 0 1 7.5 2H18a1.5 1.5 0 0 1 1.5 1.5V19a1.5 1.5 0 0 1-1.5 1.5H7.5A2.5 2.5 0 0 1 5 18V4.5Zm2.5-.5a.5.5 0 0 0-.5.5v11.2c.3-.13.64-.2 1-.2h9.5V4H7.5Zm.5 13.5a1 1 0 1 0 0 2h9.5v-2H8Zm3.2-9.4a1.1 1.1 0 1 1 0 2.2 1.1 1.1 0 0 1 0-2.2Zm3.1 0a1.1 1.1 0 1 1 0 2.2 1.1 1.1 0 0 1 0-2.2Zm-1.55 2.4c1.5 0 2.55.9 2.55 2.15 0 .7-.52 1.25-1.2 1.25h-2.7c-.68 0-1.2-.55-1.2-1.25 0-1.25 1.05-2.15 2.55-2.15Z" />
    </svg>
  )
}

export function IconTreeNode() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 2.5 19.6 7a2 2 0 0 1 1 1.73v6.54a2 2 0 0 1-1 1.73L12 21.5 4.4 17a2 2 0 0 1-1-1.73V8.73a2 2 0 0 1 1-1.73L12 2.5Zm-3.1 7.4a1.35 1.35 0 1 0 0 2.7c.25 0 .48-.07.68-.19l1.62 2.26a1.35 1.35 0 1 0 1.6 0l1.62-2.26c.2.12.43.19.68.19a1.35 1.35 0 1 0-1.35-1.35c0 .15.03.3.07.43l-1.54 2.15a1.3 1.3 0 0 0-.56 0l-1.54-2.15c.04-.13.07-.28.07-.43a1.35 1.35 0 0 0-1.35-1.35Z" />
    </svg>
  )
}

export function IconWorkBag() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M9.5 4h5A2.5 2.5 0 0 1 17 6.5V7h2.2A2.3 2.3 0 0 1 21.5 9.3v8.4a2.3 2.3 0 0 1-2.3 2.3H4.8a2.3 2.3 0 0 1-2.3-2.3V9.3A2.3 2.3 0 0 1 4.8 7H7v-.5A2.5 2.5 0 0 1 9.5 4Zm5.5 3v-.5a.5.5 0 0 0-.5-.5h-5a.5.5 0 0 0-.5.5V7h6Zm-4 5.2v1.6h2v-1.6h-2Z" />
    </svg>
  )
}

export function IconClock() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="9.2" />
      <path d="M12 7.2V12l3.2 2" />
    </svg>
  )
}

export function IconBolt() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M13 2.8 5.6 13.2h5.8L10.6 21.2 18.4 10.8h-5.8L13 2.8Z" />
    </svg>
  )
}

export function IconDrop() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3.2C9 7.4 6.2 11 6.2 14.4a5.8 5.8 0 0 0 11.6 0c0-3.4-2.8-7-5.8-11.2Z" />
    </svg>
  )
}

export function IconTicket() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M4 6a2 2 0 0 0-2 2v2.2a1.8 1.8 0 0 1 0 3.6V16a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2.2a1.8 1.8 0 0 1 0-3.6V8a2 2 0 0 0-2-2H4Zm5 3h6a1 1 0 1 1 0 2H9a1 1 0 1 1 0-2Zm0 4h4a1 1 0 1 1 0 2H9a1 1 0 1 1 0-2Z" />
    </svg>
  )
}

/** 轻手账步进胶囊（− [数字] +）：替代笨重大白框输入框，单手点按顺手且保留直接键盘输入 */
export function OutdoorStepper({
  value,
  min,
  max,
  step = 1,
  suffix,
  ariaLabel,
  onCommit,
}: {
  value: number
  min: number
  max: number
  step?: number
  suffix?: string
  ariaLabel: string
  onCommit: (next: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const clamp = (n: number) => Math.max(min, Math.min(max, Math.round(n)))

  const bump = (delta: number) => {
    setDraft(null)
    const next = clamp(value + delta)
    if (next !== value) onCommit(next)
  }

  const commit = (raw: string) => {
    setDraft(null)
    const n = Number(raw.trim())
    if (!Number.isFinite(n)) return
    const next = clamp(n)
    if (next !== value) onCommit(next)
  }

  return (
    <div className="oc-stepper" aria-label={ariaLabel}>
      <button
        type="button"
        className="oc-step-btn"
        aria-label={`减少${ariaLabel}`}
        disabled={value <= min}
        onClick={() => bump(-step)}
      >
        −
      </button>
      <div className={'oc-step-val-wrap' + (suffix ? ' has-suffix' : '')}>
        <input
          className="oc-step-input"
          type="text"
          inputMode={min < 0 ? 'text' : 'numeric'}
          aria-label={ariaLabel}
          value={draft !== null ? draft : String(value)}
          onFocus={(e) => {
            setDraft(String(value))
            e.currentTarget.select()
          }}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={(e) => commit(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur()
          }}
        />
        {suffix ? <span className="oc-step-suffix">{suffix}</span> : null}
      </div>
      <button
        type="button"
        className="oc-step-btn"
        aria-label={`增加${ariaLabel}`}
        disabled={value >= max}
        onClick={() => bump(step)}
      >
        +
      </button>
    </div>
  )
}

/** 共用橙色斜纹进度条（官方视图树实测：学分/工分共用 180×16.3dp 进度条组件） */
export function OutdoorProgressBar({
  value,
  max,
  label,
}: {
  value: number
  max: number
  label: string
}) {
  const safeMax = Math.max(1, max)
  const pct = Math.max(0, Math.min(100, Math.round((value / safeMax) * 100)))
  return (
    <div className="oc-stripe-bar" aria-label={label}>
      <div className="oc-stripe-fill" style={{ width: `${pct}%` }} />
      <span className="oc-stripe-label">{label}</span>
    </div>
  )
}

export interface OutdoorTopButton {
  title: string
  icon: ReactNode
  onClick: () => void
}

export interface OutdoorSquareTile {
  title: string
  value: string
  active: boolean
  tone?: 'peach' | 'lavender' | 'sky' | 'gold'
  iconSrc?: string
  onClick: () => void
}

/**
 * 宠物学园 & 职业小镇共用页面骨架（1:1 对齐真机层级与全出血构图）：
 *   Layer 1: 顶部通顶全出血实景图 + 统一暖棕三圆钮 + 像素对齐头牌层
 *   Layer 2: 可选无缝连体文件夹页签（选中页签直接融入米白方格纸卡）
 *   Layer 3: 下半暖沙底 + 中间轻手账米白方格纸卡 + 底部固定 148px 短卡片
 */
export function OutdoorShell({
  variant,
  onBack,
  topRightButtons,
  headerPlaque,
  folderTabs,
  sheetContent,
  detailTitle,
  detailSub,
  detailMeta,
  detailHireSlot,
  petAvatarUrl,
  trayStatusText,
  trayStatusWarn,
  trayTiles,
  ctaLabel,
  ctaOff,
  onCtaClick,
  modal,
}: {
  variant: 'school' | 'work'
  onBack: () => void
  topRightButtons: readonly OutdoorTopButton[]
  headerPlaque: ReactNode
  folderTabs?: ReactNode
  sheetContent: ReactNode
  detailTitle: string
  detailSub: string
  detailMeta: ReactNode
  detailHireSlot?: ReactNode
  petAvatarUrl?: string
  trayStatusText: string
  trayStatusWarn?: boolean
  trayTiles: readonly OutdoorSquareTile[]
  ctaLabel: string
  ctaOff?: boolean
  onCtaClick: () => void
  modal?: ReactNode
}) {
  const fallbackPet = assetUrl('/qp-icons/pets/pet00.png')
  const [petFailedUrl, setPetFailedUrl] = useState('')
  const resolvedPet =
    petAvatarUrl && petFailedUrl !== petAvatarUrl ? assetUrl(petAvatarUrl) : fallbackPet

  const detailCard = (
    <div className="oc-detail">
      <img
        className="oc-pet-float"
        src={resolvedPet}
        alt=""
        aria-hidden="true"
        onError={() => {
          if (petAvatarUrl) setPetFailedUrl(petAvatarUrl)
        }}
      />

      <div className="oc-detail-head">
        <div className="oc-detail-title-wrap">
          <h2 className="oc-detail-title">
            <span>{detailTitle}</span>
            <span className="oc-detail-sub">{detailSub}</span>
          </h2>
          <div className="oc-meta-row">{detailMeta}</div>
        </div>
        {detailHireSlot}
      </div>

      <div className="oc-action-row">
        <div className="oc-tray">
          <div className="oc-tray-status">
            <span className={'oc-tray-dot' + (trayStatusWarn ? ' warn' : '')}>
              {trayStatusWarn ? '!' : '✓'}
            </span>
            <span>{trayStatusText}</span>
          </div>
          {trayTiles.map((tile) => (
            <button
              key={tile.title}
              type="button"
              title={tile.title}
              aria-label={`${tile.title}：${tile.value}`}
              className={
                'oc-sq-tile' +
                (tile.active ? ' on' : '') +
                (tile.tone ? ` tone-${tile.tone}` : '')
              }
              onClick={tile.onClick}
            >
              {tile.iconSrc ? <img src={tile.iconSrc} alt="" /> : null}
              <span className="oc-sq-tile-val">{tile.value}</span>
            </button>
          ))}
        </div>
        <button
          type="button"
          className={'oc-cta-btn' + (ctaOff ? ' off' : '')}
          onClick={onCtaClick}
        >
          {ctaLabel}
        </button>
      </div>
    </div>
  )

  return (
    <div className="oc-stage">
      <header className={`oc-hero oc-hero--${variant}`}>
        <img
          className="oc-hero-bg"
          src={outdoorAsset(`/qp-icons/official/hero_${variant}.jpg`)}
          alt=""
          aria-hidden="true"
        />
        <div className="oc-topbar">
          <button
            type="button"
            className="oc-circle-btn"
            aria-label="返回总览"
            title="返回总览"
            onClick={onBack}
          >
            <span className="oc-circle-face">
              <svg
                width="20"
                height="20"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M15 18l-6-6 6-6" />
              </svg>
            </span>
          </button>

          <div className="oc-top-right">
            {topRightButtons.map((btn) => (
              <button
                key={btn.title}
                type="button"
                className="oc-circle-btn"
                title={btn.title}
                aria-label={btn.title}
                onClick={btn.onClick}
              >
                <span className="oc-circle-face">{btn.icon}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="oc-plaque-layer">{headerPlaque}</div>
      </header>

      {folderTabs ? (
        <div className="oc-body oc-body--tabbed">
          <div className="oc-tabs-dock">{folderTabs}</div>
          <div className="oc-body-floor">
            <div className="oc-sheet oc-sheet--tabbed">{sheetContent}</div>
            {detailCard}
          </div>
        </div>
      ) : (
        <div className="oc-body">
          <div className="oc-body-inner">
            <div className="oc-sheet">{sheetContent}</div>
            {detailCard}
          </div>
        </div>
      )}

      {modal}
    </div>
  )
}
