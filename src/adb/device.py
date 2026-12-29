"""adb 设备封装：设备检测与连接管理、adb 命令管道。

画面截图与点击/滑动等操控已改由 uiautomator2 负责（见 src/u2dev.py），
这里只保留 u2 连接前的 adb server/设备在线管理。
"""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable

from ..progress import log

# Windows 下隐藏 adb 子进程的命令行窗口（exe 无控制台模式下每次调用都会闪窗）
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# adb connect 输出里代表"adb server 自身网络栈异常"的关键词（而不是目标设备不在线）。
# 长期运行的 adb server 会这样：连任何局域网目标都报 No route to host，只有回环上的
# 模拟器还能用（实测跑满 5 天的 server 连手机和路由器都报不可达，kill-server 才好）。
# 单看这个词不足以定罪——手机真的关机/掉出 Wi-Fi 时内核也会回 no route to host
# ——所以还要配合 _tcp_reachable() 直连目标端口交叉验证（见 _recover_unreachable）。
_SERVER_BROKEN_HINTS = ("no route to host", "cannot connect to daemon", "protocol fault")

# 判断"adb 连不上但目标本身可达"用的 TCP 探测超时（秒）
_TCP_PROBE_TIMEOUT = 3.0


class AdbError(RuntimeError):
    pass


@dataclass(frozen=True)
class _DeviceEntry:
    serial: str
    state: str
    transport_id: int | None = None
    product: str = ""
    model: str = ""


def _parse_device_list(output: str) -> list[_DeviceEntry]:
    """解析 `adb devices -l`，保留 transport_id/model 供重复序列号消歧。"""
    entries: list[_DeviceEntry] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", "List of devices")):
            continue
        match = re.match(r"^(\S+)\s+(\S+)(?:\s+(.*))?$", line)
        if not match or match.group(1).startswith("("):
            continue
        tags: dict[str, str] = {}
        for part in (match.group(3) or "").split():
            key, sep, value = part.partition(":")
            if sep:
                tags[key] = value
        try:
            transport_id = int(tags["transport_id"]) if "transport_id" in tags else None
        except ValueError:
            transport_id = None
        entries.append(_DeviceEntry(
            serial=match.group(1),
            state=match.group(2),
            transport_id=transport_id,
            product=tags.get("product", ""),
            model=tags.get("model", ""),
        ))
    return entries


def _tcp_reachable(host: str, port: int, timeout: float = _TCP_PROBE_TIMEOUT) -> bool:
    """用本机内核直连 host:port，判断目标是否真的可达（绕过 adb server）。

    用来区分"adb server 网络栈坏了"和"手机真的不在线"：TCP 连得上说明网络与
    目标 adb 端口都正常，连不上才可能是设备侧问题。
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _split_serial(serial: str) -> tuple[str, int] | None:
    """拆 'host:port' 形式的 serial；不是远程串口（USB 真机/emulator-xxxx）返回 None。"""
    if ":" not in (serial or ""):
        return None
    host, _, port_s = serial.rpartition(":")
    try:
        return host, int(port_s)
    except ValueError:
        return None


@dataclass(frozen=True)
class MdnsService:
    """`adb mdns services` 发现的一条无线调试广播记录。"""
    instance: str
    service_type: str
    address: str
    host: str
    port: int


def _is_lan_host(host: str) -> bool:
    """判断 host 是否是局域网设备地址（排除本机回环模拟器 127.0.0.1 / localhost）。"""
    h = (host or "").strip().lower()
    if not h or h in ("localhost", "0.0.0.0", "::1", "[::1]"):
        return False
    return not h.startswith("127.")


def parse_mdns_services(output: str) -> list[MdnsService]:
    """解析 `adb mdns services` 输出，仅保留 `_adb-tls-connect` 连接服务（跳过配对服务）。"""
    services: list[MdnsService] = []
    for raw in (output or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", "List of ")):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        instance, svc_type, address = parts[0], parts[1], parts[2]
        if "_adb-tls-connect" not in svc_type:
            continue
        parsed = _split_serial(address)
        if parsed is None:
            continue
        host, port = parsed
        services.append(MdnsService(
            instance=instance,
            service_type=svc_type,
            address=address,
            host=host,
            port=port,
        ))
    return services


def _extract_ipv4(text: str) -> str:
    """从 `ip -f inet addr show wlan0` 或 `ip route` 输出提取局域网 IPv4。"""
    for pat in (
        r"\binet\s+(\d+\.\d+\.\d+\.\d+)/",
        r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)\b",
    ):
        for m in re.finditer(pat, text or ""):
            ip = m.group(1)
            if _is_lan_host(ip):
                return ip
    return ""


class Device:
    def __init__(
        self,
        adb_path: str,
        serial: str = "",
        on_serial_changed: Callable[[str, str], None] | None = None,
    ):
        self.adb = adb_path
        self.serial = serial
        self._hw_serial = ""
        self._on_serial_changed = on_serial_changed

    # ---- 基础命令 ----

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        proc = subprocess.run(cmd, capture_output=True, timeout=60,
                              creationflags=_NO_WINDOW)
        if check and proc.returncode != 0:
            raise AdbError(
                f"adb 命令失败: {' '.join(cmd)}\n{proc.stderr.decode('utf-8', 'replace')}"
            )
        return proc

    def _run_server(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """执行不绑定具体序列号的 adb 命令（server/USB transport 管理）。"""
        cmd = [self.adb, *args]
        proc = subprocess.run(cmd, capture_output=True, timeout=30,
                              creationflags=_NO_WINDOW)
        if check and proc.returncode != 0:
            raise AdbError(
                f"adb 命令失败: {' '.join(cmd)}\n{proc.stderr.decode('utf-8', 'replace')}"
            )
        return proc

    # ---- 设备状态 ----

    def online_devices(self) -> list[str]:
        """返回在线设备序列号列表（不依赖 self.serial）。"""
        proc = subprocess.run(
            [self.adb, "devices"], capture_output=True, timeout=10, check=True,
            creationflags=_NO_WINDOW,
        )
        serials = []
        for line in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
            parts = line.split()
            if len(parts) == 2 and parts[1] == "device":
                serials.append(parts[0])
        return serials

    def _device_entries(self) -> list[_DeviceEntry]:
        proc = self._run_server("devices", "-l")
        return _parse_device_list(proc.stdout.decode("utf-8", "replace"))

    def _transport_has_android_shell(self, transport_id: int) -> bool:
        """用 Android 专有属性区分手机与同样暴露 ADB 接口的 MTP/数据卡。"""
        try:
            proc = subprocess.run(
                [
                    self.adb, "-t", str(transport_id), "shell", "getprop",
                    "ro.build.version.sdk",
                ],
                capture_output=True,
                timeout=5,
                creationflags=_NO_WINDOW,
            )
        except Exception:  # noqa: BLE001 - 探测失败/超时按非 Android 处理
            return False
        return proc.returncode == 0 and proc.stdout.decode(
            "utf-8", "replace").strip().isdigit()

    def _is_android_entry(self, entry: _DeviceEntry) -> bool:
        if entry.product or entry.model:
            return True
        # 数据卡只暴露 ADB 接口、没有 product/model；先看其串口特征，避免每次探测都等 shell 超时。
        if entry.serial.lower().startswith(("mdm", "quectel")):
            return False
        return entry.transport_id is not None and self._transport_has_android_shell(
            entry.transport_id)

    def _detach_transport(self, transport_id: int) -> bool:
        try:
            proc = self._run_server(
                "-t", str(transport_id), "usb", "detach", check=False)
        except Exception as e:  # noqa: BLE001 - 老版本 adb 不支持时交给上层明确报错
            log(f"断开重复 ADB transport {transport_id} 失败: {e}")
            return False
        if proc.returncode != 0:
            detail = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
            log(f"断开重复 ADB transport {transport_id} 失败: {detail or proc.returncode}")
            return False
        return True

    def _repair_duplicate_serial(
        self, entries: list[_DeviceEntry] | None = None,
    ) -> None:
        """同序列号有多条在线 transport 时，保留手机并断开非 Android 接口。

        实际踩坑：OnePlus 手机和 DJIO 的 Quectel 数据卡都上报 `1f584daf`，
        `adb -s 1f584daf` 会报 "more than one device with serial"，调度器启动即退出。
        数据卡没有 Android shell；`usb detach` 只重枚举它自己的 ADB 接口，不杀应用、
        也不会断开手机。
        """
        rows = entries if entries is not None else self._device_entries()
        matches = [
            row for row in rows
            if row.serial == self.serial and row.state == "device"
        ]
        if len(matches) < 2:
            return

        android_rows = [row for row in matches if self._is_android_entry(row)]
        if not android_rows:
            return
        android_ids = {row.transport_id for row in android_rows}
        extras = [
            row for row in matches
            if row.transport_id is not None and row.transport_id not in android_ids
        ]
        for row in extras:
            log(
                f"检测到序列号 {self.serial} 重复：transport {row.transport_id} "
                f"无 Android shell，断开该数据卡 ADB 接口"
            )
            self._detach_transport(row.transport_id)

    def ensure_connected(self) -> str:
        """确认 adb server 已启动且有设备在线；未指定序列号时选中第一台。返回序列号。

        指定了 host:port 形式的远程设备（无线真机/模拟器）而它不在线时会自动补一次
        adb connect；若 connect 报"不可达"但目标端口本机内核直连可达，说明是 adb
        server 自身网络栈坏了（长期运行常见），重启 server 并恢复其它远程设备后再试
        （见 _recover_unreachable）。
        """
        self._run_server("start-server")
        if self.serial:
            self._repair_duplicate_serial()
        devices = self.online_devices()
        if self.serial:
            if devices.count(self.serial) > 1:
                # detach 是异步的；给 adb server 一点时间消化，避免刚断开就误报。
                time.sleep(0.5)
                devices = self.online_devices()
            if self.serial not in devices:
                devices = self._recover_unreachable(devices)
            if self.serial not in devices:
                raise AdbError(f"指定设备 {self.serial} 不在线，当前在线: {devices or '无'}")
            if devices.count(self.serial) > 1:
                raise AdbError(
                    f"序列号 {self.serial} 对应多条在线 ADB transport，"
                    "且无法自动断开非 Android 接口"
                )
            self._remember_hw_serial()
            return self.serial
        if not devices:
            raise AdbError("没有在线的 adb 设备，请检查 USB 连接与调试授权。")
        self.serial = devices[0]
        self._remember_hw_serial()
        return self.serial

    def _remember_hw_serial(self) -> None:
        """首次连上局域网设备后记住硬件序列号（ro.serialno），断网换 IP/端口时供 mDNS 精确匹配。"""
        if self._hw_serial:
            return
        parsed = _split_serial(self.serial)
        if parsed is None or not _is_lan_host(parsed[0]):
            return
        try:
            hw = self.getprop("ro.serialno")
        except Exception:  # noqa: BLE001 - 非致命缓存，读取失败不影响主流程
            return
        if hw:
            self._hw_serial = hw

    def _notify_serial_changed(self, old: str, new: str) -> None:
        if not old or not new or old == new or self._on_serial_changed is None:
            return
        try:
            self._on_serial_changed(old, new)
        except Exception as e:  # noqa: BLE001 - 回调失败不能打断连接恢复
            log(f"更新设备地址回调失败（已忽略）: {e}")

    def mdns_services(self) -> list[MdnsService]:
        """查询当前局域网内 Android 11+ 无线调试 mDNS 广播服务。"""
        try:
            proc = subprocess.run(
                [self.adb, "mdns", "services"],
                capture_output=True,
                timeout=5,
                creationflags=_NO_WINDOW,
                check=False,
            )
        except Exception:  # noqa: BLE001 - 旧版 adb 或瞬时超时按无结果处理
            return []
        if proc.returncode != 0:
            return []
        return parse_mdns_services(proc.stdout.decode("utf-8", "replace"))

    def _find_mdns_candidate(self, host: str) -> MdnsService | None:
        """在 mDNS 广播里寻找同一台手机的新无线调试地址。

        优先级：
        1. 已缓存硬件序列号（`adb-<ro.serialno>-*`），即使手机重连 Wi-Fi 后 IP 也变了仍能命中；
        2. 与旧地址相同局域网 IP（冷启动前端口已经变化时兜底）。
        """
        services = self.mdns_services()
        if not services:
            return None
        if self._hw_serial:
            prefix = f"adb-{self._hw_serial}-"
            hw_matches = [s for s in services if s.instance.startswith(prefix)]
            if hw_matches:
                for s in hw_matches:
                    if s.host == host:
                        return s
                return hw_matches[-1]
        same_host = [s for s in services if s.host == host]
        if same_host:
            return same_host[-1]
        return None

    def _try_wireless_rediscover(
        self, host: str, old_port: int, devices: list[str],
    ) -> list[str]:
        """无线真机旧端口连不上时自动找回新端口（5555 固定端口 + mDNS 无线调试广播）。"""
        if not _is_lan_host(host):
            return devices

        candidates: list[tuple[str, str]] = []
        # 1) 旧端口不是 5555 时，若同 IP 的 5555 端口已开启（如之前固定过 tcpip 5555），优先切回 5555
        if old_port != 5555:
            fixed_addr = f"{host}:5555"
            if fixed_addr in devices or _tcp_reachable(host, 5555, timeout=1.5):
                candidates.append((fixed_addr, "固定 5555 端口"))

        # 2) 查询 mDNS 无线调试广播（Android 11+ 重连 Wi-Fi / 重开无线调试后会自动换新端口）
        mdns_hit = self._find_mdns_candidate(host)
        if mdns_hit is not None and mdns_hit.address != self.serial:
            candidates.append((mdns_hit.address, f"mDNS 广播 {mdns_hit.instance}"))

        # 3) 兜底：若 adb 自己已经把同 IP 的新端口连进了 devices 列表，直接切过去
        for dev in devices:
            parsed = _split_serial(dev)
            if parsed is not None and parsed[0] == host and dev != self.serial:
                if all(addr != dev for addr, _ in candidates):
                    candidates.append((dev, "在线同 IP 新端口"))

        for new_addr, source in candidates:
            if new_addr not in devices:
                self._connect_output(new_addr)
            online = self.online_devices()
            if new_addr in online:
                old = self.serial
                self.serial = new_addr
                log(f"无线调试地址已自动切换（{source}）: {old} -> {new_addr}")
                self._remember_hw_serial()
                self._notify_serial_changed(old, new_addr)
                return online
        return devices

    def _device_wifi_ip(self) -> str:
        """从已连上的手机读取当前 Wi-Fi IPv4（供 USB 或未知 IP 切 tcpip 5555 用）。"""
        for cmd in (
            ("shell", "ip", "-f", "inet", "addr", "show", "wlan0"),
            ("shell", "ip", "route"),
        ):
            proc = self._run(*cmd, check=False)
            if proc.returncode == 0:
                ip = _extract_ipv4(proc.stdout.decode("utf-8", "replace"))
                if ip:
                    return ip
        return ""

    def switch_to_tcpip(self, port: int = 5555, wait_timeout: float = 15.0) -> str:
        """将当前在线手机切到固定 TCP/IP 端口（默认 5555），断开/切换 Wi-Fi 后端口不再变化。

        支持直接从现有无线调试连接（无需插数据线）或 USB 连接切换。
        切换完成后更新 `self.serial` 为 `<ip>:<port>` 并返回新地址。
        """
        current = self.ensure_connected()
        parsed = _split_serial(current)
        if parsed is not None and not _is_lan_host(parsed[0]):
            raise AdbError(f"当前设备 {current} 是本机模拟器，无需固定无线端口")

        host = parsed[0] if parsed is not None else self._device_wifi_ip()
        if not host:
            raise AdbError("无法获取手机局域网 IP，请确认手机已连接 Wi-Fi")

        target = f"{host}:{port}"
        if current == target:
            return target

        self._remember_hw_serial()
        log(f"正在将设备 {current} 切换到固定端口 {target}（adb tcpip {port}）...")
        self._run("tcpip", str(port))

        deadline = time.monotonic() + wait_timeout
        while time.monotonic() < deadline:
            time.sleep(1.0)
            if _tcp_reachable(host, port, timeout=1.5):
                self._connect_output(target)
                if target in self.online_devices():
                    old = self.serial
                    self.serial = target
                    # 清理旧随机端口的残留 offline 条目（仅远程 host:port 需要 disconnect）
                    if _split_serial(old) is not None and old != target:
                        self._run_server("disconnect", old, check=False)
                    log(f"已固定无线端口: {old} -> {target}（切 Wi-Fi / 断网后端口保持不变）")
                    self._notify_serial_changed(old, target)
                    return target
        raise AdbError(
            f"已执行 adb tcpip {port}，但 {wait_timeout:.0f}s 内未能连上 {target}；"
            "请确认电脑与手机在同一 Wi-Fi 下"
        )

    def _recover_unreachable(self, devices: list[str]) -> list[str]:
        """目标远程设备不在线时自救：先 adb connect，必要时重启 adb server，再走无线 mDNS 追新端口。

        只处理 host:port 形式的 serial（USB 真机不适用；emulator-* 别名由 adb 自己
        重连，不需要手动 connect）。

        重启 server 的条件 = adb 侧连不上（报不可达，或 connect 直接超时挂住）
        **且** 本机内核直连目标端口正常：证明网络与设备 adb 端口都没问题，毛病在
        server 自己。设备真的关机/掉出 Wi-Fi 时 TCP 探测同样失败，不会误重启。
        """
        target = _split_serial(self.serial)
        if target is None:
            return devices
        host, port = target
        out, timed_out = self._connect_output(self.serial)
        if not timed_out and out and "failed" not in out.lower():
            online = self.online_devices()
            if self.serial in online:
                return online
        broken = timed_out or any(h in (out or "").lower() for h in _SERVER_BROKEN_HINTS)
        if broken and _tcp_reachable(host, port):
            reason = 'adb connect 超时挂住' if timed_out else f'adb 报告不可达（{out}）'
            log(f'{reason}，但本机直连 {self.serial} 正常，'
                f'疑似 adb server 网络栈异常，重启 adb server 后重试')
            self._restart_server_restoring_remotes(devices)
            online = self.online_devices()
            if self.serial in online:
                return online
        else:
            online = self.online_devices()
            if self.serial in online:
                return online

        # 旧端口仍不在线：尝试局域网固定 5555 或 Android 11+ mDNS 广播找新端口
        return self._try_wireless_rediscover(host, port, online)

    def _connect_output(self, serial: str) -> tuple[str, bool]:
        """执行 adb connect，返回 (输出文本, 是否超时)。

        adb connect 的失败信息走 stdout 且退出码仍为 0，只能靠文本判断；server
        挂起时命令会超时，返回 (空串, True) 让调用方走重启 server 分支。
        """
        try:
            proc = subprocess.run([self.adb, "connect", serial], capture_output=True,
                                  timeout=15, creationflags=_NO_WINDOW, check=False)
        except subprocess.TimeoutExpired:
            return "", True
        except Exception:  # noqa: BLE001 - 其它连接层失败按"connect 未成功"处理
            return "", False
        return (proc.stdout.decode("utf-8", "replace")
                + proc.stderr.decode("utf-8", "replace")).strip(), False

    def _restart_server_restoring_remotes(self, known: list[str]) -> None:
        """重启 adb server，并重新 connect 之前在线过的所有远程设备。

        kill-server 会把本机所有设备（其它模拟器实例、USB 真机）踢下线，而 host:port
        条目不会自动恢复——必须逐个 connect 回来，否则修好一个设备会弄丢其它设备。
        每步都不抛异常：server 已经不正常时，尽力恢复优于中断启动流程。
        """
        remotes = [s for s in known if _split_serial(s) is not None and s != self.serial]
        for args in (("kill-server",), ("start-server",)):
            try:
                subprocess.run([self.adb, *args], capture_output=True, timeout=30,
                               creationflags=_NO_WINDOW, check=False)
            except Exception as e:  # noqa: BLE001 - 卡死时超时，继续走后续 connect
                log(f'adb {" ".join(args)} 执行异常（继续尝试恢复）: {e}')
        if remotes:
            log(f'adb server 已重启，恢复其它远程设备连接: {", ".join(remotes)}')
        for s in [*remotes, self.serial]:
            self._connect_output(s)

    def connect_remote(self, serial: str | None = None) -> None:
        """尝试 adb connect 远程设备（模拟器 127.0.0.1:xxxx）。

        模拟器（MuMu/雷电等）自带 adb 端口，但设备可能尚未出现在 adb devices；
        这里先 connect 一下。adb connect 不区分设备，不能带 -s；失败不抛错
        （可能本来就已连接，交给后续 ensure_connected 判断）。

        注意：这里**故意不吞** subprocess.TimeoutExpired（与 _connect_output 不同）
        ——recover._adb_back_online 靠这个异常统计连续超时次数，判定 adb 服务是否卡死。
        """
        target = serial or self.serial
        if not target or ":" not in target:
            return
        subprocess.run([self.adb, "connect", target], capture_output=True, timeout=10,
                       creationflags=_NO_WINDOW, check=False)

    def getprop(self, name: str) -> str:
        """读设备属性（ro.product.model 等），失败/为空返回空串。"""
        proc = self._run("shell", "getprop", name, check=False)
        if proc.returncode != 0:
            return ""
        return proc.stdout.decode("utf-8", "replace").strip()

    def reboot_and_wait(self, timeout: float = 180.0, interval: float = 5.0) -> None:
        """重启设备并等待开机完成（sys.boot_completed=1），超时抛 AdbError。"""
        self._run("reboot")
        self.wait_boot_completed(timeout, interval)

    def wait_boot_completed(self, timeout: float = 180.0, interval: float = 5.0) -> None:
        """轮询等开机完成（sys.boot_completed=1），超时抛 AdbError。

        开机/掉线过程中设备反复 offline/online，wait-for-device 容易卡在
        子进程超时上，改为轮询 getprop：未就绪时 adb 直接报错返回，继续等。
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(interval)
            proc = self._run("shell", "getprop", "sys.boot_completed", check=False)
            if proc.returncode == 0 and proc.stdout.decode("utf-8", "replace").strip() == "1":
                return
        raise AdbError(f"{timeout:.0f}s 内未完成开机")

    def force_stop_app(self, package: str) -> None:
        """强停应用（重启游戏恢复用，如 QQ）。"""
        self._run('shell', 'am', 'force-stop', package)

    def launch_app(self, package: str) -> None:
        """用 monkey 启动应用主 Activity（无需知道具体 Activity 名）。"""
        self._run("shell", "monkey", "-p", package,
                  "-c", "android.intent.category.LAUNCHER", "1")
