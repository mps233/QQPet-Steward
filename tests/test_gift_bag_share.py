"""福袋「分享领双倍」配置接线与流程单测（不连设备）。"""
from __future__ import annotations

import pytest

import dashboard
import scenarios.gift_bag as gb_mod
import src.settings as S
from scenarios.gift_bag import GiftBagScenario
from src.config import Config, GiftBagConfig, load_config


# ---------------------------------------------------------------------------
# 配置与设置页接线
# ---------------------------------------------------------------------------

def test_load_config_gift_bag_share(tmp_path):
    p = tmp_path / 'config.yaml'
    p.write_text(
        'gift_bag:\n'
        '  enabled: true\n'
        '  share_double: true\n'
        '  share_target: "我的电脑"\n',
        encoding='utf-8',
    )
    cfg = load_config(p)
    assert cfg.gift_bag.share_double is True
    assert cfg.gift_bag.share_target == '我的电脑'


def test_validate_field_gift_bag_share():
    ok, val = S.validate_field('gift_bag.share_double', True)
    assert ok is True and val is True
    ok, val = S.validate_field('gift_bag.share_double', 'yes')
    assert ok is False and val is False

    ok, val = S.validate_field('gift_bag.share_target', '  我的电脑  ')
    assert ok is True and val == '我的电脑'
    ok, val = S.validate_field('gift_bag.share_target', '')
    assert ok is True and val == ''


def test_dashboard_apply_and_snapshot_gift_bag_share(monkeypatch, tmp_path):
    fake: dict = {}
    monkeypatch.setattr(S, 'load_raw', lambda: fake)
    monkeypatch.setattr(S, 'save_raw', lambda data: None)
    res = dashboard.apply_settings({
        'gift_bag_share_double': True,
        'gift_bag_share_target': '  墨瞳  ',
    })
    assert res['ok'], res
    assert fake['gift_bag']['share_double'] is True
    assert fake['gift_bag']['share_target'] == '墨瞳'

    (tmp_path / 'config.yaml').write_text(
        'gift_bag:\n'
        '  share_double: true\n'
        '  share_target: "墨瞳"\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(dashboard, 'APP_ROOT', tmp_path)
    ed = dashboard.editable_snapshot()
    assert ed['gift_bag_share_double'] is True
    assert ed['gift_bag_share_target'] == '墨瞳'


# ---------------------------------------------------------------------------
# 分享流程（假设备 + XML 序列，不碰真实设备）
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr(gb_mod.time, 'sleep', lambda *_a, **_k: None)


class _FakeU2:
    def __init__(self, xmls: list[str]):
        self._xmls = list(xmls)
        self.typed: list[str] = []

    def dump_hierarchy(self) -> str:
        if len(self._xmls) > 1:
            return self._xmls.pop(0)
        return self._xmls[0]

    def send_keys(self, text: str, clear: bool = False) -> None:
        self.typed.append(text)


class _FakeDev:
    def __init__(self, xmls: list[str]):
        self.d = _FakeU2(xmls)

    @staticmethod
    def window_size():
        return 1080, 2412


def _make_scenario(xmls: list[str], *, share_double: bool, share_target: str):
    sc = GiftBagScenario.__new__(GiftBagScenario)
    sc.dev = _FakeDev(xmls)
    sc.cfg = Config(gift_bag=GiftBagConfig(
        share_double=share_double,
        share_target=share_target,
    ))
    clicks: list[tuple[int, int]] = []
    backs: list[int] = []
    sc.click = lambda x, y: clicks.append((x, y))
    sc.go_back = lambda: backs.append(1)
    return sc, clicks, backs


_POPUP_SHARE_READY = """<hierarchy>
  <node content-desc="5个福袋共 100 金币，已领 1 个" bounds="[100,400][980,500]" />
  <node content-desc="分享金币翻倍" bounds="[200,1400][880,1520]" />
  <node content-desc="关闭" bounds="[920,300][990,370]" />
</hierarchy>"""

_POPUP_SHARE_CLAIMED = """<hierarchy>
  <node content-desc="5个福袋共 100 金币，已领 1 个" bounds="[100,400][980,500]" />
  <node content-desc="分享金币翻倍，已获取过分享金币" bounds="[200,1400][880,1520]" />
  <node content-desc="关闭" bounds="[920,300][990,370]" />
</hierarchy>"""

_PICKER_WITH_PC = """<hierarchy>
  <node text="选择一个聊天" bounds="[300,100][780,180]" />
  <node text="取消" bounds="[920,100][1040,180]" />
  <node class="android.widget.EditText" text="搜索" bounds="[60,220][1020,310]" />
  <node text="我的电脑" bounds="[160,500][600,580]" />
  <node text="无关路人" bounds="[160,650][600,730]" />
</hierarchy>"""

_PICKER_NO_TARGET = """<hierarchy>
  <node text="选择一个聊天" bounds="[300,100][780,180]" />
  <node text="取消" bounds="[920,100][1040,180]" />
  <node class="android.widget.EditText" text="搜索" bounds="[60,220][1020,310]" />
  <node text="无关路人" bounds="[160,650][600,730]" />
</hierarchy>"""

_PICKER_SEARCH_HIT = """<hierarchy>
  <node class="android.widget.EditText" text="Tom &amp; Jerry" bounds="[60,220][860,310]" />
  <node text="取消" bounds="[900,220][1040,310]" />
  <node text="Tom &amp; Jerry" bounds="[160,420][700,500]" />
</hierarchy>"""

_CONFIRM_SEND = """<hierarchy>
  <node text="发送给 我的电脑" bounds="[120,800][960,880]" />
  <node text="取消" bounds="[120,1300][520,1420]" />
  <node text="发送" bounds="[560,1300][960,1420]" />
</hierarchy>"""

_SENT_RETURN_DIALOG = """<hierarchy>
  <node text="已发送" bounds="[300,900][780,980]" />
  <node text="返回QQ宠物" bounds="[120,1300][520,1420]" />
  <node text="留在QQ" bounds="[560,1300][960,1420]" />
</hierarchy>"""

_REWARD_OVERLAY = """<hierarchy>
  <node content-desc="点击空白处退出" bounds="[0,0][1080,2412]" />
</hierarchy>"""

_MAIN_PAGE = """<hierarchy>
  <node content-desc="钱袋" bounds="[60,1356][360,1656]" />
</hierarchy>"""


def test_share_disabled_skips_button():
    sc, clicks, backs = _make_scenario(
        [_POPUP_SHARE_READY],
        share_double=False,
        share_target='我的电脑',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个'
    # 只点了福袋 + 弹窗关闭按钮，未点「分享金币翻倍」(540, 1460)
    assert (540, 1460) not in clicks
    assert (955, 335) in clicks
    assert backs == []


def test_share_empty_target_skips_safely():
    sc, clicks, backs = _make_scenario(
        [_POPUP_SHARE_READY],
        share_double=True,
        share_target='   ',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个'
    assert (540, 1460) not in clicks
    assert backs == []


def test_share_already_claimed_skips():
    sc, clicks, backs = _make_scenario(
        [_POPUP_SHARE_CLAIMED],
        share_double=True,
        share_target='我的电脑',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个'
    assert (540, 1460) not in clicks
    assert backs == []


def test_share_direct_hit_and_dismiss_popup():
    sc, clicks, backs = _make_scenario(
        [
            _POPUP_SHARE_READY,    # 领福袋后弹窗
            _PICKER_WITH_PC,       # 选人页直接看到「我的电脑」
            _CONFIRM_SEND,         # 确认发送弹窗
            _REWARD_OVERLAY,       # 分享双倍成功遮罩
            _POPUP_SHARE_CLAIMED,  # 关闭遮罩后底层福袋弹窗（已变已领态）
        ],
        share_double=True,
        share_target='我的电脑',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个（已分享领双倍）'
    assert clicks == [
        (200, 1500),   # 点福袋
        (540, 1460),   # 点「分享金币翻倍」
        (380, 540),    # 点「我的电脑」
        (760, 1360),   # 点「发送」
        (540, 1206),   # 点「点击空白处退出」
        (955, 335),    # 点底层福袋弹窗关闭 ×
    ]
    assert backs == []


def test_share_search_hit_html_unescape_and_no_extra_back_when_popup_closed():
    sc, clicks, backs = _make_scenario(
        [
            _POPUP_SHARE_READY,    # 领福袋后弹窗
            _PICKER_NO_TARGET,     # 最近列表里没有目标
            _PICKER_SEARCH_HIT,    # 搜索后命中（带 &amp; 转义，且应跳过 EditText）
            _CONFIRM_SEND,         # 点发送
            _SENT_RETURN_DIALOG,   # 「已发送 → 返回QQ宠物」
            _REWARD_OVERLAY,       # 双倍奖励遮罩
            _MAIN_PAGE,            # 遮罩关闭后已回到主页（没有福袋弹窗）
        ],
        share_double=True,
        share_target='Tom & Jerry',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个（已分享领双倍）'
    assert sc.dev.d.typed == ['Tom & Jerry']
    assert clicks == [
        (200, 1500),   # 点福袋
        (540, 1460),   # 点「分享金币翻倍」
        (540, 265),    # 点顶部搜索框
        (430, 460),    # 点搜索结果行（不是 EditText (460, 265)）
        (760, 1360),   # 点「发送」
        (320, 1360),   # 点「返回QQ宠物」
        (540, 1206),   # 点「点击空白处退出」
    ]
    # 底层弹窗已自动关闭，绝不能在主页误按 go_back()
    assert backs == []


def test_share_missing_target_aborts_without_clicking_stranger():
    sc, clicks, backs = _make_scenario(
        [
            _POPUP_SHARE_READY,    # 领福袋后弹窗
            _PICKER_NO_TARGET,     # 最近列表里没有目标
            _PICKER_NO_TARGET,     # 搜索第 1 次仍无
            _PICKER_NO_TARGET,     # 搜索第 2 次仍无
            _PICKER_NO_TARGET,     # _exit_share_picker 看到「取消」点取消
            _POPUP_SHARE_READY,    # 回到福袋弹窗，退出 picker 循环
        ],
        share_double=True,
        share_target='不存在的好友',
    )
    res = sc._claim_at(200, 1500)
    assert res == 'ok:5个福袋共 100 金币，已领 1 个'
    assert sc.dev.d.typed == ['不存在的好友']
    # 绝不能点「无关路人」(380, 690)
    assert (380, 690) not in clicks
    # 点了取消按钮 (980, 140) 退回弹窗，再点关闭 × (955, 335)
    assert (980, 140) in clicks
    assert (955, 335) in clicks
    assert backs == []


def test_alpha_masked_bag_detection_across_backgrounds():
    """官方透明 RGBA 模板在雪地蓝白底 / 暗夜紫底上都能稳定区分系绳/敞口/无袋。"""
    import os
    import numpy as np
    from PIL import Image

    sc = GiftBagScenario.__new__(GiftBagScenario)
    sc._tpl_tied = sc._load_tpls(
        'home_bag_tied_day_rgba.png', 'home_bag_tied_night_rgba.png',
        allow_alpha=True,
    )
    sc._tpl_open = sc._load_tpls('home_bag_open_rgba.png', allow_alpha=True)
    sc._tpl_home_tied = sc._tpl_tied
    sc._tpl_home_open = sc._tpl_open

    def _compose(bg_color: tuple[int, int, int], asset_name: str | None):
        canvas = Image.new('RGB', (1080, 2412), bg_color)
        if asset_name:
            fg = Image.open(os.path.join(gb_mod.TEMPLATE_DIR, asset_name)).convert('RGBA')
            canvas.paste(fg, (110, 1380), fg)
        return np.array(canvas)

    # 雪地蓝白背景 + 夜间系绳袋 → tied
    snow_tied = _compose((185, 210, 240), 'home_bag_tied_night_rgba.png')
    assert sc.home_bag_state(snow_tied) == 'tied'
    pt = sc.home_bag_click_point(snow_tied)
    assert pt is not None and 150 <= pt[0] <= 260 and 1430 <= pt[1] <= 1560

    # 暗夜紫背景 + 白天系绳袋 → tied
    dark_tied = _compose((48, 36, 78), 'home_bag_tied_day_rgba.png')
    assert sc.home_bag_state(dark_tied) == 'tied'

    # 雪地背景 + 已领敞口袋 → open
    snow_open = _compose((185, 210, 240), 'home_bag_open_rgba.png')
    assert sc.home_bag_state(snow_open) == 'open'

    # 纯空雪地背景（无袋） → none
    snow_empty = _compose((185, 210, 240), None)
    assert sc.home_bag_state(snow_empty) == 'none'

