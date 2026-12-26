"""从已连 Android 设备的 QQ 缓存同步当前宠物透明全身立绘。

来源目录：`/sdcard/Android/data/com.tencent.mobileqq/files/ActionSnapshots/`
QQ 每次在宠物装扮里保存新穿搭时，会往该目录写入带毫秒时间戳的透明 PNG：
  - `SITDOWNSHAKE_<ts>.png`（750×750 RGBA 高清全身立绘）
  - `CLOTHING_PICTURE_<ts>.png`（240×240 RGBA 换装快照）

本模块只做只读 `adb shell ls` + 按需 `adb pull`（免 Root、不碰手机界面），
裁切掉四周透明留白后原子写入 `runs/my_pet_avatar.png`，并把来源文件名与
版本号记在 `runs/my_pet_avatar.json`。一旦手机上生成了新时间戳文件，下一次
后台轮询会自动拉取替换并更新版本号，前端凭 `?v=<version>` 立即换图。
"""
from __future__ import annotations

from collections import deque
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .config import APP_ROOT

PET_AVATAR_FILE = APP_ROOT / "runs" / "my_pet_avatar.png"
PET_AVATAR_META_FILE = APP_ROOT / "runs" / "my_pet_avatar.json"
REMOTE_SNAPSHOT_DIR = "/sdcard/Android/data/com.tencent.mobileqq/files/ActionSnapshots"

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_TS_RE = re.compile(r"(\d{10,16})")
_SYNC_LOCK = threading.Lock()
_LAST_CHECK_TS = 0.0
_SYNC_IN_FLIGHT = False


def _extract_ts(filename: str) -> int:
    m = _TS_RE.search(filename)
    return int(m.group(1)) if m else 0


def pick_latest_snapshot(filenames: list[str]) -> str | None:
    """挑选最新一套穿搭的透明立绘文件名。

    同一套穿搭保存时 QQ 会先后写 `SITDOWNSHAKE_<ts>.png`（750×750）与
    `CLOTHING_PICTURE_<ts>.png`（240×240），两者时间戳通常相差 1~3 秒。
    若两者在 60 秒内，优先选高清的 `SITDOWNSHAKE_`；若有更新的 `CLOTHING_PICTURE_`
    （超 60 秒），则始终以最新穿搭为准。
    """
    pngs = [f.strip() for f in filenames if f.strip().lower().endswith(".png")]
    if not pngs:
        return None
    best = max(pngs, key=lambda n: (_extract_ts(n), n.startswith("SITDOWNSHAKE_"), n))
    best_ts = _extract_ts(best)
    if not best.startswith("SITDOWNSHAKE_") and best_ts > 0:
        hi_candidates = [
            n for n in pngs
            if n.startswith("SITDOWNSHAKE_") and abs(best_ts - _extract_ts(n)) <= 60_000
        ]
        if hi_candidates:
            return max(hi_candidates, key=_extract_ts)
    return best


def trim_and_save_avatar(src_png: Path, dst_png: Path, max_side: int = 256) -> bool:
    """裁切透明留白 + 等比缩放到 max_side，原子写入目标路径。"""
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        with Image.open(src_png) as raw:
            im = raw.convert("RGBA")
            bbox = im.getbbox()
            if not bbox:
                return False
            cropped = im.crop(bbox)
            cw, ch = cropped.size
            pad = max(2, round(max(cw, ch) * 0.04))
            canvas = Image.new("RGBA", (cw + pad * 2, ch + pad * 2), (0, 0, 0, 0))
            canvas.paste(cropped, (pad, pad), cropped)
            if max(canvas.size) > max_side:
                canvas.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            dst_png.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst_png.with_suffix(".png.tmp")
            canvas.save(tmp, "PNG", optimize=True)
            os.replace(tmp, dst_png)
            return True
    except Exception:
        return False


def _read_meta() -> dict:
    try:
        data = json.loads(PET_AVATAR_META_FILE.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_meta(meta: dict) -> None:
    PET_AVATAR_META_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PET_AVATAR_META_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PET_AVATAR_META_FILE)


def current_avatar_version() -> str:
    """零耗时读取本地已缓存宠物立绘的版本号（不存在则返回空串）。"""
    if not PET_AVATAR_FILE.is_file():
        return ""
    ver = str(_read_meta().get("version") or "").strip()
    if ver:
        return ver
    try:
        return str(int(PET_AVATAR_FILE.stat().st_mtime))
    except OSError:
        return ""


def _candidate_serials(adb_bin: str, preferred: str) -> list[str]:
    """返回候选在线设备序列号列表（配置优先，其后按 adb devices 顺序兜底）。"""
    out_list: list[str] = []
    if preferred:
        out_list.append(preferred)
    try:
        out = subprocess.run(
            [adb_bin, "devices"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_NO_WINDOW,
        )
        for line in (out.stdout or "").splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device" and parts[0] not in out_list:
                out_list.append(parts[0])
    except Exception:
        pass
    return out_list


def _is_v2_card_bg(r: int, g: int, b: int) -> bool:
    """判断像素是否属于新版宠物学园/职业小镇底部短卡片背景（米白 #fff5da / 暖沙 #e6c6a0 及过渡边）。"""
    if abs(r - 255) + abs(g - 245) + abs(b - 216) < 36:
        return True
    if abs(r - 230) + abs(g - 198) + abs(b - 160) < 40:
        return True
    return (
        205 <= r <= 255
        and 175 <= g <= 252
        and 140 <= b <= 232
        and r >= g >= b
        and (r - b) >= 18
        and (r - g) <= 38
    )


def _auto_find_pet_bottom(arr_rgb, h: int, w: int, cta_cy: float | None) -> int:
    """定位宠物立绘下沿（严格停在底部橙/绿 CTA 按钮上方，避免把按钮边裁进来）。"""
    if cta_cy is not None and cta_cy > h * 0.78:
        return max(int(h * 0.82), min(int(h * 0.90), int(cta_cy - h * 0.032)))
    x1, x2 = int(w * 0.74), int(w * 0.93)
    y_start = min(h - 1, int(h * 0.905))
    y_stop = int(h * 0.835)
    cream_streak = 0
    for y in range(y_start, y_stop, -1):
        row = arr_rgb[y, x1:x2]
        step = max(1, len(row) // 24)
        cream_hits = 0
        total = 0
        for px in row[::step]:
            total += 1
            r, g, b = int(px[0]), int(px[1]), int(px[2])
            if abs(r - 255) + abs(g - 245) + abs(b - 216) < 42:
                cream_hits += 1
        if total and (cream_hits / total) >= 0.75:
            cream_streak += 1
            if cream_streak >= 3:
                return y
        else:
            cream_streak = 0
    return int(h * 0.868)


def extract_pet_from_v2_screen(screen_rgb, cta_cy: float | None = None, max_side: int = 256):
    """从新版宠物学园/职业小镇截图右下角抠出当前穿衣宠物透明立绘（返回 PIL RGBA Image 或 None）。"""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    try:
        arr_full = np.asarray(screen_rgb)
        if arr_full.ndim != 3 or arr_full.shape[2] < 3:
            return None
        H, W = arr_full.shape[:2]
        if H < 400 or W < 200:
            return None

        y2 = _auto_find_pet_bottom(arr_full, H, W, cta_cy)
        y1 = max(0, int(H * 0.768))
        x1 = int(W * 0.772)
        x2 = min(W, int(W * 0.996))
        if y2 - y1 < 48 or x2 - x1 < 48:
            return None

        crop_rgb = arr_full[y1:y2, x1:x2, :3]
        ch, cw = crop_rgb.shape[:2]
        bg = np.zeros((ch, cw), dtype=bool)
        q: deque[tuple[int, int]] = deque()

        for x in range(cw):
            for y in (0, ch - 1):
                px = crop_rgb[y, x]
                if not bg[y, x] and _is_v2_card_bg(int(px[0]), int(px[1]), int(px[2])):
                    bg[y, x] = True
                    q.append((y, x))
        for y in range(ch):
            for x in (0, cw - 1):
                px = crop_rgb[y, x]
                if not bg[y, x] and _is_v2_card_bg(int(px[0]), int(px[1]), int(px[2])):
                    bg[y, x] = True
                    q.append((y, x))

        while q:
            cy, cx = q.popleft()
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < ch and 0 <= nx < cw and not bg[ny, nx]:
                    px = crop_rgb[ny, nx]
                    if _is_v2_card_bg(int(px[0]), int(px[1]), int(px[2])):
                        bg[ny, nx] = True
                        q.append((ny, nx))

        # 清除贴在最顶边/最左边的孤立杂像素（如打工卡底沿露出的数字角），只保留宠物主体及紧邻高光
        fg = ~bg
        comp_id = np.zeros((ch, cw), dtype=np.int32)
        cid = 0
        comp_stats: list[tuple[int, int, int, int, int, int]] = []  # (cid, area, miny, maxy, minx, maxx)
        for sy in range(ch):
            for sx in range(cw):
                if fg[sy, sx] and comp_id[sy, sx] == 0:
                    cid += 1
                    cq: deque[tuple[int, int]] = deque([(sy, sx)])
                    comp_id[sy, sx] = cid
                    area = 0
                    miny = maxy = sy
                    minx = maxx = sx
                    while cq:
                        py, px_i = cq.popleft()
                        area += 1
                        if py < miny:
                            miny = py
                        if py > maxy:
                            maxy = py
                        if px_i < minx:
                            minx = px_i
                        if px_i > maxx:
                            maxx = px_i
                        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                            ny, nx = py + dy, px_i + dx
                            if 0 <= ny < ch and 0 <= nx < cw and fg[ny, nx] and comp_id[ny, nx] == 0:
                                comp_id[ny, nx] = cid
                                cq.append((ny, nx))
                    comp_stats.append((cid, area, miny, maxy, minx, maxx))
        if not comp_stats:
            return None
        main_cid, main_area, m_miny, m_maxy, m_minx, m_maxx = max(comp_stats, key=lambda s: s[1])
        keep = comp_id == main_cid
        # 保留宠物主体外围 16px 内的装饰星星/饰品，剔除顶边/左边远离主体的杂块
        for c_id, area, miny, maxy, minx, maxx in comp_stats:
            if c_id == main_cid:
                continue
            near_main = (
                maxy >= m_miny - 16
                and miny <= m_maxy + 8
                and maxx >= m_minx - 16
                and minx <= m_maxx + 16
            )
            touches_outer = (miny == 0 and maxy < m_miny) or (minx == 0 and maxx < m_minx)
            if near_main and not touches_outer:
                keep |= (comp_id == c_id)
        bg = ~keep

        fg_ratio = float(keep.mean())
        if not (0.08 <= fg_ratio <= 0.85):
            return None

        rgba = np.empty((ch, cw, 4), dtype=np.uint8)
        rgba[:, :, :3] = crop_rgb
        rgba[:, :, 3] = np.where(bg, 0, 255)
        im = Image.fromarray(rgba, mode="RGBA")
        bbox = im.getbbox()
        if not bbox:
            return None
        cropped = im.crop(bbox)
        bw, bh = cropped.size
        if min(bw, bh) < 36:
            return None
        pad = max(2, round(max(bw, bh) * 0.04))
        canvas = Image.new("RGBA", (bw + pad * 2, bh + pad * 2), (0, 0, 0, 0))
        canvas.paste(cropped, (pad, pad), cropped)
        if max(canvas.size) > max_side:
            canvas.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        return canvas
    except Exception:
        return None


def _avatar_fingerprint(im) -> list[int]:
    """8×8 颜色均值指纹，区分同一套衣服的轻微帧抖动和真正换装。"""
    import numpy as np
    small = np.asarray(im.convert("RGBA").resize((8, 8))).reshape(-1, 4)
    vals: list[int] = []
    for r, g, b, a in small:
        if int(a) < 64:
            vals.extend((0, 0, 0))
        else:
            vals.extend((int(r), int(g), int(b)))
    return vals


def capture_pet_from_outdoor_screen(screen_rgb, cta_cy: float | None = None) -> str | None:
    """调度器进入新版学园/小镇面板时顺手截取当前穿衣宠物并写入缓存。

    无论在 iPhone 还是 Android 换装，下一次托管进学园/打工面板就会自动更新到
    真实最新穿搭（不再受旧版 ActionSnapshots 未刷新限制）。
    """
    im = extract_pet_from_v2_screen(screen_rgb, cta_cy=cta_cy)
    if im is None:
        return None

    fp = _avatar_fingerprint(im)
    meta = _read_meta()
    now = time.time()
    prev_fp = meta.get("fp")
    if (
        meta.get("source") == "screen_capture"
        and PET_AVATAR_FILE.is_file()
        and isinstance(prev_fp, list)
        and len(prev_fp) == len(fp)
    ):
        diff = sum(abs(a - b) for a, b in zip(prev_fp, fp)) / max(1, len(fp))
        if diff < 6.0 and (now - float(meta.get("updated_at") or 0)) < 1800:
            return str(meta.get("version") or "")

    PET_AVATAR_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PET_AVATAR_FILE.with_suffix(".png.tmp")
    im.save(tmp, "PNG", optimize=True)
    os.replace(tmp, PET_AVATAR_FILE)

    digest = hashlib.sha1(PET_AVATAR_FILE.read_bytes()).hexdigest()[:8]
    now_ms = int(now * 1000)
    version = f"live_{now_ms}_{digest}"
    _write_meta({
        "source": "screen_capture",
        "source_ms": now_ms,
        "version": version,
        "fp": fp,
        "updated_at": now,
    })
    return version


def sync_pet_avatar(adb_bin: str, serial: str = "") -> str | None:
    """检查在线设备的 ActionSnapshots 并在有更新立绘时拉取；绝不拿旧快照覆盖更新的实屏截图。"""
    if not adb_bin:
        return current_avatar_version() or None
    candidates = _candidate_serials(adb_bin, serial.strip())
    if not candidates:
        return current_avatar_version() or None

    target = ""
    latest: str | None = None
    for cand in candidates:
        try:
            ls = subprocess.run(
                [adb_bin, "-s", cand, "shell", "ls", "-1", REMOTE_SNAPSHOT_DIR],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=_NO_WINDOW,
            )
        except Exception:
            continue
        if ls.returncode != 0:
            continue
        picked = pick_latest_snapshot((ls.stdout or "").splitlines())
        if picked:
            target = cand
            latest = picked
            break

    if not target or not latest:
        return current_avatar_version() or None

    meta = _read_meta()
    latest_ts = _extract_ts(latest)
    existing_ms = int(meta.get("source_ms") or 0)
    if PET_AVATAR_FILE.is_file() and meta.get("version"):
        if meta.get("source") == latest:
            return str(meta["version"])
        if existing_ms > 0 and latest_ts > 0 and latest_ts <= existing_ms:
            return str(meta["version"])

    base_cmd = [adb_bin, "-s", target]
    with tempfile.TemporaryDirectory(prefix="qqpet-avatar-") as td:
        pulled = Path(td) / latest
        try:
            res = subprocess.run(
                [*base_cmd, "pull", f"{REMOTE_SNAPSHOT_DIR}/{latest}", str(pulled)],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=_NO_WINDOW,
            )
        except Exception:
            return current_avatar_version() or None
        if res.returncode != 0 or not pulled.is_file():
            return current_avatar_version() or None
        if not trim_and_save_avatar(pulled, PET_AVATAR_FILE):
            return current_avatar_version() or None

    digest = hashlib.sha1(PET_AVATAR_FILE.read_bytes()).hexdigest()[:8]
    version = f"{latest_ts}_{digest}" if latest_ts else digest
    _write_meta({
        "source": latest,
        "source_ms": latest_ts,
        "version": version,
        "updated_at": time.time(),
    })
    return version


def maybe_sync_async(adb_bin: str, serial: str = "", min_interval: float = 120.0) -> None:
    """非阻塞后台触发一次同步（默认每 2 分钟最多查一次手机目录）。"""
    global _LAST_CHECK_TS, _SYNC_IN_FLIGHT
    if not adb_bin:
        return
    now = time.monotonic()
    with _SYNC_LOCK:
        if _SYNC_IN_FLIGHT or (now - _LAST_CHECK_TS < min_interval and _LAST_CHECK_TS > 0):
            return
        _SYNC_IN_FLIGHT = True
        _LAST_CHECK_TS = now

    def _run() -> None:
        global _SYNC_IN_FLIGHT
        try:
            sync_pet_avatar(adb_bin, serial)
        except Exception:
            pass
        finally:
            with _SYNC_LOCK:
                _SYNC_IN_FLIGHT = False

    threading.Thread(target=_run, name="pet-avatar-sync", daemon=True).start()
