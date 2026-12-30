"""离线单测：好友家 hire 按钮倒计时 HH:MM / MM:SS 速率判定与自适应复测间隔。"""
from datetime import datetime
from types import SimpleNamespace

import pytest

import scenarios.hire_friend as hf_mod
from scenarios.hire_friend import (
    FriendHireScenario,
    _format_cd,
    _hire_cd_poll_seconds,
)
from src.scenario import TaskDeferred


def _make_hire(pairs: list[tuple[int, int] | None], monkeypatch):
    """构造无设备依赖的 FriendHireScenario 桩，按序返回模拟 OCR 结果。"""
    scen = FriendHireScenario.__new__(FriendHireScenario)
    scen.dev = SimpleNamespace(hierarchy=lambda: '<xml/>')
    scen.see = lambda *a, **kw: True
    sleeps: list[float] = []
    it = iter(pairs)

    monkeypatch.setattr(hf_mod, 'see_bounds', lambda dev, name: (0, 0, 100, 100))
    monkeypatch.setattr(hf_mod.time, 'sleep', lambda s: sleeps.append(s))
    scen._read_hire_cd_pair = lambda bounds: next(it, None)
    return scen, sleeps


def test_large_first_segment_is_mmss_without_sleep(monkeypatch):
    scen, sleeps = _make_hire([(28, 5)], monkeypatch)
    assert scen.hire_cd_seconds() == 28 * 60 + 5
    assert sleeps == []


def test_zero_first_segment_is_mmss_without_sleep(monkeypatch):
    scen, sleeps = _make_hire([(0, 41)], monkeypatch)
    assert scen.hire_cd_seconds() == 41
    assert sleeps == []


def test_ambiguous_stable_after_2s_detected_as_hhmm(monkeypatch):
    scen, sleeps = _make_hire([(2, 4), (2, 4)], monkeypatch)
    assert scen.hire_cd_seconds() == (2 * 60 + 4) * 60
    assert len(sleeps) == 1


def test_ambiguous_dropping_fast_detected_as_mmss(monkeypatch):
    scen, sleeps = _make_hire([(2, 9), (2, 7)], monkeypatch)
    assert scen.hire_cd_seconds() == 2 * 60 + 7
    assert len(sleeps) == 1


def test_ambiguous_minute_boundary_rechecked_as_hhmm(monkeypatch):
    """恰好撞上整分钟切换（02:00 -> 01:59）后第二次复读停在 01:59 -> 判 HH:MM。"""
    scen, sleeps = _make_hire([(2, 0), (1, 59), (1, 59)], monkeypatch)
    assert scen.hire_cd_seconds() == (1 * 60 + 59) * 60
    assert len(sleeps) == 2


def test_ambiguous_slow_tick_rechecked_as_mmss(monkeypatch):
    """慢帧导致首轮只降 1，二次复读继续降 -> 判 MM:SS。"""
    scen, sleeps = _make_hire([(2, 5), (2, 4), (2, 2)], monkeypatch)
    assert scen.hire_cd_seconds() == 2 * 60 + 2
    assert len(sleeps) == 2


def test_poll_interval_and_formatting():
    assert _format_cd(7440) == '2小时04分'
    assert _format_cd(1685) == '28:05'
    assert _hire_cd_poll_seconds(41) == 43
    assert _hire_cd_poll_seconds(5) == 15
    assert _hire_cd_poll_seconds(150) == 60
    assert _hire_cd_poll_seconds(600) == 200
    assert _hire_cd_poll_seconds(7440) == 600


def test_wait_hire_ready_defers_10_min_for_multi_hour_cd(monkeypatch):
    scen, _ = _make_hire([(2, 4), (2, 4)], monkeypatch)
    before = datetime.now()
    with pytest.raises(TaskDeferred) as exc_info:
        scen.wait_hire_ready(policy='defer', prefer='adventure', note='等柠檬')
    d = exc_info.value
    delta = (d.until - before).total_seconds()
    assert 595 <= delta <= 605
    assert '2小时04分' in d.reason
    assert '10 分钟后复测' in d.reason
    assert d.prefer == 'adventure'
