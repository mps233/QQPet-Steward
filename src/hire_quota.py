"""好友被雇时长配额（游戏机制：每个好友每天最多被雇 4 小时）。

「雇佣好友」并入打工后不再用"每天雇佣 N 次"来限制，而是按游戏规则记账：
每雇某个好友打工一次，就把他当天的被雇时长加上这次打工的时长（`work.duration`）；
累计到上限（`work.hire_daily_hours`，默认 4）后就不再雇他——**再雇也不给收益**。

记账键用**配置里那个目标名**（`work.hire_name`）：面板/好友列表里同一个人可能显示
主人名，也可能显示宠物名，用配置名当键才不会把自己拆成两条账。

文件：`runs/hire_quota.json`
    {"date": "2026-09-30", "mins": {"柠檬..": 135, "张二狗": 45}}
跨天在读取时自动清零（日期不一致就当空账本）。
"""
from __future__ import annotations

import json
from datetime import date

from .config import PROJECT_ROOT
from .jsonio import write_json

HIRE_QUOTA_FILE = PROJECT_ROOT / 'runs' / 'hire_quota.json'

# 打工时长文案 → 分钟（与 scenarios/work.py 的 DURATION_BOXES 键一一对应；也支持任意 N分钟/N小时）
DURATION_MINUTES = {'10分钟': 10, '45分钟': 45, '2小时': 120, '4小时': 240}


def duration_minutes(duration: str) -> int:
    """'45分钟' → 45，'240分钟'/'4小时' → 240；未知时长按 45 分钟算（与默认配置一致）。"""
    if duration in DURATION_MINUTES:
        return DURATION_MINUTES[duration]
    from .progress import course_seconds
    secs = course_seconds(duration)
    return max(1, secs // 60) if secs else 45


def _load_raw() -> tuple[str, dict[str, int], set[str]]:
    """读当天账本（含已用分钟与今日已标记很累的好友集合）。文件缺失/损坏/跨天 → 空账本。"""
    today = date.today().isoformat()
    try:
        raw = json.loads(HIRE_QUOTA_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return today, {}, set()
    if not isinstance(raw, dict) or raw.get('date') != today:
        return today, {}, set()   # 跨天（或格式不对）→ 清零
    mins = raw.get('mins')
    out: dict[str, int] = {}
    if isinstance(mins, dict):
        for k, v in mins.items():
            if isinstance(v, (int, float)) and v > 0:
                out[str(k)] = int(v)
    raw_tired = raw.get('tired')
    tired: set[str] = set()
    if isinstance(raw_tired, list):
        for item in raw_tired:
            s = str(item or '').strip()
            if s:
                tired.add(s)
    return today, out, tired


def load_hire_quota() -> tuple[str, dict[str, int]]:
    """读当天账本：返回 (日期, {好友名: 已用分钟})。文件缺失/损坏/跨天 → 空账本。"""
    today, out, _tired = _load_raw()
    return today, out


def _write(today: str, mins: dict[str, int], tired: set[str] | None = None) -> None:
    try:
        # 原子写（见 docs/review/07-进程间契约.md B 节）
        payload: dict = {'date': today, 'mins': mins}
        if tired:
            payload['tired'] = sorted(tired)
        write_json(HIRE_QUOTA_FILE, payload)
    except OSError:
        pass   # 记账失败只影响"还要不要雇"，不该让打工中断


def used_minutes(name: str) -> int:
    """某个好友今天已被雇的分钟数（name 传配置里的目标名）。"""
    _, mins, _ = _load_raw()
    return int(mins.get(name, 0))


def is_tired_today(name: str) -> bool:
    """该好友今天是否已被雇佣面板确认「对方今天很累了」（当天不可再雇，跨天自动清零）。"""
    if not _name_configured(name):
        return False
    _, _, tired = _load_raw()
    return name.strip() in tired


def mark_tired_today(name: str, quiet_log=None) -> None:
    """把该好友标记为今天已很累（当天后续轮次直接跳过进他家空点 hire 与下拉查找）。"""
    if not _name_configured(name):
        return
    today, mins, tired = _load_raw()
    key = name.strip()
    if key in tired:
        return
    tired.add(key)
    _write(today, mins, tired)
    if quiet_log is not None:
        quiet_log(f'好友配额记账: 已标记「{key}」今天很累（当天不再重复去他家点雇佣）')


def is_full(name: str, limit_hours: float) -> bool:
    """该好友今天是否已被雇满（limit_hours <= 0 表示不限制，但仍尊重今日很累标记）。"""
    if not name or not _name_configured(name):
        return False
    if is_tired_today(name):
        return True
    if limit_hours <= 0:
        return False
    return used_minutes(name) >= int(limit_hours * 60)


def add_hire(name: str, minutes: int, quiet_log=None) -> int:
    """记一次雇佣：把该好友今天的被雇时长加上 minutes，返回累计分钟数。"""
    if not name or minutes <= 0:
        return 0
    today, mins, tired = _load_raw()
    mins[name] = int(mins.get(name, 0)) + int(minutes)
    _write(today, mins, tired)
    if quiet_log is not None:
        quiet_log(f'好友配额记账: {name} 今天已被雇 {mins[name]} 分钟')
    return mins[name]


def _name_configured(name: str) -> bool:
    """占位判断：只有"配置过的目标名"才记账/判满，避免把面板自动挑的人也记进来。

    面板路径自动选人时传的是**实际被雇者**的行文字，与配置名不一定一致——
    那种情况调用方会自己决定是否记账（见 scenarios/work.py）。
    """
    return bool(name and name.strip())
