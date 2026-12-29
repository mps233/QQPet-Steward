"""离线单测：主任务组优先级保护与让路优先任务（_main_choice / _run_first_due）。

锁住 2026-12-29 实机日志暴露的两条调度 bug：
1. `tasks.order` 里 `school` 排在 `adventure` 前面时，`work` 抛 `TaskDeferred(prefer='adventure')`
   后 `_run_first_due` 先扫到 `school` 调用 `_main_choice()`，旧实现一进函数就清空
   `_prefer_task`，导致紧接着扫到 `adventure` 时 prefer 已丢，下一轮反而启动 45 分钟学习；
   且长等待（好友忙 40 分钟）期间第一轮冒险结束后也应持续优先冒险直至 `_prefer_until` 到期。
2. `work` 排在 `school` 前面（`main_order: work>school>adventure`）且今日打工配额未满时，
   若 `work` 仅处于 60 秒 `success_interval` 冷却（如刚清掉残留结算页），旧实现直接跳过
   `work` 让 45 分钟 `school` 插队；现在短冷却期间应等待高优先级主任务冷却结束。
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

from scenarios.runner import TaskQueueRunner, _QueueTask
from src.scenario import TaskDeferred


def _make_runner(
    *,
    main_order=None,
    study_s=0,
    work_s=0,
    work_quota_hours=8.0,
    study_quota_hours=8.0,
    daily_hour_limit=12.0,
    work_stop_hours=12.0,
    coins=99999,
    threshold=10000,
    adventure_due=True,
    adventure_done=False,
):
    """构造无设备依赖的最小 TaskQueueRunner 测试桩。"""
    r = TaskQueueRunner.__new__(TaskQueueRunner)
    r._main_order = list(main_order or ['work', 'school', 'adventure'])
    r._prefer_task = ''
    r._prefer_note = ''
    r._prefer_until = None
    r._prefer_source = ''
    r._prefer_logged = False
    r._active_note = ''
    r._current_task = None
    r._career_check_due = False
    r._last_cfg = SimpleNamespace(schedule=SimpleNamespace(task_jitter_max=0))

    # 四个主场景：无 pending
    for name in ('adventure', 'school', 'hire_friend', 'work'):
        setattr(r, name, SimpleNamespace(pending=None))
    r.care = SimpleNamespace(cfg=SimpleNamespace(care=SimpleNamespace(only_before_main=False)))
    r.visit = SimpleNamespace()
    r.touch = SimpleNamespace()
    r.pk = SimpleNamespace()
    r.daily_gift = SimpleNamespace()
    r.friend_care = SimpleNamespace()
    r.gift_bag = SimpleNamespace()

    r.work_quota_hours = work_quota_hours
    r.study_quota_hours = study_quota_hours
    r.daily_hour_limit = daily_hour_limit
    r.work_stop_hours = work_stop_hours
    r.threshold = threshold
    r.adventure_times = 500

    r._durations = (study_s, work_s)
    r._coins_calls = 0
    r._coins_val = coins
    r._adventure_due_val = adventure_due
    r._adventure_done_val = adventure_done

    r._load_durations = lambda: r._durations
    r._ctx_durations = lambda ctx: ctx.setdefault('durations', r._load_durations())
    r._fatigue_skip = lambda s, w: False
    r._quota_over = lambda secs, hours: (hours is not None and hours >= 0 and secs >= hours * 3600)
    r._duration_over = lambda s, w: (r.daily_hour_limit > 0 and (s + w) >= r.daily_hour_limit * 3600)
    r._work_over = lambda s, w: (r.work_stop_hours > 0 and (s + w) >= r.work_stop_hours * 3600)
    r._log_quota_over = lambda kind: None
    r._log_work_over = lambda dur: None
    r.employed_window_active = lambda: False
    r.employed_due = lambda: False
    r.adventure_due = lambda: r._adventure_due_val
    r.hire_friend_due = lambda: False
    r._adventure_done = lambda tasks: r._adventure_done_val

    def _read_coins():
        r._coins_calls += 1
        return r._coins_val

    r.read_main_coins = _read_coins
    r._back_to_main = lambda stage: None
    r._write_queue_status = lambda tasks, order: None
    return r


def _make_tasks(keys=('work', 'school', 'adventure')):
    tasks = {}
    for k in keys:
        t = _QueueTask(k)
        t.cfg.enabled = True
        t.cfg.trigger = 'interval'
        t.cfg.interval_seconds = 60
        t.cfg.success_interval = 60
        t.cfg.failure_interval = 1800
        t.cfg.enabled_time_range = '00:00:00-23:59:59'
        tasks[k] = t
    return tasks


def test_prefer_adventure_not_eaten_when_school_scanned_before_adventure():
    """order 中 school 在 adventure 前面时，work 让路 prefer='adventure' 必须执行冒险而非学习。"""
    r = _make_runner(main_order=['work', 'school', 'adventure'], work_s=3600)
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    # 模拟 work 抛出 TaskDeferred(prefer='adventure')
    until = datetime.now() + timedelta(seconds=60)
    r.run_one = lambda scen, name, fatal=False: (_ for _ in ()).throw(
        TaskDeferred(until, '雇佣剩余 CD 1:20，60 秒后复测', prefer='adventure', note='等 CD 去冒险')
    )
    r._execute_body(tasks['work'], tasks, datetime.now())
    assert r._prefer_task == 'adventure'
    assert r._prefer_source == 'work'

    # 下一轮扫描：work 冷却中，school 先于 adventure 被扫描到；实际执行的必须是 adventure！
    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    ok = r._run_first_due(tasks, order)
    assert ok is True
    assert executed == ['adventure']
    assert r._active_note == '等 CD 去冒险'


def test_prefer_adventure_persists_across_long_hire_wait_until_expiry():
    """好友忙 40 分钟（prefer='adventure'）：多轮冒险期间不让学习插队，到期后恢复打工。"""
    r = _make_runner(main_order=['work', 'school', 'adventure'], work_s=3600)
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    # 模拟好友忙 40 分钟
    until = datetime.now() + timedelta(minutes=40)
    tasks['work'].next_at = until
    r._prefer_task = 'adventure'
    r._prefer_note = '好友正忙碌，先去冒险'
    r._prefer_until = until
    r._prefer_source = 'work'

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)

    # 第 1 轮：执行冒险
    assert r._run_first_due(tasks, order) is True
    assert executed == ['adventure']

    # 第 2 轮（冒险刚结束，仍在 40 分钟等待期内）：依然执行冒险，而不是学习！
    assert r._run_first_due(tasks, order) is True
    assert executed == ['adventure', 'adventure']

    # 若冒险短暂进入 60s 冷却且今日未满：本轮先等，仍不让学习插队
    tasks['adventure'].next_at = datetime.now() + timedelta(seconds=45)
    assert r._run_first_due(tasks, order) is False
    assert executed == ['adventure', 'adventure']

    # 到期后：prefer 过期，work 恢复可执行 → 立刻切回打工！
    past = datetime.now() - timedelta(seconds=1)
    tasks['work'].next_at = past
    r._prefer_until = past
    assert r._run_first_due(tasks, order) is True
    assert executed == ['adventure', 'adventure', 'work']
    assert r._prefer_task == ''


def test_prefer_adventure_falls_back_when_adventure_quota_full_on_long_wait():
    """长等待（40 分钟）期间若冒险已满今日上限，清理 prefer 并允许学习利用空档。"""
    r = _make_runner(
        main_order=['work', 'school', 'adventure'],
        work_s=3600,
        adventure_due=False,
        adventure_done=True,
    )
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    until = datetime.now() + timedelta(minutes=40)
    tasks['work'].next_at = until
    r._prefer_task = 'adventure'
    r._prefer_until = until
    r._prefer_source = 'work'

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    assert r._run_first_due(tasks, order) is True
    assert executed == ['school']
    assert r._prefer_task == ''


def test_work_short_success_cooldown_holds_against_school_cutting_in():
    """16:27 复现场景：work > school 且打工未满，work 处于 60 秒成功冷却时不得让学习插队。"""
    r = _make_runner(main_order=['work', 'school', 'adventure'], work_s=145 * 60, work_quota_hours=8.0)
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    # work 刚完成一轮结算（无 pending），进入 60s success_interval 冷却
    tasks['work'].next_at = datetime.now() + timedelta(seconds=59)
    tasks['work'].failed_backoff = False

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    assert r._run_first_due(tasks, order) is False
    assert executed == []

    # 冷却结束 → 立刻执行 work
    tasks['work'].next_at = datetime.now() - timedelta(seconds=1)
    assert r._run_first_due(tasks, order) is True
    assert executed == ['work']


def test_work_quota_full_switches_to_school_immediately_even_in_cooldown():
    """打工今日配额已满（480/480 分）：即使 work 还在 60 秒冷却内，也立刻切到学习不等冷却。"""
    r = _make_runner(main_order=['work', 'school', 'adventure'], work_s=8 * 3600, work_quota_hours=8.0)
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    tasks['work'].next_at = datetime.now() + timedelta(seconds=55)
    tasks['work'].failed_backoff = False

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    assert r._run_first_due(tasks, order) is True
    assert executed == ['school']


def test_work_failed_backoff_does_not_block_school():
    """work 处于失败退避（_fail_task）时不拦住排后面的学习。"""
    r = _make_runner(main_order=['work', 'school', 'adventure'], work_s=3600, work_quota_hours=8.0)
    tasks = _make_tasks()
    order = ['work', 'school', 'adventure']

    # 即使 failure_interval 设得比 600s 短，failed_backoff=True 也不应卡死学习
    tasks['work'].cfg.failure_interval = 300
    r._fail_task(tasks['work'], datetime.now(), '打工测试失败')
    assert tasks['work'].failed_backoff is True

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    assert r._run_first_due(tasks, order) is True
    assert executed == ['school']


def test_school_first_coins_low_still_falls_through_to_work_and_caches_coins():
    """main_order: school>work 且金币不足阈值时正常回落打工，且同一轮内只查一次金币。"""
    r = _make_runner(
        main_order=['school', 'work', 'adventure'],
        coins=500,
        threshold=10000,
    )
    tasks = _make_tasks()
    order = ['school', 'work', 'adventure']

    executed = []
    r._execute = lambda task, tks, now, ord_: executed.append(task.key)
    assert r._run_first_due(tasks, order) is True
    assert executed == ['work']
    assert r._coins_calls == 1
