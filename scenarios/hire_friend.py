"""好友雇佣场景：访问指定好友家，雇佣好友打工。

流程（好友导航复用 friend_care.py / visit.py：累积名单、按顺序切换）：
0. 雇佣前预检：出门检测宠物是否正在打工/学习/冒险/被雇佣中（detect_busy_remaining），
   命中则 OCR 剩余时间，抛 TaskDeferred 延后到活动结束（非阻塞，调度层到点再调度）
1. 点击 好友（visit_friends）-> 访问（visit）进入第一个好友宠物页
2. 依次切换好友列表（content-desc "好友 xxx"），找到配置的好友名称，点击进入其家
3. OCR hire 控件（//*[@content-desc="hire"]）范围内是否有雇佣剩余 CD 倒计时
   （如 28:05）：有则抛 TaskDeferred 延后 HIRE_CD_POLL_SECONDS 秒复测（不原地等待，
   CD 可能提前结束；延后期间调度器先跑其他任务），没有倒计时才点 hire
4. 点击 hire 雇佣 -> 跳转到打工面板（面板加载需要时间：点击后固定等
   HIRE_PANEL_WAIT 秒再检测，未出现则重试点击；等待期间可能弹职业升级/
   获得新职业弹窗，先 dismiss_career_popup 处理再检测）
5. 后面跟打工流程一样：select_place 确认/重选打工地点（当前面板已是配置地点就直接用，
   不是则 back 重置 -> OCR 找配置地点重进），归位选择框后按 work.duration 点
   对应工作选择框（10分钟/45分钟/2小时 -> select_box_1/2/3）
   （不做打工流程里的雇佣部分 work.hire_friend），点 work_start（去打工）开始打工
6. 等待打工结束（work_end -> quit）后计数：当天雇佣好友次数 +1 持久化到
   runs/hire_friend_progress.json，同时计入一次打工（runs/work_progress.json）

配置（config.yaml 的 hire_friend 段）：enabled 开关 / time_range 雇佣时间段
（HH:MM-HH:MM）/ interval_seconds 调度间隔（秒）/ friend_name 雇佣好友名称
（多个用逗号/顿号分隔，按序取第一个能在好友轮播里找到的）/
times_per_day 每天雇佣次数（0 不雇佣）。

运行：python scenarios/hire_friend.py            （Ctrl+C 停止）
      python scenarios/hire_friend.py --times 2  （覆盖配置的每天雇佣次数，0 为不限）
"""

import os
import re
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.fatigue import mark_fatigue
from src.hire_quota import add_hire, duration_minutes
from src.locators import see_bounds
from src.ocr import ocr_texts
from src.progress import (
    HIRE_FRIEND_PROGRESS_FILE,
    WORK_PROGRESS_FILE,
    load_progress,
    log,
    log_history,
    save_progress,
    record_work_finish,
)
from src.scenario import CLICK_INTERVAL, DeviceScenario, TaskDeferred
from scenarios.friend_care import FriendCareScenario
from scenarios.work import DURATION_BOXES, WorkScenario

PROGRESS_FILE = HIRE_FRIEND_PROGRESS_FILE

HIRE_CD_POLL_SECONDS = 60      # 短 CD（<= 3 分钟）时的基础复测间隔（秒）
HIRE_CD_POLL_MIN_SECONDS = 15  # 临近结束时的最短复测间隔（秒）
HIRE_CD_POLL_MAX_SECONDS = 600 # 长 CD（小时级）时的复测上限（秒 = 10 分钟，兼顾省切换与防对方提前召回）
HIRE_CD_PROBE_SLEEP = 2.0      # 01:xx~04:xx 歧义区间原地复读间隔（秒），区分 HH:MM 与 MM:SS
HIRE_CD_PROBE_RETRY = 1.5      # 首次复读恰逢整分跳变（差 1）时的二次复核间隔（秒）
HIRE_CD_AMBIGUOUS_MAX_FIRST = 4  # 单次打工/被雇佣最长 4 小时，仅 1<=XX<=4 可能是 HH:MM
HIRE_CD_WAIT_SLICE = 120   # `hire_cd_policy: wait` 时单次原地睡眠上限（秒），醒来复读 CD（可能提前结束）
HIRE_PANEL_WAIT = 3.0   # 点 hire 后打工面板的加载等待（秒），等完再检测面板
HIRE_PANEL_ATTEMPTS = 3  # 点 hire 未进打工面板的重试次数
HIRE_PANEL_CHECKS = 3   # 每次等待后面板（选择框）出现的检测次数


def _format_cd(secs: int) -> str:
    """格式化剩余 CD 给日志与仪表盘展示：>=1 小时显示「X小时YY分」，否则显示「MM:SS」。"""
    if secs >= 3600:
        return f'{secs // 3600}小时{(secs % 3600) // 60:02d}分'
    return f'{secs // 60}:{secs % 60:02d}'


def _hire_cd_poll_seconds(secs: int) -> int:
    """按剩余 CD 动态计算复测间隔：短 CD 精准蹲点，长 CD 拉长至最多 10 分钟避免每分钟白跑。"""
    if secs <= 180:
        return max(HIRE_CD_POLL_MIN_SECONDS, min(HIRE_CD_POLL_SECONDS, secs + 2))
    return min(HIRE_CD_POLL_MAX_SECONDS, max(HIRE_CD_POLL_SECONDS, secs // 3))


class FriendHireScenario(FriendCareScenario):
    def __init__(self, dev=None):
        DeviceScenario.__init__(self, dev)  # 跳过 FriendCare/Visit 的字段与日志
        self.last_hire_at: datetime | None = None  # 上次调度触发时间（调度间隔用）
        hf = self.cfg.hire_friend
        log(f'好友雇佣: {"启用" if hf.enabled else "未启用"}，好友: {hf.friend_name or "未配置"}'
            f'，每天次数: {hf.times_per_day if hf.times_per_day else "不雇佣"}'
            f'，时间段: {hf.time_range}，调度间隔: {hf.interval_seconds}秒')

    # ---- 雇佣 CD ----

    def _read_hire_cd_pair(self, bounds) -> tuple[int, int] | None:
        """对 hire 控件区域做一次 OCR，解析 XX:YY 二元组；无倒计时返回 None。"""
        x1, y1, x2, y2 = bounds
        results = ocr_texts(self.screen()[y1:y2, x1:x2])
        log('雇佣按钮区域 OCR: '
            + (', '.join(f'{t!r}@({x},{y})' for t, x, y, _ in results) or '无'))
        for text, *_ in results:
            m = re.search(r'(\d{1,3}):(\d{2})', text.replace(' ', ''))
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if 0 <= b < 60:
                    return a, b
        return None

    def hire_cd_seconds(self, *, probe_unit: bool = True) -> int | None:
        """OCR hire 控件范围，解析雇佣剩余 CD 倒计时并返回剩余秒数；无倒计时返回 None。

        游戏在好友家 hire 按钮上同时用 `XX:YY` 表示两种精度：
          · 剩余 >= 1 小时：显示 `HH:MM`（每分钟减 1，且 1 <= XX <= 4）
          · 剩余 < 1 小时：显示 `MM:SS`（每秒减 1）
        单帧无法区分 `02:04` 是 2 小时 04 分还是 2 分 04 秒。当 `1 <= XX <= 4` 且
        `probe_unit=True` 时，原地间隔 2 秒再读一次看跳变速率：
          · 没动 → `HH:MM`；降 >= 2 → `MM:SS`；恰降 1 再等 1.5 秒复核一次，消除整分边界误判。
        """
        bounds = see_bounds(self.dev, 'hire')
        if not bounds:
            return None
        first = self._read_hire_cd_pair(bounds)
        if first is None:
            return None
        a1, b1 = first
        val1 = a1 * 60 + b1
        if not probe_unit or a1 == 0 or a1 > HIRE_CD_AMBIGUOUS_MAX_FIRST:
            return val1
        time.sleep(HIRE_CD_PROBE_SLEEP)
        second = self._read_hire_cd_pair(bounds)
        if second is None:
            return None
        a2, b2 = second
        val2 = a2 * 60 + b2
        drop = val1 - val2
        if drop == 0:
            log(f'雇佣 CD 复读未跳变（{a1:02d}:{b1:02d}），判定为小时:分钟格式（{a2}小时{b2:02d}分）')
            return val2 * 60
        if drop >= 2:
            return val2
        if drop == 1:
            time.sleep(HIRE_CD_PROBE_RETRY)
            third = self._read_hire_cd_pair(bounds)
            if third is None:
                return None
            a3, b3 = third
            val3 = a3 * 60 + b3
            if val3 == val2:
                log(f'雇佣 CD 二次复读未跳变（{a3:02d}:{b3:02d}），判定为小时:分钟格式（{a3}小时{b3:02d}分）')
                return val3 * 60
            return val3
        return val2

    def wait_hire_ready(self, policy: str = 'defer', prefer: str = '',
                        note: str = '') -> bool:
        """检查雇佣 CD，按 `work.hire_cd_policy` 决定 CD 没好时怎么办。

        policy：
          defer = 抛 TaskDeferred 延后复测（短 CD 精准蹲点、长 CD 最长 10 分钟复测，
                  不原地等，等待期间调度器去跑冒险/护理等其他任务）—— 返回 True 不会发生
          wait  = 原地等 CD 走完（最长可能占住调度器半小时，配置里写明了代价）
          panel = 放弃"去好友家雇他"，返回 False 让调用方改走打工面板路径

        返回 True = CD 就绪、可以点 hire；False = 按策略放弃（走面板）。
        没有 hire 按钮视为页面不对，抛异常走重试链路。
        """
        if not self.see('hire', source=self.dev.hierarchy()):
            raise RuntimeError('好友家未找到 hire 雇佣按钮')
        while True:
            secs = self.hire_cd_seconds()
            if secs is None:
                log('雇佣 CD 已就绪，可以雇佣')
                return True
            left = _format_cd(secs)
            if policy == 'panel':
                log(f'雇佣 CD 还剩 {left}，不空等：改走打工面板路径')
                return False
            if policy == 'wait':
                wait = min(max(1, secs + 2), HIRE_CD_WAIT_SLICE)
                log(f'雇佣 CD 还剩 {left}，按配置原地等待（本次等 {wait} 秒）')
                time.sleep(wait)
                continue
            poll = _hire_cd_poll_seconds(secs)
            until = datetime.now() + timedelta(seconds=poll)
            poll_desc = f'{poll // 60} 分钟' if poll >= 120 else f'{poll} 秒'
            raise TaskDeferred(until, f'雇佣剩余 CD {left}，{poll_desc}后复测',
                               prefer=prefer, note=note)

    # ---- 雇佣并打工 ----

    def _save_fail_shot(self, tag: str) -> None:
        """失败现场存图到 runs/<tag>_MMDD_HHMMSS.png（取证用，失败不抛）。

        加这个的起因：16:42 那次复现前，光看日志判断不了"点完 hire 页面到底停在
        哪儿"——是没点进去、弹了提示、还是面板加载慢。存一张图 + 记下点击后的 CD，
        一次复现就能定位。"""
        try:
            from src.u2dev import save_png
            path = os.path.join(os.path.dirname(PROGRESS_FILE),
                                f'{tag}_{datetime.now():%m%d_%H%M%S}.png')
            if save_png(path, self.screen()):
                log(f'雇佣好友: 失败现场已存图 {os.path.basename(path)}')
        except Exception as e:  # noqa: BLE001 - 取证失败不能影响主流程
            log(f'雇佣好友: 存现场图失败（{type(e).__name__}: {e}）')

    def _enter_work_panel(self) -> None:
        """点 hire 进打工面板：面板加载需要时间，点击后固定等 HIRE_PANEL_WAIT 秒
        再检测选择框是否出现；等待期间可能弹职业升级/获得新职业弹窗（挡住面板），
        先处理弹窗再检测；未出现重试点击，多次失败抛异常走重试链路。"""
        for attempt in range(1, HIRE_PANEL_ATTEMPTS + 1):
            hit = self.see('hire', source=self.dev.hierarchy())
            if hit:
                self.click(hit[0], hit[1])
            elif attempt == 1:
                raise RuntimeError('好友家未找到 hire 雇佣按钮')
            log(f'点击 hire，等待 {HIRE_PANEL_WAIT:.0f} 秒让打工面板加载')
            time.sleep(HIRE_PANEL_WAIT)
            for _check in range(HIRE_PANEL_CHECKS):
                # 职业升级/获得新职业弹窗会挡住打工面板：处理后继续检测
                if self.dismiss_career_popup():
                    time.sleep(CLICK_INTERVAL)
                    continue
                cur_src = self.dev.hierarchy()
                # 新版点 hire 直接落在「宠物职业小镇」地图；旧版落在打工面板（select_box_1）
                if (self.see('town_map', None, cur_src)
                        or self.see('work_start', None, cur_src)
                        or self.see('select_box_1', None, cur_src)):
                    return
                time.sleep(CLICK_INTERVAL)
            log(f'点击 hire 后未出现打工面板，重试 ({attempt}/{HIRE_PANEL_ATTEMPTS})')
        # 抛之前先取证：记下点击后的 CD + 存现场图。今天 14:50/15:28/16:13 三次都
        # 卡在"CD 走到 0、该进面板"这一步，而**失败后 CD 会被重置**（15:56 再看是
        # 14:26）——说明雇佣八成已经生效，只是面板没弹出来，却被判成"没进面板"
        # → 走重启恢复 → 白重启一次 + 白丢一次雇佣机会。CD 是不是 None 是分水岭：
        # 有倒计时 = 雇佣已生效（该去打工面板找活干，而不是重启）。
        cd_after = self.hire_cd_seconds(probe_unit=False)
        self._save_fail_shot('hire_fail')
        raise RuntimeError(f'多次点击 hire 仍未进入打工面板（点后 CD={cd_after}）')

    def _select_job(self) -> None:
        """按配置 work.duration 选工作（10分钟/45分钟/2小时 -> select_box_1/2/3）：
        归位选择框后点对应选择框，不做打工流程里的雇佣部分（不进 work_outworker 雇佣面板）。"""
        self.reset_select_boxes()
        box = DURATION_BOXES.get(self.cfg.work.duration, 'select_box_2')
        hit = self.see(box)
        if not hit:
            raise RuntimeError(f'未定位到工作选择框: {box}')
        time.sleep(CLICK_INTERVAL)
        self.click(hit[0], hit[1])

    def _hire_and_work(self) -> None:
        """点 hire 进打工面板 -> 确认/重选打工地点 -> 按 work.duration 选工作选择框 ->
        work_start 开工 ->
        等打工结束点 quit（不做打工流程里的雇佣部分，由调用方计数）。"""
        self._enter_work_panel()
        work = WorkScenario(self.dev)
        # 打工地点处理跟打工流程完全一致（select_place）：当前面板已是配置地点就直接用；
        # 不是则走重选分支——back 重置 -> OCR 找配置地点 -> 点击进入，仍不行回主页面
        # 重新进小镇再选（此时 hire 已生效/CD 已起，重选的是自己干活的打工面板）
        work.select_place()
        if self._screen_has_fatigue():
            # 游戏疲劳提示：只记录，不据此拦停——是否停止由调度层按合计时长
            # 分层判定（第一层 8~12h 仍可继续，第二层 >=12h 才禁止）
            mark_fatigue('hire_friend')
            log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                '是否停止由调度层按合计时长分层判定）')
        work.select_job(open_employ=False)
        # work_start 没出现时，先处理体力/清洁不足或"去照顾一下"弹窗
        if not work._has_work_start():
            work.handle_low_stat_dialog()
            work._recover_work_start()
        # work_start 仍未出现（面板没加载出来/被关闭等）：重选一次，
        # 避免白等后直接重启设备；仍失败才交给上层重启恢复（同 work.py 的兜底）
        if not work._has_work_start():
            log('未回到工作面板，重新选一次委托')
            work.select_job(open_employ=False)
        work._start_work()
        log('已开始雇佣打工，等待结束...')
        if self.defer_wait:
            # 延时收尾：登记 pending（到点由调度器 finish_pending 收尾，计雇佣+打工
            # 各一次）后回主页面，本轮直接结束
            self.defer_busy_end('work_in', 'work_end', self._count_hire_and_work,
                                '雇佣打工', encourage=True)
            self.ensure_main_page()
            return
        work.wait_work_end()

    def _count_hire_and_work(self) -> None:
        """延时收尾的计数（pending 收尾时由 finish_pending 调用）。

        **「雇佣好友」已并入打工**：只计一次打工（不再有独立的雇佣次数），
        并把这 45 分钟记到"今天雇的是谁"的配额账上（每人每天 4 小时上限）。
        """
        self._count_work()
        self._record_hire_usage()

    def _record_hire_usage(self) -> None:
        """把这次雇佣记进当天配额（键 = 配置的目标名，见 src/hire_quota.py）。"""
        name = str(getattr(self.cfg.work, 'hire_name', '') or '').strip()
        limit = float(getattr(self.cfg.work, 'hire_daily_hours', 4) or 0)
        if not name or limit <= 0:
            return
        total = add_hire(name, duration_minutes(str(self.cfg.work.duration)), log)
        if total >= limit * 60:
            log(f'{name} 今天已被雇到 {total} 分钟（上限 {limit:g} 小时），'
                f'接下来不再雇他，改走面板挑别人')

    @staticmethod
    def _count_work() -> None:
        """雇佣打工同时计入一次打工（runs/work_progress.json，并累计打工时长）。"""
        today, done, history = load_progress(WORK_PROGRESS_FILE)
        done += 1
        save_progress(WORK_PROGRESS_FILE, today, done, history)
        record_work_finish()
        log(f'计入打工次数: 今天已打工 {done} 次')

    # ---- 入口 ----

    def run(self, max_times: int | None = None, max_rounds: int = 0) -> bool:
        """回主页面 -> 进目标好友家 -> 等雇佣 CD -> 雇佣打工一轮 -> 计数，
        直到当天次数满或跑完 max_rounds 轮，结束回主页面。

        max_times: 当天雇佣次数上限，0 表示不限；None 表示用配置值。
        返回本次调用是否完成了至少一次雇佣。
        """
        hf = self.cfg.hire_friend
        if not hf.enabled:
            log('好友雇佣未启用，跳过')
            return False
        names = [s.strip() for s in re.split(r'[，,、;；]', hf.friend_name or '') if s.strip()]
        if not names:
            log('未配置雇佣好友名称，跳过好友雇佣')
            return False
        if len(names) > 1:
            log(f'雇佣好友列表: {" / ".join(names)}（按序取第一个能找到的）')
        if max_times is None:
            max_times = hf.times_per_day
        today, done, history = load_progress(PROGRESS_FILE)
        log_history(history, today)
        if max_times and done >= max_times:
            log(f'今天已雇佣好友满 {max_times} 次，无需再雇佣')
            return False
        start_done = done
        # 雇佣前先出门检查宠物是否正在打工/学习/冒险/被雇佣中：命中则 OCR 剩余时间，
        # 延后到活动结束（非阻塞，由调度层到点再调度），不阻塞等待
        self.ensure_main_page()
        busy = self.detect_busy_remaining()
        if busy is not None:
            kind, secs = busy
            until = datetime.now() + timedelta(seconds=secs)
            names = {'school': '学习', 'work': '打工', 'adventure': '冒险', 'employed': '被雇佣'}
            raise TaskDeferred(
                until, f'宠物正在{names[kind]}（剩余约 {secs // 60} 分钟），'
                f'雇佣好友延后到 {until:%H:%M:%S}')
        self.ensure_main_page()  # 出门检测后回到主页面再走好友导航
        round_no = 0
        while True:
            round_no += 1
            log(f'===== 雇佣好友第 {round_no} 轮 =====')
            self.ensure_main_page()
            last_err = None
            for cand in names:
                try:
                    self.goto_friend_home(cand)
                    break
                except RuntimeError as e:
                    if '未找到' not in str(e):
                        raise
                    last_err = e
                    log(f'雇佣好友: 好友轮播里没有 {cand}，试下一个')
            else:
                raise last_err or RuntimeError('雇佣好友: 列表里的好友都不在轮播里')
            self.wait_hire_ready()
            # 游戏疲劳提示不再在此拦停（场景层只记录，是否停止由调度层按合计时长
            # 分层判定：第一层 8~12h 仍可继续，第二层 >=12h 才禁止），故不再捕获异常
            self._hire_and_work()
            if self.defer_wait:
                # 延时收尾模式：计数在 pending 收尾时统一进行（_count_hire_and_work），
                # 本地 done 不再自增，本轮直接结束
                return True
            # 打工结束（点完 quit）后才计数：雇佣好友次数 + 打工次数各一次
            done += 1
            save_progress(PROGRESS_FILE, today, done, history)
            log(f'已完成 {done} 次雇佣好友' + (f' / 目标 {max_times} 次' if max_times else ''))
            self._count_work()
            if max_times and done >= max_times:
                log('达到当天雇佣好友次数，结束')
                return True
            if max_rounds and round_no >= max_rounds:
                log(f'已跑完 {max_rounds} 轮，返回')
                return done > start_done
            log('本轮结束，回主页面重新开始')


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser(description='好友雇佣场景')
    ap.add_argument('--times', type=int, default=None,
                    help='当天雇佣好友次数上限，0 为不限；不指定则读 config.yaml 的 hire_friend.times_per_day')
    args = ap.parse_args()

    try:
        FriendHireScenario().run(max_times=args.times)
    except KeyboardInterrupt:
        log('手动停止')
