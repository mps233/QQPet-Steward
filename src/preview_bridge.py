"""On-demand manager for the lightweight Go scrcpy-WebRTC preview sidecar.

The sidecar is only spawned when live preview is explicitly requested, binds to
127.0.0.1 on an ephemeral port with a per-process shared secret, and stops
scrcpy-server + embedded TURN automatically when idle.
"""
from __future__ import annotations

import atexit
import json
import os
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from src.config import resource_path

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
ALLOWED_NAV_KEYCODES = frozenset({3, 4, 187})  # Home, Back, Recents
DEFAULT_SERVER_VERSION = '5.0.1'
DEFAULT_DEVICE_ID = 'qqpet-device'


def bridge_binary_name() -> str:
    return 'qpet-preview.exe' if sys.platform == 'win32' else 'qpet-preview'


def find_bridge_binary() -> Path | None:
    override = os.environ.get('QQPET_PREVIEW_BRIDGE_BIN', '').strip()
    if override:
        p = Path(override).expanduser()
        if p.is_file():
            return p
    cand = resource_path(Path('resources') / 'preview-bridge' / bridge_binary_name())
    return cand if cand.is_file() else None


def find_scrcpy_server() -> Path | None:
    override = os.environ.get('QQPET_SCRCPY_SERVER_PATH', '').strip()
    if override:
        p = Path(override).expanduser()
        if p.is_file():
            return p
    for rel in (
        Path('resources') / 'scrcpy' / 'scrcpy-server',
        Path('resources') / 'scrcpy-server',
    ):
        cand = resource_path(rel)
        if cand.is_file():
            return cand
    return None


def _parse_first_online_device(adb_path: str) -> str:
    proc = subprocess.run(
        [adb_path, 'devices'],
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=_NO_WINDOW,
    )
    for line in (proc.stdout or '').splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == 'device':
            return parts[0]
    return ''


def _adb_send_keyevent(adb_path: str, serial: str, keycode: int) -> None:
    target = (serial or '').strip()
    if not target:
        target = _parse_first_online_device(adb_path)
    cmd = [adb_path] + (['-s', target] if target else []) + ['shell', 'input', 'keyevent', str(keycode)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        detail = ((proc.stderr or '') + (proc.stdout or '')).strip()[:200]
        raise RuntimeError(detail or f'adb keyevent {keycode} failed (exit {proc.returncode})')


class PreviewBridge:
    """Thread-safe controller for the local Go preview sidecar."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._port: int = 0
        self._secret: str = ''
        self._stderr_tail: list[str] = []

    def is_installed(self) -> tuple[bool, str]:
        bin_path = find_bridge_binary()
        if bin_path is None:
            return False, '未找到实时画面桥接程序（请先运行 tools/build_preview_bridge.py）'
        jar_path = find_scrcpy_server()
        if jar_path is None:
            return False, '未找到 resources/scrcpy/scrcpy-server'
        return True, ''

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None and self._port > 0

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                text = line.rstrip()
                if not text:
                    continue
                with self._lock:
                    self._stderr_tail.append(text)
                    if len(self._stderr_tail) > 40:
                        self._stderr_tail = self._stderr_tail[-40:]
        except Exception:
            pass

    def ensure_started(self) -> tuple[int, str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._port > 0:
                return self._port, self._secret
            self._cleanup_locked()
            bin_path = find_bridge_binary()
            jar_path = find_scrcpy_server()
            if bin_path is None:
                raise RuntimeError('未找到实时画面桥接程序（请先构建 preview-bridge）')
            if jar_path is None:
                raise RuntimeError('未找到 resources/scrcpy/scrcpy-server')
            secret = secrets.token_hex(24)
            cmd = [
                str(bin_path),
                '--bind', '127.0.0.1',
                '--port', '0',
                '--secret', secret,
                '--server-path', str(jar_path),
                '--server-version', DEFAULT_SERVER_VERSION,
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
                creationflags=_NO_WINDOW,
            )
            self._stderr_tail = []
            threading.Thread(target=self._drain_stderr, args=(proc,), daemon=True).start()

            ready_line = self._read_ready_line(proc, timeout=10.0)
            if not ready_line:
                tail = ' | '.join(self._stderr_tail[-4:])
                try:
                    proc.terminate()
                except Exception:
                    pass
                raise RuntimeError(f'实时画面服务启动超时或失败{": " + tail if tail else ""}')

            try:
                info = json.loads(ready_line)
                port = int(info['port'])
            except Exception as exc:
                try:
                    proc.terminate()
                except Exception:
                    pass
                raise RuntimeError(f'实时画面服务返回异常握手信息: {ready_line[:120]}') from exc

            self._proc = proc
            self._port = port
            self._secret = secret
            return port, secret

    @staticmethod
    def _read_ready_line(proc: subprocess.Popen[str], timeout: float) -> str:
        result: list[str] = []

        def _reader() -> None:
            if proc.stdout is None:
                return
            try:
                line = proc.stdout.readline()
                if line:
                    result.append(line.strip())
            except Exception:
                pass

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout)
        return result[0] if result else ''

    def _cleanup_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = 0
        self._secret = ''
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def shutdown(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._port > 0:
                try:
                    self._request_json('POST', '/api/stop', {}, timeout=2.0)
                except Exception:
                    pass
            self._cleanup_locked()

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout: float = 20.0,
    ) -> tuple[int, dict[str, Any]]:
        with self._lock:
            port = self._port
            secret = self._secret
        if port <= 0:
            raise RuntimeError('实时画面服务未运行')
        url = f'http://127.0.0.1:{port}{path}'
        data = json.dumps(payload).encode('utf-8') if payload is not None else None
        headers = {'X-Bridge-Secret': secret}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', 'replace')
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as err:
            raw = err.read().decode('utf-8', 'replace')
            try:
                parsed = json.loads(raw) if raw else {'ok': False, 'error': str(err)}
            except ValueError:
                parsed = {'ok': False, 'error': raw or str(err)}
            return err.code, parsed

    def status(self) -> dict[str, Any]:
        installed, reason = self.is_installed()
        base: dict[str, Any] = {
            'installed': installed,
            'bridgeRunning': False,
            'serverRunning': False,
            'signalingUrl': '/webrtc-signaling',
            'deviceId': DEFAULT_DEVICE_ID,
            'devices': [],
            'serverVersion': DEFAULT_SERVER_VERSION,
        }
        if reason:
            base['reason'] = reason
        if not self.is_running():
            return base
        try:
            code, resp = self._request_json('GET', '/api/status', timeout=4.0)
            if code == 200 and isinstance(resp.get('data'), dict):
                merged = dict(resp['data'])
                merged['bridgeRunning'] = True
                return merged
        except Exception:
            with self._lock:
                self._cleanup_locked()
        return base

    def start(
        self,
        adb_path: str,
        address: str = '',
        max_size: int = 960,
        max_fps: int = 60,
        bit_rate: int = 4_000_000,
    ) -> tuple[int, dict[str, Any]]:
        self.ensure_started()
        jar = find_scrcpy_server()
        payload = {
            'adbPath': adb_path,
            'address': address,
            'deviceId': DEFAULT_DEVICE_ID,
            'serverPath': str(jar) if jar else '',
            'serverVersion': DEFAULT_SERVER_VERSION,
            'maxSize': max(240, min(int(max_size or 960), 4096)),
            'maxFps': max(5, min(int(max_fps or 60), 120)),
            'bitRate': max(500_000, min(int(bit_rate or 4_000_000), 32_000_000)),
        }
        return self._request_json('POST', '/api/start', payload, timeout=25.0)

    def stop(self) -> tuple[int, dict[str, Any]]:
        if not self.is_running():
            return 200, {'ok': True, 'data': self.status()}
        return self._request_json('POST', '/api/stop', {}, timeout=10.0)

    def signaling_login(self) -> tuple[int, dict[str, Any]]:
        if not self.is_running():
            return 503, {'ok': False, 'error': 'WebRTC 服务尚未启动'}
        return self._request_json('POST', '/webrtc-signaling/api/login', {}, timeout=6.0)

    def send_keyevent(self, keycode: int, adb_path: str, address: str = '') -> tuple[int, dict[str, Any]]:
        if keycode not in ALLOWED_NAV_KEYCODES:
            return 400, {'ok': False, 'error': f'不支持的导航按键: {keycode}'}
        if self.is_running():
            try:
                code, resp = self._request_json(
                    'POST',
                    '/api/keyevent',
                    {'keycode': keycode, 'adbPath': adb_path, 'address': address},
                    timeout=10.0,
                )
                if code == 200 and resp.get('ok'):
                    return 200, resp
            except Exception:
                pass
        if not adb_path:
            return 502, {'ok': False, 'error': '找不到 adb，无法发送按键'}
        try:
            _adb_send_keyevent(adb_path, address, keycode)
            return 200, {'ok': True, 'via': 'adb', 'keycode': keycode}
        except Exception as exc:
            return 502, {'ok': False, 'error': str(exc)}

    def proxy_websocket(
        self,
        client_sock: socket.socket,
        path_with_query: str,
        headers: Any,
    ) -> None:
        """Transparently tunnel a WebSocket upgrade request to the local sidecar."""
        with self._lock:
            port = self._port
        if port <= 0 or not self.is_running():
            client_sock.sendall(
                b'HTTP/1.1 503 Service Unavailable\r\n'
                b'Content-Type: text/plain; charset=utf-8\r\n'
                b'Connection: close\r\n'
                b'Content-Length: 29\r\n\r\n'
                b'WebRTC service is not running'
            )
            return

        upstream = socket.create_connection(('127.0.0.1', port), timeout=10.0)
        try:
            upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

            orig_host = (headers.get('X-Forwarded-Host') or headers.get('Host') or '').strip()
            forward_headers = [
                f'GET {path_with_query} HTTP/1.1',
                f'Host: 127.0.0.1:{port}',
            ]
            if orig_host:
                forward_headers.append(f'X-Forwarded-Host: {orig_host}')
            for name in (
                'Upgrade',
                'Connection',
                'Sec-WebSocket-Key',
                'Sec-WebSocket-Version',
                'Sec-WebSocket-Protocol',
                'Sec-WebSocket-Extensions',
                'Origin',
            ):
                val = headers.get(name)
                if val:
                    forward_headers.append(f'{name}: {val}')
            raw_req = ('\r\n'.join(forward_headers) + '\r\n\r\n').encode('latin-1', 'replace')
            upstream.sendall(raw_req)
            upstream.settimeout(None)
            client_sock.settimeout(None)

            sockets = [client_sock, upstream]
            while True:
                readable, _, errored = select.select(sockets, [], sockets, 30.0)
                if errored:
                    break
                for sock in readable:
                    data = sock.recv(65536)
                    if not data:
                        return
                    target = upstream if sock is client_sock else client_sock
                    target.sendall(data)
        except OSError:
            pass
        finally:
            try:
                upstream.close()
            except OSError:
                pass


_BRIDGE = PreviewBridge()
atexit.register(_BRIDGE.shutdown)


def get_bridge() -> PreviewBridge:
    return _BRIDGE
