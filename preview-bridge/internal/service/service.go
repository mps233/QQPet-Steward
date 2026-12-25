package service

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"log/slog"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/pion/turn/v5"

	"qqpet-preview-bridge/internal/adb"
	"qqpet-preview-bridge/internal/scrcpy"
	scwebrtc "qqpet-preview-bridge/internal/webrtc"
)

const (
	defaultDeviceID        = "qqpet-device"
	defaultTURNPort        = 3478
	turnFallbackPortSpan   = 32
	turnRealm              = "qqpet-steward"
	mumuSoftEncoderMaxBits = 12_000_000
	backendScrcpy          = "scrcpy"
	defaultIdleStopDelay   = 8 * time.Second
	initialIdleStopDelay   = 30 * time.Second
)

type Config struct {
	ADBPath       string
	Address       string
	DeviceID      string
	ServerPath    string
	ServerVersion string
	TurnDisabled  bool
	TurnPort      int
	TurnPublicIP  string
	TurnUsername  string
	TurnPassword  string
	IdleStopDelay time.Duration
}

type StartRequest struct {
	ADBPath       string `json:"adbPath"`
	Address       string `json:"address"`
	DeviceID      string `json:"deviceId"`
	ServerPath    string `json:"serverPath"`
	ServerVersion string `json:"serverVersion"`
	MaxSize       int    `json:"maxSize"`
	MaxFPS        int    `json:"maxFps"`
	BitRate       int    `json:"bitRate"`
}

type turnCredentials struct {
	port               int
	publicIP           net.IP
	username, password string
	hasUDP, hasTCP     bool
}

type activeRuntime struct {
	session                    *scrcpy.Session
	captureBackend             string
	publisher                  *scwebrtc.Publisher
	idleTimer                  *time.Timer
	adbPath, address, deviceID string
	maxSize, maxFPS, bitRate   int
	startedAt                  time.Time
}

func (r *activeRuntime) stopIdleTimer() {
	if r != nil && r.idleTimer != nil {
		r.idleTimer.Stop()
		r.idleTimer = nil
	}
}

func (r *activeRuntime) closeAll() error {
	if r == nil {
		return nil
	}
	r.stopIdleTimer()
	if r.publisher != nil {
		r.publisher.Close()
	}
	if r.session != nil {
		return r.session.Close()
	}
	return nil
}

type Service struct {
	cfg             Config
	logger          *slog.Logger
	mu              sync.Mutex
	current         *activeRuntime
	turnMu          sync.Mutex
	turnServer      *turn.Server
	turnCredentials *turnCredentials
	adbPath         string
	address         string
	deviceID        string
	serverPath      string
	serverVersion   string
	maxSize         int
	maxFPS          int
	bitRate         int
	idleStopDelay   time.Duration
}

func New(cfg Config, logger *slog.Logger) *Service {
	if logger == nil {
		logger = slog.Default()
	}
	return &Service{
		cfg:           cfg,
		logger:        logger,
		adbPath:       firstNonEmpty(cfg.ADBPath, "adb"),
		address:       strings.TrimSpace(cfg.Address),
		deviceID:      firstNonEmpty(cfg.DeviceID, defaultDeviceID),
		serverPath:    resolveServerPath(cfg.ServerPath),
		serverVersion: firstNonEmpty(cfg.ServerVersion, "5.0.1"),
		maxSize:       960,
		maxFPS:        60,
		bitRate:       4_000_000,
		idleStopDelay: cfg.IdleStopDelay,
	}
}

func resolveServerPath(configured string) string {
	if v := strings.TrimSpace(configured); v != "" {
		return v
	}
	cands := []string{
		"resources/scrcpy/scrcpy-server",
		"resources/scrcpy-server",
		"../resources/scrcpy/scrcpy-server",
	}
	if exe, err := os.Executable(); err == nil {
		dir := filepath.Dir(exe)
		cands = append(cands,
			filepath.Join(dir, "scrcpy-server"),
			filepath.Join(dir, "..", "scrcpy", "scrcpy-server"),
			filepath.Join(dir, "resources", "scrcpy", "scrcpy-server"),
		)
	}
	for _, c := range cands {
		if info, err := os.Stat(c); err == nil && !info.IsDir() {
			if abs, err := filepath.Abs(c); err == nil {
				return abs
			}
			return c
		}
	}
	return ""
}

func (s *Service) Start(ctx context.Context, req StartRequest) (map[string]any, error) {
	s.ensureTURN()
	s.mu.Lock()
	defer s.mu.Unlock()
	adbPath := firstNonEmpty(req.ADBPath, s.adbPath)
	addr := firstNonEmpty(req.Address, s.address)
	devID := firstNonEmpty(req.DeviceID, s.deviceID)
	srvPath := firstNonEmpty(req.ServerPath, s.serverPath)
	maxSize := positive(req.MaxSize, s.maxSize)
	maxFPS := positive(req.MaxFPS, s.maxFPS)
	bitRate := positive(req.BitRate, s.bitRate)

	client := adb.New(adbPath)
	resolvedAddr, err := resolveAndEnsureDevice(ctx, client, addr)
	if err != nil {
		return nil, err
	}
	addr = resolvedAddr

	if s.current != nil {
		changed := (req.MaxSize > 0 && maxSize != s.current.maxSize) ||
			(req.MaxFPS > 0 && maxFPS != s.current.maxFPS) ||
			(req.BitRate > 0 && bitRate != s.current.bitRate) ||
			(adbPath != s.current.adbPath) ||
			(addr != s.current.address) ||
			(devID != s.current.deviceID)
		if !changed {
			return s.statusLocked(), nil
		}
		_ = s.current.closeAll()
		s.current = nil
	}

	if srvPath == "" {
		return nil, fmt.Errorf("找不到 scrcpy-server，请确认 resources/scrcpy/scrcpy-server 存在")
	}

	srvVer := firstNonEmpty(req.ServerVersion, s.serverVersion)
	session, pub, backend, err := s.startCapturePipeline(ctx, client, addr, srvPath, srvVer, maxSize, maxFPS, bitRate)
	if err != nil {
		return nil, err
	}
	pub.SetOnEnded(func() { s.handleVideoEnded(pub) })
	pub.SetOnPeerCountChanged(func(count int) { s.handlePeerCountChanged(pub, count) })
	go pub.FeedVideo()
	rt := &activeRuntime{
		session: session, captureBackend: backend, publisher: pub,
		adbPath: adbPath, address: addr, deviceID: devID,
		maxSize: maxSize, maxFPS: maxFPS, bitRate: bitRate, startedAt: time.Now(),
	}
	rt.idleTimer = time.AfterFunc(s.initialIdleTimeout(), func() { s.stopIfIdle(pub) })
	s.current = rt
	return s.statusLocked(), nil
}

func (s *Service) startCapturePipeline(
	ctx context.Context, client *adb.Client, addr, srvPath, srvVer string, maxSize, maxFPS, bitRate int,
) (*scrcpy.Session, *scwebrtc.Publisher, string, error) {
	scrcpyBitRate := bitRate
	if isLocalEmulatorAddress(addr) && scrcpyBitRate > mumuSoftEncoderMaxBits {
		scrcpyBitRate = mumuSoftEncoderMaxBits
	}
	session := scrcpy.New(scrcpy.Options{
		ADB: client, Serial: addr, ServerPath: srvPath, ServerVersion: srvVer,
		BitRate: scrcpyBitRate, MaxSize: maxSize, MaxFPS: maxFPS, Control: true, Logger: s.logger,
	})
	if err := session.Start(ctx); err != nil {
		return nil, nil, "", err
	}
	pub, err := scwebrtc.New(session, s.logger)
	if err != nil {
		_ = session.Close()
		return nil, nil, "", err
	}
	return session, pub, backendScrcpy, nil
}

func (s *Service) idleTimeout() time.Duration {
	if s.idleStopDelay > 0 {
		return s.idleStopDelay
	}
	return defaultIdleStopDelay
}

func (s *Service) initialIdleTimeout() time.Duration {
	if s.idleStopDelay > 0 {
		return s.idleStopDelay
	}
	return initialIdleStopDelay
}

func (s *Service) handlePeerCountChanged(pub *scwebrtc.Publisher, count int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.current == nil || s.current.publisher != pub {
		return
	}
	if count > 0 {
		s.current.stopIdleTimer()
		return
	}
	s.current.stopIdleTimer()
	delay := s.idleTimeout()
	s.current.idleTimer = time.AfterFunc(delay, func() { s.stopIfIdle(pub) })
}

func (s *Service) stopIfIdle(pub *scwebrtc.Publisher) {
	s.mu.Lock()
	if s.current == nil || s.current.publisher != pub || pub.PeerCount() > 0 {
		s.mu.Unlock()
		return
	}
	entry := s.current
	s.current = nil
	s.mu.Unlock()
	if s.logger != nil {
		s.logger.Info("webrtc preview idle with no viewers, stopping capture", "address", entry.address)
	}
	_ = entry.closeAll()
	s.stopTURN()
}

func (s *Service) handleVideoEnded(pub *scwebrtc.Publisher) {
	s.mu.Lock()
	if s.current == nil || s.current.publisher != pub {
		s.mu.Unlock()
		return
	}
	entry := s.current
	s.current = nil
	s.mu.Unlock()
	_ = entry.closeAll()
	s.stopTURN()
}

func (s *Service) Stop(_ context.Context) error {
	s.stopTURN()
	s.mu.Lock()
	entry := s.current
	s.current = nil
	s.mu.Unlock()
	if entry == nil {
		return nil
	}
	return entry.closeAll()
}

func IsAllowedNavigationKeycode(keycode int) bool {
	return keycode == scrcpy.KeycodeHome || keycode == scrcpy.KeycodeBack || keycode == scrcpy.KeycodeAppSwitch
}

func (s *Service) SendKeyEvent(ctx context.Context, keycode int, adbPath, address string) (string, error) {
	if !IsAllowedNavigationKeycode(keycode) {
		return "", fmt.Errorf("不支持的导航按键 keycode: %d", keycode)
	}
	s.mu.Lock()
	var sess *scrcpy.Session
	defADB, defAddr := s.adbPath, s.address
	if s.current != nil {
		sess = s.current.session
		defADB = s.current.adbPath
		defAddr = s.current.address
	}
	s.mu.Unlock()
	if sess != nil {
		if err := sess.SendKeyTap(keycode); err == nil {
			return "scrcpy", nil
		}
	}
	p := firstNonEmpty(adbPath, defADB)
	a := firstNonEmpty(address, defAddr)
	client := adb.New(p)
	resolved, err := resolveAndEnsureDevice(ctx, client, a)
	if err != nil {
		return "", err
	}
	kcStr := strconv.Itoa(keycode)
	if _, err := client.Input(ctx, resolved, "keyevent", kcStr); err != nil {
		return "", fmt.Errorf("发送按键失败: %w", err)
	}
	return "adb", nil
}

func (s *Service) CurrentPublisher() *scwebrtc.Publisher {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.current == nil {
		return nil
	}
	return s.current.publisher
}

func (s *Service) Status() map[string]any {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.statusLocked()
}

func (s *Service) statusLocked() map[string]any {
	info, err := os.Stat(s.serverPath)
	installed := s.serverPath != "" && err == nil && !info.IsDir()
	st := map[string]any{
		"installed":     installed,
		"serverRunning": s.current != nil,
		"signalingUrl":  "/webrtc-signaling",
		"deviceId":      s.deviceID,
		"devices":       []string{},
		"serverVersion": s.serverVersion,
	}
	if s.current != nil {
		w, h := s.current.publisher.SessionWidth(), s.current.publisher.SessionHeight()
		if w == 0 || h == 0 {
			w, h = s.current.session.FrameSize()
		}
		st["deviceId"] = s.current.deviceID
		st["address"] = s.current.address
		st["width"] = w
		st["height"] = h
		st["captureBackend"] = s.current.captureBackend
		st["viewers"] = s.current.publisher.PeerCount()
		st["startedAt"] = s.current.startedAt.UTC().Format(time.RFC3339)
		st["devices"] = []string{s.current.address}
		st["maxSize"] = s.current.maxSize
		st["maxFps"] = s.current.maxFPS
		st["bitRate"] = s.current.bitRate
	}
	return st
}

func resolveAndEnsureDevice(ctx context.Context, client *adb.Client, address string) (string, error) {
	address = strings.TrimSpace(address)
	devs, err := client.Devices(ctx)
	if err != nil {
		return "", err
	}
	if address == "" {
		for _, d := range devs {
			if d.State == "device" {
				return d.Serial, nil
			}
		}
		return "", fmt.Errorf("未检测到在线 ADB 设备")
	}
	for _, d := range devs {
		if d.Serial == address && d.State == "device" {
			return address, nil
		}
	}
	if strings.Contains(address, ":") {
		if _, err := client.Connect(ctx, address); err != nil {
			return "", err
		}
		devs, err = client.Devices(ctx)
		if err != nil {
			return "", err
		}
		for _, d := range devs {
			if d.Serial == address && d.State == "device" {
				return address, nil
			}
		}
	}
	return "", fmt.Errorf("ADB 设备不可用: %s", address)
}

// --- Embedded TURN ---

func (s *Service) ensureTURN() {
	s.turnMu.Lock()
	defer s.turnMu.Unlock()
	if (s.turnServer != nil && s.turnCredentials != nil) || s.cfg.TurnDisabled {
		return
	}
	port := positive(s.cfg.TurnPort, defaultTURNPort)
	user := firstNonEmpty(s.cfg.TurnUsername, "qqpet")
	pass := s.cfg.TurnPassword
	if pass == "" {
		var b [16]byte
		if _, err := rand.Read(b[:]); err == nil {
			pass = hex.EncodeToString(b[:])
		} else {
			pass = "qqpet-turn"
		}
	}
	pubIP := net.ParseIP(s.cfg.TurnPublicIP)
	if pubIP == nil {
		pubIP = localIPv4()
	}
	if pubIP == nil {
		s.logger.Warn("embedded TURN disabled: unable to resolve local IPv4")
		return
	}
	ln, tcpLn, boundPort, err := bindTURNListeners(port)
	if err != nil {
		s.logger.Warn("embedded TURN bind failed", "requested_port", port, "error", err)
		return
	}
	if uc, ok := ln.(*net.UDPConn); ok {
		_ = uc.SetReadBuffer(2 << 20)
		_ = uc.SetWriteBuffer(2 << 20)
	}
	relayGen := &turn.RelayAddressGeneratorStatic{RelayAddress: pubIP, Address: "0.0.0.0"}
	authKey := turn.GenerateAuthKey(user, turnRealm, pass)
	srvCfg := turn.ServerConfig{
		Realm: turnRealm,
		AuthHandler: func(attr *turn.RequestAttributes) (string, []byte, bool) {
			if attr.Username != user {
				return "", nil, false
			}
			return user, authKey, true
		},
	}
	if ln != nil {
		srvCfg.PacketConnConfigs = []turn.PacketConnConfig{{
			PacketConn:            ln,
			RelayAddressGenerator: relayGen,
		}}
	}
	if tcpLn != nil {
		srvCfg.ListenerConfigs = []turn.ListenerConfig{{
			Listener:              tcpLn,
			RelayAddressGenerator: relayGen,
		}}
	}
	srv, err := turn.NewServer(srvCfg)
	if err != nil {
		if ln != nil {
			_ = ln.Close()
		}
		if tcpLn != nil {
			_ = tcpLn.Close()
		}
		s.logger.Warn("embedded TURN server start failed", "port", boundPort, "error", err)
		return
	}
	s.turnServer = srv
	s.turnCredentials = &turnCredentials{
		port: boundPort, publicIP: pubIP, username: user, password: pass,
		hasUDP: ln != nil, hasTCP: tcpLn != nil,
	}
	s.logger.Info("embedded TURN started", "port", boundPort, "public_ip", pubIP.String(), "udp", ln != nil, "tcp", tcpLn != nil)
}

func listenTURNUDP(port int) (net.PacketConn, error) {
	ln, err := net.ListenPacket("udp", fmt.Sprintf(":%d", port))
	if err != nil {
		ln, err = net.ListenPacket("udp4", fmt.Sprintf("0.0.0.0:%d", port))
	}
	return ln, err
}

func listenTURNTCP(port int) (net.Listener, error) {
	ln, err := net.Listen("tcp", fmt.Sprintf(":%d", port))
	if err != nil {
		ln, err = net.Listen("tcp4", fmt.Sprintf("0.0.0.0:%d", port))
	}
	return ln, err
}

func bindTURNListeners(preferredPort int) (net.PacketConn, net.Listener, int, error) {
	var lastErr error
	for offset := 0; offset <= turnFallbackPortSpan; offset++ {
		p := preferredPort + offset
		if p <= 0 || p > 65535 {
			break
		}
		udpLn, udpErr := listenTURNUDP(p)
		if udpErr != nil {
			lastErr = udpErr
			continue
		}
		tcpLn, tcpErr := listenTURNTCP(p)
		if tcpErr == nil {
			return udpLn, tcpLn, p, nil
		}
		lastErr = tcpErr
		_ = udpLn.Close()
	}
	if udpLn, err := listenTURNUDP(0); err == nil {
		if addr, ok := udpLn.LocalAddr().(*net.UDPAddr); ok && addr.Port > 0 {
			tcpLn, _ := listenTURNTCP(addr.Port)
			return udpLn, tcpLn, addr.Port, nil
		}
		_ = udpLn.Close()
	} else {
		lastErr = err
	}
	if tcpLn, err := listenTURNTCP(preferredPort); err == nil {
		return nil, tcpLn, preferredPort, nil
	}
	if tcpLn, err := listenTURNTCP(0); err == nil {
		if addr, ok := tcpLn.Addr().(*net.TCPAddr); ok && addr.Port > 0 {
			return nil, tcpLn, addr.Port, nil
		}
		_ = tcpLn.Close()
	}
	if lastErr == nil {
		lastErr = fmt.Errorf("unable to bind TURN port starting at %d", preferredPort)
	}
	return nil, nil, 0, lastErr
}

func (s *Service) ICEServersForHost(requestHost string) []any {
	s.mu.Lock()
	running := s.current != nil
	s.mu.Unlock()
	if running {
		s.ensureTURN()
	}
	s.turnMu.Lock()
	srv, creds := s.turnServer, s.turnCredentials
	s.turnMu.Unlock()
	if srv == nil || creds == nil {
		return []any{}
	}
	host := creds.publicIP.String()
	if reqHost := usableRequestHost(requestHost); reqHost != "" && strings.TrimSpace(s.cfg.TurnPublicIP) == "" {
		host = reqHost
	}
	hp := net.JoinHostPort(host, strconv.Itoa(creds.port))
	urls := make([]string, 0, 3)
	if creds.hasUDP {
		urls = append(urls, "turn:"+hp+"?transport=udp")
	}
	if creds.hasTCP {
		urls = append(urls, "turn:"+hp+"?transport=tcp")
	}
	if creds.hasUDP {
		urls = append(urls, "stun:"+hp)
	}
	if len(urls) == 0 {
		return []any{}
	}
	return []any{map[string]any{"urls": urls, "username": creds.username, "credential": creds.password}}
}

func usableRequestHost(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return ""
	}
	if idx := strings.IndexByte(raw, ','); idx >= 0 {
		raw = strings.TrimSpace(raw[:idx])
	}
	host := raw
	if h, _, err := net.SplitHostPort(raw); err == nil {
		host = h
	}
	host = strings.Trim(strings.TrimSpace(host), "[]")
	if host == "" || strings.EqualFold(host, "localhost") {
		return ""
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return ""
	}
	return host
}

func (s *Service) stopTURN() {
	s.turnMu.Lock()
	srv := s.turnServer
	s.turnServer, s.turnCredentials = nil, nil
	s.turnMu.Unlock()
	if srv != nil {
		_ = srv.Close()
	}
}

func localIPv4() net.IP {
	ifaces, err := net.Interfaces()
	if err != nil {
		return nil
	}
	var fallback net.IP
	for _, iface := range ifaces {
		if iface.Flags&net.FlagUp == 0 || iface.Flags&net.FlagLoopback != 0 {
			continue
		}
		virtual := isVirtualInterface(iface.Name)
		addrs, _ := iface.Addrs()
		for _, a := range addrs {
			var ip net.IP
			switch v := a.(type) {
			case *net.IPNet:
				ip = v.IP
			case *net.IPAddr:
				ip = v.IP
			}
			v4 := ip.To4()
			if v4 == nil || v4.IsLoopback() || v4.IsLinkLocalUnicast() || isFakeIPv4(v4) {
				continue
			}
			if !virtual {
				return v4
			}
			if fallback == nil {
				fallback = v4
			}
		}
	}
	return fallback
}

func isVirtualInterface(name string) bool {
	lower := strings.ToLower(name)
	for _, prefix := range []string{"utun", "bridge", "vmenet", "awdl", "llw", "anpi", "gif", "stf", "docker", "vmnet", "tap", "tun"} {
		if strings.HasPrefix(lower, prefix) {
			return true
		}
	}
	return false
}

func isFakeIPv4(ip net.IP) bool {
	v4 := ip.To4()
	return v4 != nil && v4[0] == 198 && (v4[1] == 18 || v4[1] == 19)
}

func isLocalEmulatorAddress(addr string) bool {
	a := strings.ToLower(strings.TrimSpace(addr))
	return strings.HasPrefix(a, "127.0.0.1:") || strings.HasPrefix(a, "localhost:") || strings.HasPrefix(a, "emulator-")
}

func firstNonEmpty(vals ...string) string {
	for _, v := range vals {
		if t := strings.TrimSpace(v); t != "" {
			return t
		}
	}
	return ""
}

func positive(v, fb int) int {
	if v > 0 {
		return v
	}
	return fb
}
