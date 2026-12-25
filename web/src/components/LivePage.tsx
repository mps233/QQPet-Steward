import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  apiUrl,
  fetchPreviewStatus,
  readConnection,
  sendPreviewKeyevent,
  startPreview,
  stopPreview,
  type PreviewStatus,
} from '../api'
import { assetUrl } from '../lib/connection'
import {
  PREVIEW_QUALITY_KEYS,
  PREVIEW_QUALITY_PRESETS,
  buildScrcpyStartParams,
  loadPreviewPrefs,
  savePreviewPrefs,
  type PreviewMode,
  type PreviewQuality,
} from '../lib/previewPrefs'
import { useScrcpyInput } from '../lib/useScrcpyInput'
import { captureVideoFrame, useScrcpyWebRTC, type VideoRotation } from '../lib/useScrcpyWebRTC'

const SNAPSHOT_INTERVAL_MS = 10_000
const CONNECTING_STATES = new Set(['connecting', 'signaling', 'waiting_offer', 'connecting_webrtc'])

const NAV_ACTIONS = [
  { label: '返回', keycode: 4, command: 'input keyevent 4' },
  { label: '主页', keycode: 3, command: 'input keyevent 3' },
  { label: '多任务', keycode: 187, command: 'input keyevent 187' },
] as const

const MODE_OPTIONS: ReadonlyArray<{ value: PreviewMode; label: string }> = [
  { value: 'off', label: '关闭' },
  { value: 'snapshot', label: '快照' },
  { value: 'live', label: '实时' },
]

interface ShotFrame {
  url: string
  at: string
}

async function fetchShot(fresh = false, signal?: AbortSignal): Promise<ShotFrame> {
  const c = readConnection()
  const qs = `t=${Date.now()}${fresh ? '&fresh=1' : ''}`
  const r = await fetch(apiUrl(`/api/screenshot?${qs}`, c.server), {
    cache: 'no-store',
    credentials: c.server ? 'omit' : 'same-origin',
    headers: c.token ? { Authorization: `Bearer ${c.token}` } : {},
    signal,
  })
  if (!r.ok) {
    const detail = (await r.text().catch(() => '')).trim().slice(0, 120)
    throw new Error(detail || `HTTP ${r.status}`)
  }
  const blob = await r.blob()
  return {
    url: URL.createObjectURL(blob),
    at: r.headers.get('X-Shot-At') || '',
  }
}

function NavIcon({ keycode }: { keycode: number }) {
  if (keycode === 4) {
    return (
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M15 18l-6-6 6-6" />
      </svg>
    )
  }
  if (keycode === 3) {
    return (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
        <circle cx="12" cy="12" r="7" />
      </svg>
    )
  }
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round" aria-hidden="true">
      <rect x="6" y="6" width="12" height="12" rx="2.5" />
    </svg>
  )
}

function FullscreenIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M8 3H5a2 2 0 0 0-2 2v3" />
      <path d="M21 8V5a2 2 0 0 0-2-2h-3" />
      <path d="M3 16v3a2 2 0 0 0 2 2h3" />
      <path d="M16 21h3a2 2 0 0 0 2-2v-3" />
    </svg>
  )
}

function RefreshIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12a9 9 0 1 1-2.64-6.36" />
      <path d="M21 3v6h-6" />
    </svg>
  )
}

/** 实时画面页：单顶栏（返回 + 模式切换 + 状态）+ 最大化竖屏无黑边舞台 + 单底栏（导航键 + 画质弹层 + 全屏）。 */
export function LivePage({ onBack }: { onBack?: () => void }) {
  const initialPrefs = useMemo(() => loadPreviewPrefs(), [])
  const [mode, setModeState] = useState<PreviewMode>(initialPrefs.mode)
  const [quality, setQualityState] = useState<PreviewQuality>(initialPrefs.quality)
  const [qualityMenuOpen, setQualityMenuOpen] = useState(false)
  const [previewStatus, setPreviewStatus] = useState<PreviewStatus | null>(null)
  const [startError, setStartError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [showLiveVideo, setShowLiveVideo] = useState(false)
  const [lastFramePoster, setLastFramePoster] = useState<string | null>(null)

  const [shot, setShot] = useState<ShotFrame | null>(null)
  const [shotError, setShotError] = useState<string | null>(null)
  const [navError, setNavError] = useState<string | null>(null)

  const [immersive, setImmersive] = useState(false)
  const [rotation, setRotation] = useState<VideoRotation>(0)

  const videoRef = useRef<HTMLVideoElement | null>(null)
  const immersiveVideoRef = useRef<HTMLVideoElement | null>(null)
  const qualityPopRef = useRef<HTMLDivElement | null>(null)
  const shotUrlRef = useRef<string | null>(null)
  const navErrTimerRef = useRef<number | null>(null)
  const pendingKeyRef = useRef<number | null>(null)
  const historyPushedRef = useRef(false)
  const startSeqRef = useRef(0)

  const startParams = useMemo(() => buildScrcpyStartParams(quality), [quality])
  const scrcpyOptions = useMemo(
    () => ({
      max_fps: startParams.maxFps,
      max_size: startParams.maxSize,
      bitrate: startParams.bitRate,
      max_bitrate: startParams.maxBitrate,
    }),
    [startParams],
  )

  const webrtc = useScrcpyWebRTC({
    deviceId: previewStatus?.deviceId || 'qqpet-device',
    signalingUrl: previewStatus?.signalingUrl || '/webrtc-signaling',
    videoRef,
    scrcpyOptions,
  })
  const { connect, disconnect, sendTouch, sendScroll, sendCommand } = webrtc

  const inputHandlers = useScrcpyInput({
    enabled: mode === 'live' && showLiveVideo,
    inputReady: webrtc.inputReady,
    sendTouch,
    sendScroll,
  })

  const setMode = useCallback(
    (next: PreviewMode) => {
      setQualityMenuOpen(false)
      if (next === mode) return
      if (mode === 'live') {
        const poster = captureVideoFrame(videoRef.current)
        if (poster) setLastFramePoster(poster)
        disconnect()
        void stopPreview().catch(() => {})
      }
      setStartError(null)
      setShowLiveVideo(false)
      setModeState(next)
      savePreviewPrefs({ mode: next, quality })
    },
    [disconnect, mode, quality],
  )

  const setQuality = useCallback(
    (next: PreviewQuality) => {
      setQualityMenuOpen(false)
      if (next === quality) return
      const poster = captureVideoFrame(videoRef.current)
      if (poster) setLastFramePoster(poster)
      setQualityState(next)
      savePreviewPrefs({ mode, quality: next })
    },
    [mode, quality],
  )

  // 点击外部收起画质选择弹层
  useEffect(() => {
    if (!qualityMenuOpen) return
    const onDocDown = (e: MouseEvent) => {
      if (qualityPopRef.current && !qualityPopRef.current.contains(e.target as Node)) {
        setQualityMenuOpen(false)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setQualityMenuOpen(false)
    }
    document.addEventListener('mousedown', onDocDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [qualityMenuOpen])

  useEffect(() => {
    let alive = true
    void fetchPreviewStatus()
      .then((st) => {
        if (!alive) return
        setPreviewStatus(st)
        if (!st.installed && mode === 'live') {
          setStartError(st.reason || '实时画面组件未就绪，可先切换到快照模式')
        }
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [mode])

  const startLivePipeline = useCallback(() => {
    const seq = ++startSeqRef.current
    setStarting(true)
    setStartError(null)
    void startPreview({
      maxSize: startParams.maxSize,
      maxFps: startParams.maxFps,
      bitRate: startParams.bitRate,
    })
      .then((st) => {
        if (startSeqRef.current !== seq) return
        setPreviewStatus(st)
        setStarting(false)
        connect(st.signalingUrl || '/webrtc-signaling')
      })
      .catch((err: unknown) => {
        if (startSeqRef.current !== seq) return
        setStarting(false)
        setStartError(err instanceof Error ? err.message : '启动实时画面失败')
      })
  }, [connect, startParams.bitRate, startParams.maxFps, startParams.maxSize])

  useEffect(() => {
    if (mode !== 'live') {
      startSeqRef.current += 1
      setStarting(false)
      disconnect()
      return
    }
    startLivePipeline()
  }, [disconnect, mode, startLivePipeline])

  useEffect(() => {
    if (mode !== 'live' || !webrtc.mediaStream) {
      setShowLiveVideo(false)
      return
    }
    const video = videoRef.current
    const track = webrtc.mediaStream.getVideoTracks?.()[0]
    let settled = false
    let timer: number | null = null
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 8
    const ctx = canvas.getContext('2d', { willReadFrequently: true })

    const markLive = () => {
      settled = true
      if (timer !== null) {
        window.clearInterval(timer)
        timer = null
      }
      setShowLiveVideo(true)
      setLastFramePoster(null)
    }

    const checkFrame = () => {
      if (settled || document.hidden) return
      const el = videoRef.current
      if (!el || el.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !el.videoWidth || !el.videoHeight) return
      if (!ctx) {
        markLive()
        return
      }
      try {
        ctx.drawImage(el, 0, 0, 8, 8)
        const d = ctx.getImageData(0, 0, 8, 8).data
        let sum = 0
        for (let i = 0; i < d.length; i += 4) sum += (d[i] ?? 0) + (d[i + 1] ?? 0) + (d[i + 2] ?? 0)
        if (sum / (8 * 8 * 3) > 12) markLive()
      } catch {
        markLive()
      }
    }

    const onLost = () => {
      settled = false
      setShowLiveVideo(false)
    }

    checkFrame()
    video?.addEventListener('loadeddata', checkFrame)
    video?.addEventListener('playing', checkFrame)
    video?.addEventListener('emptied', onLost)
    track?.addEventListener?.('ended', onLost)
    if (!settled) timer = window.setInterval(checkFrame, 200)
    return () => {
      if (timer !== null) window.clearInterval(timer)
      video?.removeEventListener('loadeddata', checkFrame)
      video?.removeEventListener('playing', checkFrame)
      video?.removeEventListener('emptied', onLost)
      track?.removeEventListener?.('ended', onLost)
    }
  }, [mode, webrtc.mediaStream])

  const needSnapshotPoll = mode === 'snapshot'
  const needWarmupSnapshot = mode === 'live' && !showLiveVideo && !lastFramePoster && !shot

  const loadSnapshot = useCallback(async (fresh = false, signal?: AbortSignal) => {
    try {
      const frame = await fetchShot(fresh, signal)
      if (signal?.aborted) {
        URL.revokeObjectURL(frame.url)
        return
      }
      if (shotUrlRef.current) URL.revokeObjectURL(shotUrlRef.current)
      shotUrlRef.current = frame.url
      setShot(frame)
      setShotError(null)
    } catch (err) {
      if (signal?.aborted) return
      setShotError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  useEffect(() => {
    if (!needSnapshotPoll && !needWarmupSnapshot) return
    const ctrl = new AbortController()
    void loadSnapshot(false, ctrl.signal)
    if (!needSnapshotPoll) {
      return () => ctrl.abort()
    }
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadSnapshot(false, ctrl.signal)
    }, SNAPSHOT_INTERVAL_MS)
    const onVis = () => {
      if (!document.hidden) void loadSnapshot(false, ctrl.signal)
    }
    document.addEventListener('visibilitychange', onVis)
    return () => {
      ctrl.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [loadSnapshot, needSnapshotPoll, needWarmupSnapshot])

  useEffect(() => {
    return () => {
      if (shotUrlRef.current) {
        URL.revokeObjectURL(shotUrlRef.current)
        shotUrlRef.current = null
      }
      if (navErrTimerRef.current !== null) window.clearTimeout(navErrTimerRef.current)
    }
  }, [])

  const openImmersive = () => {
    setQualityMenuOpen(false)
    setRotation(0)
    if (!historyPushedRef.current) {
      try {
        const cur = window.history.state && typeof window.history.state === 'object' ? window.history.state : {}
        window.history.pushState({ ...cur, scrcpyImmersive: true }, '', window.location.href)
        historyPushedRef.current = true
      } catch {
        /* ignore */
      }
    }
    setImmersive(true)
  }

  const closeImmersive = useCallback(() => {
    setImmersive(false)
    if (historyPushedRef.current) {
      historyPushedRef.current = false
      try {
        window.history.back()
      } catch {
        /* ignore */
      }
    }
  }, [])

  useEffect(() => {
    if (!immersive) return
    const onPop = () => {
      historyPushedRef.current = false
      setImmersive(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        closeImmersive()
      }
    }
    window.addEventListener('popstate', onPop)
    document.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('popstate', onPop)
      document.removeEventListener('keydown', onKey)
    }
  }, [closeImmersive, immersive])

  useEffect(() => {
    const el = immersiveVideoRef.current
    if (!immersive || !el) return
    const stream = webrtc.mediaStream || (videoRef.current?.srcObject as MediaStream | null)
    if (stream) {
      el.srcObject = stream
      void el.play().catch(() => {})
    }
    return () => {
      el.srcObject = null
    }
  }, [immersive, webrtc.mediaStream])

  const showNavError = (msg: string) => {
    if (navErrTimerRef.current !== null) window.clearTimeout(navErrTimerRef.current)
    setNavError(msg)
    navErrTimerRef.current = window.setTimeout(() => {
      navErrTimerRef.current = null
      setNavError(null)
    }, 3500)
  }

  const triggerNav = (keycode: number, command: string) => {
    if (pendingKeyRef.current === keycode) return
    pendingKeyRef.current = keycode
    void (async () => {
      try {
        if (mode === 'live' && webrtc.status === 'connected') {
          const wsRes = await sendCommand(command)
          if (wsRes.success) {
            setNavError(null)
            return
          }
        }
        await sendPreviewKeyevent(keycode)
        setNavError(null)
        if (mode === 'snapshot') {
          window.setTimeout(() => void loadSnapshot(true), 350)
        }
      } catch (err) {
        showNavError(err instanceof Error ? err.message : '按键发送失败')
      } finally {
        if (pendingKeyRef.current === keycode) pendingKeyRef.current = null
      }
    })()
  }

  const isConnecting = mode === 'live' && (starting || CONNECTING_STATES.has(webrtc.status))
  const liveError = startError || webrtc.error
  const posterUrl =
    mode === 'live' && !showLiveVideo
      ? lastFramePoster || shot?.url || null
      : mode === 'snapshot'
        ? shot?.url || null
        : null
  const hasFrame = (mode === 'live' && showLiveVideo) || Boolean(posterUrl)
  const shotHref = apiUrl('/api/screenshot', readConnection().server)

  const statusPill = useMemo(() => {
    if (mode === 'off') return { text: '已关闭', title: '实时画面已关闭', tone: 'idle' as const }
    if (mode === 'snapshot') {
      if (shotError && !shot) return { text: '失败', title: shotError, tone: 'warn' as const }
      const shortAt = shot?.at ? shot.at.slice(0, 5) : ''
      return {
        text: shortAt || '快照中',
        title: shot?.at ? `拍摄于 ${shot.at}` : '获取快照中',
        tone: shot ? ('ok' as const) : ('idle' as const),
      }
    }
    if (showLiveVideo) {
      const w = webrtc.stats?.width || previewStatus?.width || 0
      const h = webrtc.stats?.height || previewStatus?.height || 0
      const fps = webrtc.stats?.fps || 0
      const full = w && h ? `${w}×${h}${fps ? ` · ${fps}fps` : ''}` : '实时连接中'
      return {
        text: fps ? `${fps}fps` : 'Live',
        title: full,
        tone: 'ok' as const,
      }
    }
    if (liveError && !isConnecting) return { text: '断开', title: liveError, tone: 'warn' as const }
    return { text: isConnecting ? '连接中' : '等待中', title: '正在建立连接', tone: 'idle' as const }
  }, [isConnecting, liveError, mode, previewStatus?.height, previewStatus?.width, shot, shotError, showLiveVideo, webrtc.stats?.fps, webrtc.stats?.height, webrtc.stats?.width])

  const cycleRotation = () => {
    setRotation((cur) => (cur === 0 ? 90 : cur === 90 ? 270 : 0))
  }

  return (
    <>
      {/* 单行紧凑顶栏：返回 + 模式切换 + 状态 */}
      <header className="navhead shothead">
        <button className="backbtn" data-back="main" title="返回总览" onClick={onBack}>
          <img src={assetUrl('/qp-icons/official/off_l1_back.png')} alt="" />
        </button>

        <div className="shotseg" role="tablist" aria-label="画面模式">
          {MODE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              role="tab"
              aria-selected={mode === opt.value}
              className={'shotseg-btn' + (mode === opt.value ? ' active' : '')}
              onClick={() => setMode(opt.value)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <span
          className={'shotpill ' + statusPill.tone}
          role="status"
          aria-live="polite"
          title={statusPill.title}
        >
          <i className="shotpill-dot" aria-hidden="true" />
          <span>{statusPill.text}</span>
        </span>
      </header>

      <div className="shotbody">
        {/* 无黑边竖屏舞台：尽量吃满全部剩余高度 */}
        <div className={'shotstage' + (hasFrame ? ' has-frame' : '')} id="shotCardWrap">
          <div className="shotscreen">
            <video
              ref={videoRef}
              autoPlay
              muted
              playsInline
              disablePictureInPicture
              aria-label={mode === 'live' && showLiveVideo ? '模拟器实时画面' : undefined}
              aria-hidden={mode === 'live' && showLiveVideo ? undefined : true}
              className={'shotvideo' + (mode === 'live' && showLiveVideo ? ' live' : '')}
              onPointerDown={inputHandlers.onPointerDown}
              onPointerMove={inputHandlers.onPointerMove}
              onWheel={inputHandlers.onWheel}
              onPointerUp={inputHandlers.onPointerUp}
              onPointerCancel={inputHandlers.onPointerCancel}
              onLostPointerCapture={inputHandlers.onLostPointerCapture}
            />

            {posterUrl ? (
              <div className="shotposter-wrap">
                <img
                  id="phoneShot"
                  src={posterUrl}
                  alt={mode === 'live' ? '模拟器最近画面' : '手机当前画面'}
                  draggable={false}
                />
                {mode === 'snapshot' && shot?.url ? (
                  <span className="shotprogress" key={shot.url} aria-hidden="true" />
                ) : null}
              </div>
            ) : null}

            {mode === 'live' && showLiveVideo && !webrtc.inputReady ? (
              <div className="shothint-wrap" role="status">
                <span className="shothint">触控连接中…</span>
              </div>
            ) : null}

            {!hasFrame ? (
              <div
                className={
                  'shotempty' +
                  ((mode === 'live' && liveError) || (mode === 'snapshot' && shotError) ? ' failed' : '')
                }
              >
                {mode === 'off' ? (
                  <>
                    <span className="shotempty-t">实时画面已关闭</span>
                    <span className="shotempty-s">关闭时不占用设备与网络资源</span>
                    <div className="shotempty-acts">
                      <button type="button" className="shotmini primary" onClick={() => setMode('live')}>
                        启动实时
                      </button>
                      <button type="button" className="shotmini" onClick={() => setMode('snapshot')}>
                        查看快照
                      </button>
                    </div>
                  </>
                ) : mode === 'snapshot' ? (
                  <>
                    {!shotError ? <span className="shotspin" aria-hidden="true" /> : null}
                    <span className="shotempty-t">{shotError ? '暂时连不上设备' : '正在获取画面快照'}</span>
                    <span className="shotempty-s">{shotError ? '10 秒后自动重试' : '每 10 秒自动刷新'}</span>
                    {shotError ? (
                      <div className="shotempty-acts">
                        <button type="button" className="shotmini primary" onClick={() => void loadSnapshot(true)}>
                          立即重试
                        </button>
                      </div>
                    ) : null}
                  </>
                ) : liveError && !isConnecting ? (
                  <>
                    <span className="shotempty-t">实时画面连接失败</span>
                    <span className="shotempty-s">{liveError}</span>
                    <div className="shotempty-acts">
                      <button type="button" className="shotmini primary" onClick={startLivePipeline}>
                        重试连接
                      </button>
                      <button type="button" className="shotmini" onClick={() => setMode('snapshot')}>
                        改用快照
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <span className="shotspin" aria-hidden="true" />
                    <span className="shotempty-t">正在建立实时画面</span>
                    <span className="shotempty-s">scrcpy-server H.264 低延迟直连</span>
                  </>
                )}
              </div>
            ) : null}
          </div>
        </div>

        {navError ? (
          <div className="shoterr" role="alert">
            {navError}
          </div>
        ) : mode === 'live' && liveError && hasFrame ? (
          <div className="shoterr" role="alert">
            {liveError}
          </div>
        ) : mode === 'snapshot' && shotError && shot ? (
          <div className="shoterr" role="alert">
            刷新失败：{shotError}
          </div>
        ) : null}

        {/* 单行底栏：Android 导航键 + 画质弹层/刷新 + 全屏 */}
        <div className="shotdock" role="toolbar" aria-label="模拟器导航与控制">
          <div className="shotdock-keys">
            {NAV_ACTIONS.map(({ label, keycode, command }) => (
              <button
                key={keycode}
                type="button"
                className="shotdock-btn"
                title={label}
                aria-label={label}
                onClick={() => triggerNav(keycode, command)}
              >
                <NavIcon keycode={keycode} />
                <span className="shotdock-lbl">{label}</span>
              </button>
            ))}
          </div>

          <div className="shotdock-right">
            {mode === 'live' ? (
              <>
                <div className="shotqpop-anchor" ref={qualityPopRef}>
                  <button
                    type="button"
                    className={'shotdock-btn' + (qualityMenuOpen ? ' active' : '')}
                    aria-haspopup="listbox"
                    aria-expanded={qualityMenuOpen}
                    onClick={() => setQualityMenuOpen((v) => !v)}
                    title="切换实时画质"
                  >
                    <span>{PREVIEW_QUALITY_PRESETS[quality].label}</span>
                    <span className="shotcaret" aria-hidden="true">▾</span>
                  </button>
                  {qualityMenuOpen ? (
                    <div className="shotqpop" role="listbox" aria-label="实时画质预设">
                      {PREVIEW_QUALITY_KEYS.map((key) => {
                        const preset = PREVIEW_QUALITY_PRESETS[key]
                        const selected = quality === key
                        return (
                          <button
                            key={key}
                            type="button"
                            role="option"
                            aria-selected={selected}
                            className={'shotqpop-item' + (selected ? ' active' : '')}
                            onClick={() => setQuality(key)}
                          >
                            <span className="shotqpop-name">{preset.label}</span>
                            <span className="shotqpop-spec">
                              {preset.fps}fps · {preset.maxSize}p
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  ) : null}
                </div>
                {!showLiveVideo || liveError ? (
                  <button
                    type="button"
                    className="shotdock-btn accent"
                    onClick={startLivePipeline}
                    title="重新连接"
                    aria-label="重新连接"
                  >
                    <RefreshIcon />
                  </button>
                ) : null}
                {hasFrame ? (
                  <button
                    type="button"
                    className="shotdock-btn icon-only"
                    onClick={openImmersive}
                    title="全屏控制"
                    aria-label="全屏控制"
                  >
                    <FullscreenIcon />
                  </button>
                ) : null}
              </>
            ) : mode === 'snapshot' ? (
              <>
                <button
                  type="button"
                  className="shotdock-btn accent"
                  onClick={() => void loadSnapshot(true)}
                  title="立即刷新快照"
                >
                  <RefreshIcon />
                  <span className="shotdock-lbl">刷新</span>
                </button>
                <a
                  className="shotdock-btn"
                  href={shotHref}
                  target="_blank"
                  rel="noopener"
                  onClick={(e) => {
                    if (shot?.url && readConnection().server) {
                      e.preventDefault()
                      window.open(shot.url, '_blank', 'noopener')
                    } else if (!shot?.url) {
                      e.preventDefault()
                    }
                  }}
                >
                  原图
                </a>
                {hasFrame ? (
                  <button
                    type="button"
                    className="shotdock-btn icon-only"
                    onClick={openImmersive}
                    title="全屏查看"
                    aria-label="全屏查看"
                  >
                    <FullscreenIcon />
                  </button>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      </div>

      {/* 全屏沉浸预览（挂载到 body，走浏览器历史栈，侧滑返回自动退出） */}
      {immersive
        ? createPortal(
            <div className="shotimm" role="dialog" aria-modal="true" aria-label="全屏实时控制">
              <div className="shotimm-stage" data-rot={String(rotation)}>
                <video
                  ref={immersiveVideoRef}
                  autoPlay
                  muted
                  playsInline
                  disablePictureInPicture
                  data-video-rotation={rotation || undefined}
                  className={'shotimm-video' + (mode === 'live' && showLiveVideo ? ' live' : '')}
                  onPointerDown={inputHandlers.onPointerDown}
                  onPointerMove={inputHandlers.onPointerMove}
                  onWheel={inputHandlers.onWheel}
                  onPointerUp={inputHandlers.onPointerUp}
                  onPointerCancel={inputHandlers.onPointerCancel}
                  onLostPointerCapture={inputHandlers.onLostPointerCapture}
                />
                {(!showLiveVideo || mode !== 'live') && posterUrl ? (
                  <img className="shotimm-img" src={posterUrl} alt="模拟器画面" draggable={false} />
                ) : null}
              </div>
              <div className="shotimm-bar" role="toolbar" aria-label="全屏导航">
                {NAV_ACTIONS.map(({ label, keycode, command }) => (
                  <button
                    key={keycode}
                    type="button"
                    className="shotimm-btn"
                    onClick={() => triggerNav(keycode, command)}
                  >
                    <NavIcon keycode={keycode} />
                    <span>{label}</span>
                  </button>
                ))}
                <button type="button" className="shotimm-btn" onClick={cycleRotation}>
                  旋转
                </button>
                <button type="button" className="shotimm-btn exit" onClick={closeImmersive}>
                  退出
                </button>
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  )
}
