"""Tests for src.preview_bridge and dashboard preview proxy routes."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import dashboard
from src.dashboard_auth import COOKIE_NAME, session_value
from src.preview_bridge import PreviewBridge


def _start_test_server(tmp_path):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), dashboard.Handler)
    srv.access_key = 'test-access-key-0123456789'
    srv.access_key_file = tmp_path / 'dashboard_access.token'
    t = threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True)
    t.start()
    return srv, srv.server_port


def _req(port: int, method: str, path: str, body: dict | None = None, auth: bool = True):
    headers = {}
    if auth:
        headers['Cookie'] = f'{COOKIE_NAME}={session_value("test-access-key-0123456789")}'
    data = None
    if body is not None:
        data = json.dumps(body).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(
        f'http://127.0.0.1:{port}{path}',
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raw = err.read().decode('utf-8', 'replace')
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, {'raw': raw}


def test_bridge_status_when_missing(monkeypatch):
    bridge = PreviewBridge()
    monkeypatch.setattr('src.preview_bridge.find_bridge_binary', lambda: None)
    monkeypatch.setattr('src.preview_bridge.find_scrcpy_server', lambda: None)
    st = bridge.status()
    assert st['installed'] is False
    assert st['serverRunning'] is False
    assert st['signalingUrl'] == '/webrtc-signaling'


def test_bridge_keyevent_validation_and_adb_fallback(monkeypatch):
    bridge = PreviewBridge()
    code, resp = bridge.send_keyevent(999, adb_path='adb', address='127.0.0.1:7555')
    assert code == 400
    assert resp['ok'] is False

    sent = []
    monkeypatch.setattr(
        'src.preview_bridge._adb_send_keyevent',
        lambda adb_path, serial, keycode: sent.append((adb_path, serial, keycode)),
    )
    code, resp = bridge.send_keyevent(4, adb_path='/usr/bin/adb', address='127.0.0.1:7555')
    assert code == 200
    assert resp == {'ok': True, 'via': 'adb', 'keycode': 4}
    assert sent == [('/usr/bin/adb', '127.0.0.1:7555', 4)]


def test_dashboard_preview_routes_enforce_auth(tmp_path, monkeypatch):
    fake_bridge = PreviewBridge()
    monkeypatch.setattr('src.preview_bridge.find_bridge_binary', lambda: None)
    monkeypatch.setattr('src.preview_bridge.find_scrcpy_server', lambda: None)
    monkeypatch.setattr(dashboard, '_preview_bridge', lambda: fake_bridge)

    srv, port = _start_test_server(tmp_path)
    try:
        code, _ = _req(port, 'GET', '/api/preview/status', auth=False)
        assert code == 401
        code, _ = _req(port, 'POST', '/webrtc-signaling/api/login', body={}, auth=False)
        assert code == 401

        code, body = _req(port, 'GET', '/api/preview/status', auth=True)
        assert code == 200
        assert body['ok'] is True
        assert body['data']['signalingUrl'] == '/webrtc-signaling'

        code, body = _req(port, 'POST', '/webrtc-signaling/api/login', body={}, auth=True)
        assert code == 503
        assert body['ok'] is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_dashboard_preview_keyevent_route(tmp_path, monkeypatch):
    fake_bridge = PreviewBridge()
    monkeypatch.setattr(dashboard, '_preview_bridge', lambda: fake_bridge)
    monkeypatch.setattr(dashboard, '_adb_settings', lambda: ('adb', '127.0.0.1:16384'))
    monkeypatch.setattr(dashboard, '_resolve_adb', lambda _cfg: ('/usr/bin/adb', ''))
    calls = []
    monkeypatch.setattr(
        'src.preview_bridge._adb_send_keyevent',
        lambda adb_path, serial, keycode: calls.append((adb_path, serial, keycode)),
    )

    srv, port = _start_test_server(tmp_path)
    try:
        code, body = _req(port, 'POST', '/api/preview/keyevent', body={'keycode': 3}, auth=True)
        assert code == 200
        assert body['ok'] is True
        assert body['via'] == 'adb'
        assert calls == [('/usr/bin/adb', '127.0.0.1:16384', 3)]
    finally:
        srv.shutdown()
        srv.server_close()
