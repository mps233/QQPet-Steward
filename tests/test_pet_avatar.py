"""宠物立绘自动同步（src/pet_avatar.py）离线单元测试。"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from src import pet_avatar


def test_pick_latest_snapshot_prefers_hires_in_same_save():
    names = [
        "SITDOWNSHAKE_1790093591293.png",
        "CLOTHING_PICTURE_1790093592850.png",
        "SITDOWNSHAKE_1794635908833.png",
        "CLOTHING_PICTURE_1794635909711.png",
    ]
    assert pet_avatar.pick_latest_snapshot(names) == "SITDOWNSHAKE_1794635908833.png"


def test_pick_latest_snapshot_uses_newer_clothing_picture_after_60s():
    names = [
        "SITDOWNSHAKE_1794635908833.png",
        "CLOTHING_PICTURE_1794636100000.png",
    ]
    assert pet_avatar.pick_latest_snapshot(names) == "CLOTHING_PICTURE_1794636100000.png"


def test_sync_pet_avatar_pulls_once_and_updates_on_new_outfit(tmp_path, monkeypatch):
    # 生成两套不同颜色的透明测试立绘
    def make_png(path: Path, rgba: tuple[int, int, int, int]) -> None:
        im = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
        for x in range(100, 200):
            for y in range(80, 220):
                im.putpixel((x, y), rgba)
        im.save(path, "PNG")

    remote_files = {"SITDOWNSHAKE_1794635908833.png": (255, 160, 60, 255)}
    pulls: list[str] = []

    def fake_run(cmd, **_kwargs):
        if "ls" in cmd:
            return SimpleNamespace(returncode=0, stdout="\n".join(remote_files.keys()) + "\n")
        if "pull" in cmd:
            remote = Path(cmd[-2]).name
            pulls.append(remote)
            make_png(Path(cmd[-1]), remote_files[remote])
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=0, stdout="List of devices attached\n192.168.50.40:5555\tdevice\n")

    monkeypatch.setattr(pet_avatar.subprocess, "run", fake_run)

    # 首次同步：应拉取并裁切写入
    v1 = pet_avatar.sync_pet_avatar("adb", "192.168.50.40:5555")
    assert v1 and v1.startswith("1794635908833_")
    assert pulls == ["SITDOWNSHAKE_1794635908833.png"]
    assert pet_avatar.PET_AVATAR_FILE.is_file()
    with Image.open(pet_avatar.PET_AVATAR_FILE) as saved:
        assert max(saved.size) <= 256
        assert saved.width < 200  # 透明边已裁切

    # 再次同步（未换装）：零 pull、版本号不变
    v1_again = pet_avatar.sync_pet_avatar("adb", "192.168.50.40:5555")
    assert v1_again == v1
    assert len(pulls) == 1

    # 模拟换装后 QQ 写出更新的时间戳文件：自动拉取并生成新版本号
    remote_files["SITDOWNSHAKE_1798300000000.png"] = (80, 180, 255, 255)
    v2 = pet_avatar.sync_pet_avatar("adb", "192.168.50.40:5555")
    assert v2 and v2.startswith("1798300000000_")
    assert v2 != v1
    assert pulls == ["SITDOWNSHAKE_1794635908833.png", "SITDOWNSHAKE_1798300000000.png"]


def test_sync_pet_avatar_skips_emulator_without_qq(monkeypatch):
    def fake_run(cmd, **_kwargs):
        if cmd[1] == "devices":
            return SimpleNamespace(
                returncode=0,
                stdout="List of devices attached\n127.0.0.1:16384\tdevice\n192.168.50.40:5555\tdevice\n",
            )
        if "ls" in cmd:
            if "127.0.0.1:16384" in cmd:
                return SimpleNamespace(returncode=1, stdout="")
            return SimpleNamespace(returncode=0, stdout="SITDOWNSHAKE_1794635908833.png\n")
        if "pull" in cmd:
            im = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
            im.putpixel((50, 50), (255, 120, 40, 255))
            im.save(Path(cmd[-1]), "PNG")
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=1, stdout="")

    monkeypatch.setattr(pet_avatar.subprocess, "run", fake_run)
    v = pet_avatar.sync_pet_avatar("adb", "")
    assert v and v.startswith("1794635908833_")
    assert pet_avatar.PET_AVATAR_FILE.is_file()


def test_capture_from_v2_screen_beats_older_action_snapshot(monkeypatch):
    import numpy as np

    # 构造一张 900×2000 模拟新版学园截图：米白底卡 + 顶部暖沙 + 底部橙钮 + 右上角红衣宠物
    screen = np.full((2000, 900, 3), (230, 198, 160), dtype=np.uint8)
    screen[1570:1940, 26:874] = (255, 245, 218)  # 底部短卡片米白
    screen[1765:1855, 640:860] = (255, 155, 16)  # 底部橙色 CTA 按钮
    # 红衣宠物主体（避开背景色，留在按钮上方）
    screen[1555:1725, 710:845] = (210, 48, 42)
    screen[1590:1625, 740:815] = (40, 30, 30)  # 眼镜

    v_live = pet_avatar.capture_pet_from_outdoor_screen(screen, cta_cy=1810)
    assert v_live and v_live.startswith("live_")
    assert pet_avatar.PET_AVATAR_FILE.is_file()
    with Image.open(pet_avatar.PET_AVATAR_FILE) as saved:
        # 确认底部橙钮没有被裁进宠物图
        px = np.asarray(saved.convert("RGBA"))
        opaque = px[px[:, :, 3] > 128][:, :3]
        assert opaque.shape[0] > 500
        # 红衣像素占主体
        assert (opaque[:, 0] > 170).mean() > 0.6

    # 旧时间戳 ActionSnapshots 绝不能覆盖更新的实屏截图
    pulls = []

    def fake_run(cmd, **_kwargs):
        if "ls" in cmd:
            return SimpleNamespace(returncode=0, stdout="SITDOWNSHAKE_1700000000000.png\n")
        if "pull" in cmd:
            pulls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(pet_avatar.subprocess, "run", fake_run)
    v_after = pet_avatar.sync_pet_avatar("adb", "192.168.50.40:5555")
    assert v_after == v_live
    assert pulls == []
