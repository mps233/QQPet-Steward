"""定时休眠（Quiet Hours）、按需护理（only_before_main）与范围内随机间隔单测。"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from types import SimpleNamespace

import dashboard
import scenarios.runner as runner_mod
import src.settings as S
from scenarios.runner import TaskQueueRunner, _QueueTask
from src.config import CareConfig, Config, GiftBagConfig, ScheduleConfig, TaskItemConfig, load_config
from src.pacing import QuietHoursTracker, pick_interval


def test_pick_interval_fixed_and_range():
    assert pick_interval(600, 0) == 600
    assert pick_interval(600, 600) == 600
    assert pick_interval(600, 300) == 600
    rng = random.Random(42)
    samples = [pick_interval(600, 900, rng=rng) for _ in range(50)]
    assert all(600 <= s <= 900 for s in samples)
    assert len(set(samples)) > 5


def test_quiet_hours_same_day_and_cross_midnight():
    tr = QuietHoursTracker(rng=random.Random(7))
    assert tr.active_window(datetime(2026, 12, 28, 3, 0), False, '01:00-07:30', 0) is None
    assert tr.active_window(datetime(2026, 12, 28, 3, 0), True, '00:00-00:00', 0) is None

    win = tr.active_window(datetime(2026, 12, 28, 3, 0), True, '01:00-07:30', 0)
    assert win == (datetime(2026, 12, 28, 1, 0), datetime(2026, 12, 28, 7, 30))
    assert tr.active_window(datetime(2026, 12, 28, 8, 0), True, '01:00-07:30', 0) is None

    # 跨零点：23:30-07:30 在 23:45 与次日 06:30 均命中同一个窗口
    w1 = tr.active_window(datetime(2026, 12, 27, 23, 45), True, '23:30-07:30', 0)
    w2 = tr.active_window(datetime(2026, 12, 28, 6, 30), True, '23:30-07:30', 0)
    assert w1 == w2 == (datetime(2026, 12, 27, 23, 30), datetime(2026, 12, 28, 7, 30))


def test_quiet_hours_jitter_is_stable_within_same_window():
    tr = QuietHoursTracker(rng=random.Random(123))
    w1 = tr.active_window(datetime(2026, 12, 28, 3, 0), True, '01:00-07:30', 20)
    w2 = tr.active_window(datetime(2026, 12, 28, 3, 30), True, '01:00-07:30', 20)
    assert w1 is not None and w1 == w2
    assert datetime(2026, 12, 28, 1, 0) <= w1[0] <= datetime(2026, 12, 28, 1, 20)
    assert datetime(2026, 12, 28, 7, 30) <= w1[1] <= datetime(2026, 12, 28, 7, 50)


def test_config_and_dashboard_roundtrip_for_pacing_fields(monkeypatch, tmp_path):
    fake: dict = {}
    monkeypatch.setattr(S, 'load_raw', lambda: fake)
    monkeypatch.setattr(S, 'save_raw', lambda data: None)
    res = dashboard.apply_settings({
        'quiet_enabled': True,
        'quiet_range': '23:30-07:30',
        'quiet_jitter_min': 15,
        'task_jitter_max': 25,
        'care_only_before_main': True,
        'care_interval': 600,
        'care_interval_max': 1200,
        'gift_bag_interval_max': 2400,
    })
    assert res['ok'], res
    assert fake['schedule']['quiet_enabled'] is True
    assert str(fake['schedule']['quiet_range']) == '23:30-07:30'
    assert fake['schedule']['quiet_jitter_min'] == 15
    assert fake['schedule']['task_jitter_max'] == 25
    assert fake['care']['only_before_main'] is True
    assert fake['care']['interval_seconds'] == 600
    assert fake['care']['interval_max_seconds'] == 1200
    assert fake['gift_bag']['interval_max_seconds'] == 2400

    p = tmp_path / 'config.yaml'
    p.write_text(
        'schedule:\n'
        '  quiet_enabled: true\n'
        '  quiet_range: "23:30-07:30"\n'
        '  quiet_jitter_min: 15\n'
        '  task_jitter_max: 25\n'
        'care:\n'
        '  only_before_main: true\n'
        '  interval_seconds: 600\n'
        '  interval_max_seconds: 1200\n'
        'gift_bag:\n'
        '  interval_seconds: 1800\n'
        '  interval_max_seconds: 2400\n',
        encoding='utf-8',
    )
    cfg = load_config(p)
    assert cfg.schedule.quiet_enabled is True
    assert cfg.schedule.quiet_range == '23:30-07:30'
    assert cfg.schedule.quiet_jitter_min == 15
    assert cfg.schedule.task_jitter_max == 25
    assert cfg.care.only_before_main is True
    assert cfg.care.interval_max_seconds == 1200
    assert cfg.gift_bag.interval_max_seconds == 2400

    monkeypatch.setattr(dashboard, 'APP_ROOT', tmp_path)
    ed = dashboard.editable_snapshot()
    assert ed['quiet_enabled'] is True
    assert ed['quiet_range'] == '23:30-07:30'
    assert ed['quiet_jitter_min'] == 15
    assert ed['task_jitter_max'] == 25
    assert ed['care_only_before_main'] is True
    assert ed['care_interval_max'] == 1200
    assert ed['gift_bag_interval_max'] == 2400


def test_only_before_main_suppresses_idle_care_and_runs_before_work():
    r = TaskQueueRunner.__new__(TaskQueueRunner)
    cfg = Config(care=CareConfig(only_before_main=True, interval_seconds=600, interval_max_seconds=900))
    r._last_cfg = cfg
    r.care = SimpleNamespace(cfg=cfg, last_care_at=None, next_care_at=None, check_and_care=lambda: None)
    r.gift_bag = SimpleNamespace(cfg=cfg, last_sweep_at=None, next_sweep_at=None)
    r.friend_care = SimpleNamespace(cfg=cfg, last_care_at=None)
    r.hire_friend = SimpleNamespace(cfg=cfg, pending=None)
    r.school = SimpleNamespace(pending=None)
    r.work = SimpleNamespace(pending=None)
    r.adventure = SimpleNamespace(pending=None)
    r.visit = r.touch = r.pk = r.daily_gift = SimpleNamespace()
    r._career_check_due = False

    # 空闲轮询时 care_due 返回 False
    assert r.care_due() is False

    events: list[str] = []
    r._run_care_once = lambda: events.append('care')
    r.run_one = lambda scen, name, fatal=False: events.append(f'run:{name}') or True

    t_care = _QueueTask('care')
    t_care.cfg = TaskItemConfig(enabled=True, trigger='interval', interval_seconds=60, success_interval=60)
    t_work = _QueueTask('work')
    t_work.cfg = TaskItemConfig(enabled=True, trigger='interval', interval_seconds=10, success_interval=10)
    tasks = {'care': t_care, 'work': t_work}

    r._execute_body(t_work, tasks, datetime.now())
    assert events == ['care', 'run:打工']


def test_care_and_gift_bag_random_interval_and_task_jitter():
    r = TaskQueueRunner.__new__(TaskQueueRunner)
    cfg = Config(
        schedule=ScheduleConfig(task_jitter_max=30),
        care=CareConfig(interval_seconds=600, interval_max_seconds=900),
        gift_bag=GiftBagConfig(interval_seconds=1800, interval_max_seconds=2400),
    )
    r._last_cfg = cfg
    r.care = SimpleNamespace(cfg=cfg, last_care_at=None, next_care_at=None)
    r.gift_bag = SimpleNamespace(cfg=cfg, last_sweep_at=None, next_sweep_at=None)

    now = datetime(2026, 12, 28, 10, 0, 0)
    r._schedule_next_care(now)
    assert now + timedelta(seconds=600) <= r.care.next_care_at <= now + timedelta(seconds=900)

    r._schedule_next_gift_bag(now)
    assert now + timedelta(seconds=1800) <= r.gift_bag.next_sweep_at <= now + timedelta(seconds=2400)

    tcfg = TaskItemConfig(enabled=True, trigger='interval', interval_seconds=10, success_interval=10)
    nxt = r._success_at(tcfg, now)
    assert now + timedelta(seconds=10) <= nxt <= now + timedelta(seconds=40)


def test_handle_quiet_hours_sleeps_and_writes_status(monkeypatch):
    r = TaskQueueRunner.__new__(TaskQueueRunner)
    r._last_cfg = Config(schedule=ScheduleConfig(quiet_enabled=True, quiet_range='01:00-07:30', quiet_jitter_min=0))
    r._quiet_tracker = QuietHoursTracker()
    r._quiet_logged = None
    r._run_started_ts = 100.0

    saved: list[dict] = []
    slept: list[float] = []
    monkeypatch.setattr(runner_mod, 'save_queue_status', lambda st: saved.append(st))
    monkeypatch.setattr(runner_mod, 'sleep_interruptible', lambda s: slept.append(s))

    class _FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 28, 3, 0, 0)

    monkeypatch.setattr(runner_mod, 'datetime', _FakeDT)
    assert r._handle_quiet_hours({}, ['care', 'work']) is True
    assert len(saved) == 1
    assert saved[0]['next'] == '休眠唤醒'
    assert '01:00~07:30' in saved[0]['next_reason']
    assert slept and slept[0] <= runner_mod.QUEUE_POLL_INTERVAL
