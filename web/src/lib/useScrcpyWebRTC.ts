import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { apiUrl, fetchSignalingLoginToken, readConnection } from '../api'

export type WebRTCStatus =
  | 'idle'
  | 'connecting'
  | 'signaling'
  | 'waiting_offer'
  | 'connecting_webrtc'
  | 'connected'
  | 'disconnected'
  | 'error'

export interface ScrcpyOptions {
  max_fps?: number
  max_size?: number
  bitrate?: number
  max_bitrate?: number
}

export interface VideoStats {
  fps: number
  bitrateKbps: number
  rttMs: number
  width: number
  height: number
  videoLive: boolean
  iceState: RTCIceConnectionState | 'unknown'
}

export interface ScrcpyCommandResult {
  requestId: string
  success: boolean
  output?: string
  error?: string
}

interface SignalingPayload {
  type: string
  success?: boolean
  output?: string
  result?: string
  error?: string
  request_id?: string
  message?: string
  sdp?: string
  candidate?: RTCIceCandidateInit
}

interface SignalingMessage {
  message_type?: string
  type?: string
  ice_servers?: RTCIceServer[]
  device_info?: { displays?: Array<{ x_res?: number; y_res?: number }> }
  error?: string
  payload?: SignalingPayload
}

export interface RenderedVideoGeometry {
  actualW: number
  actualH: number
  offsetX: number
  offsetY: number
}

export type VideoRotation = 0 | 90 | 270

const DEFAULT_SIGNALING_PATH = '/webrtc-signaling'
const SIGNALING_RETRY_DELAYS_MS = [300, 800]
const SIGNALING_ATTEMPT_TIMEOUT_MS = 5000
const INPUT_CHANNEL_BACKPRESSURE_BYTES = 64 * 1024
const HEARTBEAT_INTERVAL_MS = 5_000
const OFFER_TIMEOUT_MS = 15_000
const RECONNECT_DELAY_MS = 600
const COMMAND_TIMEOUT_MS = 10_000
const RECOVERY_DELAYS_MS = [800, 2_000, 5_000]
const CONNECTION_HEALTH_INTERVAL_MS = 4_000
const DISCONNECT_GRACE_MS = 8_000
const CONTROL_PLANE_GRACE_MS = 8_000
const INPUT_STABLE_WINDOW_MS = 4_000
const IN_PROGRESS_STATUSES: WebRTCStatus[] = ['connecting', 'signaling', 'waiting_offer', 'connecting_webrtc']
const IPV4_RE = /^\d{1,3}(?:\.\d{1,3}){3}$/

const clearTimer = (ref: { current: number | null }, interval = false) => {
  if (ref.current === null) return
  if (interval) window.clearInterval(ref.current)
  else window.clearTimeout(ref.current)
  ref.current = null
}

export function getRenderedVideoGeometry(
  cw: number,
  ch: number,
  vw: number,
  vh: number,
): RenderedVideoGeometry | null {
  if (!cw || !ch || !vw || !vh) return null
  const ratio = vw / vh
  if (cw / ch > ratio) {
    const actualW = ch * ratio
    return { actualW, actualH: ch, offsetX: (cw - actualW) / 2, offsetY: 0 }
  }
  const actualH = cw / ratio
  return { actualW: cw, actualH, offsetX: 0, offsetY: (ch - actualH) / 2 }
}

export function parseVideoRotation(raw?: string | number | null): VideoRotation {
  const n = typeof raw === 'number' ? raw : Number(raw)
  if (n === 90 || n === 270) return n
  if (n === -90) return 270
  return 0
}

export function mapClientPointToVideo(
  clientX: number,
  clientY: number,
  rect: Pick<DOMRect, 'left' | 'top' | 'right' | 'bottom' | 'width' | 'height'>,
  videoWidth: number,
  videoHeight: number,
  targetWidth: number,
  targetHeight: number,
  requireInside: boolean,
  rotation: VideoRotation = 0,
) {
  if (!rect.width || !rect.height || !videoWidth || !videoHeight || !targetWidth || !targetHeight) return null
  const localW = rotation === 0 ? rect.width : rect.height
  const localH = rotation === 0 ? rect.height : rect.width
  const localX =
    rotation === 90
      ? clientY - rect.top
      : rotation === 270
        ? rect.bottom - clientY
        : clientX - rect.left
  const localY =
    rotation === 90
      ? rect.right - clientX
      : rotation === 270
        ? clientX - rect.left
        : clientY - rect.top

  const g = getRenderedVideoGeometry(localW, localH, videoWidth, videoHeight)
  if (!g) return null
  const relX = localX - g.offsetX
  const relY = localY - g.offsetY
  if (requireInside && (relX < 0 || relX > g.actualW || relY < 0 || relY > g.actualH)) return null
  return {
    x: Math.max(0, Math.min(targetWidth - 1, Math.round((relX / g.actualW) * targetWidth))),
    y: Math.max(0, Math.min(targetHeight - 1, Math.round((relY / g.actualH) * targetHeight))),
    w: targetWidth,
    h: targetHeight,
  }
}

export function resolveTouchTargetSize(dw: number, dh: number, vw: number, vh: number) {
  if (!dw || !dh || !vw || !vh) return { width: dw, height: dh }
  return (vw > vh) !== (dw > dh) ? { width: dh, height: dw } : { width: dw, height: dh }
}

export function isTouchMoveBackpressured(action: number, bufferedAmount: number) {
  return action === 2 && bufferedAmount > INPUT_CHANNEL_BACKPRESSURE_BYTES
}

const endpointBase = (u: URL) =>
  `${u.origin}${u.pathname.replace(/\/+$/, '') === '/' ? '' : u.pathname.replace(/\/+$/, '')}`

export function resolveSignalingEndpoints(
  signalingPath: string,
  pageUrl = window.location.href,
  serverBase = readConnection().server,
) {
  const target = serverBase ? apiUrl(signalingPath || DEFAULT_SIGNALING_PATH, serverBase) : (signalingPath || DEFAULT_SIGNALING_PATH)
  const page = new URL(pageUrl)
  const fallback = new URL(DEFAULT_SIGNALING_PATH, page)
  let ep: URL
  try {
    ep = new URL(target, page)
  } catch {
    ep = fallback
  }
  if (!['http:', 'https:', 'ws:', 'wss:'].includes(ep.protocol)) ep = fallback
  ep.search = ''
  ep.hash = ''
  const httpEp = new URL(ep)
  httpEp.protocol = ep.protocol === 'wss:' ? 'https:' : ep.protocol === 'ws:' ? 'http:' : ep.protocol
  const wsEp = new URL(ep)
  wsEp.protocol = ep.protocol === 'https:' ? 'wss:' : ep.protocol === 'http:' ? 'ws:' : ep.protocol
  return { httpBase: endpointBase(httpEp), websocketBase: endpointBase(wsEp) }
}

export function normalizeIceServers(value: unknown): RTCIceServer[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return []
    const r = item as Record<string, unknown>
    const urls = (Array.isArray(r.urls) ? r.urls : [r.urls])
      .filter((u): u is string => typeof u === 'string' && u.trim().length > 0)
      .map((u) => u.trim().replace(/^(turns?):@/i, '$1:'))
    if (!urls.length) return []
    const s: RTCIceServer = { urls: urls.length === 1 ? urls[0]! : urls }
    if (typeof r.username === 'string' && r.username) s.username = r.username
    if (typeof r.credential === 'string' && r.credential) s.credential = r.credential
    return [s]
  })
}

const candidateAddr = (c: string) => String(c || '').trim().replace(/^a=/, '').split(/\s+/)[4] || ''
const candidateIsLoopback = (c: string) => {
  const a = candidateAddr(c)
  return a.startsWith('127.') || a === '::1'
}

function filterCandidateLine(c: string, ip: 'auto' | 'ipv4' | 'ipv6') {
  const addr = candidateAddr(c)
  const isV4 = IPV4_RE.test(addr)
  if (ip === 'ipv4' && addr.includes(':') && !isV4) return false
  if (ip === 'ipv6' && isV4) return false
  return true
}

export function filterSdpCandidates(sdp: string, ip: 'auto' | 'ipv4' | 'ipv6' = 'ipv4') {
  const lines = sdp.split('\r\n')
  const dropLoopback = lines.some((l) => l.startsWith('a=candidate:') && !candidateIsLoopback(l))
  return lines
    .filter(
      (l) =>
        !l.startsWith('a=candidate:') ||
        ((!dropLoopback || !candidateIsLoopback(l)) && filterCandidateLine(l, ip)),
    )
    .join('\r\n')
}

export function captureVideoFrame(video: HTMLVideoElement | null): string | null {
  if (!video || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth || !video.videoHeight) {
    return null
  }
  try {
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
    const dataUrl = canvas.toDataURL('image/jpeg', 0.85)
    return dataUrl.startsWith('data:image/') ? dataUrl : null
  } catch {
    return null
  }
}

export function useScrcpyWebRTC({
  deviceId = 'qqpet-device',
  signalingUrl = DEFAULT_SIGNALING_PATH,
  videoRef,
  scrcpyOptions = {},
}: {
  deviceId?: string
  signalingUrl?: string
  videoRef: RefObject<HTMLVideoElement | null>
  scrcpyOptions?: ScrcpyOptions
}) {
  const scrcpyOptionsRef = useRef(scrcpyOptions)
  useEffect(() => {
    scrcpyOptionsRef.current = scrcpyOptions
  }, [scrcpyOptions])

  const [status, setStatus] = useState<WebRTCStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const [stats, setStats] = useState<VideoStats | null>(null)
  const [inputReady, setInputReady] = useState(false)
  const [mediaStream, setMediaStream] = useState<MediaStream | null>(null)
  const [deviceSize, setDeviceSize] = useState({ width: 1080, height: 1920 })

  const wsRef = useRef<WebSocket | null>(null)
  const pcRef = useRef<RTCPeerConnection | null>(null)
  const inputChannelRef = useRef<RTCDataChannel | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const iceServersRef = useRef<RTCIceServer[]>([])
  const touchSeqRef = useRef(0)
  const generationRef = useRef(0)
  const retryTimerRef = useRef<number | null>(null)
  const attemptTimeoutRef = useRef<number | null>(null)
  const authAbortRef = useRef<AbortController | null>(null)
  const heartbeatTimerRef = useRef<number | null>(null)
  const offerTimeoutRef = useRef<number | null>(null)
  const reconnectTimerRef = useRef<number | null>(null)
  const recoveryTimerRef = useRef<number | null>(null)
  const recoveryAttemptRef = useRef(0)
  const recoveryExhaustedRef = useRef(false)
  const recoveryInFlightRef = useRef(false)
  const disconnectGraceTimerRef = useRef<number | null>(null)
  const controlPlaneTimerRef = useRef<number | null>(null)
  const controlPlaneExpiredRef = useRef(false)
  const inputStableTimerRef = useRef<number | null>(null)
  const connectionIntentRef = useRef(false)
  const mountedRef = useRef(true)
  const statusRef = useRef<WebRTCStatus>('idle')
  const connectRef = useRef<((override?: string) => void) | null>(null)
  const pendingCommandsRef = useRef(
    new Map<string, { requestId: string; resolve: (r: ScrcpyCommandResult) => void; timer: number }>(),
  )
  const prevStatsRef = useRef({ timestamp: 0, bytesReceived: 0, framesDecoded: 0 })

  useEffect(() => {
    statusRef.current = status
  }, [status])

  const sendForward = useCallback(
    (payload: unknown) => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ message_type: 'forward', device_id: deviceId, payload }))
      }
    },
    [deviceId],
  )

  const startHeartbeat = useCallback((ws: WebSocket) => {
    clearTimer(heartbeatTimerRef, true)
    heartbeatTimerRef.current = window.setInterval(() => {
      if (ws.readyState !== WebSocket.OPEN) return
      try {
        ws.send(JSON.stringify({ type: 'ping' }))
      } catch {
        /* onclose handles failure */
      }
    }, HEARTBEAT_INTERVAL_MS)
  }, [])

  const resolvePendingCommands = useCallback((err: string) => {
    const pending = pendingCommandsRef.current
    pendingCommandsRef.current = new Map()
    pending.forEach((e) => {
      window.clearTimeout(e.timer)
      e.resolve({ requestId: e.requestId, success: false, error: err })
    })
  }, [])

  const clearControlPlaneGrace = useCallback(() => {
    controlPlaneExpiredRef.current = false
    clearTimer(controlPlaneTimerRef)
  }, [])

  const resetRecoveryState = useCallback(() => {
    recoveryAttemptRef.current = 0
    recoveryExhaustedRef.current = false
    clearTimer(recoveryTimerRef)
    clearTimer(disconnectGraceTimerRef)
    clearControlPlaneGrace()
    clearTimer(inputStableTimerRef)
  }, [clearControlPlaneGrace])

  const teardownPeerMedia = useCallback(() => {
    const ch = inputChannelRef.current
    inputChannelRef.current = null
    if (ch) {
      ch.onopen = null
      ch.onclose = null
      ch.onerror = null
    }
    setInputReady(false)
    const pc = pcRef.current
    pcRef.current = null
    if (pc) {
      pc.oniceconnectionstatechange = null
      pc.onconnectionstatechange = null
      pc.close()
    }
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    setMediaStream(null)
    if (videoRef.current) videoRef.current.srcObject = null
    prevStatsRef.current = { timestamp: 0, bytesReceived: 0, framesDecoded: 0 }
    setStats(null)
  }, [videoRef])

  const scheduleRecovery = useCallback(
    (force = false) => {
      if (!mountedRef.current || !connectionIntentRef.current || document.hidden) return
      if (typeof navigator !== 'undefined' && navigator.onLine === false) return
      if (recoveryTimerRef.current !== null || IN_PROGRESS_STATUSES.includes(statusRef.current)) return
      if (!force && inputChannelRef.current?.readyState === 'open') {
        clearTimer(recoveryTimerRef)
        clearControlPlaneGrace()
        return
      }
      if (recoveryExhaustedRef.current) return
      const attempt = recoveryAttemptRef.current
      if (attempt >= RECOVERY_DELAYS_MS.length) {
        recoveryExhaustedRef.current = true
        setError('预览连接已断开，请点击重连')
        setStatus('error')
        return
      }
      recoveryTimerRef.current = window.setTimeout(() => {
        recoveryTimerRef.current = null
        if (!mountedRef.current || !connectionIntentRef.current || document.hidden) return
        if (IN_PROGRESS_STATUSES.includes(statusRef.current)) return
        recoveryAttemptRef.current += 1
        recoveryInFlightRef.current = true
        try {
          connectRef.current?.()
        } finally {
          recoveryInFlightRef.current = false
        }
      }, RECOVERY_DELAYS_MS[attempt])
    },
    [clearControlPlaneGrace],
  )

  const armControlPlaneGrace = useCallback(() => {
    if (!mountedRef.current || !connectionIntentRef.current || document.hidden) return
    if (controlPlaneExpiredRef.current) {
      scheduleRecovery(true)
      return
    }
    if (controlPlaneTimerRef.current !== null) return
    controlPlaneTimerRef.current = window.setTimeout(() => {
      controlPlaneTimerRef.current = null
      if (!mountedRef.current || !connectionIntentRef.current || document.hidden) return
      if (pcRef.current?.connectionState !== 'connected' || inputChannelRef.current?.readyState === 'open') return
      controlPlaneExpiredRef.current = true
      scheduleRecovery(true)
    }, CONTROL_PLANE_GRACE_MS)
  }, [scheduleRecovery])

  const createPeerConnection = useCallback(() => {
    if (pcRef.current) return pcRef.current
    const pc = new RTCPeerConnection({ iceServers: iceServersRef.current })
    pcRef.current = pc
    const initStream = new MediaStream()
    streamRef.current = initStream
    setMediaStream(initStream)

    pc.ontrack = (evt) => {
      if (pcRef.current !== pc || evt.track.kind !== 'video') return
      const receiver = evt.receiver as RTCRtpReceiver & {
        playoutDelayHint?: number
        jitterBufferTarget?: number | null
      }
      try {
        if ('playoutDelayHint' in receiver) receiver.playoutDelayHint = 0.015
        if ('jitterBufferTarget' in receiver) receiver.jitterBufferTarget = 15
      } catch {
        /* ignore unsupported browser hints */
      }
      const s = streamRef.current || new MediaStream()
      streamRef.current = s
      if (!s.getTracks().some((t) => t.id === evt.track.id)) s.addTrack(evt.track)
      if (videoRef.current) {
        videoRef.current.srcObject = s
        void videoRef.current.play().catch(() => {})
      }
    }

    pc.onicecandidate = (evt) => {
      if (pcRef.current !== pc || !evt.candidate) return
      const c = evt.candidate.candidate
      if (!c || !filterCandidateLine(c, 'ipv4')) return
      sendForward({
        type: 'ice-candidate',
        candidate: {
          candidate: c,
          sdpMid: evt.candidate.sdpMid,
          sdpMLineIndex: evt.candidate.sdpMLineIndex,
        },
      })
    }

    pc.ondatachannel = (evt) => {
      if (pcRef.current !== pc || evt.channel.label !== 'input-channel') return
      const ch = evt.channel
      ch.bufferedAmountLowThreshold = INPUT_CHANNEL_BACKPRESSURE_BYTES / 2
      inputChannelRef.current = ch
      const sync = () => {
        if (inputChannelRef.current !== ch) return
        const ready = ch.readyState === 'open'
        setInputReady(ready)
        clearTimer(inputStableTimerRef)
        if (!ready) return
        clearTimer(recoveryTimerRef)
        clearControlPlaneGrace()
        inputStableTimerRef.current = window.setTimeout(() => {
          inputStableTimerRef.current = null
          if (inputChannelRef.current !== ch || ch.readyState !== 'open') return
          recoveryAttemptRef.current = 0
          recoveryExhaustedRef.current = false
        }, INPUT_STABLE_WINDOW_MS)
        if (pc.connectionState === 'connected') {
          setError(null)
          setStatus('connected')
        }
      }
      ch.onopen = sync
      ch.onerror = sync
      ch.onclose = () => {
        sync()
        if (inputChannelRef.current === ch) scheduleRecovery()
      }
      sync()
    }

    pc.oniceconnectionstatechange = () => {
      if (pcRef.current !== pc) return
      if (pc.iceConnectionState === 'connected' || pc.iceConnectionState === 'completed') {
        setStatus('connected')
      } else if (pc.iceConnectionState === 'failed') {
        setError('ICE 连接失败')
        setStatus('error')
        clearControlPlaneGrace()
        clearTimer(inputStableTimerRef)
        scheduleRecovery(true)
      }
    }

    pc.onconnectionstatechange = () => {
      if (pcRef.current !== pc) return
      const s = pc.connectionState
      if (s === 'connected') {
        clearTimer(disconnectGraceTimerRef)
        setStatus('connected')
        const ch = inputChannelRef.current
        if (ch?.readyState === 'open') {
          clearControlPlaneGrace()
          clearTimer(recoveryTimerRef)
        } else if (ch?.readyState === 'closed') {
          clearControlPlaneGrace()
          scheduleRecovery()
        } else {
          armControlPlaneGrace()
        }
        return
      }
      if (s === 'failed' || s === 'closed' || s === 'disconnected') {
        if (s === 'failed') setError('WebRTC 连接失败')
        setStatus(s === 'failed' ? 'error' : 'disconnected')
        clearControlPlaneGrace()
        clearTimer(inputStableTimerRef)
        if (s !== 'disconnected') {
          scheduleRecovery(true)
          return
        }
        if (disconnectGraceTimerRef.current === null) {
          disconnectGraceTimerRef.current = window.setTimeout(() => {
            disconnectGraceTimerRef.current = null
            if (pcRef.current === pc && pc.connectionState !== 'connected') scheduleRecovery(true)
          }, DISCONNECT_GRACE_MS)
        }
      }
    }

    return pc
  }, [armControlPlaneGrace, clearControlPlaneGrace, scheduleRecovery, sendForward, videoRef])

  const teardownConnection = useCallback(() => {
    clearTimer(heartbeatTimerRef, true)
    clearTimer(offerTimeoutRef)
    clearTimer(recoveryTimerRef)
    clearTimer(disconnectGraceTimerRef)
    clearControlPlaneGrace()
    clearTimer(inputStableTimerRef)
    clearTimer(reconnectTimerRef)
    resolvePendingCommands('连接已断开')
    clearTimer(retryTimerRef)
    clearTimer(attemptTimeoutRef)
    authAbortRef.current?.abort()
    authAbortRef.current = null
    teardownPeerMedia()
    const ws = wsRef.current
    wsRef.current = null
    if (ws && ws.readyState < WebSocket.CLOSING) ws.close(1000)
  }, [clearControlPlaneGrace, resolvePendingCommands, teardownPeerMedia])

  const disconnect = useCallback(() => {
    connectionIntentRef.current = false
    resetRecoveryState()
    generationRef.current += 1
    teardownConnection()
    setError(null)
    setStatus('disconnected')
  }, [resetRecoveryState, teardownConnection])

  const connect = useCallback(
    (signalingUrlOverride?: string) => {
      connectionIntentRef.current = true
      if (!recoveryInFlightRef.current) resetRecoveryState()
      const generation = ++generationRef.current
      const hadActive = Boolean(wsRef.current || pcRef.current)
      teardownConnection()

      const endpoints = resolveSignalingEndpoints(signalingUrlOverride || signalingUrl)
      setStatus('connecting')
      setError(null)

      const armProtocolTimeout = (message: string) => {
        clearTimer(offerTimeoutRef)
        offerTimeoutRef.current = window.setTimeout(() => {
          offerTimeoutRef.current = null
          if (generationRef.current !== generation) return
          setError(message)
          setStatus('error')
          resolvePendingCommands(message)
        }, OFFER_TIMEOUT_MS)
      }

      const attemptConnection = (attemptIndex: number) => {
        if (generationRef.current !== generation) return
        let finished = false
        let socket: WebSocket | null = null
        let attemptTimeout: number | null = null
        const abort = new AbortController()
        authAbortRef.current = abort

        const clearAttempt = () => {
          if (attemptTimeout !== null) {
            window.clearTimeout(attemptTimeout)
            if (attemptTimeoutRef.current === attemptTimeout) attemptTimeoutRef.current = null
            attemptTimeout = null
          }
          if (authAbortRef.current === abort) authAbortRef.current = null
          abort.abort()
        }

        const failStartup = (reason: unknown) => {
          if (finished || generationRef.current !== generation) return
          finished = true
          clearAttempt()
          clearTimer(heartbeatTimerRef, true)
          clearTimer(offerTimeoutRef)
          resolvePendingCommands('信令连接未建立')
          if (socket) {
            socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null
            if (wsRef.current === socket) wsRef.current = null
            if (socket.readyState < WebSocket.CLOSING) socket.close()
          }
          const retryDelay = SIGNALING_RETRY_DELAYS_MS[attemptIndex]
          if (retryDelay !== undefined) {
            setError(null)
            setStatus('connecting')
            retryTimerRef.current = window.setTimeout(() => {
              retryTimerRef.current = null
              attemptConnection(attemptIndex + 1)
            }, retryDelay)
            return
          }
          setError(reason instanceof Error ? reason.message : '信令服务暂时不可用，请稍后重试')
          setStatus('error')
        }

        attemptTimeout = window.setTimeout(
          () => failStartup(new Error('信令连接超时，请稍后重试')),
          SIGNALING_ATTEMPT_TIMEOUT_MS,
        )
        attemptTimeoutRef.current = attemptTimeout

        void fetchSignalingLoginToken(endpoints.httpBase, abort.signal)
          .then((token) => {
            if (finished || generationRef.current !== generation) return
            const q = deviceId ? `&deviceId=${encodeURIComponent(deviceId)}` : ''
            const ws = new WebSocket(`${endpoints.websocketBase}/connect_client?token=${encodeURIComponent(token)}${q}`)
            socket = ws
            wsRef.current = ws
            let opened = false

            ws.onopen = () => {
              if (generationRef.current !== generation) {
                ws.close()
                return
              }
              opened = finished = true
              clearAttempt()
              setError(null)
              setStatus('signaling')
              startHeartbeat(ws)
              ws.send(JSON.stringify({ message_type: 'connect', device_id: deviceId }))
              armProtocolTimeout('等待信令配置超时，请重新连接')
            }

            ws.onmessage = (event) => {
              if (generationRef.current !== generation) return
              let msg: SignalingMessage
              try {
                msg = JSON.parse(event.data) as SignalingMessage
              } catch {
                setError('收到无效的信令消息')
                setStatus('error')
                return
              }
              const type = msg.message_type || msg.type
              if (type === 'pong') return
              if (type === 'config') {
                iceServersRef.current = Array.isArray(msg.ice_servers) ? normalizeIceServers(msg.ice_servers) : []
                setStatus('waiting_offer')
                sendForward({
                  type: 'request-offer',
                  ip_preference: 'ipv4',
                  scrcpy_options: { max_fps: 60, max_size: 960, bitrate: 4_000_000, ...scrcpyOptionsRef.current },
                })
                armProtocolTimeout('等待设备画面超时，请重试')
                return
              }
              const display = msg.device_info?.displays?.[0]
              if (type === 'device_info' && display) {
                if (display.x_res && display.y_res) {
                  setDeviceSize({ width: display.x_res, height: display.y_res })
                }
                return
              }
              if (type === 'error') {
                clearTimer(offerTimeoutRef)
                clearTimer(recoveryTimerRef)
                const m = msg.error || '信令服务返回错误'
                setError(m)
                setStatus('error')
                resolvePendingCommands(m)
                return
              }
              if (type !== 'device_msg' || !msg.payload?.type) return
              const payload = msg.payload
              if (payload.type === 'command_result') {
                const reqId = typeof payload.request_id === 'string' ? payload.request_id : ''
                const pending = pendingCommandsRef.current.get(reqId)
                if (pending) {
                  window.clearTimeout(pending.timer)
                  pendingCommandsRef.current.delete(reqId)
                  const output = typeof payload.output === 'string' ? payload.output : payload.result
                  const errText = payload.error || (payload.success === false ? output : '')
                  pending.resolve({
                    requestId: reqId,
                    success: payload.success !== false && !errText,
                    output,
                    error: errText || undefined,
                  })
                }
                return
              }
              if (payload.type === 'scrcpy_error') {
                clearTimer(offerTimeoutRef)
                clearTimer(recoveryTimerRef)
                const m = payload.message || '设备端视频服务启动失败'
                setError(m)
                setStatus('error')
                resolvePendingCommands(m)
                teardownPeerMedia()
                return
              }
              if (payload.type === 'offer' && payload.sdp) {
                clearTimer(offerTimeoutRef)
                setError(null)
                setStatus('connecting_webrtc')
                const pc = createPeerConnection()
                const isCurrent = () => generationRef.current === generation && pcRef.current === pc
                void (async () => {
                  try {
                    await pc.setRemoteDescription(
                      new RTCSessionDescription({ type: 'offer', sdp: filterSdpCandidates(payload.sdp!, 'ipv4') }),
                    )
                    if (!isCurrent()) return
                    const answer = await pc.createAnswer()
                    if (!isCurrent()) return
                    let sdp = answer.sdp || ''
                    if (/m=video 0/i.test(sdp)) {
                      setError('浏览器未接受 H.264 视频流，请尝试换用其他浏览器或使用快照模式')
                      setStatus('error')
                      return
                    }
                    const bps = Math.max(
                      1_000_000,
                      scrcpyOptionsRef.current.max_bitrate || scrcpyOptionsRef.current.bitrate || 8_000_000,
                    )
                    sdp = sdp
                      .replace(/m=video ([1-9]\d* .*)\r\n/g, `m=video $1\r\nb=AS:${Math.round(bps / 1000)}\r\n`)
                      .replace(
                        /a=fmtp:(\d+) (.*)\r\n/g,
                        `a=fmtp:$1 $2;x-google-start-bitrate=${bps};x-google-max-bitrate=${bps}\r\n`,
                      )
                    await pc.setLocalDescription(new RTCSessionDescription({ type: 'answer', sdp }))
                    if (!isCurrent() || !pc.localDescription) return
                    sendForward({ type: 'answer', sdp: filterSdpCandidates(pc.localDescription.sdp || '', 'ipv4') })
                  } catch (err) {
                    if (!isCurrent()) return
                    setError(`SDP 协商失败: ${err instanceof Error ? err.message : String(err)}`)
                    setStatus('error')
                  }
                })()
              } else if (payload.type === 'ice-candidate' && payload.candidate) {
                const c = payload.candidate.candidate ?? ''
                if (c && filterCandidateLine(c, 'ipv4')) {
                  void pcRef.current?.addIceCandidate(new RTCIceCandidate(payload.candidate)).catch(() => {})
                }
              }
            }

            ws.onerror = () => {
              if (!opened) failStartup(new Error('信令连接暂时不可用，请稍后重试'))
            }
            ws.onclose = (evt) => {
              if (generationRef.current !== generation) return
              clearTimer(heartbeatTimerRef, true)
              clearTimer(offerTimeoutRef)
              resolvePendingCommands('信令连接已中断')
              if (!opened) {
                failStartup(new Error(evt.code === 1008 ? '信令认证失败' : '信令连接暂时不可用'))
                return
              }
              if (wsRef.current === ws) wsRef.current = null
              if (evt.code === 1000) {
                setError(null)
                setStatus('disconnected')
              } else {
                setError('信令连接已中断，请点击重连')
                setStatus('error')
              }
            }
          })
          .catch(failStartup)
      }

      const begin = () => {
        if (generationRef.current === generation) attemptConnection(0)
      }
      if (hadActive) {
        reconnectTimerRef.current = window.setTimeout(() => {
          reconnectTimerRef.current = null
          begin()
        }, RECONNECT_DELAY_MS)
      } else {
        begin()
      }
    },
    [
      createPeerConnection,
      deviceId,
      resetRecoveryState,
      resolvePendingCommands,
      sendForward,
      signalingUrl,
      startHeartbeat,
      teardownConnection,
      teardownPeerMedia,
    ],
  )

  useEffect(() => {
    connectRef.current = connect
  }, [connect])

  const mapVideoPoint = useCallback(
    (clientX: number, clientY: number, requireInside: boolean, targetVideo?: HTMLVideoElement | null) => {
      const video = targetVideo || videoRef.current
      if (!video || !video.videoWidth || !video.videoHeight) return null
      const rect = video.getBoundingClientRect()
      const rotation = parseVideoRotation(video.dataset?.videoRotation)
      const { width: w, height: h } = resolveTouchTargetSize(
        deviceSize.width,
        deviceSize.height,
        video.videoWidth,
        video.videoHeight,
      )
      return mapClientPointToVideo(clientX, clientY, rect, video.videoWidth, video.videoHeight, w, h, requireInside, rotation)
    },
    [deviceSize.height, deviceSize.width, videoRef],
  )

  const sendTouch = useCallback(
    (action: number, clientX: number, clientY: number, id = 0, targetVideo?: HTMLVideoElement | null) => {
      const ch = inputChannelRef.current
      if (!ch || ch.readyState !== 'open' || isTouchMoveBackpressured(action, ch.bufferedAmount)) return false
      const pt = mapVideoPoint(clientX, clientY, action === 0, targetVideo)
      const coords =
        pt ?? (action === 1 || action === 3 ? { x: 0, y: 0, w: deviceSize.width, h: deviceSize.height } : null)
      if (!coords) return false
      try {
        ch.send(
          JSON.stringify({
            type: 'touch',
            id,
            seq: ++touchSeqRef.current,
            client_ts_ms: Date.now(),
            action,
            ...coords,
          }),
        )
        return true
      } catch {
        return false
      }
    },
    [deviceSize.height, deviceSize.width, mapVideoPoint],
  )

  const sendScroll = useCallback(
    (deltaX: number, deltaY: number, clientX: number, clientY: number, targetVideo?: HTMLVideoElement | null) => {
      const ch = inputChannelRef.current
      if (!ch || ch.readyState !== 'open') return false
      const video = targetVideo || videoRef.current
      const rotation = parseVideoRotation(video?.dataset?.videoRotation)
      const pt = mapVideoPoint(clientX, clientY, true, video)
      if (!pt) return false
      const hscroll = rotation === 90 ? deltaY : rotation === 270 ? -deltaY : deltaX
      const vscroll = rotation === 90 ? -deltaX : rotation === 270 ? deltaX : deltaY
      try {
        ch.send(JSON.stringify({ type: 'scroll', ...pt, hscroll, vscroll, buttons: 0, client_ts_ms: Date.now() }))
        return true
      } catch {
        return false
      }
    },
    [mapVideoPoint, videoRef],
  )

  const sendCommand = useCallback(
    (command: string): Promise<ScrcpyCommandResult> => {
      const ws = wsRef.current
      if (ws?.readyState !== WebSocket.OPEN) {
        return Promise.resolve({ requestId: '', success: false, error: '信令连接未就绪' })
      }
      const requestId = Math.random().toString(36).slice(2)
      return new Promise<ScrcpyCommandResult>((resolve) => {
        const timer = window.setTimeout(() => {
          pendingCommandsRef.current.delete(requestId)
          resolve({ requestId, success: false, error: '命令执行超时' })
        }, COMMAND_TIMEOUT_MS)
        pendingCommandsRef.current.set(requestId, { requestId, resolve, timer })
        try {
          ws.send(JSON.stringify({ message_type: 'command', device_id: deviceId, request_id: requestId, command }))
        } catch {
          window.clearTimeout(timer)
          pendingCommandsRef.current.delete(requestId)
          resolve({ requestId, success: false, error: '命令发送失败' })
        }
      })
    },
    [deviceId],
  )

  // Poll WebRTC stats (fps / bitrate / rtt / resolution)
  useEffect(() => {
    const timer = window.setInterval(async () => {
      const pc = pcRef.current
      if (!pc || document.hidden) return
      const reports = await pc.getStats().catch(() => null)
      if (!reports) return
      let rttMs = 0
      for (const r of reports.values()) {
        if (r.type === 'candidate-pair' && (r.state === 'succeeded' || r.selected || r.nominated)) {
          rttMs = Math.round((r.currentRoundTripTime || 0) * 1000)
          break
        }
      }
      for (const r of reports.values()) {
        if (r.type === 'inbound-rtp' && r.kind === 'video') {
          const now = r.timestamp || performance.now()
          const prev = prevStatsRef.current
          const dtSec = prev.timestamp > 0 ? Math.max(0.001, (now - prev.timestamp) / 1000) : 0
          const bytes = Number(r.bytesReceived || 0)
          const frames = Number(r.framesDecoded || 0)
          const fps =
            typeof r.framesPerSecond === 'number'
              ? Math.round(r.framesPerSecond)
              : dtSec > 0
                ? Math.round(Math.max(0, frames - prev.framesDecoded) / dtSec)
                : 0
          const bitrateKbps = dtSec > 0 ? Math.round((Math.max(0, bytes - prev.bytesReceived) * 8) / dtSec / 1000) : 0
          prevStatsRef.current = { timestamp: now, bytesReceived: bytes, framesDecoded: frames }
          const v = videoRef.current
          setStats({
            fps,
            bitrateKbps,
            rttMs,
            width: Number(r.frameWidth || v?.videoWidth || 0),
            height: Number(r.frameHeight || v?.videoHeight || 0),
            videoLive: (v?.readyState ?? 0) >= HTMLMediaElement.HAVE_CURRENT_DATA && Boolean(v?.videoWidth),
            iceState: pc.iceConnectionState || 'unknown',
          })
          break
        }
      }
    }, 1500)
    return () => window.clearInterval(timer)
  }, [videoRef])

  // Periodic health check
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!mountedRef.current || !connectionIntentRef.current || document.hidden) return
      if (IN_PROGRESS_STATUSES.includes(statusRef.current)) return
      const pc = pcRef.current
      if (!pc) {
        if (statusRef.current === 'disconnected') scheduleRecovery(true)
        return
      }
      if (pc.connectionState === 'connected') {
        if (pc.iceConnectionState === 'failed' || wsRef.current?.readyState !== WebSocket.OPEN) {
          scheduleRecovery(true)
        } else if (inputChannelRef.current?.readyState === 'closed') {
          scheduleRecovery()
        }
      } else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
        scheduleRecovery(true)
      }
    }, CONNECTION_HEALTH_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [scheduleRecovery])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      connectionIntentRef.current = false
      teardownConnection()
    }
  }, [teardownConnection])

  return {
    status,
    error,
    stats,
    inputReady,
    mediaStream,
    deviceSize,
    connect,
    disconnect,
    sendTouch,
    sendScroll,
    sendCommand,
  }
}
