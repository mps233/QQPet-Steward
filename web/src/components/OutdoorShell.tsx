import { useState, type ReactNode } from 'react'
import { assetUrl } from '../lib/connection'
import { icon } from '../lib/icons'

/** 实景头图与裁切后 3D 道具图的版本号（覆盖同名图片后 +1 破除 max-age=3600 缓存） */
export const OUTDOOR_ASSET_VER = 4

export const outdoorAsset = (path: string) =>
  assetUrl(`${path}?v=${OUTDOOR_ASSET_VER}`)

/* ---- 统一暖棕矢量图标集（对齐官方单色暖棕线/面画风，杜绝系统彩色 Emoji 混搭） ---- */

export function IconBook() {
  return (
    <img
      src={icon('/qp-icons/official/off_book_paw.png')}
      alt=""
      width={22}
      height={22}
      style={{ width: 22, height: 22, objectFit: 'contain', display: 'block' }}
    />
  )
}

export function IconTreeNode() {
  return (
    <img
      src={icon('/qp-icons/official/off_r2_career.png')}
      alt=""
      width={22}
      height={22}
      style={{ width: 22, height: 22, objectFit: 'contain', display: 'block' }}
    />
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
          className={'oc-cta-btn' + (ctaOff ? ' off' : ' on')}
          onClick={onCtaClick}
        >
          <span className="oc-cta-label">{ctaLabel}</span>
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
