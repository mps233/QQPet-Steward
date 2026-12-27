"""调度节奏辅助：范围内随机间隔（jitter）与定时休眠窗口（Quiet Hours）。

纯逻辑、无设备依赖，供 `scenarios/runner.py` 调度器与单测直接复用。
"""
from __future__ import annotations

import random
from datetime import datetime, time as dtime, timedelta


def pick_interval(low: int, high: int = 0, rng: random.Random | None = None) -> int:
    """在 `[low, high]` 闭区间内随机取一个整数秒；`high <= low` 时返回固定值 `max(0, low)`。"""
    lo = max(0, int(low or 0))
    hi = max(0, int(high or 0))
    if hi <= lo:
        return lo
    r = rng if rng is not None else random
    return r.randint(lo, hi)


def parse_hhmm_range(value: str) -> tuple[dtime, dtime]:
    """解析 `HH:MM-HH:MM` 时间段；格式非法抛 ValueError。"""
    s = str(value or '').strip()
    if '-' not in s:
        raise ValueError(f'无效时间段: {value!r}')
    left, right = s.split('-', 1)
    start = datetime.strptime(left.strip(), '%H:%M').time()
    end = datetime.strptime(right.strip(), '%H:%M').time()
    return start, end


class QuietHoursTracker:
    """定时休眠窗口计算器（支持跨零点 + 每次窗口内稳定的起止随机偏移）。

    起止偏移只在**每个休眠周期首次评估时**随机抽一次并缓存，避免每 30 秒轮询
    重抽导致入睡/唤醒边界来回抖动。配置（time_range / jitter_min）热修改时缓存自动失效。
    """

    def __init__(self, rng: random.Random | None = None):
        self._rng = rng
        self._cache: dict[tuple, tuple[int, int]] = {}

    def _offsets_for(self, anchor_date, time_range: str, jitter_min: int) -> tuple[int, int]:
        jm = max(0, int(jitter_min or 0))
        key = (anchor_date, time_range, jm)
        if key not in self._cache:
            if len(self._cache) >= 8:
                self._cache.clear()
            if jm > 0:
                r = self._rng if self._rng is not None else random
                self._cache[key] = (r.randint(0, jm), r.randint(0, jm))
            else:
                self._cache[key] = (0, 0)
        return self._cache[key]

    def active_window(
        self,
        now: datetime,
        enabled: bool,
        time_range: str,
        jitter_min: int = 0,
    ) -> tuple[datetime, datetime] | None:
        """若 `now` 落在当前休眠窗口内，返回 `(eff_start, eff_end)`，否则返回 None。

        起止时间完全相同（如 `00:00-00:00`）视为未设置休眠（防止误配锁死全天）。
        """
        if not enabled:
            return None
        try:
            start_t, end_t = parse_hhmm_range(time_range)
        except ValueError:
            return None
        if start_t == end_t:
            return None

        # 构造可能覆盖 now 的基准窗口：跨零点（如 23:30-07:30）需要检查「昨晚→今早」与「今晚→明早」
        candidates: list[tuple[datetime, datetime]] = []
        today = now.date()
        if start_t < end_t:
            # 同日窗口（如 01:00-07:30）：也检查昨天以兼容 jitter 跨过午夜的边界
            for delta in (-1, 0):
                d = today + timedelta(days=delta)
                candidates.append((datetime.combine(d, start_t), datetime.combine(d, end_t)))
        else:
            # 跨零点窗口（如 23:30-07:30）
            for delta in (-1, 0):
                d = today + timedelta(days=delta)
                candidates.append((
                    datetime.combine(d, start_t),
                    datetime.combine(d + timedelta(days=1), end_t),
                ))

        for base_start, base_end in candidates:
            s_off, e_off = self._offsets_for(base_start.date(), time_range, jitter_min)
            eff_start = base_start + timedelta(minutes=s_off)
            eff_end = base_end + timedelta(minutes=e_off)
            if eff_start < eff_end and eff_start <= now < eff_end:
                return eff_start, eff_end
        return None
