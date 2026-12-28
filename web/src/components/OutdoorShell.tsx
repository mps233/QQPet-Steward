import { useState, type ReactNode } from 'react'
import { assetUrl } from '../lib/connection'
import { icon } from '../lib/icons'

/** 实景头图与裁切后 3D 道具图的版本号（覆盖同名图片后 +1 破除 max-age=3600 缓存） */
export const OUTDOOR_ASSET_VER = 9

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

/* ---- 文件夹页签统一单色暖棕剪影图标（1:1 复刻官方学习页签 #b16834 实心+镂空风格） ---- */

export function IconTabIntel() {
  return (
    <svg className="oc-tab-svg" viewBox="0 0 24 24" aria-hidden="true">
      <defs>
        <mask id="oc-tab-mask-intel">
          <rect width="24" height="24" fill="#fff" />
          <path
            d="M12.9 7.6c-1.55 0-2.1 1.05-1.15 2.0l.95.95c.95.95.35 2.1-1.25 2.1"
            fill="none"
            stroke="#000"
            strokeWidth="1.6"
            strokeLinecap="round"
            transform="rotate(-24 12 10.2)"
          />
        </mask>
      </defs>
      <g transform="rotate(38 12 12)">
        <path
          d="M12 2.4c-4.05 0-6.85 2.95-6.85 6.6 0 2.35 1.25 4.25 2.65 5.85.55.62.9 1.28 1.05 1.95h6.3c.15-.67.5-1.33 1.05-1.95 1.4-1.6 2.65-3.5 2.65-5.85 0-3.65-2.8-6.6-6.85-6.6Z"
          fill="currentColor"
          mask="url(#oc-tab-mask-intel)"
        />
        <path d="M9 18.4h6c0 1.85-1.35 3.2-3 3.2s-3-1.35-3-3.2Z" fill="currentColor" />
      </g>
    </svg>
  )
}

export function IconTabStrength() {
  return (
    <svg className="oc-tab-svg" viewBox="0 0 24 24" aria-hidden="true">
      <defs>
        <mask id="oc-tab-mask-strength">
          <rect width="24" height="24" fill="#fff" />
          <path
            d="M3.2 10.7c2.4-.55 4.9.3 6.2 2.1"
            fill="none"
            stroke="#000"
            strokeWidth="1.55"
            strokeLinecap="round"
          />
          <rect
            x="13.5"
            y="14.7"
            width="5.2"
            height="2.7"
            rx="1.1"
            transform="rotate(-42 16.1 16.05)"
            fill="#000"
          />
        </mask>
      </defs>
      <path
        d="M8.8 3.2c3.5-.8 7.3 1.3 8.9 4.9.85 1.9.9 3.6.7 4.7l2 2c.7.7.7 1.85 0 2.55l-3 3c-.7.7-1.85.7-2.55 0l-1.9-1.9c-1.5.25-3.4-.15-5.1-1.05-2.6-1.35-4.3-3.5-4.1-5.6.12-1.25.85-2.1 1.75-2.5-.6-2.8 1-5.55 3.3-6.1Z"
        fill="currentColor"
        mask="url(#oc-tab-mask-strength)"
      />
    </svg>
  )
}

export function IconTabCharm() {
  return (
    <svg className="oc-tab-svg" viewBox="0 0 24 24" aria-hidden="true">
      <defs>
        <mask id="oc-tab-mask-charm">
          <rect width="24" height="24" fill="#fff" />
          <circle cx="12" cy="12.3" r="1.25" fill="#000" />
          <g stroke="#000" strokeWidth="1.35" strokeLinecap="round">
            <line x1="12" y1="9.2" x2="12" y2="6.9" />
            <line x1="12" y1="9.2" x2="12" y2="6.9" transform="rotate(72 12 12.3)" />
            <line x1="12" y1="9.2" x2="12" y2="6.9" transform="rotate(144 12 12.3)" />
            <line x1="12" y1="9.2" x2="12" y2="6.9" transform="rotate(216 12 12.3)" />
            <line x1="12" y1="9.2" x2="12" y2="6.9" transform="rotate(288 12 12.3)" />
          </g>
        </mask>
      </defs>
      <g fill="currentColor" mask="url(#oc-tab-mask-charm)">
        <circle cx="12" cy="7.2" r="4.3" />
        <circle cx="12" cy="7.2" r="4.3" transform="rotate(72 12 12.3)" />
        <circle cx="12" cy="7.2" r="4.3" transform="rotate(144 12 12.3)" />
        <circle cx="12" cy="7.2" r="4.3" transform="rotate(216 12 12.3)" />
        <circle cx="12" cy="7.2" r="4.3" transform="rotate(288 12 12.3)" />
        <circle cx="12" cy="12.3" r="4.6" />
      </g>
    </svg>
  )
}

export function IconTabCompass() {
  return (
    <svg className="oc-tab-svg" viewBox="0 0 24 24" aria-hidden="true">
      <defs>
        <mask id="oc-tab-mask-compass">
          <rect width="24" height="24" fill="#fff" />
          <circle cx="6.2" cy="5.7" r="1.25" fill="#000" />
          <path d="M16.2 8.7l-2.3 5.5-5.5 2.3 2.3-5.5 5.5-2.3Z" fill="#000" />
          <circle cx="12.3" cy="6.6" r="0.85" fill="#000" />
          <circle cx="12.3" cy="18.6" r="0.85" fill="#000" />
          <circle cx="6.3" cy="12.6" r="0.85" fill="#000" />
          <circle cx="18.3" cy="12.6" r="0.85" fill="#000" />
        </mask>
      </defs>
      <g fill="currentColor" mask="url(#oc-tab-mask-compass)">
        <circle cx="6.2" cy="5.7" r="2.8" />
        <circle cx="12.3" cy="12.6" r="8.6" />
      </g>
      <circle cx="12.3" cy="12.6" r="1.15" fill="currentColor" />
    </svg>
  )
}

export function IconTabChest() {
  return (
    <svg className="oc-tab-svg" viewBox="0 0 24 24" aria-hidden="true">
      <defs>
        <mask id="oc-tab-mask-chest">
          <rect width="24" height="24" fill="#fff" />
          <line x1="2.5" y1="11.6" x2="21.5" y2="11.6" stroke="#000" strokeWidth="1.5" />
          <line x1="7.5" y1="4" x2="7.5" y2="11.6" stroke="#000" strokeWidth="1.2" />
          <line x1="16.5" y1="4" x2="16.5" y2="11.6" stroke="#000" strokeWidth="1.2" />
          <rect x="9.6" y="9.4" width="4.8" height="5" rx="1.4" fill="#000" />
        </mask>
      </defs>
      <path
        d="M6.8 4.4h10.4c2.55 0 4.3 2 4.3 4.8v7.6c0 1.65-1.35 2.95-3 2.95H5.5c-1.65 0-3-1.3-3-2.95V9.2c0-2.8 1.75-4.8 4.3-4.8Z"
        fill="currentColor"
        mask="url(#oc-tab-mask-chest)"
      />
      <rect x="10.7" y="10.5" width="2.6" height="2.8" rx="0.85" fill="currentColor" />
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
  variant: 'school' | 'work' | 'adventure'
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
