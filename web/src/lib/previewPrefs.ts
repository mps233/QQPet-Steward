/** 实时画面预览偏好（模式 / 画质预设），持久化在 localStorage。 */

export type PreviewMode = 'off' | 'snapshot' | 'live'

export const PREVIEW_QUALITY_PRESETS = {
  power: { label: '省电', fps: 30, maxSize: 720, bitrateMbps: 2, maxBitrateMbps: 4 },
  smooth: { label: '流畅', fps: 60, maxSize: 960, bitrateMbps: 4, maxBitrateMbps: 8 },
  balanced: { label: '均衡', fps: 45, maxSize: 1280, bitrateMbps: 8, maxBitrateMbps: 16 },
  crisp: { label: '清晰', fps: 60, maxSize: 1600, bitrateMbps: 14, maxBitrateMbps: 24 },
} as const

export type PreviewQuality = keyof typeof PREVIEW_QUALITY_PRESETS

export const PREVIEW_QUALITY_KEYS: readonly PreviewQuality[] = ['power', 'smooth', 'balanced', 'crisp']

export interface PreviewPrefs {
  mode: PreviewMode
  quality: PreviewQuality
}

const STORAGE_KEY = 'qpet_preview_prefs_v1'

const DEFAULT_PREFS: PreviewPrefs = {
  mode: 'live',
  quality: 'smooth',
}

function isMode(v: unknown): v is PreviewMode {
  return v === 'off' || v === 'snapshot' || v === 'live'
}

function isQuality(v: unknown): v is PreviewQuality {
  return typeof v === 'string' && Object.prototype.hasOwnProperty.call(PREVIEW_QUALITY_PRESETS, v)
}

export function loadPreviewPrefs(): PreviewPrefs {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULT_PREFS }
    const parsed = JSON.parse(raw) as Record<string, unknown>
    return {
      mode: isMode(parsed?.mode) ? parsed.mode : DEFAULT_PREFS.mode,
      quality: isQuality(parsed?.quality) ? parsed.quality : DEFAULT_PREFS.quality,
    }
  } catch {
    return { ...DEFAULT_PREFS }
  }
}

export function savePreviewPrefs(prefs: PreviewPrefs): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    /* private mode / restricted webview */
  }
}

export function buildScrcpyStartParams(quality: PreviewQuality) {
  const preset = PREVIEW_QUALITY_PRESETS[quality]
  const bitRate = Math.round(preset.bitrateMbps * 1_000_000)
  return {
    maxSize: preset.maxSize,
    maxFps: preset.fps,
    bitRate,
    maxBitrate: Math.round(preset.maxBitrateMbps * 1_000_000),
  }
}
