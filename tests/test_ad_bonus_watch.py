"""激励视频观看流程（src/ad_bonus.watch_ad）的离线测试。

不连设备：OCR 结果用序列喂入，控件定位用假场景。重点锁住两条：
  ① 倒计时走完 → 点 X（优先用 content-desc 定位）→ 关掉奖励弹层；
  ② 没有倒计时文字的广告不能提前点 X，要等「恭喜已获得奖励」再关。
"""
from __future__ import annotations

import src.ad_bonus as ab


class _FakeTime:
    """只给 src.ad_bonus 用的假时钟：每次 time() 前进 1 秒，sleep 不等待。"""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        self.now += 1.0
        return self.now

    def sleep(self, *_a, **_k):
        pass


class _FakeScen:
    class dev:
        @staticmethod
        def window_size():
            return 1080, 2412

    def __init__(self, close_point=(1004, 243), popup=True):
        self.clicks: list[tuple[int, int, bool]] = []
        self._close_point = close_point
        self._popup = popup
        self.ad_seen = False       # 已经通过 content-desc 认出广告页
        self.banner_seen = False   # OCR 已经读到「恭喜已获得奖励」
        self.post_ad_calls = 0

    def screen(self):
        return object()

    def see(self, name):
        if name == 'ad_close' and self._close_point:
            self.ad_seen = True
            return (*self._close_point, 1.0)
        if name == 'reward_popup' and self._popup:
            return (540, 1206, 1.0)
        return None

    def click(self, x, y):
        self.clicks.append((x, y, self.banner_seen))


def _install(monkeypatch, scen, *, countdown_frames=None):
    """装假时钟 + OCR：countdown_frames 用于"有倒计时"的用例。"""
    monkeypatch.setattr(ab, 'time', _FakeTime())
    state = {'i': 0}

    def fake_ocr(_screen):
        if countdown_frames is not None:
            i = min(state['i'], len(countdown_frames) - 1)
            state['i'] += 1
            return countdown_frames[i]
        # 无倒计时用例：认出广告页后先空几帧，再给播完横幅
        if not scen.ad_seen:
            return []
        scen.post_ad_calls += 1
        if scen.post_ad_calls <= 3:
            return []
        scen.banner_seen = True
        return [('恭喜已获得奖励', 232, 246, 1.0)]

    monkeypatch.setattr(ab, 'ocr_screen', fake_ocr)


def test_watch_ad_countdown_then_close(monkeypatch):
    scen = _FakeScen()
    _install(monkeypatch, scen, countdown_frames=[
        [('观看2秒后即可获得奖励', 300, 246, 1.0)],
        [('观看2秒后即可获得奖励', 300, 246, 1.0)],
        [('观看1秒后即可获得奖励', 300, 246, 1.0)],
        [('恭喜获得', 543, 860, 1.0)],
    ])
    assert ab.watch_ad(scen) is True
    # 优先用 content-desc（ad_close）点 X，而不是坐标
    assert scen.clicks[0] == (1004, 243, False)
    # 奖励弹层：点 0.83h 的空白区关闭
    assert scen.clicks[-1][:2] == (540, int(2412 * 0.83))


def test_watch_ad_without_countdown_does_not_click_early(monkeypatch):
    """没有倒计时文字时（只靠 X 按钮认出的广告）不能当成"已播完"提前点 X。"""
    scen = _FakeScen()
    _install(monkeypatch, scen)
    assert ab.watch_ad(scen, max_wait=20) is True
    # 点 X 的那一刻，OCR 已经读到「恭喜已获得奖励」
    assert scen.clicks[0] == (1004, 243, True)


def test_watch_ad_no_ad_page_returns_false(monkeypatch):
    scen = _FakeScen(close_point=None)
    _install(monkeypatch, scen)
    # 等广告出现的时间调小，避免真等 8 秒（假时钟下 1 秒/次）
    assert ab.watch_ad(scen, appear_wait=0.01) is False
    assert scen.clicks == []


def test_claim_ad_bonus_study_ad_task_milk(monkeypatch):
    """新版学习结算页「广告任务 · 高钙奶 +1」：点击卡片正中、看 30 秒广告、关「点击空白处退出」弹层。"""
    scen = _FakeScen(popup=False)
    _install(monkeypatch, scen, countdown_frames=[
        # 1. 结算页 OCR（含「广告任务」角标与正下方「高钙奶+1」）
        [
            ('恭喜完成', 537, 291, 1.0),
            ('本次获得', 537, 1623, 1.0),
            ('广告任务', 784, 1686, 1.0),
            ('学分+10', 333, 1884, 1.0),
            ('力量+5', 538, 1884, 1.0),
            ('高钙奶+1', 742, 1884, 1.0),
            ('再学一次', 796, 2211, 1.0),
        ],
        # 2. 广告页出现（30 秒倒计时）
        [('观看29秒后即可获得奖励', 300, 256, 1.0)],
        # 3. 倒计时中
        [('观看2秒后即可获得奖励', 291, 256, 1.0)],
        # 4. 播完横幅
        [('恭喜已获得奖励', 232, 258, 1.0)],
        # 5. 点 X 后弹新版奖励弹层（「点击空白处退出」）
        [('恭喜获得', 542, 892, 1.0), ('高钙奶', 538, 1329, 1.0), ('点击空白处退出', 538, 2282, 1.0)],
    ])
    got = ab.claim_ad_bonus(scen, tag='测试学习结算')
    assert got == 1
    # 第 1 次点击落在「高钙奶+1」卡片正中 (742, 1785)，位于 [658,1677][831,1850] 内
    assert scen.clicks[0][:2] == (742, 1785)
    # 第 2 次点击关闭广告 X
    assert scen.clicks[1][:2] == (1004, 243)
    # 第 3 次点击顶部空白安全区关掉「恭喜获得」弹层
    assert scen.clicks[2][:2] == (int(0.5 * 1080), int(0.13 * 2412))


def test_claim_ad_bonus_study_without_ad_task_skips_immediately(monkeypatch):
    """新版学习结算页未刷出「广告任务」时直接跳过，不点击、不等重试。"""
    scen = _FakeScen(popup=False)
    calls = {'n': 0}

    def fake_ocr(_screen):
        calls['n'] += 1
        return [
            ('恭喜完成', 538, 291, 1.0),
            ('本次获得', 537, 1623, 1.0),
            ('学分+45', 438, 1884, 1.0),
            ('魅力+52', 640, 1884, 1.0),
            ('再学一次', 796, 2211, 1.0),
        ]

    monkeypatch.setattr(ab, 'time', _FakeTime())
    monkeypatch.setattr(ab, 'ocr_screen', fake_ocr)
    assert ab.claim_ad_bonus(scen, tag='无广告任务') == 0
    assert calls['n'] == 1
    assert scen.clicks == []


def test_claim_ad_bonus_ad_task_claimed_on_retry_check(monkeypatch):
    """第一次看广告未抓到奖励弹层，重试重看结算页时「广告任务」已变绿勾消失 -> 判成功不重复看。"""
    scen = _FakeScen(popup=False)
    monkeypatch.setattr(ab, 'time', _FakeTime())
    frames = iter([
        [('本次获得', 537, 1623, 1.0), ('广告任务', 784, 1686, 1.0), ('高钙奶+1', 742, 1884, 1.0)],
        [('本次获得', 537, 1623, 1.0), ('高钙奶+1', 742, 1884, 1.0), ('再学一次', 796, 2211, 1.0)],
    ])
    monkeypatch.setattr(ab, 'ocr_screen', lambda _s: next(frames))
    monkeypatch.setattr(ab, 'watch_ad', lambda *_a, **_k: False)
    assert ab.claim_ad_bonus(scen, tag='重试复查') == 1
    assert len(scen.clicks) == 1
