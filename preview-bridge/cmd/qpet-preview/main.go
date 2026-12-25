package main

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"flag"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"qqpet-preview-bridge/internal/service"
	"qqpet-preview-bridge/internal/signaling"
)

func main() {
	var (
		bind          = flag.String("bind", "127.0.0.1", "listen host")
		port          = flag.Int("port", 0, "listen port (0 = ephemeral)")
		secret        = flag.String("secret", "", "optional shared secret for control endpoints")
		serverPath    = flag.String("server-path", "", "path to scrcpy-server jar")
		serverVersion = flag.String("server-version", "5.0.1", "scrcpy-server version")
		adbPath       = flag.String("adb-path", "", "default adb executable path")
		address       = flag.String("address", "", "default adb device serial")
		turnDisabled  = flag.Bool("turn-disabled", false, "disable embedded TURN server")
		turnPort      = flag.Int("turn-port", 3478, "preferred embedded TURN port")
	)
	flag.Parse()

	logger := slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelInfo}))
	svc := service.New(service.Config{
		ADBPath:       *adbPath,
		Address:       *address,
		ServerPath:    *serverPath,
		ServerVersion: *serverVersion,
		TurnDisabled:  *turnDisabled,
		TurnPort:      *turnPort,
	}, logger)

	sigSrv := signaling.New(svc.CurrentPublisher, logger)
	sigSrv.SetICEServersForHost(svc.ICEServersForHost)

	requireSecret := func(next http.HandlerFunc) http.HandlerFunc {
		expected := strings.TrimSpace(*secret)
		return func(w http.ResponseWriter, r *http.Request) {
			if expected != "" {
				got := strings.TrimSpace(r.Header.Get("X-Bridge-Secret"))
				if subtle.ConstantTimeCompare([]byte(got), []byte(expected)) != 1 {
					writeJSON(w, http.StatusUnauthorized, map[string]any{"ok": false, "error": "unauthorized"})
					return
				}
			}
			next(w, r)
		}
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "pid": os.Getpid()})
	})
	mux.HandleFunc("GET /api/status", requireSecret(func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "data": svc.Status()})
	}))
	mux.HandleFunc("POST /api/start", requireSecret(func(w http.ResponseWriter, r *http.Request) {
		var req service.StartRequest
		if r.Body != nil {
			_ = json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&req)
		}
		ctx, cancel := context.WithTimeout(r.Context(), 25*time.Second)
		defer cancel()
		st, err := svc.Start(ctx, req)
		if err != nil {
			writeJSON(w, http.StatusBadGateway, map[string]any{"ok": false, "error": err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "data": st})
	}))
	mux.HandleFunc("POST /api/stop", requireSecret(func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		if err := svc.Stop(ctx); err != nil {
			writeJSON(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "data": svc.Status()})
	}))
	mux.HandleFunc("POST /api/keyevent", requireSecret(func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Keycode int    `json:"keycode"`
			ADBPath string `json:"adbPath"`
			Address string `json:"address"`
		}
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10)).Decode(&body); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "无效的请求体"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		via, err := svc.SendKeyEvent(ctx, body.Keycode, body.ADBPath, body.Address)
		if err != nil {
			writeJSON(w, http.StatusBadGateway, map[string]any{"ok": false, "error": err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "via": via, "keycode": body.Keycode})
	}))
	mux.HandleFunc("POST /webrtc-signaling/api/login", requireSecret(sigSrv.Login))
	mux.HandleFunc("GET /webrtc-signaling/connect_client", sigSrv.Connect)

	ln, err := net.Listen("tcp", fmt.Sprintf("%s:%d", *bind, *port))
	if err != nil {
		logger.Error("listen failed", "error", err)
		os.Exit(1)
	}
	boundPort := ln.Addr().(*net.TCPAddr).Port
	srv := &http.Server{Handler: mux, ReadHeaderTimeout: 10 * time.Second}

	go func() {
		sigCh := make(chan os.Signal, 2)
		signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)
		<-sigCh
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = svc.Stop(ctx)
		_ = srv.Shutdown(ctx)
	}()

	// Signal readiness on stdout as a single JSON line so dashboard.py discovers the bound port immediately.
	readyLine, _ := json.Marshal(map[string]any{"ready": true, "port": boundPort, "pid": os.Getpid()})
	fmt.Println(string(readyLine))

	if err := srv.Serve(ln); err != nil && err != http.ErrServerClosed {
		logger.Error("http serve failed", "error", err)
		os.Exit(1)
	}
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
