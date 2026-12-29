"""无线调试断网自愈（mDNS 自动追新端口 + 一键固定 5555 端口）离线单元测试。"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.adb import device as adb_mod
from src.adb.device import AdbError, Device, MdnsService, _extract_ipv4, _is_lan_host, parse_mdns_services
from src.u2dev import U2Device


def test_parse_mdns_services_filters_connect_only():
    sample = (
        "List of discovered mdns services\n"
        "adb-1f584daf-hevzyB\t_adb-tls-connect._tcp\t192.168.50.40:40973\n"
        "adb-1f584daf-pair12\t_adb-tls-pairing._tcp\t192.168.50.40:37001\n"
        "adb-other999-abc123\t_adb-tls-connect._tcp\t192.168.50.99:44112\n"
    )
    svcs = parse_mdns_services(sample)
    assert len(svcs) == 2
    assert svcs[0] == MdnsService(
        instance="adb-1f584daf-hevzyB",
        service_type="_adb-tls-connect._tcp",
        address="192.168.50.40:40973",
        host="192.168.50.40",
        port=40973,
    )
    assert svcs[1].host == "192.168.50.99"
    assert svcs[1].port == 44112


def test_is_lan_host_excludes_loopback():
    assert _is_lan_host("192.168.50.40") is True
    assert _is_lan_host("10.0.0.12") is True
    assert _is_lan_host("127.0.0.1") is False
    assert _is_lan_host("127.0.1.1") is False
    assert _is_lan_host("localhost") is False
    assert _is_lan_host("") is False


def test_extract_ipv4():
    ip_addr_out = (
        "28: wlan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500\n"
        "    inet 192.168.50.40/24 brd 192.168.50.255 scope global wlan0\n"
    )
    assert _extract_ipv4(ip_addr_out) == "192.168.50.40"
    assert _extract_ipv4("default via 192.168.50.1 dev wlan0 src 192.168.50.40") == "192.168.50.40"
    assert _extract_ipv4("inet 127.0.0.1/8 scope host lo") == ""


def test_recover_unreachable_rediscovers_new_mdns_port_by_ip():
    changed: list[tuple[str, str]] = []
    dev = Device("adb", "192.168.50.40:40973", on_serial_changed=lambda o, n: changed.append((o, n)))

    online_state = ["127.0.0.1:16384"]

    def fake_connect(serial: str):
        if serial == "192.168.50.40:43210":
            online_state.append(serial)
            return f"connected to {serial}", False
        return f"cannot connect to {serial}: Connection refused", False

    with (
        patch.object(dev, "_connect_output", side_effect=fake_connect),
        patch.object(dev, "online_devices", side_effect=lambda: list(online_state)),
        patch.object(dev, "getprop", return_value="1f584daf"),
        patch.object(
            dev,
            "mdns_services",
            return_value=[
                MdnsService("adb-1f584daf-hevzyB", "_adb-tls-connect._tcp", "192.168.50.40:43210", "192.168.50.40", 43210),
            ],
        ),
        patch.object(adb_mod, "_tcp_reachable", return_value=False),
    ):
        online = dev._recover_unreachable(list(online_state))

    assert dev.serial == "192.168.50.40:43210"
    assert "192.168.50.40:43210" in online
    assert dev._hw_serial == "1f584daf"
    assert changed == [("192.168.50.40:40973", "192.168.50.40:43210")]


def test_recover_unreachable_matches_hw_serial_even_if_ip_changes():
    dev = Device("adb", "192.168.50.40:5555")
    dev._hw_serial = "1f584daf"

    online_state: list[str] = []

    def fake_connect(serial: str):
        if serial == "192.168.50.88:39999":
            online_state.append(serial)
            return f"connected to {serial}", False
        return "failed to connect", False

    with (
        patch.object(dev, "_connect_output", side_effect=fake_connect),
        patch.object(dev, "online_devices", side_effect=lambda: list(online_state)),
        patch.object(
            dev,
            "mdns_services",
            return_value=[
                MdnsService("adb-other-xyz", "_adb-tls-connect._tcp", "192.168.50.77:40000", "192.168.50.77", 40000),
                MdnsService("adb-1f584daf-new", "_adb-tls-connect._tcp", "192.168.50.88:39999", "192.168.50.88", 39999),
            ],
        ),
        patch.object(adb_mod, "_tcp_reachable", return_value=False),
    ):
        online = dev._recover_unreachable([])

    assert dev.serial == "192.168.50.88:39999"
    assert "192.168.50.88:39999" in online


def test_recover_unreachable_skips_mdns_for_loopback_emulator():
    dev = Device("adb", "127.0.0.1:16384")
    with (
        patch.object(dev, "_connect_output", return_value=("cannot connect", False)),
        patch.object(dev, "online_devices", return_value=[]),
        patch.object(dev, "mdns_services") as mock_mdns,
        patch.object(adb_mod, "_tcp_reachable", return_value=False),
    ):
        dev._recover_unreachable([])
    mock_mdns.assert_not_called()
    assert dev.serial == "127.0.0.1:16384"


def test_switch_to_tcpip_from_wireless_random_port():
    changed: list[tuple[str, str]] = []
    dev = Device("adb", "192.168.50.40:40973", on_serial_changed=lambda o, n: changed.append((o, n)))
    online = ["192.168.50.40:40973"]

    def fake_connect(serial: str):
        if serial == "192.168.50.40:5555":
            online.append(serial)
            return "connected to 192.168.50.40:5555", False
        return "failed", False

    with (
        patch.object(dev, "ensure_connected", return_value="192.168.50.40:40973"),
        patch.object(dev, "getprop", return_value="1f584daf"),
        patch.object(dev, "_run") as mock_run,
        patch.object(dev, "_connect_output", side_effect=fake_connect),
        patch.object(dev, "online_devices", side_effect=lambda: list(online)),
        patch.object(adb_mod, "_tcp_reachable", return_value=True),
        patch.object(adb_mod.time, "sleep", return_value=None),
    ):
        result = dev.switch_to_tcpip(5555, wait_timeout=5.0)

    mock_run.assert_called_once_with("tcpip", "5555")
    assert result == "192.168.50.40:5555"
    assert dev.serial == "192.168.50.40:5555"
    assert changed == [("192.168.50.40:40973", "192.168.50.40:5555")]


def test_switch_to_tcpip_rejects_local_emulator():
    dev = Device("adb", "127.0.0.1:16384")
    with patch.object(dev, "ensure_connected", return_value="127.0.0.1:16384"):
        with pytest.raises(AdbError, match="模拟器"):
            dev.switch_to_tcpip(5555)


def test_u2dev_wait_device_online_picks_up_rediscovered_serial():
    u2dev = U2Device.__new__(U2Device)
    u2dev.adb = MagicMock()
    u2dev.adb.serial = "192.168.50.40:40973"
    calls = {"n": 0}

    def fake_ensure():
        calls["n"] += 1
        if calls["n"] < 2:
            raise AdbError("不在线")
        u2dev.adb.serial = "192.168.50.40:45678"
        return "192.168.50.40:45678"

    u2dev.adb.ensure_connected.side_effect = fake_ensure
    with patch("src.u2dev.time.sleep", return_value=None):
        resolved = u2dev._wait_device_online()

    assert resolved == "192.168.50.40:45678"
    assert calls["n"] == 2
