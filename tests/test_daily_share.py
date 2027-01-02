"""每日分享领金币（主页面左侧第 2 个「分享」按钮，并入「每日福利」）单测。"""
from __future__ import annotations

import numpy as np
import pytest

import dashboard
import scenarios.daily_gift as dg_mod
import src.settings as S
from scenarios.daily_gift import DailyGiftScenario
from src.config import Config, DailyShareConfig, GiftBagConfig, load_config


# ---------------------------------------------------------------------------
# 配置与设置页接线
# ---------------------------------------------------------------------------

def test_load_config_daily_share(tmp_path):
    p = tmp_path / 'config.yaml'
    p.write_text(
        'daily_share:\n'
        '  enabled: true\n'
        '  share_target: "我的电脑"\n',
        encoding='utf-8',
    )
    cfg = load_config(p)
    assert cfg.daily_share.enabled is True
    assert cfg.daily_share.share_target == '我的电脑'


def test_validate_field_daily_share():
    ok, val = S.validate_field('daily_share.enabled', True)
    assert ok is True and val is True
    ok, val = S.validate_field('daily_share.enabled', 'true')
    assert ok is False and val is False
    ok, val = S.validate_field('daily_share.share_target', '  汤钒  ')
    assert ok is True and val == '汤钒'
    ok, val = S.validate_field('daily_share.share_target', '')
    assert ok is True and val == ''


def test_dashboard_apply_and_snapshot_daily_share(monkeypatch, tmp_path):
    fake: dict = {}
    monkeypatch.setattr(S, 'load_raw', lambda: fake)
    monkeypatch.setattr(S, 'save_raw', lambda data: None)
    res = dashboard.apply_settings({
        'daily_share_enabled': True,
        'daily_share_target': '  汤钒  ',
    })
    assert res['ok'], res
    assert fake['daily_share']['enabled'] is True
    assert fake['daily_share']['share_target'] == '汤钒'

    (tmp_path / 'config.yaml').write_text(
        'daily_share:\n'
        '  enabled: true\n'
        '  share_target: "汤钒"\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(dashboard, 'APP_ROOT', tmp_path)
    ed = dashboard.editable_snapshot()
    assert ed['daily_share_enabled'] is True
    assert ed['daily_share_target'] == '汤钒'


# ---------------------------------------------------------------------------
# 每日分享流程（假设备 + XML + 合成按钮红点截图）
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr(dg_mod.time, 'sleep', lambda *_a, **_k: None)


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


def _make_button_screen(*, orange: bool = False, red_dot: bool = False) -> np.ndarray:
    """合成 1080x2412 屏幕：弹窗按钮区域 [600,1520][920,1640] 涂成蓝色/橙色，可选右上角红点。"""
    img = np.full((2412, 1080, 3), 245, dtype=np.uint8)
    if orange:
        img[1520:1640, 600:920] = (238, 170, 10)  # 官方橙黄「领取」按钮
    else:
        img[1520:1640, 600:920] = (0, 153, 255)   # 官方蓝色「分享」按钮
    if red_dot:
        # 官方红点 #FF6E30（右上角约 24x24 像素）
        img[1524:1548, 892:916] = (255, 110, 48)
    return img


def _make_scenario(
    xmls: list[str],
    screens: list[np.ndarray],
    *,
    daily_share_enabled: bool = True,
    daily_share_target: str = '',
    gift_bag_target: str = '',
):
    sc = DailyGiftScenario.__new__(DailyGiftScenario)
    sc.dev = _FakeDev(xmls)
    sc.cfg = Config(
        daily_share=DailyShareConfig(
            enabled=daily_share_enabled,
            share_target=daily_share_target,
        ),
        gift_bag=GiftBagConfig(share_target=gift_bag_target),
    )
    sc_list = list(screens)
    sc.screen = lambda: sc_list.pop(0) if len(sc_list) > 1 else sc_list[0]
    clicks: list[tuple[int, int]] = []
    backs: list[int] = []
    sc.click = lambda x, y: clicks.append((x, y))
    sc.go_back = lambda: backs.append(1)
    return sc, clicks, backs


_MAIN_WITH_ENTRY = """<hierarchy>
  <node content-desc="分享" bounds="[54,280][182,408]" />
  <node content-desc="装扮" bounds="[890,110][1018,238]" />
</hierarchy>"""

_DIALOG_SHARE = """<hierarchy>
  <node content-desc="分享" bounds="[600,1520][920,1640]" />
  <node content-desc="关闭" bounds="[495,1800][585,1890]" />
</hierarchy>"""

_DIALOG_CLAIM = """<hierarchy>
  <node content-desc="领取" bounds="[600,1520][920,1640]" />
  <node content-desc="关闭" bounds="[495,1800][585,1890]" />
</hierarchy>"""

_PICKER_HIT = """<hierarchy>
  <node text="选择一个聊天" bounds="[300,100][780,180]" />
  <node text="取消" bounds="[920,100][1040,180]" />
  <node text="汤钒" bounds="[160,500][600,580]" />
</hierarchy>"""

_CONFIRM_SEND = """<hierarchy>
  <node text="发送给 汤钒" bounds="[120,800][960,880]" />
  <node text="取消" bounds="[120,1300][520,1420]" />
  <node text="发送" bounds="[560,1300][960,1420]" />
</hierarchy>"""

_REWARD_OVERLAY = """<hierarchy>
  <node content-desc="点击空白处退出" bounds="[0,0][1080,2412]" />
</hierarchy>"""


def test_daily_share_full_flow_reuses_gift_bag_target():
    """每日分享留空对象时自动复用福袋对象，完整跑通：点入口→点分享→选人→发送→点领取→关奖励→关弹窗。"""
    sc, clicks, backs = _make_scenario(
        [
            _MAIN_WITH_ENTRY,  # 主页找左侧第 2 个「分享」
            _DIALOG_SHARE,     # 弹出 DailyShareDialog（蓝色「分享」+ 红点）
            _PICKER_HIT,       # QQ 选人页看到「汤钒」
            _CONFIRM_SEND,     # 发送确认弹窗
            _DIALOG_CLAIM,     # 回到 DailyShareDialog，按钮已翻成「领取」
            _REWARD_OVERLAY,   # 点「领取」后弹「点击空白处退出」
            _DIALOG_SHARE,     # 收尾关弹窗时读到「关闭」
        ],
        [
            _make_button_screen(orange=False, red_dot=True),
            _make_button_screen(orange=True, red_dot=True),
        ],
        daily_share_enabled=True,
        daily_share_target='',
        gift_bag_target='汤钒',
    )
    sc._do_daily_share()
    assert clicks == [
        (118, 344),    # 主页左侧「分享」入口
        (760, 1580),   # 弹窗「分享」按钮
        (380, 540),    # QQ 选人页「汤钒」
        (760, 1360),   # 确认「发送」
        (760, 1580),   # 弹窗「领取」按钮
        (540, 1206),   # 奖励弹窗「点击空白处退出」
        (540, 1845),   # 每日分享弹窗「关闭」
    ]
    assert backs == []


def test_daily_share_skips_when_already_claimed_no_red_dot():
    """蓝色「分享」按钮右上角无红点 → 今日已领过，直接关闭弹窗，绝不点分享。"""
    sc, clicks, backs = _make_scenario(
        [
            _MAIN_WITH_ENTRY,
            _DIALOG_SHARE,
            _DIALOG_SHARE,
        ],
        [_make_button_screen(orange=False, red_dot=False)],
        daily_share_enabled=True,
        daily_share_target='汤钒',
    )
    sc._do_daily_share()
    assert clicks == [
        (118, 344),   # 点主页入口打开弹窗核对
        (540, 1845),  # 发现无红点，直接点「关闭」
    ]
    assert backs == []


def test_daily_share_direct_claim_when_already_shared():
    """上次已分享但没点领取（弹窗打开直接是橙色「领取」）→ 直接点领取不重复分享。"""
    sc, clicks, backs = _make_scenario(
        [
            _MAIN_WITH_ENTRY,
            _DIALOG_CLAIM,
            _REWARD_OVERLAY,
            _DIALOG_SHARE,
        ],
        [_make_button_screen(orange=True, red_dot=True)],
        daily_share_enabled=True,
        daily_share_target='',
    )
    sc._do_daily_share()
    assert clicks == [
        (118, 344),    # 主页左侧入口
        (760, 1580),   # 直接点「领取」
        (540, 1206),   # 关闭奖励遮罩
        (540, 1845),   # 关闭每日分享弹窗
    ]
    assert backs == []


def test_unified_share_target_syncs_and_clears(monkeypatch, tmp_path):
    """统一「分享给谁」入口写入 gift_bag.share_target 并清理旧副本，清空时三处一起生效。"""
    import dashboard
    import src.settings as S
    from src.config import Config, DailyShareConfig, GiftBagConfig, NewYearEventConfig
    from src.qq_share import resolve_share_target

    fake = {
        'gift_bag': {'share_target': '旧福袋对象'},
        'daily_share': {'share_target': '旧每日对象'},
        'newyear_event': {'share_target': '旧活动对象'},
    }
    monkeypatch.setattr(S, 'load_raw', lambda: fake)
    monkeypatch.setattr(S, 'save_raw', lambda d: None)

    r = dashboard.apply_settings({'share_target': '  汤钒  '})
    assert r['ok'] is True
    assert fake['gift_bag']['share_target'] == '汤钒'
    assert fake['daily_share']['share_target'] == ''
    assert fake['newyear_event']['share_target'] == ''

    r2 = dashboard.apply_settings({'share_target': ''})
    assert r2['ok'] is True
    assert fake['gift_bag']['share_target'] == ''
    assert fake['daily_share']['share_target'] == ''
    assert fake['newyear_event']['share_target'] == ''

    # 兼容仅填在旧字段的历史配置
    cfg_legacy = Config(
        gift_bag=GiftBagConfig(share_target=''),
        daily_share=DailyShareConfig(share_target='我的电脑'),
        newyear_event=NewYearEventConfig(share_target=''),
    )
    assert resolve_share_target(cfg_legacy) == '我的电脑'
