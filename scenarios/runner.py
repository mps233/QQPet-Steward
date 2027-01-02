"""统一执行器：按主页金币数量调度学习 / 打工。

调度引擎（config.yaml 的 runner.engine）：
- task_queue（默认）：任务队列调度（TaskQueueRunner），执行顺序由 tasks.order
  配置（> 分隔，越靠前越优先，不在 order 里的任务不调度），每个任务有独立的
  enabled / trigger（interval 间隔 / daily 每日时间点）/ enabled_time_range /
  success_interval / failure_interval 调度设置（config.yaml 的 tasks 段）；
  冒险/学习/打工/雇佣好友互斥，作为主任务组按 tasks.main_order（默认
  学习>雇佣好友>冒险>打工）统一调度，且非阻塞等待：进行中 OCR 剩余时间后
  先调度其他任务，到点再收尾计数
- legacy：老主循环调度（Runner.run），顺序写死：护理检查 -> 冒险 -> 踩踩 -> PK
  -> 好友雇佣 -> 好友护理 -> 学习/打工

调度逻辑（两种引擎共通）：
- 所有任务开始之前：检查一次体力/清洁（主页展开状态面板 OCR），
  低于 care 阈值则喂食/洗澡到达标
- 冒险优先：当天到达 adventure.start_time 且冒险次数未满（adventure.times_per_day）
  -> 优先处理冒险，每次冒险后回主页面重新判断；当天次数用完后等第二天该时间再冒险
- 学习工作时长规则：学习按学园（初级10/中级20/高级30/进修45 分钟）、
  打工按所选时长（10分钟/45分钟/2小时）结算累计，累计 >= daily_hour_limit（小时）
  后今天不再学习只打工，第二天自动清零；合计 >= work_stop_hours（默认 12）后
  今天连打工也停（游戏效率档：合计 >8h 收益 25%、>12h 10%，默认避开 10% 档；0=不限）
- 每轮先在主页面 OCR 金币数量（顶部状态栏最右侧数值）
- 金币 >= schedule.coin_threshold -> 优先学习
- 金币 < 阈值 -> 先打工（每次打工一轮后重新判断），赚够了自然切换去学习
- 金币识别失败 -> 默认先打工
- 首选场景当天已达上限 -> 换另一个；都达上限则结束
- 踩踩/PK：到达各自 start_time 且当天次数未满时，在主页面处理；
  PK 每轮最多 16 局（超出下一轮接着跑），开始前检查体力/清洁
  （每局各耗 5，不足则喂食/洗澡到 90）
- 好友护理：friend_care.enabled 开启且配置了好友名称时，在 friend_care.time_range
  时间段内按 friend_care.interval_seconds 间隔调度：每次访问该好友家按
  friend_care.method 护理一次（单次巡检，不再场景内切换好友刷新状态）后回主页面
  （scenarios/friend_care.py）
- 福袋：gift_bag.enabled 开启时在 gift_bag.time_range 内按 gift_bag.interval_seconds
  间隔调度：遍历好友列表领取系绳的福袋（敞口/无袋跳过；非好友弹加好友提示不领），
  一轮结束回主页面（scenarios/gift_bag.py）
- 好友雇佣：hire_friend.enabled 开启且配置了好友名称时，在 hire_friend.time_range
  时间段内按 hire_friend.interval_seconds 间隔调度且当天次数未满
  （hire_friend.times_per_day）时访问该好友家，OCR hire 按钮上的
  雇佣剩余 CD，有 CD 抛 TaskDeferred 延后 60 秒复测（不原地等待），
  没有 CD 点 hire 进打工面板（固定等 3 秒加载，重试点击），
  按打工流程 select_place 确认/重选打工地点后按 work.duration 选工作选择框
  （10分钟/45分钟/2小时 -> select_box_1/2/3）点 work_start
  打工一轮；打工结束后计数（雇佣好友 + 打工各一次）（scenarios/hire_friend.py）
- 异常分级重试：场景执行抛异常 -> 先回主页面重进场景重试一次（页面状态
  错乱多半能自愈，不必重启）-> 仍失败才 adb reboot 重启设备 -> 启动 QQ ->
  点 Q宠-* 入口回宠物页面（src/recover.py）-> 最后再试一次；
  连续恢复 RECOVERY_LIMIT 次仍失败则放弃恢复
- 多次重试仍失败按任务类型分流：
  学习/打工是主任务 -> 发告警通知（src/notify.py：飞书群机器人 / Telegram Bot /
  桌面通知 / OnePush，在仪表盘设置页「通知」组配置；附当前手机屏幕截图）后退出调度器，
  不静默挂起空跑——设备/游戏状态异常需要人工介入；
  冒险/踩踩/PK/好友护理/好友雇佣 是支线任务 -> 重新排期延后 SIDE_TASK_RETRY_DELAY 秒重试
  （参考 qq-farm-copilot 的 failure_interval 队列机制），先执行其他任务；
  主任务当天结束后若还有延后重试的支线任务，调度器睡到重试点继续，不提前退出

模拟器（Root 模拟器）：python scenarios/runner.py --emulator [--emulator-device 127.0.0.1:7555]
  （QQ 搜索卡片空入口打不开宠物主页，opener 一次性初始化 SDK 后 root am start 直开）

运行：python scenarios/runner.py                     （调度循环，Ctrl+C 停止）
单测：python scenarios/runner.py --test coins         （只测主页金币识别）
      python scenarios/runner.py --test recover       （只测异常恢复链路：reboot -> 重进宠物页）
      python scenarios/runner.py --test opener        （模拟器：直接用 opener 打开宠物主页）
      python scenarios/runner.py --test work.select_place   （只跑某个阶段方法）
      python scenarios/runner.py --test school.select_course
"""

import atexit
import os
import sys
import time
import traceback
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.adb.device import Device
from src.career_watch import (check_career_tree, load_unlock_data,
                              save_unlock_data, TARGETS_DEFAULT, touch_last_check)
from src.coins import read_coins
from src.config import (
    MAIN_TASK_KEYS,
    PROJECT_ROOT,
    TASK_KEYS,
    TaskItemConfig,
    find_adb,
    is_emulator_build,
    load_config,
)
from src.fatigue import fatigue_today
from src.notify import notify_error, send, send_alert, remember_config
from src.pacing import QuietHoursTracker, pick_interval
from src import notification_outbox
from src import daily_summary
from src import instance
from src import opener
from src.opener import open_pet_page
from src.ocr import get_engine
from src.progress import (
    ADVENTURE_PROGRESS_FILE,
    HIRE_FRIEND_PROGRESS_FILE,
    PK_PROGRESS_FILE,
    VISIT_PROGRESS_FILE,
    course_kind,
    count_cross,
    exp_daily_done,
    load_durations,
    load_progress,
    log,
)
from src.queue_status import mark_starting, mark_stopped, save_queue_status
from src.recover import launch_emulator_if_offline, reenter_pet
from src.scenario import AccountRestricted, StatBlocked, TaskDeferred
from src.status_cache import update_status
from src.u2dev import U2Device
from PIL import Image
from scenarios.adventure import AdventureScenario
from scenarios.care import CareScenario
from scenarios.daily_gift import DailyGiftScenario
from scenarios.employed import EmployedScenario
from scenarios.friend_care import FriendCareScenario, in_time_range, parse_time_range
from scenarios.gift_bag import GiftBagScenario
from scenarios.hire_friend import FriendHireScenario
from scenarios.newyear_event import NewYearEventScenario
from scenarios.pk import PKDeferred, PKScenario
from scenarios.school import ATTRIBUTE_CHOICES, SchoolScenario
from scenarios.touch import TouchScenario
from scenarios.visit import VisitScenario
from scenarios.work import DURATION_BOXES, WorkScenario

# 连续异常恢复（adb reboot）次数上限，超过认为设备/环境有硬故障，放弃
RECOVERY_LIMIT = 3
# 距上次恢复超过该时长后计数重置：只拦"短时间内连续恢复"的死循环，
# 支线任务长期失败（每 SIDE_TASK_RETRY_DELAY 重试一轮）不应永久锁死恢复能力
RECOVERY_RESET_AFTER = 3600
# 支线任务（冒险/踩踩/PK/好友护理/好友雇佣）多次重试仍失败后的延后重试间隔（秒）：
# 参考 qq-farm-copilot 的 failure_interval 队列机制——失败任务重新排期，
# 调度器先执行其他任务，到点后 due() 自动放行重试
SIDE_TASK_RETRY_DELAY = 1800

# 游戏机制：学习+打工合计时长的收益效率档（用户确认：>8 小时效率 25%、>12 小时 10%）
# (秒门槛, 效率百分比)，按门槛从高到低匹配。门槛可用配置覆盖（schedule.efficiency_tier*_hours）
DEFAULT_EFFICIENCY_TIERS = ((12 * 3600, 10), (8 * 3600, 25))


def efficiency_tiers(tier1_hours: int, tier2_hours: int):
    """按配置的门槛小时数生成效率档（高门槛在前，便于顺序匹配）。

    tier1=8h→25%、tier2=12h→10%；门槛 <=0 表示该档禁用（不参与判定）。"""
    tiers = []
    if tier2_hours > 0:
        tiers.append((tier2_hours * 3600, 10))
    if tier1_hours > 0:
        tiers.append((tier1_hours * 3600, 25))
    return tuple(tiers)


def daily_efficiency_pct(study_s: int, work_s: int,
                         tiers=DEFAULT_EFFICIENCY_TIERS) -> int:
    """按学习+打工合计时长取当前收益效率（100 / 25 / 10）。"""
    total = study_s + work_s
    for threshold_s, pct in tiers:
        if total >= threshold_s:
            return pct
    return 100


class ScenarioFailed(Exception):
    """支线任务多次重试仍失败（内部信号：调用方捕获后重新排期，不退出调度器）。"""


def parse_hhmm(value, field: str):
    """解析 HH:MM 时间配置（YAML 1.1 会把不带引号的 9:00 解析成分钟数 540）。"""
    if isinstance(value, int):
        value = f'{value // 60:02d}:{value % 60:02d}'
    try:
        return datetime.strptime(value, '%H:%M').time()
    except ValueError:
        raise ValueError(f'config.yaml 中 {field} 格式无效: {value!r}，应为 HH:MM') from None


class Runner:
    def __init__(self, use_opener: bool = False, opener_serial: str | None = None,
                 skip_opener: bool = False):
        '''use_opener: 模拟器模式，用 src/opener.py（一次性 SDK 初始化 + am start 直开）打开宠物主页；
        opener_serial: 模拟器 ADB 地址（如 127.0.0.1:7555），默认用 config 的 adb.device_serial；
        skip_opener: 宠物主页已打开（如 GUI 手动重启刚恢复完），启动时跳过 opener 打开。'''
        self.use_opener = use_opener
        self.opener_serial = opener_serial
        self.skip_opener = skip_opener
        if use_opener:
            log('模拟器模式已开启，启动时用 opener 打开宠物主页' if not skip_opener
                else '模拟器模式已开启，宠物主页已就绪，启动跳过 opener 打开')
        else:
            log('未开启模拟器模式（源码运行需加 --emulator；打包的模拟器版默认开启）')
        # 启动时就加载 OCR 引擎（模型加载要几秒，避免第一轮调度才卡）
        log('加载 OCR 引擎...')
        get_engine()
        log('OCR 引擎就绪')
        # 共享一个 u2 连接，避免每个场景重复连接和打印
        cfg = load_config()
        self._last_cfg = cfg  # 最近一次加载的配置（任务队列调度读 tasks 段用）
        # 预热通知配置缓存：此刻配置是好的，把渠道配置记下来，之后若 config.yaml
        # 被改坏（notify_error 最典型的使用场景），错误通知仍能依靠这份缓存发出去
        # ——否则会死锁：配置坏了要通知，读渠道又需要先读配置（实测踩坑）。
        try:
            from src.notify import prime_config as _prime_notify
            _prime_notify()
        except Exception as e:
            log(f'通知配置预热失败（不影响运行）: {e}')
        serial = opener_serial or cfg.adb.device_serial
        if use_opener and serial:
            adb_dev = Device(find_adb(cfg.adb.path), serial)
            if ':' in serial:
                # 模拟器（MuMu/雷电等 127.0.0.1:port）可能还没进 adb devices，先 connect 一次
                try:
                    adb_dev.connect_remote(serial)
                except Exception as e:
                    log(f'adb connect {serial} 失败: {e}')
            try:
                if serial not in adb_dev.online_devices():
                    # 目标设备不在线：自动探测并启动所属模拟器实例（只启动，不重启）
                    launch_emulator_if_offline(adb_dev, cfg.emulator)
            except Exception as e:
                log(f'检查/启动模拟器失败: {e}')
        dev = U2Device(find_adb(cfg.adb.path), serial)
        self.school = SchoolScenario(dev)
        self.work = WorkScenario(dev)
        self.adventure = AdventureScenario(dev)
        self.care = CareScenario(dev)
        self.daily_gift = DailyGiftScenario(dev)
        self.newyear_event = NewYearEventScenario(dev)
        self.visit = VisitScenario(dev)
        self.touch = TouchScenario(dev)
        self.pk = PKScenario(dev)
        self.friend_care = FriendCareScenario(dev)
        self.gift_bag = GiftBagScenario(dev)
        self.hire_friend = FriendHireScenario(dev)
        self.employed = EmployedScenario(dev)
        # 把"回主页面护理一次"回调注入给所有场景（基类 DeviceScenario.care_once 用）。
        # 目的是断开 src ↔ scenarios 的 import 环：护理实现在 scenarios/care.py，
        # 而 care.py 顶层 import src.scenario，基类里直接 import 会形成环
        # （见 docs/review/06-后端架构拆分.md A 节）。
        # 用**共享实例**而不是每次新建：护理有节流（CareScenario.last_care_at），
        # 每次新建会丢掉节流状态。
        self._care_for_scenario = CareScenario(dev)
        _care_fn = self._care_for_scenario.check_and_care
        for _scen in (self.school, self.work, self.adventure, self.care,
                      self.visit, self.touch, self.pk, self.friend_care, self.gift_bag,
                      self.daily_gift, self.newyear_event, self.hire_friend, self.employed):
            _scen.care_fn = _care_fn
        self.recoveries = 0  # 连续异常恢复次数（成功跑完一轮清零；距上次超过 RECOVERY_RESET_AFTER 也清零）
        self.last_recovery_at = 0.0  # 上次发起恢复的 monotonic 时间
        self.retry_after: dict[str, datetime] = {}  # 支线任务名 -> 失败后的下次可执行时间
        self._quiet_tracker = QuietHoursTracker()
        self._quiet_logged: tuple[datetime, datetime] | None = None
        # 主任务（学习/打工）主动延后的时间点（如"等好友空闲再雇佣"读到好友忙碌
        # 剩余时间）：legacy 主循环到点前不再进小镇空跑，与支线 retry_after 分开
        self.work_deferred_until: datetime | None = None
        self.visit_dead = False  # 踩踩今天不再可用（执行失败）
        self.pk_dead = False     # PK 今天不再可用（执行失败）
        self.friend_care_dead = False  # 好友护理今天不再可用（执行失败）
        self.hire_friend_dead = False  # 好友雇佣今天不再可用（执行失败）
        self._fc_bad_range_logged = False  # 时间段格式错误只记一次日志（due() 每轮都调）
        self._gb_bad_range_logged = False  # 福袋时间段格式错误只记一次日志（同上）
        self._hf_bad_time_logged = False   # 雇佣好友时间格式错误只记一次日志（同上）
        self._ec_bad_range_logged = False  # 被雇佣时间段格式错误只记一次日志（同上）
        self._work_over_logged_on = None   # “打工停止时长已达”日志每天只记一次的日期标记
        self._study_quota_logged_on = None  # “今日学习配额已满”日志每天只记一次的日期标记
        self._work_quota_logged_on = None   # “今日打工配额已满”日志每天只记一次的日期标记
        self._fatigue_logged_on = None     # “游戏疲劳提示转冒险”日志每天只记一次的日期标记
        self._idle_logged_at = None        # “主任务组已结束，留守轮询”日志限频（10 分钟）
        self._durations_logged = (None, datetime.now())  # 今日时长日志去重/限频（值变化或 10 分钟）
        self._employed_last_check = None   # 上次被雇佣检查时间（interval_seconds 起算点）
        sched = self.school.cfg.schedule
        self.threshold = sched.coin_threshold
        self.daily_hour_limit = sched.daily_hour_limit
        self.work_stop_hours = sched.work_stop_hours  # 学习+打工合计达该时长后今天不再打工
        # 今日学习/打工配额（小时，0=今天不做该项）：当天想怎么花掉共享总预算
        self.study_quota_hours = sched.study_quota_hours
        self.work_quota_hours = sched.work_quota_hours
        # 效率档门槛（小时）→ 预生成 (秒门槛, 效率%) 供日志/界面展示
        self._eff_tiers = efficiency_tiers(sched.efficiency_tier1_hours,
                                           sched.efficiency_tier2_hours)
        # 疲劳分层的两道门槛（小时）：游戏 8h/12h 的提示文案相同、区分不了层，
        # 故用工具自己的时长账本分层（见 _fatigue_skip）
        self.eff_tier1_hours = sched.efficiency_tier1_hours   # 第一层：效率 25%，仍可继续
        self.eff_tier2_hours = sched.efficiency_tier2_hours   # 第二层：效率 10%，完全禁止
        # 旧版点数系数：仅首次运行把老进度次数换算成时长用（不再参与调度）
        self.school_factor = sched.school_factor
        self.work_factor = sched.work_factor
        adv = self.school.cfg.adventure
        self.adventure_times = adv.times_per_day
        start_time = adv.start_time
        if isinstance(start_time, int):
            # YAML 1.1 会把不带引号的 9:00 解析成分钟数 540，转回 HH:MM
            start_time = f'{start_time // 60:02d}:{start_time % 60:02d}'
        try:
            self.adventure_start = datetime.strptime(start_time, '%H:%M').time()
        except ValueError:
            raise ValueError(
                f'config.yaml 中 adventure.start_time 格式无效: {adv.start_time!r}，应为 HH:MM')
        log(f'金币阈值: {self.threshold}，'
            f'今日配额: 学习 {self.study_quota_hours} 小时'
            f'{"（不学习）" if self.study_quota_hours <= 0 else ""}'
            f' / 打工 {self.work_quota_hours} 小时'
            f'{"（不打工）" if self.work_quota_hours <= 0 else ""}'
            f'（两者共享同一份合计预算），'
            f'停止点: 学习 {self.daily_hour_limit if self.daily_hour_limit else "不限"} 小时'
            f'（学习+打工合计，0=不限）、'
            f'打工 {self.work_stop_hours if self.work_stop_hours else "不限"} 小时，'
            f'效率档: 合计 {sched.efficiency_tier1_hours}h→25%、'
            f'{sched.efficiency_tier2_hours}h→10%（两档均为疲劳层：第一层仍可继续，'
            f'第二层完全禁止学习/打工），'
            f'冒险: 每天 {self.adventure_times} 次 @ {start_time}')
        visit = self.school.cfg.visit
        self.visit_times = visit.times_per_day
        self.visit_start = parse_hhmm(visit.start_time, 'visit.start_time')
        pk = self.school.cfg.pk
        self.pk_times = pk.times_per_day
        self.pk_start = parse_hhmm(pk.start_time, 'pk.start_time')
        log(f'踩踩: 每天 {self.visit_times} 次 @ {self.visit_start.strftime("%H:%M")}'
            f'，PK: 每天 {self.pk_times} 次 @ {self.pk_start.strftime("%H:%M")}')

    def _deferred(self, name: str) -> bool:
        """支线任务是否处于失败延后期（未到重新排期时间）。"""
        return datetime.now() < self.retry_after.get(name, datetime.min)

    def adventure_due(self) -> bool:
        """是否该冒险了：已到调度时间、当天次数未满且不在失败延后期。"""
        if not self.adventure_times or self._deferred('冒险'):
            return False
        _, done, _ = load_progress(ADVENTURE_PROGRESS_FILE, quiet=True)
        if done >= self.adventure_times:
            return False
        return datetime.now().time() >= self.adventure_start

    def visit_due(self) -> bool:
        """是否该踩踩了：已到调度时间、当天次数未满且不在失败延后期；
        或踩满但经验日常未完成（需继续遍历好友做经验照顾）。"""
        if not self.visit_times or self._deferred('踩踩'):
            return False
        _, done, _ = load_progress(VISIT_PROGRESS_FILE, quiet=True)
        if done >= self.visit_times and exp_daily_done():
            return False
        return datetime.now().time() >= self.visit_start

    def pk_due(self) -> bool:
        """是否该 PK 了：已到调度时间、当天次数未满且不在失败延后期。"""
        if not self.pk_times or self._deferred('PK'):
            return False
        _, done, _ = load_progress(PK_PROGRESS_FILE, quiet=True)
        if done >= self.pk_times:
            return False
        return datetime.now().time() >= self.pk_start

    def _care_next_at(self) -> datetime | None:
        """护理下一次巡检时间点（优先读随机抽好的 next_care_at，兼容旧字段 last_care_at + interval）。"""
        nxt = getattr(self.care, 'next_care_at', None)
        if nxt is not None:
            return nxt
        last = getattr(self.care, 'last_care_at', None)
        if last is None:
            return None
        interval = max(1, int(getattr(self.care.cfg.care, 'interval_seconds', 60) or 60))
        return last + timedelta(seconds=interval)

    def _schedule_next_care(self, now: datetime) -> None:
        """护理结束后登记下一次巡检时间（支持 interval_seconds ~ interval_max_seconds 随机取）。"""
        ccfg = self.care.cfg.care
        lo = max(1, int(getattr(ccfg, 'interval_seconds', 60) or 60))
        hi = max(0, int(getattr(ccfg, 'interval_max_seconds', 0) or 0))
        secs = pick_interval(lo, hi)
        self.care.last_care_at = now
        self.care.next_care_at = now + timedelta(seconds=secs)
        if hi > lo:
            log(f'护理: 下次巡检随机间隔 {secs} 秒（范围 {lo}~{hi} 秒，约 {self.care.next_care_at:%H:%M:%S}）')

    def _run_care_once(self) -> None:
        """执行一次护理检查 + 补刷金币 + 顺路好友护理。"""
        self.care.check_and_care()
        self._schedule_next_care(datetime.now())
        self._refresh_coins()
        self._friend_care_round()

    def care_due(self) -> bool:
        """是否该做护理检查了：开启 only_before_main 时不做空闲巡检；否则按 interval（含随机上限）判定。"""
        if getattr(self.care.cfg.care, 'only_before_main', False):
            return False
        nxt = self._care_next_at()
        return nxt is None or datetime.now() >= nxt

    def friend_care_due(self) -> bool:
        """是否该好友护理了：已启用、配置了好友名称、当前时间在时间段内、
        距上次巡检已过 friend_care.interval_seconds 且不在失败延后期。"""
        fc = self.friend_care.cfg.friend_care
        if not fc.enabled or not fc.friend_name.strip() or self._deferred('好友护理'):
            return False
        last = getattr(self.friend_care, 'last_care_at', None)
        interval = max(0, int(getattr(fc, 'interval_seconds', 1800) or 0))
        if last is not None and datetime.now() < last + timedelta(seconds=interval):
            return False
        try:
            start, end = parse_time_range(fc.time_range)
        except ValueError as e:
            if not self._fc_bad_range_logged:
                log(f'{e}，好友护理不调度')
                self._fc_bad_range_logged = True
            return False
        self._fc_bad_range_logged = False
        return in_time_range(datetime.now().time(), start, end)

    def _friend_care_round(self) -> None:
        """好友护理（**已并入护理任务**）：到点就顺路去好友家护理一次。

        - 开关 / 时间段 / 间隔 / 好友名全都还是 `friend_care` 段里那一套
          （由 `friend_care_due()` 判定），所以"单独开关"照旧生效 —— 没开或没到点
          就什么都不做；
        - **失败不拖垮护理**：它原来是独立支线（失败走任务级退避 + 恢复链路），
          并入后这里只记日志，并把 `last_care_at` 推到此刻（等效按
          friend_care.interval_seconds 退避一次）——好友家卡顿很常见，不该让
          "自己的护理"跟着失败。
        """
        if not self.friend_care_due():
            return
        try:
            self.friend_care.run(max_rounds=1)
        except Exception as e:  # noqa: BLE001 - 好友护理失败只记日志
            log(f'好友护理失败（已并入护理，本次护理不受影响）: {e}')
            self.friend_care.last_care_at = datetime.now()

    def _gift_bag_next_at(self) -> datetime | None:
        """福袋下一次扫描时间点（优先读随机抽好的 next_sweep_at，兼容 last_sweep_at + interval）。"""
        nxt = getattr(self.gift_bag, 'next_sweep_at', None)
        if nxt is not None:
            return nxt
        last = getattr(self.gift_bag, 'last_sweep_at', None)
        if last is None:
            return None
        interval = max(0, int(getattr(self.gift_bag.cfg.gift_bag, 'interval_seconds', 1800) or 0))
        return last + timedelta(seconds=interval)

    def _schedule_next_gift_bag(self, now: datetime) -> None:
        """福袋扫描结束后登记下一次扫描时间（支持 interval_seconds ~ interval_max_seconds 随机取）。"""
        gb = self.gift_bag.cfg.gift_bag
        lo = max(0, int(getattr(gb, 'interval_seconds', 1800) or 0))
        hi = max(0, int(getattr(gb, 'interval_max_seconds', 0) or 0))
        secs = pick_interval(lo, hi)
        self.gift_bag.last_sweep_at = now
        self.gift_bag.next_sweep_at = now + timedelta(seconds=secs)
        if hi > lo:
            log(f'福袋: 下次扫描随机间隔 {secs} 秒（范围 {lo}~{hi} 秒，约 {self.gift_bag.next_sweep_at:%H:%M:%S}）')

    def gift_bag_due(self) -> bool:
        """是否该扫福袋了：已启用、当前时间在时间段内、距上次扫描已过
        gift_bag.interval_seconds（含随机上限）且不在失败延后期。"""
        gb = self.gift_bag.cfg.gift_bag
        if not gb.enabled or self._deferred('福袋'):
            return False
        nxt = self._gift_bag_next_at()
        if nxt is not None and datetime.now() < nxt:
            return False
        try:
            start, end = parse_time_range(gb.time_range)
        except ValueError as e:
            if not self._gb_bad_range_logged:
                log(f'{e}，福袋不调度')
                self._gb_bad_range_logged = True
            return False
        self._gb_bad_range_logged = False
        return in_time_range(datetime.now().time(), start, end)

    def newyear_event_due(self) -> bool:
        """是否该巡检「好事发生」活动页：已启用、距上次巡检已过 interval_seconds 且不在失败延后期。"""
        ny_scen = getattr(self, 'newyear_event', None)
        ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
        if ny_scen is None or ev is None or not ev.enabled or self._deferred('好事发生'):
            return False
        last = getattr(ny_scen, 'last_run_at', None)
        if last is not None:
            iv = max(0, int(getattr(ev, 'interval_seconds', 1800) or 0))
            if (datetime.now() - last).total_seconds() < iv:
                return False
        return True

    def _hire_merged_into_work(self) -> bool:
        """「雇佣好友」是否已并入打工（配了 `work.hire_name` 就是并入状态）。

        并入后 work 每轮会顺路去好友家雇人（scenarios/work.py 的 `_work_via_friend_hire`），
        legacy 主循环里那段老「雇佣好友」必须让位——否则同一个好友一天被雇两遍
        （配额账也只会记到一份上）。task_queue 引擎不用管：`hire_friend` 已不在 TASK_KEYS 里。
        """
        return bool(str(getattr(self.work, 'hire_name', '') or '').strip())

    def hire_friend_due(self) -> bool:
        """是否该雇佣好友了：已启用、配置了好友名称、当前在雇佣时间段内、
        距上次执行已过 hire_friend.interval_seconds、当天次数未满且不在失败延后期。
        纯查询无副作用：last_hire_at 由执行处记录——本方法每轮会被主任务组内
        多个任务的扫描重复调用（_main_choice），在判定里记时间会把雇佣卡死。"""
        hf = self.hire_friend.cfg.hire_friend
        if (not hf.enabled or not hf.times_per_day or not hf.friend_name.strip()
                or self._deferred('雇佣好友')):
            return False
        _, done, _ = load_progress(HIRE_FRIEND_PROGRESS_FILE, quiet=True)
        if done >= hf.times_per_day:
            return False
        last = getattr(self.hire_friend, 'last_hire_at', None)
        interval = max(1, int(getattr(hf, 'interval_seconds', 5) or 5))
        if last is not None and datetime.now() < last + timedelta(seconds=interval):
            return False
        try:
            start, end = parse_time_range(hf.time_range, 'hire_friend.time_range')
        except ValueError as e:
            if not self._hf_bad_time_logged:
                log(f'{e}，好友雇佣不调度')
                self._hf_bad_time_logged = True
            return False
        self._hf_bad_time_logged = False
        if not in_time_range(datetime.now().time(), start, end):
            return False
        return True

    def employed_due(self) -> bool:
        """是否该被雇佣检查了：已启用、当前在被雇佣时间段内、
        距上次检查已过 employed.interval_seconds 且不在失败延后期。"""
        ec = self.school.cfg.employed
        if not ec.enabled or self._deferred('被雇佣'):
            return False
        last = self._employed_last_check
        interval = max(1, int(getattr(ec, 'interval_seconds', 60) or 60))
        if last is not None and datetime.now() < last + timedelta(seconds=interval):
            return False
        try:
            start, end = parse_time_range(ec.time_range, 'employed.time_range')
        except ValueError as e:
            if not self._ec_bad_range_logged:
                log(f'{e}，被雇佣检查不调度')
                self._ec_bad_range_logged = True
            return False
        self._ec_bad_range_logged = False
        return in_time_range(datetime.now().time(), start, end)

    def employed_window_active(self) -> bool:
        """被雇佣时间段是否生效中（开关打开且当前在时间段内）：
        生效期间主任务（冒险/学习/打工/雇佣好友）不触发。"""
        ec = self.school.cfg.employed
        if not ec.enabled:
            return False
        try:
            start, end = parse_time_range(ec.time_range, 'employed.time_range')
        except ValueError:
            return False
        return in_time_range(datetime.now().time(), start, end)

    def _load_durations(self) -> tuple[int, int]:
        """读取今日累计时长（带旧版系数迁移）。"""
        return load_durations(self.school_factor, self.work_factor)

    def _duration_over(self, study_s: int, work_s: int) -> bool:
        """学习+工作时长是否已达上限（daily_hour_limit，0=不限）。"""
        limit = self.daily_hour_limit
        return limit > 0 and study_s + work_s >= limit * 3600

    def _work_over(self, study_s: int, work_s: int) -> bool:
        """学习+打工合计是否已达“打工停止时长”（work_stop_hours，0=不限）。

        游戏效率档：合计 >8 小时收益效率 25%、>12 小时降至 10%；默认 12 表示
        今天不再打工、避开 10% 档。条件实时求值——跨天时长清零后自然恢复，
        不设“当天不可继续”死标记。"""
        limit = self.work_stop_hours
        return limit > 0 and study_s + work_s >= limit * 3600

    def _quota_over(self, own_s: int, quota_hours: int) -> bool:
        """某项（学习/打工）自身配额是否已满（schedule.*_quota_hours）。

        配额是**当天想怎么花掉共享总预算**的选择器：0 = 今天不做该项
        （study_quota=8/work_quota=0 → 只学习；4/4 → 各 4 小时自动切换）。
        与总预算（daily_hour_limit/work_stop_hours，均按学习+打工合计计）是 AND
        关系：配额先到就切另一项，总预算到点两项一起停（转冒险）。"""
        return quota_hours <= 0 or own_s >= quota_hours * 3600

    def efficiency_pct(self, study_s: int, work_s: int) -> int:
        """当前收益效率档（读配置门槛，见 schedule.efficiency_tier*_hours）。"""
        return daily_efficiency_pct(study_s, work_s, self._eff_tiers)

    def _eff_tier_hint(self, study_s: int, work_s: int) -> str:
        """当前档位 + 距下一档还有多久，供日志/界面展示（不参与调度判定）。

        下一档 = 所有未达门槛里**最小**的那个（门槛表按高→低排，直接取第一个
        未达项会跳到最高门槛，如 0h 时报"再 720 分钟降到 10%"而非 8h 的 25%）。"""
        total = study_s + work_s
        pct = self.efficiency_pct(study_s, work_s)
        nxt = None
        for ts, p in self._eff_tiers:
            if total < ts and (nxt is None or ts < nxt[0]):
                nxt = (ts, p)
        if nxt is None:
            return f'效率 {pct}%'
        left_min = max(0, (nxt[0] - total)) // 60
        return (f'效率 {pct}%（合计 {total / 3600:.1f}h，'
                f'再 {left_min} 分钟降到 {nxt[1]}%）')

    def _ctx_durations(self, ctx: dict) -> tuple[int, int]:
        """本轮（ctx）第一次取学习/打工时长时加载；数值变化时（或每 10 分钟）记一次日志。

        主任务结束后每 30 秒一循环的重复轮询不重复刷屏。"""
        if ctx.get('durations') is None:
            study_s, work_s = self._load_durations()
            ctx['durations'] = (study_s, work_s)
            last_pair, last_at = self._durations_logged
            now = datetime.now()
            if last_pair != (study_s, work_s) or (now - last_at).total_seconds() > 600:
                self._durations_logged = ((study_s, work_s), now)
                log(f'今日时长: 已学习 {study_s // 60} 分钟 + 已打工 {work_s // 60} 分钟'
                    f' = {(study_s + work_s) // 60} 分钟'
                    f'（{self._eff_tier_hint(study_s, work_s)}）'
                    f' / 今日配额 学习 {self.study_quota_hours} 小时'
                    f'、打工 {self.work_quota_hours} 小时'
                    f' / 合计上限 学习 {self.daily_hour_limit if self.daily_hour_limit else "不限"} 小时'
                    f'、打工 {self.work_stop_hours if self.work_stop_hours else "不限"} 小时')
        return ctx['durations']

    def _log_quota_over(self, which: str) -> None:
        """“今日配额已满”日志每天每项只记一次（ctx 每轮重建，用日期标记防刷屏）。

        配额 0 表示“今天不做该项”，不算达成。**只记日志不发通知**：单条配额
        达成通知已由 `_daily_summary_tick` 的收工总账（学习+打工一起报）取代
        —— 学工两项的收益本来就该一起看，分开报还会漏掉学习那条（学习配额
        与合计停止点撞在同一个数时，学习分支永远轮不到判定）。
        """
        today = date.today()
        if which == 'school':
            if self._study_quota_logged_on == today:
                return
            self._study_quota_logged_on = today
            log(f'今日学习配额 {self.study_quota_hours} 小时已满，今天不再学习'
                + ('（配额 0 = 今天不学习）' if self.study_quota_hours <= 0 else ''))
        else:
            if self._work_quota_logged_on == today:
                return
            self._work_quota_logged_on = today
            log(f'今日打工配额 {self.work_quota_hours} 小时已满，今天不再打工'
                + ('（配额 0 = 今天不打工）' if self.work_quota_hours <= 0 else ''))

    # ---- 日内收益汇总通知（收工总账 + 冒险日报） ----

    def _study_work_finished(self, tasks: dict) -> bool:
        """学习与打工今天是否**确实跑过并且都不会再跑了**。

        判据用 `_task_done_today`（全项目唯一的“某任务今天是否已完成”口径），
        所以配额满 / 合计停止点 / 疲劳第二层 / 当天判死 任一命中都算跑完。
        被关掉的任务不参与判定；两项都没启用则返回 False（没有账可报）。

        **"跑过"这半个条件不能省**：深夜才启动调度器时，疲劳标记或配额可能
        让两项瞬间都判完 —— 此时若只凭"都完成了"就发通知，用户会收到一条
        「学习 0.0 小时 · 打工 0.0 小时…两项都已跑完」的空账。
        """
        active = [k for k in ('school', 'work')
                  if tasks.get(k) is not None and tasks[k].cfg.enabled]
        if not active:
            return False
        if not all(self._task_done_today(k, tasks) for k in active):
            return False
        study_s, work_s = self._load_durations()
        return study_s + work_s > 0

    def _notify_daily_summary(self, key: str, title: str, content: str) -> None:
        """把一条汇总通知投进持久化队列（幂等 + 失败按退避补发）。

        与 `_retry_notifications` 的入队路径同一套：先查是否已送达/已在队列，
        避免同一 key 重复入队；发送交给后台线程，调度循环不等网络。
        """
        try:
            ncfg = getattr(getattr(self, '_last_cfg', None), 'notify', None)
            if ncfg is not None and not getattr(ncfg, 'quota_done', True):
                return
            if notification_outbox.delivered_at(key):
                return
            if notification_outbox.contains(key):
                self._retry_notifications()
                return
            expires = datetime.combine(date.today() + timedelta(days=1),
                                       datetime.min.time()).replace(
                hour=SUMMARY_TTL_HOUR).timestamp()
            notification_outbox.enqueue(key, 'daily', title, content,
                                        expires_at=expires)
            self._retry_notifications()
            log(f'日报通知已推送（{key}）' if notification_outbox.delivered_at(key)
                else f'日报通知已入发送队列（{key}；失败会按退避间隔补发）')
        except Exception as e:   # 通知失败绝不能影响调度
            log(f'日报通知发送异常（{key}）: {e}')

    def _daily_summary_tick(self, tasks: dict) -> None:
        """两条日内收益通知的触发点（每轮调度开头调用，幂等由 outbox 的 key 保证）。

        1) 学习+打工当天都跑完 → 收工总账：各跑了多久 + 各自收益
           （学习=三维属性与学分，打工=工分与金币）；
        2) 到 23:59 → 冒险日报：当天总次数与总金币。

        只读已落盘的结算记录与时长账本，不截图、不碰设备。

        **绝不抛异常**：调用点在调度主循环里，主循环的 except 会把异常当成
        "设备/页面出问题"去走重启恢复、连败还发告警退出——一条通知的读文件
        小错不值得把整套调度掀翻。
        """
        try:
            day = date.today().isoformat()
            now = datetime.now()
            if self._study_work_finished(tasks):
                study_s, work_s = self._load_durations()
                title, content = daily_summary.report_work_summary(day, study_s, work_s)
                self._notify_daily_summary(f'daily:work:{day}', title, content)
            # 冒险日报：23:59 之后（当天内）补发一次。用 `>=` 而不是 `==` 是为了
            # 容忍轮询粒度 —— 调度循环最多睡 30 秒，正好卡在 23:59:15 也会漏掉。
            if now.strftime('%H:%M') >= '23:59':
                title, content = daily_summary.report_adventure(day)
                self._notify_daily_summary(f'daily:adventure:{day}', title, content)
        except Exception as e:   # noqa: BLE001 - 汇总失败绝不拦调度
            log(f'日报汇总检查失败（不影响调度）: {e}')

    def _retry_notifications(self) -> None:
        """Retry persisted events without changing task scheduling or progress."""
        try:
            cfg = getattr(self, '_last_cfg', None)
            if cfg is None:
                return
            notification_outbox.start_flush(cfg.notify)
            delivered = notification_outbox.delivery_stamps()
            career_stamps = {key.removeprefix('career:'): stamp
                             for key, stamp in delivered.items() if key.startswith('career:')}
            if career_stamps:
                data = load_unlock_data()
                changed = False
                for event in data.get('events', []):
                    stamp = career_stamps.get(event.get('career'))
                    if stamp and not event.get('notified_at'):
                        event['notified_at'] = stamp
                        changed = True
                if changed:
                    save_unlock_data(data)
        except Exception as e:
            log(f'通知补发检查失败（不影响调度）: {e}')

    def _log_work_over(self, durations: tuple[int, int]) -> None:
        """“打工停止时长已达”日志每天只记一次（条件实时求值，防调度轮询刷屏）。"""
        today = date.today()
        if self._work_over_logged_on != today:
            self._work_over_logged_on = today
            total_h = (durations[0] + durations[1]) / 3600
            log(f'学习+打工合计已达 {total_h:.1f} 小时'
                f'（{self._eff_tier_hint(*durations)}），今天不再打工'
                f'（work_stop_hours={self.work_stop_hours}，0=不限）')

    def _log_fatigue(self, tier: int) -> None:
        """疲劳档日志：(日期, 层级) 各只记一次（条件实时求值，防调度轮询刷屏）。"""
        key = (date.today(), tier)
        if self._fatigue_logged_on == key:
            return
        self._fatigue_logged_on = key
        if tier >= 2:
            log(f'疲劳第二层（学习+打工合计已达 {self.eff_tier2_hours} 小时，'
                f'效率 {self.efficiency_pct(0, 0)}% 档）：今天完全禁止学习/打工，转冒险')
        else:
            log(f'疲劳第一层（合计已达 {self.eff_tier1_hours} 小时，效率 25% 档）：'
                f'收益降档但**仍可继续**学习/打工（要停请调低配额或停止点）')

    def _fatigue_tier(self, study_s: int, work_s: int) -> int:
        """疲劳层（决定学习/打工能否继续）：

        0 = 未进疲劳档（效率 100%）
        1 = 第一层（合计 >= efficiency_tier1_hours，默认 8h）：效率 25%，**仍可继续**
        2 = 第二层（合计 >= efficiency_tier2_hours，默认 12h）：效率 10%，**完全禁止**

        游戏在 8h/12h 的提示文案相同、分不出层，故分层以**工具自己的时长账本**为准；
        游戏疲劳提示命中时至少算第一层（把玩家手动游玩计入疲劳状态、日志能看到），
        但**不据此硬停**——旧逻辑"一遇提示就停"会把 8h 后的学习也一起停掉，
        导致配置的 12h 配额永远用不上。
        """
        total = study_s + work_s
        if self.eff_tier2_hours > 0 and total >= self.eff_tier2_hours * 3600:
            return 2
        if self.eff_tier1_hours > 0 and total >= self.eff_tier1_hours * 3600:
            return 1
        if fatigue_today():
            return 1  # 游戏提示：至少第一层（含手动游玩时长），但不据此禁止
        return 0

    def _fatigue_skip(self, study_s: int, work_s: int) -> bool:
        """今天是否**完全禁止**学习/打工：只有第二层疲劳才禁止（第一层只警告）。"""
        tier = self._fatigue_tier(study_s, work_s)
        if tier >= 2:
            self._log_fatigue(2)
            return True
        if tier == 1:
            self._log_fatigue(1)  # 只记日志，不拦任务
        return False

    def read_main_coins(self) -> int | None:
        """回主页面 OCR 金币数量，失败返回 None。识别成功写状态缓存（GUI 状态条）。"""
        self.school.ensure_main_page()
        coins = read_coins(self.school.screen())
        if coins is None:
            log('金币 OCR 识别失败')
        else:
            update_status(None, coins=coins)
        return coins

    COINS_REFRESH_SECONDS = 300  # 状态缓存金币兜底刷新间隔（秒，节流用）

    def _refresh_coins(self) -> None:
        """金币状态缓存兜底刷新（节流）。

        金币只在 _school_due（"去学习还是去打工"判定）里读：只打工策略
        （tasks.school.enabled=false）下这条路径不会执行，状态缓存/仪表盘里的
        金币会一直停在最后一次读取的旧值（历史问题：「金币怎么一直是1500」）。
        护理巡检每 90 秒本来就在主页面，顺带按 COINS_REFRESH_SECONDS 节流补读。
        """
        if time.time() - getattr(self, '_coins_refreshed_at', 0.0) < self.COINS_REFRESH_SECONDS:
            return
        self._coins_refreshed_at = time.time()
        try:
            coins = self.read_main_coins()
            if coins is not None:
                log(f'金币状态缓存刷新: {coins}')
        except Exception as e:
            log(f'金币状态缓存刷新失败（不影响调度）: {e}')

    def run_one(self, scen, name: str, fatal: bool = True) -> bool:
        """跑一个场景一轮（一节课/一次打工）。

        抛异常分级重试：先回主页面重进场景试一次（页面状态错乱多半能自愈，
        不必重启设备），仍失败才走 adb reboot 恢复（重进宠物页面）后试最后一次；
        每次中间异常都会截图存 runs/error_*.png 供排查（不发告警）。
        都失败时按任务类型分流：
        - fatal=True（学习/打工主任务）：发告警通知并退出调度器
          （设备/游戏状态异常，需要人工介入，不静默挂起空跑）；
        - fatal=False（冒险/踩踩/PK/好友护理/好友雇佣 支线任务）：抛 ScenarioFailed，
          由调度循环重新排期延后重试，先执行其他任务。
        场景 run() 正常返回 False（达当天上限等）不算失败。
        """
        try:
            return self._run_round(scen)
        except StatBlocked:
            # 开始任务时体力/清洁不足弹窗：handle_low_stat_dialog 已回主页面护理
            # 一次，立即重试当前任务一次（不截图/不重启/不算失败）；再被拦截则
            # 按常规失败分流（护理一次没解决，交给失败退避/告警）
            log(f'{name}: 体力/清洁不足已护理，重试当前任务')
            try:
                return self._run_round(scen)
            except StatBlocked:
                last = f'{name} 护理后重试仍被体力/清洁不足拦截'
                log(last)
                if fatal:
                    self._alert_and_exit(last)
                raise ScenarioFailed(last)
        except AccountRestricted as r:
            self._alert_restriction_and_exit(r)
        except (PKDeferred, TaskDeferred):
            raise  # 场景主动要求临时推迟（如 PK 连续超时 / 雇佣好友发现活动进行中），不做重试/恢复
        except Exception as e:
            self._check_restriction_now()
            log(f'{name} 执行异常: {e}，回主页面重试一次')
            self._capture_failure_image('retry1')  # 截图记录现场，不发告警
        try:
            return self._run_round(scen)
        except AccountRestricted as r:
            self._alert_restriction_and_exit(r)
        except Exception as e:
            self._check_restriction_now()
            log(f'{name} 回主页面重试仍失败: {e}，尝试重启设备恢复')
            self._capture_failure_image('retry2')  # 截图记录现场，不发告警
        if self.recover():
            try:
                return self._run_round(scen)
            except AccountRestricted as r:
                self._alert_restriction_and_exit(r)
            except Exception as e:
                self._check_restriction_now()
                last = f'{name} 恢复后重试仍失败: {e}'
        else:
            last = f'{name} 恢复失败'
        if fatal:
            self._alert_and_exit(last)
        raise ScenarioFailed(last)

    def _reschedule(self, name: str) -> None:
        """支线任务多次重试仍失败：延后 SIDE_TASK_RETRY_DELAY 秒重试
        （参考 qq-farm-copilot 的失败重排期），先执行其他任务。"""
        at = datetime.now() + timedelta(seconds=SIDE_TASK_RETRY_DELAY)
        self.retry_after[name] = at
        log(f'{name} 多次重试仍失败，延后到 {at:%H:%M} 重试，先执行其他任务')

    def _wait_for_deferred(self, adventure_dead: bool) -> bool:
        """主任务（学习/打工）当天结束后，若还有延后重试的支线任务，
        睡到最近的重试点再继续调度（返回 True）；没有则返回 False（正常结束）。

        不等待就直接退出会让延后重试永远不发生——调度器是长驻进程，
        支线任务到点重试完（或再次失败重新排期）后才真正收工。
        """
        dead = {'冒险': adventure_dead, '踩踩': self.visit_dead, 'PK': self.pk_dead,
                '好友护理': self.friend_care_dead, '雇佣好友': self.hire_friend_dead}
        future = [at for name, at in self.retry_after.items()
                  if at > datetime.now() and not dead.get(name, False)]
        if not future:
            return False
        at = min(future)
        log(f'学习/打工当天已结束，还有支线任务延后到 {at:%H:%M} 重试，调度器等待')
        time.sleep(max(1.0, (at - datetime.now()).total_seconds()))
        return True

    def _check_restriction_now(self) -> None:
        """异常发生后立即查一次当前画面，若已弹出账号受限/外挂提示则直接告警停机，不走重试/重启。"""
        try:
            self.school.check_account_restriction(ocr_if_needed=True)
        except AccountRestricted as r:
            self._alert_restriction_and_exit(r)
        except Exception:  # noqa: BLE001 - 检测本身失败不影响既有错误处理
            pass

    def _alert_restriction_and_exit(self, err: AccountRestricted) -> None:
        """检测到「疑似外挂 / 暂时无法使用宠物」弹窗：立即发通知、写停机原因并退出调度器。"""
        title = 'QQ宠物账号受限告警（已自动停止托管）'
        lines = [
            f'识别到提示：{err.raw_text}',
        ]
        if err.recover_at:
            lines.append(f'预计自动恢复时间：{err.recover_at}')
        lines.append('调度器已立即停止，未进行重试或重启设备。请等到恢复时间后再手动启动，并建议降低高频操作频率。')
        body = '\n'.join(lines)
        log(f'⚠️ {title} | {err}')
        img = self._capture_alert_image()
        send(title, body, img)
        note = (f'检测到账号受限提示，将于 {err.recover_at} 自动恢复（已自动停机）'
                if err.recover_at else '检测到账号受限提示（已自动停机）')
        mark_stopped(note=note)
        raise SystemExit(2)

    def _alert_and_exit(self, reason: str) -> None:
        """多次重试仍失败：发告警通知（附当前手机屏幕截图）后退出调度器。"""
        log(f'{reason}，发送告警通知并退出调度器')
        send_alert(reason, self._capture_alert_image())
        raise SystemExit(1)

    def _capture_failure_image(self, stage: str) -> str | None:
        """分级重试的中间异常截图存到 runs/ 供排查（不发告警通知）。

        stage 用于文件名区分阶段（如 retry1=首次执行异常、retry2=回主页面重试仍失败）；
        失败只记日志，不阻塞重试/恢复流程。
        """
        try:
            path = PROJECT_ROOT / 'runs' / f'error_{stage}_{datetime.now():%Y%m%d_%H%M%S}.png'
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(self.school.dev.screenshot()).save(path)
            log(f'异常截图已保存: {path}')
            return str(path)
        except Exception as e:
            log(f'异常截图失败: {e}')
            return None

    def _capture_alert_image(self) -> str | None:
        """告警时截取当前手机屏幕存到 runs/，随通知附上；失败不阻塞告警。"""
        try:
            path = PROJECT_ROOT / 'runs' / f'alert_{datetime.now():%Y%m%d_%H%M%S}.png'
            Image.fromarray(self.school.dev.screenshot()).save(path)
            log(f'告警截图已保存: {path}')
            return str(path)
        except Exception as e:
            log(f'告警截图失败: {e}')
            return None

    def _run_round(self, scen) -> bool:
        result = scen.run(max_rounds=1)
        self.recoveries = 0  # 成功跑完一轮，重置连续恢复计数
        return result

    def recover(self) -> bool:
        """异常恢复：重启设备/模拟器（或重启游戏）-> 启动 QQ -> 回宠物页面，
        并刷新各场景的设备连接。返回是否成功。"""
        now = time.monotonic()
        if self.recoveries >= RECOVERY_LIMIT:
            if now - self.last_recovery_at < RECOVERY_RESET_AFTER:
                log(f'已连续恢复 {self.recoveries} 次仍异常，放弃恢复')
                return False
            log(f'距上次恢复已超 {RECOVERY_RESET_AFTER}s，重置恢复计数再试')
            self.recoveries = 0
        self.recoveries += 1
        self.last_recovery_at = now
        try:
            dev = reenter_pet(self.school.dev.adb, self.school.cfg.recover.method,
                              use_opener=self.use_opener,
                              opener_serial=self.opener_serial,
                              emulator_restart_cmd=self.school.cfg.recover.emulator_restart_cmd,
                              emulator_cfg=self.school.cfg.emulator)
        except Exception as e:
            log(f'恢复失败: {e}')
            return False
        for scen in (self.school, self.work, self.adventure, self.care, self.visit, self.touch, self.pk,
                     self.friend_care, self.gift_bag, self.daily_gift, self.newyear_event,
                     self.hire_friend, self.employed):
            scen.dev = dev
        log('恢复完成，继续调度')
        return True

    def reload_config(self) -> None:
        """每轮重新读取 config.yaml，设置页热修改无需重启即生效（adb 连接除外）。

        各场景每轮（一节课/一次打工）执行时都读自己的字段，
        所以这里更新字段后下一轮自然生效。
        """
        try:
            cfg = load_config()
        except Exception as e:
            log(f'配置读取失败，沿用旧配置: {e}')
            # 配置坏了会一直沿用旧配置、界面改啥都不生效，用户却看不出来
            # （实测：调度器跑了 7 小时、刷了 1188 次这条日志没人发现）。
            # 按错误指纹限频推送，让人及时知道"你的设置没生效"。
            notify_error(f'配置读取失败，正在沿用旧配置（改动不会生效）\n{e}',
                         key='reload_config', log=log)
            return
        self._last_cfg = cfg
        remember_config(cfg.notify)
        self._retry_notifications()
        sched = cfg.schedule
        self.threshold = sched.coin_threshold
        self.daily_hour_limit = sched.daily_hour_limit
        self.work_stop_hours = sched.work_stop_hours
        self.school_factor = sched.school_factor
        self.work_factor = sched.work_factor
        # schedule 整体替换到各场景实例：check_interval / encourage_times /
        # main_page_checks / 金币阈值等全部热加载（设置页保存后下一轮即生效）
        for scen in (self.school, self.work, self.adventure, self.care, self.visit, self.touch, self.pk,
                     self.friend_care, self.gift_bag, self.daily_gift, self.newyear_event,
                     self.hire_friend, self.employed):
            scen.cfg.schedule = sched
            # 控制方案热加载（各场景共享同一个 dev，同步一次即全部生效；
            # minitouch 会话懒加载，切换方案后下次点击自动按新方案走）
            scen.dev.control_method = cfg.control.method
            # 被雇佣配置整体替换（开关/时间段/检查间隔/处理方式下一轮即生效）
            scen.cfg.employed = cfg.employed
            scen.cfg.recover.method = cfg.recover.method
            scen.cfg.recover.emulator_restart_cmd = cfg.recover.emulator_restart_cmd
            scen.cfg.emulator = cfg.emulator
            # 学习/打工用道具（items 段）整体替换：开关与每日额度下一轮即生效
            scen.cfg.items = cfg.items
        # 好友护理/好友雇佣配置整体替换（启用开关/时间段/好友名称/方式/次数下一轮即生效）
        self.friend_care.cfg.friend_care = cfg.friend_care
        self.gift_bag.cfg.gift_bag = cfg.gift_bag
        self.newyear_event.cfg.newyear_event = cfg.newyear_event
        self.newyear_event.cfg.daily_share = cfg.daily_share
        self.newyear_event.cfg.gift_bag = cfg.gift_bag
        self.daily_gift.cfg.daily_share = cfg.daily_share
        self.daily_gift.cfg.gift_bag = cfg.gift_bag
        # 摸摸：每个好友摸几秒（场景 run() 每轮重新读 cfg.touch）
        self.touch.cfg.touch = cfg.touch
        self.hire_friend.cfg.hire_friend = cfg.hire_friend

        adv = cfg.adventure
        self.adventure_times = adv.times_per_day
        # 场景 run(max_times=None) 时用自己的 times_per_day，必须一起热更新
        # （否则 _run_round 跑 adventure 时日志/内部上限还是旧值）
        self.adventure.times_per_day = adv.times_per_day
        self.adventure.skip_bad_weather = adv.skip_bad_weather
        self.adventure.batch = adv.batch
        if adv.type in ('附近走走', '诗和远方'):
            self.adventure.adv_type = adv.type
        else:
            log(f'冒险类型配置无效 {adv.type!r}，沿用旧值 {self.adventure.adv_type}')
        start_time = adv.start_time
        if isinstance(start_time, int):
            # YAML 1.1 会把不带引号的 9:00 解析成分钟数 540，转回 HH:MM
            start_time = f'{start_time // 60:02d}:{start_time % 60:02d}'
        try:
            self.adventure_start = datetime.strptime(start_time, '%H:%M').time()
        except ValueError:
            log(f'冒险时间格式无效 {start_time!r}，沿用旧值')

        self.care.energy_threshold = cfg.care.energy_threshold
        self.care.clean_threshold = cfg.care.clean_threshold
        self.care.method = cfg.care.method
        # care.interval_seconds 热加载（care_due 读 self.care.cfg.care.interval_seconds）
        self.care.cfg.care = cfg.care
        self.school.times_per_day = cfg.school.times_per_day
        if cfg.school.attribute in ATTRIBUTE_CHOICES:
            self.school.attribute = cfg.school.attribute
        else:
            log(f'属性点配置无效 {cfg.school.attribute!r}，沿用 {self.school.attribute}')
        # school.duration 热加载：值为"短课/长课"（旧的分钟数会自动归一化）
        kind = course_kind(cfg.school.duration)
        if kind:
            self.school.duration = kind
        else:
            log(f'课时档位配置无效 {cfg.school.duration!r}，沿用 {self.school.duration}')
        self.work.location = cfg.work.location
        # work.duration / work.refresh_mode 热加载：work.py 用 self.duration / self.refresh_mode，
        # hire_friend.py 用 cfg.work.duration，两个都要更新；非法值回退旧值
        if cfg.work.duration in DURATION_BOXES:
            self.work.duration = cfg.work.duration
        else:
            log(f'打工选卡策略配置无效 {cfg.work.duration!r}，沿用 {self.work.duration}')
        rm = str(getattr(cfg.work, 'refresh_mode', '仅无目标时长') or '仅无目标时长')
        if rm in ('仅无目标时长', '低品质免费刷新', '免费+刷新券刷橙红', '关闭'):
            self.work.refresh_mode = rm
        self.hire_friend.cfg.work = cfg.work
        self.work.times_per_day = cfg.work.times_per_day
        self.work.employ_scroll_limit = cfg.work.employ_scroll_limit
        self.work.hire_name = str(getattr(cfg.work, 'hire_name', '') or '').strip()
        self.work.hire_wait = bool(getattr(cfg.work, 'hire_wait', False))
        # 顺路雇好友的每日配额（原「雇佣好友」任务已并入打工）：同样要热加载，
        # 否则设置页改了"每人每天被雇上限"要重启调度器才生效
        self.work.hire_daily_hours = float(getattr(cfg.work, 'hire_daily_hours', 4) or 0)
        self.visit.times_per_day = cfg.visit.times_per_day
        self.visit_times = cfg.visit.times_per_day
        try:
            self.visit_start = parse_hhmm(cfg.visit.start_time, 'visit.start_time')
        except ValueError as e:
            log(f'{e}，沿用旧值')
        self.pk.times_per_day = cfg.pk.times_per_day
        self.pk_times = cfg.pk.times_per_day
        self.pk.only_names = str(getattr(cfg.pk, 'only_names', '') or '').strip()
        self.pk.skip_names = str(getattr(cfg.pk, 'skip_names', '') or '').strip()
        self.pk.max_level = int(getattr(cfg.pk, 'max_level', 0) or 0)
        self.pk.helper_names = str(getattr(cfg.pk, 'helper_names', '') or '').strip()
        self.pk.helper_fallback = bool(getattr(cfg.pk, 'helper_fallback', False))
        self.pk.sync_filters()
        try:
            self.pk_start = parse_hhmm(cfg.pk.start_time, 'pk.start_time')
        except ValueError as e:
            log(f'{e}，沿用旧值')

    def _open_pet_page_or_exit(self) -> None:
        '''模拟器模式启动：QQ 搜索卡片空入口无法手动进宠物主页，先由 opener 打开。

        失败视为硬故障（模拟器上没宠物主页后续任务无从谈起），发告警后退出调度器。'''
        log('模拟器模式：正在打开 QQ 宠物主页（一次性初始化 + intent 直开）...')
        try:
            serial = self.opener_serial or self.school.dev.adb.serial
            open_pet_page(serial=serial, adb_path=self.school.dev.adb.adb)
        except Exception as e:
            self._alert_and_exit(f'模拟器模式打开宠物主页失败: {e}')

    def _ensure_pet_page_or_relaunch(self) -> None:
        '''真机启动检查：识别不到宠物主页面时，不在当前页面按 back（可能根本不在游戏里，
        back 无意义甚至误退出别的 App），直接走"重启游戏"分支：强停 QQ -> 启动 QQ ->
        点 Q宠-* 入口进宠物页。启动检查永远走轻量的重启游戏（不受 recover.method
        配置影响，不重启设备）。失败发告警退出（主页都进不去后续任务无从谈起）。'''
        try:
            screen, source = self.school.snapshot()
            self.school.check_account_restriction(screen, source, ocr_if_needed=True)
            if self.school.see('main_sign', screen, source):
                log('启动检查：已在宠物主页面')
                return
        except AccountRestricted as r:
            self._alert_restriction_and_exit(r)
        except Exception as e:
            log(f'启动检查主页面识别异常: {e}')
        log('启动检查：未识别到宠物主页面，走重启游戏分支（启动 QQ -> 点宠物入口）')
        try:
            dev = reenter_pet(self.school.dev.adb, '重启游戏')
        except Exception as e:
            self._alert_and_exit(f'启动进入宠物页失败: {e}')
            return
        for scen in (self.school, self.work, self.adventure, self.care, self.visit, self.touch, self.pk,
                     self.friend_care, self.gift_bag, self.daily_gift, self.newyear_event,
                     self.hire_friend, self.employed):
            scen.dev = dev
        log('启动检查：已进入宠物主页面')

    def run(self) -> None:
        if self.use_opener and not self.skip_opener:
            self._open_pet_page_or_exit()
        elif not self.use_opener:
            self._ensure_pet_page_or_relaunch()
        school_dead = False  # 学习今天不再可用（达上限/没有课程/执行失败）
        work_dead = False    # 打工今天不再可用
        adventure_dead = False  # 冒险今天不再可用（执行失败）
        sched_day = datetime.now().date()  # 调度日期：跨天时清除"当天不可继续"标记
        while True:
            try:
                # 热修改：每轮调度前重读配置，设置页存盘最迟下一轮生效
                self.reload_config()
                # 跨天（进度按天持久化、第二天清零）：清除各任务"当天不可继续"标记，
                # 否则学习在 23:59 学到当天上限后，第二天会一直不调度（只能打工/退出）
                today = datetime.now().date()
                if today != sched_day:
                    sched_day = today
                    reset = [name for name, flag in
                             (('学习', school_dead), ('打工', work_dead), ('冒险', adventure_dead),
                              ('踩踩', self.visit_dead), ('PK', self.pk_dead),
                              ('好友护理', self.friend_care_dead), ('雇佣好友', self.hire_friend_dead))
                             if flag]
                    school_dead = work_dead = adventure_dead = False
                    self.visit_dead = self.pk_dead = False
                    self.friend_care_dead = self.hire_friend_dead = False
                    if reset:
                        log(f'跨天 {today}：清除任务"当天不可继续"标记: {"、".join(reset)}')

                # 所有任务开始之前：按护理间隔检查一次体力/清洁，不足则喂食/洗澡；
                # 失败直接抛给外层：走 adb reboot 恢复链路（src/recover.py）
                if self.care_due():
                    self.care.check_and_care()
                    self.care.last_care_at = datetime.now()

                # 被雇佣时间段内主任务（冒险/学习/打工/雇佣好友）不触发
                suppress_main = self.employed_window_active()

                # 被雇佣检查：到达检查间隔出门看是否被雇佣中，是则按配置召回
                if self.employed_due():
                    log('到达被雇佣检查时间，出门检查是否被雇佣中')
                    try:
                        self.run_one(self.employed, '被雇佣检查', fatal=False)
                    except ScenarioFailed:
                        self._reschedule('被雇佣')
                        # 中断时页面可能停在出门页，先退回主页面再继续调度
                        try:
                            self.school.ensure_main_page()
                        except Exception as e:
                            log(f'被雇佣检查失败后回主页面失败: {e}')
                        continue
                    self._employed_last_check = datetime.now()
                    continue

                # 冒险优先：到达调度时间且当天次数未满
                if not suppress_main and not adventure_dead and self.adventure_due():
                    log('到达冒险调度时间，优先处理冒险')
                    try:
                        done = self.run_one(self.adventure, '冒险', fatal=False)
                    except ScenarioFailed:
                        self._reschedule('冒险')  # 延后重试，回顶部先检查体力/清洁再判断其他任务
                        continue
                    else:
                        if done:
                            _, adv_done, _ = load_progress(ADVENTURE_PROGRESS_FILE, quiet=True)
                            if adv_done >= self.adventure_times:
                                log(f'今日冒险 {adv_done}/{self.adventure_times} 次已满，'
                                    f'明天 {self.adventure_start.strftime("%H:%M")} 后再冒险')
                            continue
                        adventure_dead = True
                        log('冒险当天不可继续')

                # 踩踩：到达调度时间且当天次数未满
                if not self.visit_dead and self.visit_due():
                    log('到达踩踩调度时间，处理踩踩')
                    try:
                        done = self.run_one(self.visit, '踩踩', fatal=False)
                    except ScenarioFailed:
                        self._reschedule('踩踩')
                        continue
                    else:
                        if done:
                            continue
                        self.visit_dead = True
                        log('踩踩当天不可继续')

                # PK：到达调度时间且当天次数未满
                if not self.pk_dead and self.pk_due():
                    log('到达 PK 调度时间，处理 PK')
                    try:
                        done = self.run_one(self.pk, 'PK', fatal=False)
                    except (PKDeferred, ScenarioFailed):
                        self._reschedule('PK')
                        # 推迟后先把页面退回主页面，再继续调度其他任务
                        # （PK 中断时页面停在好友/PK 页，主任务正常会自己回主页面，
                        #   但主任务当天已结束时会在 _wait_for_deferred 里长睡，先退回来更稳）
                        try:
                            self.school.ensure_main_page()
                        except Exception as e:
                            log(f'PK 推迟后回主页面失败: {e}')
                        # 回循环顶部重新检查体力/清洁（PK 会消耗体力/清洁），
                        # 再判断冒险/踩踩/主任务；PK 已延后，due() 不会立即放行
                        continue
                    else:
                        if done:
                            continue
                        self.pk_dead = True
                        log('PK 当天不可继续')

                # 好友雇佣：到达调度时间且当天次数未满（雇佣 CD 未到时场景抛
                # TaskDeferred 延后 60 秒复测，不原地等待）
                # **已并入打工**（work.hire_on_work + hire_name）：work 每轮会顺路去好友家
                # 雇人，这里让位，否则同一个好友一天被雇两遍（配额账也只会记一份）
                if (not suppress_main and not self.hire_friend_dead
                        and not self._hire_merged_into_work()
                        and self.hire_friend_due()):
                    log('到达雇佣好友调度时间，处理好友雇佣')
                    self.hire_friend.last_hire_at = datetime.now()  # 调度间隔从实际执行起算
                    try:
                        done = self.run_one(self.hire_friend, '雇佣好友', fatal=False)
                    except TaskDeferred as d:
                        # 宠物正在打工/学习/冒险/被雇佣中：按剩余时间延后，不算失败
                        self.retry_after['雇佣好友'] = d.until
                        log(f'雇佣好友: {d}，先执行其他任务')
                        try:
                            self.school.ensure_main_page()
                        except Exception as e:
                            log(f'好友雇佣延后后回主页面失败: {e}')
                        continue
                    except ScenarioFailed:
                        self._reschedule('雇佣好友')
                        # 中断时页面停在好友/打工页，先退回主页面再继续调度其他任务
                        try:
                            self.school.ensure_main_page()
                        except Exception as e:
                            log(f'好友雇佣失败后回主页面失败: {e}')
                        continue
                    else:
                        if done:
                            continue
                        self.hire_friend_dead = True
                        log('好友雇佣当天不可继续')

                # 好友护理：到达时间段且启用（场景内持续护理直到时间段结束）
                if not self.friend_care_dead and self.friend_care_due():
                    log('到达好友护理时间段，处理好友护理')
                    try:
                        done = self.run_one(self.friend_care, '好友护理', fatal=False)
                    except ScenarioFailed:
                        self._reschedule('好友护理')
                        # 中断时页面停在好友页，先退回主页面再继续调度其他任务
                        try:
                            self.school.ensure_main_page()
                        except Exception as e:
                            log(f'好友护理失败后回主页面失败: {e}')
                        continue
                    else:
                        if done:
                            continue
                        self.friend_care_dead = True
                        log('好友护理当天不可继续')

                if suppress_main:
                    # 被雇佣时间段内主任务（学习/打工）不触发：睡到下次被雇佣检查
                    # （醒来到点由循环顶部的被雇佣检查处理，支线任务下轮仍可调度）
                    ec = self.school.cfg.employed
                    time.sleep(max(1, int(getattr(ec, 'interval_seconds', 60) or 60)))
                    continue

                study_s, work_s = self._load_durations()
                over_limit = self._duration_over(study_s, work_s)
                log(f'今日时长: 已学习 {study_s // 60} 分钟 + 已打工 {work_s // 60} 分钟'
                    f' = {(study_s + work_s) // 60} 分钟'
                    f'（{self._eff_tier_hint(study_s, work_s)}）'
                    f' / 上限 {self.daily_hour_limit if self.daily_hour_limit else "不限"} 小时')
                if over_limit:
                    # 学习+工作时长达上限：今天不再学习，只打工直到第二天清零
                    log('学习工作时长已达上限，今天不再学习，只打工')
                if self._work_over(study_s, work_s):
                    # 达到“打工停止时长”（效率 10% 档）：今天连打工也停，第二天清零恢复
                    self._log_work_over((study_s, work_s))
                    work_dead = True

                try:
                    coins = None if over_limit else self.read_main_coins()
                except RuntimeError as e:
                    log(f'金币读取失败: {e}，默认先去打工')
                    coins = None
                prefer_school = not over_limit and coins is not None and coins >= self.threshold
                if not over_limit:
                    if coins is None:
                        log('金币识别失败，默认先去打工')
                    elif prefer_school:
                        log(f'金币 {coins} >= 阈值 {self.threshold}，去学习')
                    else:
                        log(f'金币 {coins} < 阈值 {self.threshold}，先去打工')

                # 打工延后期（"等好友空闲再雇佣"读到好友忙碌剩余时间）：到点前别再去
                # 打工（进小镇重读面板纯属白跑，一轮约 30s）。学习不受影响——延后只让
                # "打工本轮不可用"，不置 work_dead（那是"今天不再打工"的持久语义）
                work_paused = 0.0
                if self.work_deferred_until and not work_dead:
                    work_paused = (self.work_deferred_until - datetime.now()).total_seconds()
                    work_paused = work_paused if work_paused > 0 else 0.0
                work_blocked = work_dead or bool(work_paused)

                first = (self.school, '学习', school_dead) if prefer_school else (self.work, '打工', work_blocked)
                second = (self.work, '打工', work_blocked) if prefer_school else (self.school, '学习', school_dead)
                if over_limit:
                    # 学习工作时长达上限时只打工，不回退到学习
                    if work_paused:
                        # 只差打工、但打工在延后期：挂起到延后点（护理/踩踩照常调度）
                        log(f'等好友空闲再雇佣：打工暂缓 {work_paused:.0f} 秒'
                            f'（到 {self.work_deferred_until:%H:%M:%S} 再继续）')
                        time.sleep(min(max(1.0, work_paused), QUEUE_POLL_INTERVAL))
                        continue
                    if work_dead:
                        if self._wait_for_deferred(adventure_dead):
                            continue
                        log('打工当天已达上限，结束')
                        return
                    if not self.run_one(self.work, '打工'):
                        work_dead = True
                        if self._wait_for_deferred(adventure_dead):
                            continue
                        log('打工当天已达上限，结束')
                        return
                    continue
                if not first[2] and self.run_one(first[0], first[1]):
                    continue
                if not first[2]:
                    log(f'{first[1]}当天不可继续，切换到另一个')
                    if prefer_school:
                        school_dead = True
                    else:
                        work_dead = True
                if work_paused:
                    # 首选学习已判死，剩下的打工又在延后期：挂起到延后点
                    log(f'等好友空闲再雇佣：打工暂缓 {work_paused:.0f} 秒'
                        f'（到 {self.work_deferred_until:%H:%M:%S} 再继续）')
                    time.sleep(min(max(1.0, work_paused), QUEUE_POLL_INTERVAL))
                    continue
                if not second[2] and self.run_one(second[0], second[1]):
                    continue
                if not second[2]:
                    if prefer_school:
                        work_dead = True
                    else:
                        school_dead = True
                if school_dead and work_dead:
                    if self._wait_for_deferred(adventure_dead):
                        continue
                    log('学习和打工都已达当天上限，结束')
                    return
            except AccountRestricted as r:
                self._alert_restriction_and_exit(r)
            except TaskDeferred as d:
                # 主任务主动延后（如"等好友空闲再雇佣"读到好友忙碌剩余时间）：
                # 不算失败、不重启设备，记到延后期，到点前不再重复进小镇
                self.work_deferred_until = max(self.work_deferred_until or datetime.min, d.until)
                log(f'主任务延后: {d}，到点 {d.until:%H:%M:%S} 再继续')
                try:
                    self.school.ensure_main_page()
                except AccountRestricted as r:
                    self._alert_restriction_and_exit(r)
                except Exception as e:
                    log(f'主任务延后后回主页面失败: {e}')
                continue
            except Exception as e:
                self._check_restriction_now()
                # 兜底：循环体内未捕获的异常（u2 断开、设备卡死等）走重启恢复，
                # 恢复失败（连续 RECOVERY_LIMIT 次）发告警通知后退出
                log(f'调度循环异常: {e}')
                if not self.recover():
                    self._alert_and_exit(f'调度循环异常且恢复失败: {e}')


# ---- 任务队列调度（engine: task_queue） ----

TASK_NAMES = {'care': '护理', 'adventure': '冒险', 'visit': '踩踩', 'touch': '摸摸',
              'pk': 'PK', 'daily_gift': '每日福利', 'newyear_event': '好事发生',
              'hire_friend': '雇佣好友', 'friend_care': '好友护理', 'gift_bag': '福袋',
              'school': '学习', 'work': '打工'}
# 支线任务（异常重排期/主任务结束后可等待的任务）。
# 注：雇佣好友属于主任务组（互斥统一调度），但失败处理仍按支线语义
# （回主页面 + failure_interval 退避重试，不发告警不退出）
SIDE_TASK_KEYS = ('adventure', 'visit', 'touch', 'pk', 'hire_friend', 'friend_care',
                  'gift_bag', 'daily_gift', 'newyear_event')
# 主任务组键定义在 src/config.py 的 MAIN_TASK_KEYS（GUI 设置校验也用）
# 没有任务可执行且没有明确等待点时的短轮询间隔（秒），顺带热加载配置
QUEUE_POLL_INTERVAL = 30

# 日内收益汇总通知（收工总账 / 冒险日报）的存活期：次日 12:00 前发不出去就作废。
# 不能像旧的配额通知那样设成次日 0 点 —— 冒险日报 23:59 才入队，只剩 1 分钟窗口，
# 网络抖一下当天的账就永远收不到。
SUMMARY_TTL_HOUR = 12

# 配置热加载信号文件：设置页保存后写入（内容为时间戳），调度器睡眠期间每秒轮询，
# 检测到更新就立即醒来重读配置 —— 把"最迟下一轮（最多 30s）生效"变成"秒级生效"。
RELOAD_SIGNAL = PROJECT_ROOT / 'runs' / 'reload.signal'
_RELOAD_SEEN = None   # 上次已处理到的信号 mtime


# 远程让路暂停信号：dashboard（Telegram `/pause`）写入，调度器在安全点原地等待，
# 恢复（`/resume`）后从原处继续 —— 比停掉进程好：不丢 pending、不中断进度累计。
# 带超时兜底：信号 mtime 超过 PAUSE_MAX_SECONDS 未更新就自动忽略并删除，
# 避免写入方异常退出后把调度器永久挂住。
PAUSE_SIGNAL = PROJECT_ROOT / 'runs' / 'pause.signal'
PAUSE_MAX_SECONDS = 300


def wait_if_paused() -> None:
    """存在暂停信号时原地等待（不退出进程、状态全保留）。在安全点调用。"""
    waited = 0
    while True:
        try:
            if not PAUSE_SIGNAL.exists():
                break
            age = time.time() - PAUSE_SIGNAL.stat().st_mtime
        except OSError:
            break
        if age > PAUSE_MAX_SECONDS:
            log(f'暂停信号超过 {PAUSE_MAX_SECONDS}s 未续期，自动恢复调度')
            try:
                PAUSE_SIGNAL.unlink()
            except OSError:
                pass
            break
        if waited == 0:
            log(f'已暂停：收到远程让路信号（/resume 恢复，或 {PAUSE_MAX_SECONDS}s 超时自动恢复）')
        waited += 1
        time.sleep(1)
    if waited:
        log(f'恢复调度（共暂停 {waited} 秒）')


def sleep_interruptible(seconds: float, chunk: float = 1.0) -> None:
    """可被配置热加载信号打断的睡眠。

    把长睡眠切成 chunk 秒的小段，每段结束检查信号文件；
    信号文件的 mtime 比进入睡眠时新 -> 立即返回（调用方随后 reload_config）。

    为什么不用信号/线程：调度器是独立进程，跨平台（Windows/模拟器场景）用文件最稳。
    """
    seconds = max(0.0, float(seconds))
    if seconds <= 0:
        return
    global _RELOAD_SEEN
    try:
        cur = RELOAD_SIGNAL.stat().st_mtime if RELOAD_SIGNAL.exists() else 0.0
    except OSError:
        cur = 0.0
    if _RELOAD_SEEN is None:
        # 首次调用：以当前 mtime 为基准（清掉进程启动前遗留的陈旧信号），
        # 否则上一轮运行留下的信号会让本次一进入睡眠就立刻醒来。
        _RELOAD_SEEN = cur
    seen = _RELOAD_SEEN
    end = time.monotonic() + seconds
    while True:
        remain = end - time.monotonic()
        if remain <= 0:
            return
        time.sleep(min(chunk, remain))
        wait_if_paused()          # 远程让路：睡眠期间也能秒级响应
        try:
            if RELOAD_SIGNAL.exists():
                cur = RELOAD_SIGNAL.stat().st_mtime
                if cur > seen:
                    _RELOAD_SEEN = cur
                    log('检测到配置更新，立即重载')
                    return
        except OSError:
            pass


# 主任务 pending 收尾前 PENDING_FINISH_HORIZON 秒内不执行支线任务：
# 护理/好友护理等一轮可跑 30~40s，若在收尾点前开跑会把 finish_pending 挤后几十秒
# （冒险短任务实测收尾偏晚 ~30s 就是这个原因），到点前先让出、睡到收尾点先收尾
PENDING_FINISH_HORIZON = 15
# 高优先级长主任务（打工/学习）处于短冷却或短延后（<= 此阈值）时，不让排后面的
# 主任务趁机插队抢占 45 分钟～数小时槽位；长退避（failure_interval=1800s）或
# 长时间等待（如好友忙 40 分钟、被雇佣 1 小时）不拦，允许按优先级顺延
MAIN_COOLDOWN_HOLD_MAX_SECONDS = 600

_COINS_UNSET = object()  # 本轮循环还没读过金币


class _QueueTask:
    """任务队列里的单个任务：配置 + 运行时调度状态。"""

    def __init__(self, key: str):
        self.key = key
        self.name = TASK_NAMES[key]
        self.cfg = TaskItemConfig()
        self.next_at = datetime.min  # 间隔/退避的最早可执行时间
        self.dead = False            # run() 返回 False（当天上限等），当天不再可用
        self.failed_backoff = False  # True = 当前 next_at 来自失败退避（非成功冷却/主动延后）
        self.window: datetime | None = None  # daily trigger：当前服务的每日时间点
        # 场景主动延后的原因（TaskDeferred.reason，如"想雇的「墨瞳」正打工中"）：
        # 队列状态把它当"为什么在等"显示给仪表盘，执行成功/失败后清空
        self.defer_reason = ''


def _parse_clock(value, field: str):
    """解析 HH:MM 或 HH:MM:SS 时间（YAML 1.1 会把不带引号的 9:00 解析成分钟数 540）。"""
    if isinstance(value, int):
        value = f'{value // 60:02d}:{value % 60:02d}'
    for fmt in ('%H:%M:%S', '%H:%M'):
        try:
            return datetime.strptime(str(value), fmt).time()
        except ValueError:
            continue
    raise ValueError(f'{field} 时间格式无效: {value!r}，应为 HH:MM 或 HH:MM:SS')


def _parse_range(value, field: str) -> tuple:
    """解析 'HH:MM:SS-HH:MM:SS'（也接受 HH:MM）时间窗。"""
    try:
        start_s, end_s = str(value).split('-', 1)
        return _parse_clock(start_s.strip(), field), _parse_clock(end_s.strip(), field)
    except ValueError:
        raise ValueError(f'{field} 格式无效: {value!r}，应为 HH:MM:SS-HH:MM:SS') from None


def _in_clock_range(now, start, end) -> bool:
    """now 是否在 [start, end) 时间窗内（end <= start 视为跨零点）。"""
    if end > start:
        return start <= now < end
    return now >= start or now < end


class TaskQueueRunner(Runner):
    """任务队列调度：按 config.yaml 的 tasks.order 顺序扫描，执行第一个可执行的任务。

    与 legacy 主循环的差异：
    - 执行顺序完全由 tasks.order 配置（> 分隔，越靠前越优先），不在 order 里的任务不调度；
    - 每个任务有独立的调度设置（tasks.<任务名>）：enabled 开关、trigger
      （interval=按间隔秒数 / daily=按每日时间点列表，到点打开执行窗口，窗口内可反复执行
      直到任务返回 False；下一个时间点会重新打开窗口并清除当天不可继续标记）、
      enabled_time_range 执行时间窗、success_interval / failure_interval 成功/失败退避；
    - 冒险/学习/打工/雇佣好友互斥（共用"出门-进行中"一条线，不能同时做），作为**主任务组
      统一调度**：组内优先级由 tasks.main_order 配置（默认 学习>雇佣好友>冒险>打工），
      按顺序判定——冒险（到点且次数未满）/ 学习（点数未超限且金币 >= 阈值，
      或打工当天不可继续时回退）/ 雇佣好友（到点且次数未满）/ 打工（兜底，始终可执行），
      不受 tasks.order 里四者相对位置影响；四者当天都结束后调度器才退出
      （等支线退避，没有则退出）；
    - 主任务组**非阻塞等待**（延时收尾）：出发后识别到进行中状态（"正在学习"等）时
      OCR 剩余时间（"剩余00:02:50"）登记场景的 pending（参考 qq-farm-copilot 的
      倒计时调度），立即回主页面调度其他任务；到点由 _main_choice 调
      finish_pending() 收尾计数后再选下一个主任务；组内有 pending 且未到收尾时间时
      本轮不调度主任务（跳过，先去跑支线）；
    - 没有任务可执行时睡到最近的等待点（退避/每日窗口/pending 收尾时间，上限
      QUEUE_POLL_INTERVAL 轮询，顺带热加载配置）；主任务组当天结束后只等支线任务的
      失败退避，没有则退出调度器；
    - 被雇佣检查（employed.enabled 开启时）不在 tasks.order 里：被雇佣时间段内
      按 employed.interval_seconds 间隔优先于队列任务出门检查，被雇佣中则按
      employed.action 召回；被雇佣时间段内主任务组不触发（_main_choice 返回 None，
      pending 收尾不受影响）。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 主任务组开启延时收尾（非阻塞等待）：进行中 OCR 剩余时间登记 pending 后
        # 先回主页面调度其他任务，到点由 finish_pending() 收尾计数；
        # legacy 引擎不开启（保持原场景内阻塞等待）
        for scen in (self.adventure, self.school, self.hire_friend, self.work):
            scen.defer_wait = True
        self._main_order: list[str] = list(MAIN_TASK_KEYS)
        self._current_task: str | None = None  # 正在执行的任务名（队列状态展示用）
        # 场景让路时登记的**优先任务**（TaskDeferred.prefer，如"去冒险"）：
        # 在 _prefer_until 到期或发起让路的源任务（_prefer_source）重新执行前持续有效
        # （当下不可执行则清理并记日志，退回正常顺序）；
        # _prefer_note 是随之带给仪表盘的一句话说明（"为什么在做那件事"）。
        self._prefer_task = ''
        self._prefer_note = ''
        self._prefer_until: datetime | None = None
        self._prefer_source = ''
        self._prefer_logged = False
        self._active_note = ''   # 正在执行那个优先任务期间挂出去的说明（队列状态 note）
        self._sched_day: date | None = None  # 调度日期：跨天时清除任务"当天不可继续"标记
        self._startup_probe_done = False  # 启动实测（出门确认有无进行中活动）只做一次
        self._run_started_ts = time.time()  # 本次运行的启动时间（写进队列状态供判新鲜度）
        self._career_check_due = False  # 学习结算后待检查职业树（职业解锁哨兵）
        # 上次哨兵检查时间（从 runs/career_unlock.json 恢复：频繁重启时启动检查不重复耗时）
        self._career_last_check: datetime | None = None
        try:
            _lc = load_unlock_data().get('last_check')
            if _lc:
                self._career_last_check = datetime.strptime(_lc, '%Y-%m-%d %H:%M:%S')
        except Exception:
            self._career_last_check = None

    def run(self) -> None:
        if self.use_opener and not self.skip_opener:
            self._open_pet_page_or_exit()
        elif not self.use_opener:
            self._ensure_pet_page_or_relaunch()
        tasks: dict[str, _QueueTask] = {}
        order: list[str] = []
        self._apply_tasks_config(tasks, order)
        self._sched_day = datetime.now().date()  # 调度日期：跨天时清除任务"当天不可继续"标记
        log(f'任务队列调度已启用，执行顺序: {" > ".join(TASK_NAMES[k] for k in order)}')
        # 启动实测：重启会丢掉内存里的 pending（"正在上课"的登记），"宠物现在到底
        # 还有没有事在做"只能出门实测一次；不实测就会把上一轮的活动当成现状
        # （用户实报：宠物去上课→手动召回→停掉再启动调度器，显示还是"在上课"）。
        self._startup_activity_probe(tasks, order)
        # 职业解锁哨兵：启动先查一次（防停机期间解锁漏报；10 分钟内刚查过则跳过）
        if self._career_startup_check_due():
            self._career_check(tasks, order, '启动检查')
        while True:
            try:
                wait_if_paused()          # 远程让路：每轮调度开头响应，不打断进行中的场景
                # 热修改：每轮调度前重读配置（含 tasks.order 与各任务调度设置）
                self.reload_config()
                self._apply_tasks_config(tasks, order)
                # 跨天（进度按天持久化、第二天清零）：清除各任务"当天不可继续"标记
                self._rollover_dead_flags(tasks)
                # 定时休眠（Quiet Hours）：休眠窗口内暂停一切操作并展示预计唤醒时间
                if self._handle_quiet_hours(tasks, order):
                    continue
                # 日内收益汇总：学工跑完发收工总账、到 23:59 发冒险日报
                # （幂等，由 outbox 的 daily:* key 保证不重复发）
                self._daily_summary_tick(tasks)
                executed = self._run_first_due(tasks, order)
                # 队列状态写 runs/queue_status.json，供 GUI 状态条显示
                # （在睡前写，睡眠期间 GUI 读到的是最新状态）
                self._write_queue_status(tasks, order)
                # 职业解锁哨兵：学习结算后优先检查；其余时段按兜底间隔检查
                # （收尾窗口内不插检查，别让检查把即将到点的收尾挤后）
                if self._career_check_due:
                    self._career_check_due = False
                    self._career_check(tasks, order, '学习结算后')
                elif (not executed and self._career_interval_due()
                        and not self._career_blocked_by_pending()):
                    self._career_check(tasks, order, '定时检查')
                if not executed:
                    if not self._sleep_until_next(tasks, order):
                        return
            except AccountRestricted as r:
                self._alert_restriction_and_exit(r)
            except Exception as e:
                self._check_restriction_now()
                # 兜底：循环体内未捕获的异常（u2 断开、设备卡死等）走重启恢复，
                # 恢复失败（连续 RECOVERY_LIMIT 次）发告警通知后退出
                log(f'调度循环异常: {e}')
                if not self.recover():
                    self._alert_and_exit(f'调度循环异常且恢复失败: {e}')

    # ---- 配置 ----

    def _apply_tasks_config(self, tasks: dict, order: list) -> None:
        """按最新配置刷新任务列表与执行顺序（支持热修改 tasks.order）。"""
        tcfg = self._last_cfg.tasks
        new_order = []
        for raw_key in tcfg.order.split('>'):
            key = raw_key.strip()
            if not key:
                continue
            if key not in TASK_KEYS:
                if key not in getattr(self, '_bad_task_keys', set()):
                    self._bad_task_keys = getattr(self, '_bad_task_keys', set()) | {key}
                    log(f'tasks.order 中未知任务名: {key!r}，已忽略（可选: {"/".join(TASK_KEYS)}）')
                continue
            new_order.append(key)
        if not new_order:
            log('tasks.order 为空或全部无效，使用默认顺序')
            new_order = list(TASK_KEYS)
        for key in new_order:
            task = tasks.get(key)
            if task is None:
                task = tasks[key] = _QueueTask(key)
            task.cfg = getattr(tcfg, key)
        order[:] = new_order
        # 主任务组内优先级（tasks.main_order）：没列出的主任务按默认顺序兜底排最后
        main_order = []
        for raw_key in tcfg.main_order.split('>'):
            key = raw_key.strip()
            if not key:
                continue
            if key not in MAIN_TASK_KEYS:
                if key not in getattr(self, '_bad_main_keys', set()):
                    self._bad_main_keys = getattr(self, '_bad_main_keys', set()) | {key}
                    log(f'tasks.main_order 中未知主任务名: {key!r}，已忽略'
                        f'（可选: {"/".join(MAIN_TASK_KEYS)}）')
                continue
            if key not in main_order:
                main_order.append(key)
        for key in MAIN_TASK_KEYS:
            if key not in main_order:
                main_order.append(key)
        self._main_order = main_order

    def _rollover_dead_flags(self, tasks: dict) -> None:
        """跨天（日期变化）时清除各任务"当天不可继续"标记。

        队列任务的 dead 表示"当天配额用尽/当天不可继续"，进度按天持久化、
        第二天自动清零，dead 也应随之失效。但 interval 触发任务（学习/打工/
        雇佣好友等）的 dead 没有自动重开机制（daily 触发任务会在下一个每日
        时间点由 _eligible 重开窗口并清 dead），一旦在 23:59 学到当天上限被
        标记 dead，第二天会一直不可调度——主任务组只剩打工兜底，整晚/整天
        只打工，直到重启调度器。这里每轮调度前检测日期变化，统一清除所有
        任务的 dead（daily 任务即使清了 dead 仍受每日时间点窗口约束）。
        """
        today = datetime.now().date()
        if self._sched_day is None:
            self._sched_day = today
            return
        if self._sched_day == today:
            return
        self._sched_day = today
        cleared = [t.name for t in tasks.values() if t.dead]
        if not cleared:
            return
        for task in tasks.values():
            task.dead = False
        log(f'跨天 {today}：清除任务"当天不可继续"标记: {"、".join(cleared)}')

    # ---- 可执行判定 ----

    def _latest_daily_time(self, daily_times: list, now: datetime) -> datetime | None:
        """daily trigger：今天已到点的最近一个每日时间点（没有返回 None）。"""
        latest = None
        for value in daily_times or []:
            try:
                dt = datetime.combine(now.date(), _parse_clock(value, 'daily_times'))
            except ValueError as e:
                log(f'{e}，忽略该时间点')
                continue
            if dt <= now and (latest is None or dt > latest):
                latest = dt
        return latest

    def _next_daily_time(self, daily_times: list, now: datetime) -> datetime | None:
        """daily trigger：下一个每日时间点（今天没到点的，否则明天最早一个）。"""
        future = []
        for value in daily_times or []:
            try:
                dt = datetime.combine(now.date(), _parse_clock(value, 'daily_times'))
            except ValueError:
                continue
            future.append(dt if dt > now else dt + timedelta(days=1))
        return min(future) if future else None

    def _eligible(self, task: _QueueTask, now: datetime) -> bool:
        """任务当前是否可进入执行判定：开关、执行时间窗、trigger 窗口、退避间隔。"""
        cfg = task.cfg
        if not cfg.enabled:
            return False
        try:
            start, end = _parse_range(cfg.enabled_time_range, 'enabled_time_range')
        except ValueError as e:
            log(f'{e}，{task.name} 不调度')
            return False
        if not _in_clock_range(now.time(), start, end):
            return False
        if cfg.trigger == 'daily':
            latest = self._latest_daily_time(cfg.daily_times, now)
            if latest is None:
                return False
            if task.window is None or task.window < latest:
                # 新每日时间点：打开执行窗口，清除当天不可继续标记
                task.window = latest
                task.dead = False
                task.failed_backoff = False
                task.next_at = datetime.min
                log(f'{task.name}: 到达每日时间点 {latest:%H:%M}，打开执行窗口')
        if task.dead:
            return False
        return now >= task.next_at

    @staticmethod
    def _dead(tasks: dict, key: str) -> bool:
        """任务当天是否不可继续；不在 tasks.order 里的任务视为不可用。"""
        task = tasks.get(key)
        return task is None or task.dead

    def _main_pending_scen(self):
        """主任务组里当前有 pending（进行中活动延时收尾）的场景，没有返回 None。"""
        for scen in (self.adventure, self.school, self.hire_friend, self.work):
            if scen.pending is not None:
                return scen
        return None

    def _main_pending_key(self) -> str:
        """主任务组里 pending 那个活动对应的**任务键**（写进队列状态，仪表盘据此高亮对应行）。

        为什么要单独给键：延时收尾期间 `current` 是空的（调度器在跑别的支线），
        只有 `pending: '雇佣打工'` 这种中文描述 —— 仪表盘拿不到"是哪一行"，
        于是"宠物正在被雇佣打工、列表里雇佣好友却不亮"（用户实报）。
        """
        # 优先按 pending 的**描述**认键：启动实测是"借道 school 场景"做的检测
        # （检测逻辑都在基类，`_startup_activity_probe` 里 `scen = self.school`），
        # 但它登记的是"正在打工"这类活动 —— 只看场景归属会把键写成 school（实测踩到）。
        # `pend` 必须先取到：这里原来直接引用了未定义的 `pend`，而任何一次重启都会走
        # 启动实测 → _write_queue_status → 本函数，必崩 NameError（2026-09-28 实发）。
        pend = self._main_pending_scen()
        desc = (pend.pending or {}).get('desc', '') if pend is not None else ''
        by_desc = {'上课': 'school', '打工': 'work', '独自打工': 'work',
                   '雇佣打工': 'hire_friend', '冒险': 'adventure'}
        if desc in by_desc:
            return by_desc[desc]
        for key, scen in (('adventure', self.adventure), ('school', self.school),
                          ('hire_friend', self.hire_friend), ('work', self.work)):
            if scen.pending is not None:
                return key
        return ''

    def _school_due(self, tasks: dict, ctx: dict) -> bool:
        """学习是否可执行（主任务组内）：学习工作时长未达上限，且金币 >= 阈值
        （金币识别失败/不足时本来该打工；打工当天不可继续才回退学习）。

        点数/金币每轮循环只读一次（ctx 缓存）：金币读取要截图 OCR，不能每个任务读一次。
        """
        study_s, work_s = self._ctx_durations(ctx)
        if self._fatigue_skip(study_s, work_s):
            return False  # 疲劳第二层（合计 >= tier2）：今天完全禁止学习
        if self._quota_over(study_s, self.study_quota_hours):
            # 今日学习配额已满（0=今天不学习）：让位给打工/冒险
            self._log_quota_over('school')
            return False
        over_limit = self._duration_over(study_s, work_s)
        if over_limit:
            if not ctx.get('over_logged'):
                ctx['over_logged'] = True
                log(f'学习+打工合计已达上限 {self.daily_hour_limit} 小时，今天不再学习，只打工')
            return False
        if ctx.get('coins', _COINS_UNSET) is _COINS_UNSET:
            try:
                ctx['coins'] = self.read_main_coins()
            except RuntimeError as e:
                log(f'金币读取失败: {e}，默认先去打工')
                ctx['coins'] = None
            coins = ctx['coins']
            if coins is None:
                log('金币识别失败，默认先去打工')
            elif coins >= self.threshold:
                log(f'金币 {coins} >= 阈值 {self.threshold}，去学习')
            else:
                log(f'金币 {coins} < 阈值 {self.threshold}，先去打工')
        if ctx['coins'] is not None and ctx['coins'] >= self.threshold:
            return True
        # 金币不足（或识别失败）时想先去打工赚钱——但必须先确认打工今天真能跑，
        # 否则配额 0 / 已达停止时长时打工也不跑，学习和打工双双返回 False 卡死
        # （历史 bug：work_quota=0 只学习 + 金币 < 阈值 → 一整天什么都不做）。
        return self._work_blocked(tasks, study_s, work_s)

    def _work_blocked(self, tasks: dict, study_s: int, work_s: int) -> bool:
        """打工今天是否不可继续：任务判死 / 今日配额已满 / 已达停止时长。

        供 _school_due 的「金币不足回退打工」判定——打工不可继续时才让学习兜底。"""
        return (self._dead(tasks, 'work')
                or self._quota_over(work_s, self.work_quota_hours)
                or self._work_over(study_s, work_s))

    def _clear_prefer(self) -> None:
        """清除场景让路期间登记的优先任务状态。"""
        self._prefer_task = ''
        self._prefer_note = ''
        self._prefer_until = None
        self._prefer_source = ''
        self._prefer_logged = False

    def _is_short_cooldown(self, task: _QueueTask, now: datetime) -> bool:
        """任务是否仅处于短暂成功冷却 / 短延后（非禁用、非当天结束、非失败退避、
        在允许时间窗与每日窗口内、且距 next_at 不超过 MAIN_COOLDOWN_HOLD_MAX_SECONDS）。"""
        cfg = task.cfg
        if not cfg.enabled or task.dead or getattr(task, 'failed_backoff', False):
            return False
        try:
            start, end = _parse_range(cfg.enabled_time_range, 'enabled_time_range')
        except ValueError:
            return False
        if not _in_clock_range(now.time(), start, end):
            return False
        if cfg.trigger == 'daily' and self._latest_daily_time(cfg.daily_times, now) is None:
            return False
        remain = (task.next_at - now).total_seconds()
        return 0 < remain <= MAIN_COOLDOWN_HOLD_MAX_SECONDS

    def _should_hold_for_higher_main(self, key: str, task: _QueueTask,
                                     tasks: dict, ctx: dict, now: datetime) -> bool:
        """高优先级主任务（打工/学习）仅处于短暂冷却/短延后且今天仍有配额时返回 True，
        让本轮先等它冷却结束，避免排后面的长任务（如 45 分钟学习）趁 60 秒冷却插队。"""
        if key not in ('work', 'school'):
            return False
        if not self._is_short_cooldown(task, now):
            return False
        study_s, work_s = self._ctx_durations(ctx)
        if self._fatigue_skip(study_s, work_s):
            return False
        if key == 'work':
            return (not self._quota_over(work_s, self.work_quota_hours)
                    and not self._work_over(study_s, work_s))
        # key == 'school'
        if (self._quota_over(study_s, self.study_quota_hours)
                or self._duration_over(study_s, work_s)):
            return False
        coins = ctx.get('coins', _COINS_UNSET)
        if coins is not _COINS_UNSET and (coins is None or coins < self.threshold):
            return self._work_blocked(tasks, study_s, work_s)
        return True

    def _main_choice(self, tasks: dict, ctx: dict) -> str | None:
        """主任务组（冒险/学习/打工/雇佣好友，互斥不能同时做）本轮该执行哪个。

        同一轮 _run_first_due 扫描会按 tasks.order 对每个主任务依次查询本方法；
        结果缓存在 ctx['_main_choice'] 里，保证每轮只计算一次（既避免重复 OCR，
        也避免第一次查询清掉 _prefer_task 导致后续同轮查询选错任务）。
        """
        if '_main_choice' in ctx:
            return ctx['_main_choice']
        choice = self._select_main_choice(tasks, ctx)
        ctx['_main_choice'] = choice
        return choice

    def _select_main_choice(self, tasks: dict, ctx: dict) -> str | None:
        """_main_choice 的实际决策主体（每轮最多调用一次）。

        组内有 pending（进行中活动延时收尾）时：未到收尾时间返回 None（本轮不调度
        主任务，先去跑支线）；到点调 finish_pending() 收尾计数，还没结束（已重估
        收尾时间）也返回 None，收尾完成本轮继续选择下一个主任务。
        否则按 tasks.main_order 顺序判定：冒险（到点且当天次数未满）/ 学习
        （点数未超限且金币 >= 阈值，或打工不可继续时回退）/ 雇佣好友（到点且
        次数未满）/ 打工（兜底，当天可继续就可执行）。都不可以返回 None。
        """
        pend = self._main_pending_scen()
        if pend is not None:
            if datetime.now() < pend.pending['until']:
                return None  # 还没到收尾时间，本轮不调度主任务
            if not pend.finish_pending():
                return None  # 尚未结束（已重估收尾时间），本轮继续等
            # 收尾完成（已计数），本轮继续选择下一个主任务
            if pend is self.school:
                self._career_check_due = True  # 一节课结算完，职业哨兵检查
                self._wake_newyear_if_daily_needed(tasks, 'school')
            elif pend is self.work or pend is self.hire_friend:
                self._wake_newyear_if_daily_needed(tasks, 'work')
        if self.employed_window_active():
            return None  # 被雇佣时间段内主任务不触发
        now = datetime.now()
        # 场景让路时登记的优先任务（如"雇好友的人正忙 / 雇佣 CD 中 → 先去冒险"）：
        # 在 _prefer_until 到期前持续生效（直到发起让路的任务到点复测），不能在
        # 扫描到同组其他任务（如 order 中排在 adventure 前面的 school）时被误清掉；
        # 若它当下确实不可执行（当天次数满 / 未到每日窗口 / 禁用），则清理并退回正常顺序。
        if self._prefer_task:
            prefer_until = getattr(self, '_prefer_until', None)
            if prefer_until is not None and now >= prefer_until:
                self._clear_prefer()
            else:
                prefer = self._prefer_task
                pt = tasks.get(prefer)
                if prefer == 'adventure':
                    if pt is not None and self._eligible(pt, now) and self.adventure_due():
                        self._active_note = self._prefer_note          # 给仪表盘显示
                        if not getattr(self, '_prefer_logged', False):
                            self._prefer_logged = True
                            log('让路期间优先冒险（配置：等他空闲时去冒险）')
                        return prefer
                    # 冒险若仅处于短暂成功冷却（未满今日配额且让路期未到期），
                    # 先等冒险冷却结束，不让排后面的学习趁机插队 45 分钟
                    if (pt is not None and prefer_until is not None
                            and not self._task_done_today(prefer, tasks)
                            and self._is_short_cooldown(pt, now)):
                        return None
                    log(f'想让路优先执行{TASK_NAMES.get(prefer, prefer)}，但它现在不可执行'
                        f'（冒险有每日时间窗与次数限制），按正常顺序调度')
                self._clear_prefer()
        # 好事发生活动每日任务主动完成兜底（如「累计上课 4 次」「完成 1 次出门打工」）：
        # 在遵守学习/打工配额与金币阈值的前提下，临时把对应主任务提到 main_order 前面完成每日任务
        ny_main = self._newyear_daily_main_choice(tasks, ctx, now)
        if ny_main is not None:
            return ny_main
        for key in self._main_order:
            task = tasks.get(key)
            # 跳过不可执行的任务（不在 order / 当天不可继续 / 退避未到点）；
            # 但对排在前面的打工/学习：若仅处于短暂成功冷却或短延后（<= 10 分钟）
            # 且今天配额未满，先等它冷却结束，不让排后面的长任务趁机插队抢占槽位。
            if task is None or not self._eligible(task, now):
                if task is not None and self._should_hold_for_higher_main(key, task, tasks, ctx, now):
                    return None
                continue
            if key == 'adventure':
                if self.adventure_due():
                    return 'adventure'
            elif key == 'school':
                if self._school_due(tasks, ctx):
                    return 'school'
            elif key == 'hire_friend':
                if self.hire_friend_due():
                    return 'hire_friend'
            elif key == 'work':
                study_s, work_s = self._ctx_durations(ctx)
                if self._fatigue_skip(study_s, work_s):
                    continue  # 疲劳第二层：今天完全禁止打工（转冒险）
                if self._quota_over(work_s, self.work_quota_hours):
                    # 今日打工配额已满（0=今天不打工）：让位给冒险
                    self._log_quota_over('work')
                    continue
                if self._work_over(study_s, work_s):
                    self._log_work_over((study_s, work_s))
                    continue  # 已达打工停止时长，今天不再打工
                return 'work'  # 兜底：打工当天可继续就可执行
        return None

    def _newyear_daily_main_choice(self, tasks: dict, ctx: dict, now: datetime) -> str | None:
        """若「好事发生」开启了每日任务优先完成，且当天还有未完成的打工/上课每日任务，
        则在满足各自配额/金币阈值的前提下，临时优先调度对应主任务。"""
        ny_scen = getattr(self, 'newyear_event', None)
        if ny_scen is None:
            return None
        ev_task = tasks.get('newyear_event')
        if ev_task is None or not ev_task.cfg.enabled:
            return None
        ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
        if ev is None or not ev.enabled or not getattr(ev, 'complete_daily_tasks', True):
            return None
        need_work, need_study = ny_scen.daily_task_need()
        if need_work:
            wt = tasks.get('work')
            if wt is not None and self._eligible(wt, now):
                study_s, work_s = self._ctx_durations(ctx)
                if (not self._fatigue_skip(study_s, work_s)
                        and not self._quota_over(work_s, self.work_quota_hours)
                        and not self._work_over(study_s, work_s)):
                    log('好事发生: 每日任务有未完成的打工任务，本轮优先打工')
                    return 'work'
        if need_study:
            st = tasks.get('school')
            if st is not None and self._eligible(st, now) and self._school_due(tasks, ctx):
                log('好事发生: 每日任务有未完成的上课任务（如累计上课 4 次），本轮优先学习')
                return 'school'
        return None

    def _wake_newyear_if_daily_needed(self, tasks: dict | None, finished_key: str) -> None:
        """学习/打工结算后，若好事发生正等待对应每日任务完成，立即唤醒活动巡检以便及时领奖。"""
        if not tasks:
            return
        ny_scen = getattr(self, 'newyear_event', None)
        if ny_scen is None:
            return
        ev_task = tasks.get('newyear_event')
        if ev_task is None or not ev_task.cfg.enabled:
            return
        need_work, need_study = ny_scen.daily_task_need()
        if (finished_key == 'school' and need_study) or (finished_key == 'work' and need_work):
            ny_scen.last_run_at = None
            ev_task.dead = False
            ev_task.next_at = datetime.min

    def _task_due(self, key: str, tasks: dict, ctx: dict) -> bool:
        """任务自身的执行条件（配额/场景时间窗/主任务组统一判定），在 _eligible 之后判定。"""
        if key in MAIN_TASK_KEYS:
            # 主任务组互斥：组内统一决定本轮执行谁，order 里谁先扫到不影响结果
            return self._main_choice(tasks, ctx) == key
        if key == 'care':
            return self.care_due()
        if key == 'visit':
            return self.visit_due()
        if key == 'touch':
            # 摸摸没有额外配额：任务可执行就扫一轮，扫完 run() 返回 False
            # 标记当天完成（碰撞到第一个没有火花的好友即停止）
            return True
        if key == 'pk':
            return self.pk_due()
        if key == 'friend_care':
            return self.friend_care_due()
        if key == 'gift_bag':
            return self.gift_bag_due()
        if key == 'daily_gift':
            # 每日福利：daily 触发窗口一开就执行；场景自己判断两张卡领没领过，
            # 处理完 run() 返回 False -> 标记当天不可继续（次日跨天自动重开）
            return True
        if key == 'newyear_event':
            return self.newyear_event_due()
        return False

    # ---- 执行 ----

    def _startup_activity_probe(self, tasks: dict, order: list) -> bool:
        """启动实测（每次启动只做一次）：出门确认宠物现在到底有没有进行中的活动。

        调度器重启会丢掉内存里的 pending（"正在上课/打工/冒险"的登记），重启后
        "宠物还在不在上课"没有任何本地记录——不实测就只能等第一个主任务出门才
        发现，期间界面还停在上一轮的"进行中"上（用户实报：宠物去上课 → 手动召回
        → 停掉调度器再启动，显示还是"在上课"）。所以启动后立刻出门实测一次
        （不阻塞、不等待收尾）：

          - 活动进行中 → 登记 pending（到点照常收尾计数，并避免重复开场）；
          - 出门即是结算页（上次活动结束没收尾）→ 点 quit 收尾并按类型计数；
          - 被雇佣中 → 交给被雇佣检查/召回流程；
          - 什么都没有 → 明确记一条"当前没有进行中的活动"，按最新配置继续调度。

        返回 True = 这次出门命中了活动/结算/被雇佣；False = 当前确实空闲
        （返回值主要给测试用，调度循环不依赖它——pending 由 _main_choice 兜住）。
        """
        if self._startup_probe_done:
            return False
        self._startup_probe_done = True
        scen = self.school  # 借道 school 场景：检测逻辑都在基类，defer_wait 已开启
        self._current_task = '启动检查'
        self._write_queue_status(tasks, order)  # 先落状态：GUI/仪表盘立刻显示"启动检查"
        log('启动检查: 出门实测宠物当前状态（重启会丢 pending，不能沿用上一轮）')
        try:
            scen.ensure_main_page()
            hit = scen.probe_activity_state()
        except AccountRestricted:
            raise
        except Exception as e:  # noqa: BLE001 - 实测失败只记日志，不拦调度
            log(f'启动检查: 实测失败（{type(e).__name__}: {e}），'
                f'按"当前没有进行中的活动"继续调度')
            hit = None
        finally:
            self._current_task = None
        self._back_to_main('启动检查后')
        names = {'school': '上课', 'work': '打工', 'adventure': '冒险', 'employed': '被雇佣'}
        if hit is None:
            log('启动检查: 当前没有进行中的活动，按最新配置继续调度')
            self._write_queue_status(tasks, order)
            return False
        kind, settled = hit
        name = names.get(kind, kind)
        if settled:
            # 结算页（上次活动已结束未收尾）：按"出门时等完了活动"的口径计数
            # （与 wait_busy_end → 场景 run() 的计数路径一致；含被雇佣自然结束结算页）
            count_cross(kind)
            if kind == 'school':
                self._career_check_due = True  # 一节课结算完，职业哨兵检查
            log(f'启动检查: 出门遇到{name}结算页，已收尾并计数')
        elif kind == 'employed':
            log('启动检查: 宠物被雇佣中，交给被雇佣检查/召回流程处理')
        elif scen.pending is not None:
            log(f'启动检查: 检测到正在{name}，已登记延时收尾'
                f'（{scen.pending["until"]:%H:%M:%S} 收尾），先调度其他任务')
        else:
            log(f'启动检查: 检测到正在{name}（未识别到剩余时间，没登记收尾），'
                f'先按队列调度（下一个主任务出门时会重新检测）')
        self._write_queue_status(tasks, order)
        return True

    def _pending_finish_first(self, tasks: dict | None = None) -> str | None:
        """主任务 pending 收尾优先：已到点立即收尾返回 'finish'；
        即将到点（<= PENDING_FINISH_HORIZON）返回 'wait'（本轮不执行任务，
        交给 _sleep_until_next 睡到收尾点，避免护理/好友护理等长支线挤占收尾）；
        无 pending 或还早返回 None。"""
        pend = self._main_pending_scen()
        if pend is None:
            return None
        wait = (pend.pending['until'] - datetime.now()).total_seconds()
        if wait <= 0:
            log(f"{pend.pending['desc']}: 已到收尾时间，优先收尾")
            done = pend.finish_pending()
            if done and pend is self.school:
                self._career_check_due = True  # 一节课结算完，职业哨兵检查
                self._wake_newyear_if_daily_needed(tasks, 'school')
            elif done and (pend is self.work or pend is self.hire_friend):
                self._wake_newyear_if_daily_needed(tasks, 'work')
            return 'finish'
        if wait <= PENDING_FINISH_HORIZON:
            log(f"{pend.pending['desc']}: 即将在 {wait:.0f}s 后收尾，先不执行其他任务")
            return 'wait'
        return None

    def _run_first_due(self, tasks: dict, order: list) -> bool:
        """按 order 扫描，执行第一个可执行的任务，返回是否执行了任务。
        被雇佣检查不在 tasks.order 里：到点优先于队列任务先检查。"""
        now = datetime.now()
        if self.employed_due():
            self._run_employed_check(tasks, order, now)
            return True
        # 主任务 pending 到点/即将到点：优先收尾，别让支线把收尾挤后几十秒
        pend_act = self._pending_finish_first(tasks)
        if pend_act == 'finish':
            return True
        if pend_act == 'wait':
            return False  # 本轮不执行任务 -> _sleep_until_next 睡到收尾点
        ctx: dict = {}  # 本轮循环的 点数/金币 缓存（_main_due 用）
        ny_course_tried = False
        for key in order:
            if (key in MAIN_TASK_KEYS and not ny_course_tried
                    and self._newyear_course_due(tasks)):
                ny_course_tried = True
                if self._run_newyear_course(tasks, order):
                    return True
            task = tasks[key]
            if not self._eligible(task, now):
                continue
            if not self._task_due(key, tasks, ctx):
                continue
            self._execute(task, tasks, now, order)
            return True
        if not ny_course_tried and self._newyear_course_due(tasks):
            if self._run_newyear_course(tasks, order):
                return True
        return False

    def _newyear_course_due(self, tasks: dict) -> bool:
        """宠物主任务空闲且「好事发生」开启了自动上限定课时，是否应优先上今天的限定课。"""
        ny_scen = getattr(self, 'newyear_event', None)
        if ny_scen is None or self._main_pending_scen() is not None or self.employed_window_active():
            return False
        t = tasks.get('newyear_event')
        if t is None or not t.cfg.enabled:
            return False
        ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
        if ev is None or not ev.enabled or not ev.auto_course:
            return False
        return ny_scen.has_pending_course()

    def _run_newyear_course(self, tasks: dict, order: list) -> bool:
        """优先执行一节「好事发生」7 日限定课（复用 school 场景的延时收尾与结算链路）。"""
        if (getattr(self.care.cfg.care, 'only_before_main', False)
                and tasks.get('care') is not None and tasks['care'].cfg.enabled):
            log('好事发生(限定课): 准备开始主任务，按需检查一次护理')
            self._run_care_once()
            tasks['care'].next_at = self._success_at(tasks['care'].cfg, datetime.now())

        def _wake_event(_course_name: str) -> None:
            self.newyear_event.last_run_at = None
            ev_task = tasks.get('newyear_event')
            if ev_task is not None:
                ev_task.dead = False
                ev_task.next_at = datetime.min
            self._career_check_due = True

        self._current_task = '好事发生'
        self._write_queue_status(tasks, order)
        try:
            for attempt in range(2):
                try:
                    return self.newyear_event.run_special_course(
                        school_scen=self.school,
                        on_course_finish=_wake_event,
                    )
                except StatBlocked as b:
                    if attempt == 0:
                        log(f'好事发生限定课: {b}，已护理完成，立即重试')
                        continue
                    log(f'好事发生限定课: 护理后仍受限（{b}），本次跳过并继续正常调度')
                    return False
                except AccountRestricted:
                    raise
                except Exception as e:  # noqa: BLE001 - 限定课异常不阻断常规主任务
                    log(f'好事发生限定课异常（不阻断常规调度）: {e}')
                    self._back_to_main('好事发生限定课异常后')
                    return False
            return False
        finally:
            self._current_task = None

    def _run_employed_check(self, tasks: dict, order: list, now: datetime) -> None:
        """被雇佣检查一轮：出门看是否被雇佣中，是则按 employed.action 召回处理。
        成功后按 employed.interval_seconds 间隔再次检查；失败延后重试。"""
        self._current_task = '被雇佣检查'
        self._write_queue_status(tasks, order)  # 检查期间 GUI 状态条显示"当前任务"
        try:
            try:
                self.run_one(self.employed, '被雇佣检查', fatal=False)
            except ScenarioFailed:
                at = now + timedelta(seconds=SIDE_TASK_RETRY_DELAY)
                self.retry_after['被雇佣'] = at
                log(f'被雇佣检查多次重试仍失败，延后到 {at:%H:%M} 重试，先执行其他任务')
                # 中断时页面可能停在出门页，先退回主页面再调度其他任务
                self._back_to_main('被雇佣检查失败后')
                return
            self._employed_last_check = datetime.now()
        finally:
            self._current_task = None

    # ---- 职业解锁哨兵（runs/career_unlock.json + 隐藏线解锁检测） ----

    def _career_startup_check_due(self) -> bool:
        """启动检查是否该跑：距上次检查超过 10 分钟才查（防频繁重启时重复耗时）。"""
        ccfg = getattr(self._last_cfg, 'career', None)
        if ccfg is None or not getattr(ccfg, 'watch', False):
            return False
        if self._career_last_check is None:
            return True
        return (datetime.now() - self._career_last_check).total_seconds() >= 600

    def _career_interval_due(self) -> bool:
        """兜底检查是否到点（每 check_interval_min 分钟一次；0 = 关闭兜底）。"""
        ccfg = getattr(self._last_cfg, 'career', None)
        if ccfg is None or not getattr(ccfg, 'watch', False):
            return False
        try:
            minutes = int(getattr(ccfg, 'check_interval_min', 0) or 0)
        except (TypeError, ValueError):
            minutes = 0
        if minutes <= 0:
            return False
        if self._career_last_check is None:
            return True
        return (datetime.now() - self._career_last_check).total_seconds() >= minutes * 60

    def _career_blocked_by_pending(self) -> bool:
        """收尾窗口（PENDING_FINISH_HORIZON 内即将到点）时不插检查，先收尾。"""
        pend = self._main_pending_scen()
        return (pend is not None and
                (pend.pending['until'] - datetime.now()).total_seconds()
                <= PENDING_FINISH_HORIZON)

    def _career_check(self, tasks: dict, order: list, reason: str) -> None:
        """职业解锁哨兵检查一轮：读职业树（三维同步 + 隐藏线解锁判定），失败只记日志。

        触发时机：每节课结算后 / 调度器启动时 / 每 check_interval_min 分钟兜底；
        发现解锁 → **就地推送通知**（飞书/Telegram/桌面/OnePush，见仪表盘设置页
        「通知」组）+ 记录事件（仪表盘横幅）+ 可选自动停止学习。
        """
        ccfg = getattr(self._last_cfg, 'career', None)
        if ccfg is None or not getattr(ccfg, 'watch', False):
            return
        targets = [t.strip() for t in str(getattr(ccfg, 'careers', '') or '').split(',')
                   if t.strip()] or list(TARGETS_DEFAULT)
        self._career_last_check = datetime.now()
        self._current_task = '职业解锁检查'
        self._write_queue_status(tasks, order)  # 检查期间 GUI 状态条显示当前动作
        try:
            result = check_career_tree(self.school, targets=targets, log=log)
        except Exception as e:
            result = {'ok': False, 'reason': f'{type(e).__name__}: {e}'}
            self._back_to_main(f'职业哨兵[{reason}]失败后')
        finally:
            self._current_task = None
            self._write_queue_status(tasks, order)
        try:
            touch_last_check()
        except Exception:
            pass
        if not result.get('ok'):
            log(f'职业哨兵[{reason}]: 本轮未完成（{result.get("reason") or "未知原因"}），跳过')
            return
        attrs = result.get('attrs') or {}
        states = result.get('states') or {}
        unlocks = result.get('unlocks') or {}
        attrs_txt = (f"力{attrs.get('力量','?')}/智{attrs.get('智力','?')}/魅{attrs.get('魅力','?')}"
                     if attrs else '三维未读到')
        if unlocks:
            log(f"职业哨兵[{reason}]: 检测到解锁 {'、'.join(unlocks.keys())} · {attrs_txt}")
            self._career_on_unlock(unlocks, attrs, result, tasks)
        else:
            locked_txt = '、'.join(t for t in targets if states.get(t, {}).get('state') == 'locked')
            unknown = [t for t in targets if states.get(t, {}).get('state') != 'locked']
            extra = f"（{'、'.join(unknown)} 本轮未读到）" if unknown else ''
            log(f'职业哨兵[{reason}]: 隐藏线未解锁（{locked_txt or "未读到"}）· {attrs_txt} {extra}'.rstrip())

    def _career_on_unlock(self, unlocks: dict, attrs: dict, result: dict,
                          tasks: dict | None = None) -> None:
        """解锁处理：通知入持久化队列 + 写事件文件，可选自动停止学习。

        后台通过 src/notify.py 发送（飞书 / Telegram / 桌面 / OnePush，
        在仪表盘设置页「通知」组配置）；送达后把事件的 notified_at 置上，避免
        外部脚本（历史上是 Hermes cron）重复推送。
        """
        shots = result.get('unlock_shots') or {}
        ccfg = getattr(self._last_cfg, 'career', None)
        stop = bool(getattr(ccfg, 'stop_study_on_unlock', True))
        data = load_unlock_data()
        known = {e.get('career') for e in data.get('events', [])}
        fresh = [(c, n) for c, n in unlocks.items() if c not in known]
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        for career, name in fresh:
            event = {
                'career': career, 'name': name, 'ts': now_str, 'attrs': attrs,
                'shot': shots.get(career), 'stopped': bool(stop), 'notified_at': None,
            }
            data['events'].append(event)
            log(f'🎉 职业解锁：「{career}」（见习·{name}）'
                + ('——已自动停止学习（职业哨兵触发）' if stop else ''))
        save_unlock_data(data)
        # Existing, unnotified events are also eligible; discovery is not delivery.
        for event in data.get('events', []):
            if event.get('notified_at'):
                continue
            if self._notify_career_unlock(event['career'], event.get('name') or '',
                                          event.get('attrs') or {}, event.get('shot'),
                                          bool(event.get('stopped'))):
                event['notified_at'] = notification_outbox.delivered_at(
                    f"career:{event['career']}")
        save_unlock_data(data)
        if stop and fresh:
            self._career_stop_study(tasks)

    def _notify_career_unlock(self, career: str, name: str, attrs: dict,
                              shot: str | None, stopped: bool) -> bool:
        """职业通知入队，返回是否已经送达；失败由后台退避重试。"""
        a = attrs or {}
        lines = [f'「{career}」已解锁（见习：{name}）',
                 '当前三维：力 {} / 智 {} / 魅 {}'.format(
                     a.get('力量', '?'), a.get('智力', '?'), a.get('魅力', '?'))]
        if stopped:
            lines.append('已自动停止学习（职业哨兵触发）——要接着学，在仪表盘设置里改回')
        image = None
        if shot:
            # 事件里存的是文件名（如 career_unlock_xxx.png），拼 runs/ 下绝对路径；
            # 万一存的是绝对路径则原样用。不用 pathlib：本文件没导入它。
            s = str(shot)
            p = PROJECT_ROOT / 'runs' / os.path.basename(s) if not s.startswith('/') else None
            if p is not None and p.exists():
                image = str(p)
            elif s.startswith('/') and os.path.exists(s):
                image = s
        try:
            key = f'career:{career}'
            notification_outbox.enqueue(key, 'career', '[QQ宠物·职业解锁]',
                                         '\n'.join(lines), image)
            self._retry_notifications()
            ok = bool(notification_outbox.delivered_at(key))
            log('职业哨兵: 解锁通知已推送' if ok else
                '职业哨兵: 解锁通知已入发送队列（失败会按退避间隔补发）')
            return ok
        except Exception as e:  # 通知失败绝不能影响调度
            log(f'职业哨兵: 解锁通知发送异常: {e}')
            return False

    def _career_stop_study(self, tasks: dict | None = None) -> None:
        """哨兵触发：关闭学习任务（写 config.yaml，下一轮热加载生效；仪表盘可见）。"""
        try:
            import src.settings as S
            raw = S.load_raw()
            S.set_value(raw, 'tasks.school.enabled', False)
            S.save_raw(raw)
            log('职业哨兵: 学习任务已停止（设置页「只打工不学习」开关=开；'
                '要恢复学习在仪表盘设置里关掉它即可）')
        except Exception as e:
            log(f'职业哨兵: 停止学习写入配置失败: {e}')
            return
        if tasks:
            t = tasks.get('school')
            if t is not None:
                t.cfg.enabled = False  # 内存副本同步：本循环内立即不再调度学习

    def _execute(self, task: _QueueTask, tasks: dict, now: datetime,
                 order: list) -> None:
        """执行一个任务一轮，按结果更新退避/不可继续状态。"""
        self._current_task = task.name
        self._write_queue_status(tasks, order)  # 执行期间 GUI 状态条显示"当前任务"
        try:
            self._execute_body(task, tasks, now)
        finally:
            self._current_task = None

    def _execute_body(self, task: _QueueTask, tasks: dict, now: datetime) -> None:
        """任务执行主体（_execute 包了当前任务状态展示）。"""
        cfg = task.cfg
        if task.key == 'care':
            # 护理检查异常直接抛给外层走重启恢复（同 legacy）
            self._run_care_once()
            task.next_at = self._success_at(cfg, now)
            return
        if (task.key in MAIN_TASK_KEYS
                and getattr(self.care.cfg.care, 'only_before_main', False)
                and tasks.get('care') is not None and tasks['care'].cfg.enabled):
            log(f'{task.name}: 准备开始主任务，按需检查一次护理')
            self._run_care_once()
            tasks['care'].next_at = self._success_at(tasks['care'].cfg, datetime.now())
        scen = {'adventure': self.adventure, 'visit': self.visit, 'touch': self.touch,
                'pk': self.pk, 'daily_gift': self.daily_gift,
                'newyear_event': getattr(self, 'newyear_event', None),
                'hire_friend': self.hire_friend, 'friend_care': self.friend_care,
                'gift_bag': self.gift_bag,
                'school': self.school, 'work': self.work}[task.key]
        if task.key == 'hire_friend':
            # 调度间隔从实际执行起算（不在 hire_friend_due 判定里记：_main_choice
            # 每轮会被同组任务的扫描重复评估，查询副作用会把雇佣好友卡死）
            self.hire_friend.last_hire_at = datetime.now()
        # 发起让路的源任务重新开跑时，清掉上一轮的优先任务登记（若再次让路会在下方重新登记）；
        # 无截止时间的一次性 prefer 在被选中执行时清掉
        if (getattr(self, '_prefer_source', '') == task.key
                or (getattr(self, '_prefer_task', '') == task.key
                    and getattr(self, '_prefer_until', None) is None)):
            self._clear_prefer()
        try:
            produced = self.run_one(scen, task.name, fatal=task.key in ('school', 'work'))
        except PKDeferred:
            self._fail_task(task, now, 'PK 结果连续超时，临时推迟')
            self._back_to_main('PK 推迟后')
            return
        except TaskDeferred as d:
            # 场景主动延后（如雇佣好友发现宠物正在打工/学习/冒险/被雇佣中）：
            # 到 until 再调度，不算失败。**reason 要留下**——它是"为什么在等"的
            # 唯一具体来源（如"想雇的「墨瞳」正打工中"），写进队列状态给仪表盘显示，
            # 否则界面只能说一句笼统的"等待下一项任务"。
            task.next_at = d.until
            task.defer_reason = d.reason
            task.failed_backoff = False
            prefer = getattr(d, 'prefer', '')
            if prefer:
                # 场景要求"让路期间优先去做某事"（如"去冒险"这个选项）：登记下来，
                # 在 d.until 到期前（或本任务重新执行前）由 _main_choice 插到主任务组最前面；
                # 它当下不可执行（冒险有时间窗/次数限制）时忽略并记日志，退回正常顺序。
                self._prefer_task = prefer
                self._prefer_note = getattr(d, 'note', '')
                self._prefer_until = d.until
                self._prefer_source = task.key
                self._prefer_logged = False
                log(f'{task.name}: 已登记让路期间优先执行 '
                    f'{TASK_NAMES.get(prefer, prefer)}（{self._prefer_note or "无说明"}）')
            log(f'{task.name}: {d}，先执行其他任务')
            self._back_to_main(f'{task.name} 延后后')
            return
        except ScenarioFailed:
            self._fail_task(task, now, f'{task.name} 多次重试仍失败')
            if task.key in SIDE_TASK_KEYS:
                # 中断时页面可能停在好友页，先退回主页面再调度其他任务
                self._back_to_main(f'{task.name} 失败后')
            return
        if produced:
            task.defer_reason = ''  # 跑成功了，延后原因作废
            task.failed_backoff = False
            if getattr(scen, 'pending', None) is not None:
                # 延时收尾（pending）的任务节奏由 pending.until 控制：next_at 立即到期，
                # 结算完成的同一轮调度就能接力下一个主任务；若按 success_interval
                # 从出发起算，活动短于 success_interval 时结算后会凭空多等
                task.next_at = now
            else:
                task.next_at = self._success_at(cfg, now)
                if task.key == 'gift_bag':
                    self._schedule_next_gift_bag(datetime.now())
                if task.key == 'school':
                    # 一节课在本轮内完整结算（无延时收尾）→ 职业哨兵检查
                    self._career_check_due = True
        else:
            task.dead = True
            log(f'{task.name} 当天不可继续')

    def _success_at(self, cfg: TaskItemConfig, now: datetime) -> datetime:
        """成功后的下次可执行时间：success_interval，interval 触发再叠加最小执行间隔与随机延迟。"""
        secs = cfg.success_interval
        if cfg.trigger == 'interval':
            secs = max(secs, cfg.interval_seconds)
        sched = getattr(getattr(self, '_last_cfg', None), 'schedule', None)
        jitter_max = max(0, int(getattr(sched, 'task_jitter_max', 0) or 0))
        if jitter_max > 0:
            secs += pick_interval(0, jitter_max)
        return now + timedelta(seconds=secs)

    def _handle_quiet_hours(self, tasks: dict, order: list) -> bool:
        """检查是否处于定时休眠时段；若在休眠内则更新状态并短睡（支持配置热修改立即唤醒）。"""
        sched = getattr(getattr(self, '_last_cfg', None), 'schedule', None)
        if sched is None:
            return False
        now = datetime.now()
        win = self._quiet_tracker.active_window(
            now,
            bool(getattr(sched, 'quiet_enabled', False)),
            str(getattr(sched, 'quiet_range', '') or ''),
            int(getattr(sched, 'quiet_jitter_min', 0) or 0),
        )
        if win is None:
            if self._quiet_logged is not None:
                log('定时休眠结束，恢复任务调度')
                self._quiet_logged = None
            return False
        q_start, q_end = win
        if self._quiet_logged != win:
            self._quiet_logged = win
            log(f'进入定时休眠（{q_start:%H:%M} ~ {q_end:%H:%M}），暂停自动操作，到点自动恢复')
        save_queue_status({
            'current': '',
            'note': f'定时休眠中（{q_start:%H:%M}~{q_end:%H:%M}）',
            'pending': '',
            'pending_key': '',
            'next': '休眠唤醒',
            'next_reason': f'定时休眠中（{q_start:%H:%M}~{q_end:%H:%M}，到点自动恢复）',
            'next_at': q_end.strftime('%H:%M:%S'),
            'next_ts': q_end.timestamp(),
            'ready': 0,
            'waiting': 0,
            'tasks': {k: {'state': 'waiting', 'next': q_end.strftime('%Y-%m-%d %H:%M:%S')} for k in order},
            'pid': os.getpid(),
            'started': self._run_started_ts,
            'updated': now.strftime('%H:%M:%S'),
        })
        delta = (q_end - now).total_seconds()
        sleep_interruptible(min(max(1.0, delta), QUEUE_POLL_INTERVAL))
        return True

    def _fail_task(self, task: _QueueTask, now: datetime, reason: str) -> None:
        """任务失败退避：延后 failure_interval 秒重试，先执行其他任务。"""
        at = now + timedelta(seconds=task.cfg.failure_interval)
        task.next_at = at
        task.defer_reason = ''  # 这次不是"主动延后"，等待原因改由退避文案表达
        task.failed_backoff = True
        log(f'{reason}，延后到 {at:%H:%M} 重试，先执行其他任务')

    def _back_to_main(self, stage: str) -> None:
        """支线任务中断后退回主页面（页面可能停在好友页），失败只记日志。"""
        try:
            self.school.ensure_main_page()
        except Exception as e:
            log(f'{stage}回主页面失败: {e}')

    # ---- 队列状态（GUI 状态条） ----

    def _throttle_reason(self, key: str) -> str:
        """被"场景级节流"挡住的任务，具体在等什么（护理/好友护理/福袋按各自 interval 巡检）。"""
        if key == 'care':
            if getattr(self.care.cfg.care, 'only_before_main', False):
                return '已设为仅在主任务前按需检查'
            secs = int(getattr(self.care.cfg.care, 'interval_seconds', 0) or 0)
            hi = int(getattr(self.care.cfg.care, 'interval_max_seconds', 0) or 0)
            if hi > secs > 0:
                return f'护理间隔未到（每 {secs}~{hi} 秒随机巡检）'
            return f'护理间隔未到（每 {secs} 秒巡检一次）' if secs else '护理间隔未到'
        if key == 'friend_care':
            return '好友护理间隔未到（按巡检间隔）'
        if key == 'gift_bag':
            secs = int(getattr(self.gift_bag.cfg.gift_bag, 'interval_seconds', 0) or 0)
            hi = int(getattr(self.gift_bag.cfg.gift_bag, 'interval_max_seconds', 0) or 0)
            if hi > secs > 0:
                return f'福袋扫描间隔未到（每 {secs // 60}~{hi // 60} 分钟随机一次）'
            return f'福袋扫描间隔未到（每 {secs // 60} 分钟一次）' if secs else '福袋扫描间隔未到'
        if key == 'newyear_event':
            ny_scen = getattr(self, 'newyear_event', None)
            ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
            secs = int(getattr(ev, 'interval_seconds', 0) or 0)
            return f'好事发生巡检间隔未到（每 {max(1, secs // 60)} 分钟一次）' if secs else '好事发生巡检间隔未到'
        return '按间隔巡检，未到下一次执行时间'

    def _write_queue_status(self, tasks: dict, order: list) -> None:
        """把队列状态写 runs/queue_status.json，供 GUI 日志页状态条显示。

        待执行 = 启用且未结束、在等退避/每日窗口的任务数（到了时间点待执行），
        主任务组 pending（进行中活动延时收尾）也算一个待执行项；
        等待中 = 启用且未结束、当前通过 _eligible（时间窗/trigger 窗口/退避）、
        等待调度器轮到它的任务数；
        下一任务 = 最近等待点（退避时间/下一个每日时间点/pending 收尾时间）对应的任务。
        tasks 字段按任务记录状态（GUI"调度"选项卡用）：disabled/dead/ready/waiting
        + 下次执行时间（dead 的 daily 任务取下一个每日时间点）。
        """
        now = datetime.now()
        ready = waiting = 0
        next_at = None
        next_name = ''
        # "为什么在等"（人类可读）：与 next_name 一起被最近的等待点覆盖，
        # 仪表盘的"等待中"下面直接显示这句，不再只说一句"等待下一项任务"
        next_reason = ''
        # "真正卡住的是什么"：场景主动延后的原因（如"宠物被雇佣中"）**不该被最近
        # 等待点盖掉** —— 护理这类 60 秒一轮的任务永远是最远的等待点，只看它就会
        # 一直显示"等护理到点"，而主任务其实在等雇佣结束（用户实报）。所以单独记
        # 一条：所有 defer 原因里**到期最早**的那个（= 最早能恢复干活的时间）。
        defer_block = ''
        defer_until = None
        task_states = {}
        for key in order:
            task = tasks[key]
            cfg = task.cfg
            if not cfg.enabled:
                task_states[key] = {'state': 'disabled', 'next': ''}
                continue
            if task.dead:
                # daily 任务在下一个每日时间点复活，也算下次执行时间
                nxt = (self._next_daily_time(cfg.daily_times, now)
                       if cfg.trigger == 'daily' else None)
                task_states[key] = {'state': 'dead',
                                    'next': nxt.strftime('%Y-%m-%d %H:%M:%S') if nxt else ''}
                continue
            # 每日配额已完成（踩踩/PK/冒险当天次数已满）：显示"今日完成"，不再计入待执行/等待中。
            # 判定统一走 _task_done_today() —— 这里原先内联了一份，且**漏了 _dead**，
            # 导致"某场景当天被标记 dead 后，调度器不执行、界面却仍显示待执行"的哑火
            # （见 docs/review/06-后端架构拆分.md B/G 节）。
            quota_done = self._task_done_today(key, tasks)
            if quota_done:
                nxt = (self._next_daily_time(cfg.daily_times, now)
                       if cfg.trigger == 'daily' else None)
                task_states[key] = {'state': 'done',
                                    'next': nxt.strftime('%Y-%m-%d %H:%M:%S') if nxt else ''}
                continue
            # 场景级开关关闭（好友护理/雇佣好友模块开关）：显示"已禁用"而不是可执行
            if key == 'care' and getattr(self.care.cfg.care, 'only_before_main', False):
                task_states[key] = {'state': 'waiting', 'next': ''}
                continue
            if key == 'friend_care':
                fc = self.friend_care.cfg.friend_care
                if not fc.enabled or not fc.friend_name.strip():
                    task_states[key] = {'state': 'disabled', 'next': ''}
                    continue
            if key == 'gift_bag':
                if not self.gift_bag.cfg.gift_bag.enabled:
                    task_states[key] = {'state': 'disabled', 'next': ''}
                    continue
            if key == 'newyear_event':
                ny_scen = getattr(self, 'newyear_event', None)
                ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
                if ev is None or not ev.enabled:
                    task_states[key] = {'state': 'disabled', 'next': ''}
                    continue
            if key == 'hire_friend':
                hf = self.hire_friend.cfg.hire_friend
                if not hf.enabled or not hf.times_per_day or not hf.friend_name.strip():
                    task_states[key] = {'state': 'disabled', 'next': ''}
                    continue
            if self._eligible(task, now):
                # 场景级节流再挡一层：护理/好友护理/福袋的真实节奏在场景级
                # （care_due / friend_care_due / gift_bag_due = 各自 last + interval），
                # 只看 _eligible 会把"被自己间隔挡着"的任务误标成"现在就能跑"
                # （实测：好友护理 600s、福袋 1800s 被标成"可执行"，而调度器其实在睡）。
                try:
                    throttled_until = self._scen_throttle_next(key)
                except Exception:
                    throttled_until = None
                if throttled_until is not None and throttled_until > now:
                    ready += 1
                    task_states[key] = {'state': 'waiting',
                                        'next': throttled_until.strftime('%Y-%m-%d %H:%M:%S')}
                    if next_at is None or throttled_until < next_at:
                        next_at, next_name = throttled_until, task.name
                        next_reason = f'{task.name}：{self._throttle_reason(key)}'
                    continue
                # 现在就能跑、在等调度器轮到 -> 等待中
                waiting += 1
                task_states[key] = {'state': 'ready', 'next': ''}
                continue
            # 在等退避/每日时间点 -> 待执行
            ready += 1
            # 最近的等待点：退避时间 / 下一个每日时间点
            cand = task.next_at if task.next_at > now else None
            nxt = None
            if cfg.trigger == 'daily':
                nxt = self._next_daily_time(cfg.daily_times, now)
                if nxt and (cand is None or nxt < cand):
                    cand = nxt
            task_states[key] = {'state': 'waiting',
                                'next': cand.strftime('%Y-%m-%d %H:%M:%S') if cand else ''}
            # 场景主动延后的原因单独收集：它回答的是"为什么整体停摆"，与
            # next_at 是不是最近无关（宠物被雇佣时 work/school 的到期点比护理晚得多）
            if cand and task.defer_reason and (defer_until is None or cand < defer_until):
                defer_until = cand
                defer_block = f'{task.name}：{task.defer_reason}'
            if cand and (next_at is None or cand < next_at):
                next_at, next_name = cand, task.name
                # 最近等待点的原因（没有 defer 原因时它才上台）
                if task.defer_reason:
                    next_reason = f'{task.name}：{task.defer_reason}'
                elif nxt is not None and cand == nxt:
                    next_reason = f'{task.name}：等每日时间点 {nxt:%H:%M}'
                else:
                    next_reason = f'{task.name}：上次未成功，退避重试中'
        pend = self._main_pending_scen()
        pending_desc = ''
        pending_key = ''
        if pend is not None:
            # pending 在等收尾时间，也算待执行
            ready += 1
            pending_desc = pend.pending['desc']
            pending_key = self._main_pending_key()
            until = pend.pending['until']
            if next_at is None or until < next_at:
                next_at, next_name = until, f'{pending_desc}收尾'
                next_reason = f'{pending_desc}：进行中，等结算完收尾'
        # "为什么在做这件事"（给仪表盘）：只在**当前执行的正是那个让路优先任务**时挂出去，
        # 任务一换就清掉（否则"冒险中"下面会挂着过期的说明）
        note_now = (self._active_note
                    if self._current_task == TASK_NAMES.get('adventure') else '')
        if not note_now:
            self._active_note = ''
        save_queue_status({
            'current': self._current_task or '',
            'note': note_now,
            'pending': pending_desc,
            'pending_key': pending_key,
            'next': next_name,
            # "为什么在等"的人类可读原因（如「雇佣好友：想雇的「墨瞳」正打工中
            # （不换人，等到空闲再雇）」）—— 仪表盘的"等待中"下面直接显示这句
            # 优先说"真正卡住的"（场景延后原因），没有才退回最近等待点的原因
            'next_reason': defer_block or next_reason,
            'next_at': next_at.strftime('%H:%M:%S') if next_at else '',
            # 时间戳：GUI 每 5 秒刷新时算"剩余xx秒"倒计时用
            'next_ts': next_at.timestamp() if next_at else 0,
            'ready': ready,
            'waiting': waiting,
            'tasks': task_states,
            # pid + 运行启动时间：消费端（GUI/仪表盘）据此判断"这份状态是不是
            # 当前这个调度器写的"——否则重启后会继续显示上一轮的"上课（进行中）"
            # （重启后新进程跑完第一个任务前不写新状态，用户实报的 bug）
            'pid': os.getpid(),
            'started': self._run_started_ts,
            'updated': now.strftime('%H:%M:%S'),
        })

    # ---- 等待 ----

    def _adventure_done(self, tasks: dict) -> bool:
        """冒险今天是否已结束：不可继续 / 未配置次数 / 当天次数已满。
        只看配额不看 start_time——主任务没结束就不退出调度器，等冒险到点。"""
        if self._dead(tasks, 'adventure') or not self.adventure_times:
            return True
        _, done, _ = load_progress(ADVENTURE_PROGRESS_FILE, quiet=True)
        return done >= self.adventure_times

    def _hire_friend_done(self, tasks: dict) -> bool:
        """雇佣好友今天是否已结束：不可继续 / 未启用或未配置 / 当天次数已满。
        只看配额不看 start_time——主任务没结束就不退出调度器，等雇佣到点。"""
        if self._dead(tasks, 'hire_friend'):
            return True
        hf = self.hire_friend.cfg.hire_friend
        if not hf.enabled or not hf.times_per_day or not hf.friend_name.strip():
            return True
        _, done, _ = load_progress(HIRE_FRIEND_PROGRESS_FILE, quiet=True)
        return done >= hf.times_per_day

    def _task_done_today(self, key: str, tasks: dict) -> bool:
        """**唯一**的"某个任务今天是否已完成"判定 —— 调度与显示共用同一份口径。

        背景（docs/review/06-后端架构拆分.md B/G 节）：这个判断原先有两份实现，
        口径还不一致：
          · `_main_finished()`（调度用）算了 `_dead(tasks, key)`；
          · `_write_queue_status()` 内联的那份（**显示用**）**漏了 `_dead`**。
        后果是哑火：某场景当天被标记 dead 后，调度器不再执行它，但界面的
        "待执行/等待中"仍把它算作可跑 —— 用户看到"应该在做却一直不动"。

        现在两边都调这里，口径不可能再漂移。注意 `_main_finished` 里 fatigue 是
        作为公共因子处理的（"只第二层才算当天结束"），这里按任务各自的口径判定，
        与它合并后语义不变。
        """
        if self._dead(tasks, key):
            return True
        if key == 'visit':
            if not self.visit_times:
                return False
            _, done, _ = load_progress(VISIT_PROGRESS_FILE, quiet=True)
            return done >= self.visit_times and exp_daily_done()
        if key == 'pk':
            if not self.pk_times:
                return False
            _, done, _ = load_progress(PK_PROGRESS_FILE, quiet=True)
            return done >= self.pk_times
        if key == 'adventure':
            return self._adventure_done(tasks)
        if key == 'hire_friend':
            return self._hire_friend_done(tasks)
        if key == 'school':
            # 疲劳提示 / 学习配额满 / 合计达上限：今天不再学习，显示"今日完成"
            study_s, work_s = self._load_durations()
            return (self._fatigue_skip(study_s, work_s)
                    or self._quota_over(study_s, self.study_quota_hours)
                    or self._duration_over(study_s, work_s))
        if key == 'work':
            # 疲劳提示 / 打工配额满 / 打工停止时长已达：明天时长清零后恢复
            study_s, work_s = self._load_durations()
            return (self._fatigue_skip(study_s, work_s)
                    or self._quota_over(work_s, self.work_quota_hours)
                    or self._work_over(study_s, work_s))
        return False

    def _main_finished(self, tasks: dict) -> bool:
        """主任务组（冒险/学习/打工/雇佣好友）今天是否已全部结束：
        学习不可继续或学习工作时长达上限，打工不可继续，冒险/雇佣好友当天结束，
        且组内没有进行中的 pending（pending 未收尾不能退出，否则丢失计数）。"""
        if self._main_pending_scen() is not None:
            return False
        study_s, work_s = self._load_durations()
        fatigue = self._fatigue_skip(study_s, work_s)  # 只第二层才算当天结束
        school_done = (fatigue or self._dead(tasks, 'school')
                       or self._quota_over(study_s, self.study_quota_hours)
                       or self._duration_over(study_s, work_s))
        work_done = (fatigue or self._dead(tasks, 'work')
                     or self._quota_over(work_s, self.work_quota_hours)
                     or self._work_over(study_s, work_s))
        return (school_done and work_done
                and self._adventure_done(tasks) and self._hire_friend_done(tasks))

    def _scen_throttle_next(self, key: str):
        """护理/好友护理/福袋的"下次可执行时间"（各自 last + interval）；其它任务返回 None。

        **纯查询、无副作用**（只读场景上的 last_* 时间戳与配置间隔）。
        存在的意义：这三个任务的真实节流在**场景级**（`care_due` / `friend_care_due` /
        `gift_bag_due`），而队列级 `_eligible` 只看退避/时间窗/开关 ——
        两处间隔不一致时（如 friend_care 队列 success_interval 已过、场景间隔 600s 未到），
        队列状态会把它们误标成"现在就能跑"，GUI 显示"可执行"却一直不动。
        """
        now = datetime.now()
        rng = None                      # 场景自己的时间段（见下）
        if key == 'care':
            if getattr(self.care.cfg.care, 'only_before_main', False):
                return None
            return self._care_next_at()
        elif key == 'friend_care':
            fc = self.friend_care.cfg.friend_care
            if not fc.enabled or not fc.friend_name.strip():
                return None
            last = getattr(self.friend_care, 'last_care_at', None)
            iv = max(0, int(getattr(fc, 'interval_seconds', 1800) or 0))
            rng = getattr(fc, 'time_range', '') or ''
        elif key == 'gift_bag':
            gb = self.gift_bag.cfg.gift_bag
            if not gb.enabled:
                return None
            due = self._gift_bag_next_at()
            rng = getattr(gb, 'time_range', '') or ''
            last = iv = None
        elif key == 'newyear_event':
            ny_scen = getattr(self, 'newyear_event', None)
            ev = getattr(getattr(ny_scen, 'cfg', None), 'newyear_event', None)
            if ny_scen is None or ev is None or not ev.enabled:
                return None
            last = getattr(ny_scen, 'last_run_at', None)
            iv = max(0, int(getattr(ev, 'interval_seconds', 1800) or 0))
            return (last + timedelta(seconds=iv)) if last is not None else None
        elif key == 'hire_friend':
            hf = self.hire_friend.cfg.hire_friend
            rng = getattr(hf, 'time_range', '') or ''
            last = iv = None
        else:
            return None
        if key != 'gift_bag':
            due = None
        if last is not None and iv is not None:
            due = last + timedelta(seconds=iv)
        # **场景自己的时间段也要算进来**：队列级 _eligible 只看 tasks.*.enabled_time_range
        #（默认空 = 不限），场景的 time_range 它不看 —— 于是"现在在窗口外"的任务被标成
        # 可执行、界面上什么状态都没有（实测：凌晨 3 点福袋显示可执行，而它的窗口是
        # 08:00-23:59，用户问"福袋为什么什么状态都没有"）。窗口外 → 下一个开始时间。
        if rng:
            try:
                start, end = parse_time_range(rng)
            except ValueError:
                start = end = None
            if start is not None and not in_time_range(now.time(), start, end):
                nxt_open = now.replace(hour=start.hour, minute=start.minute,
                                       second=0, microsecond=0)
                if nxt_open <= now:
                    nxt_open += timedelta(days=1)
                if due is None or nxt_open > due:
                    due = nxt_open
        return due

    def _sleep_until_next(self, tasks: dict, order: list) -> bool:
        """没有任务可执行时的等待：睡到最近的等待点（退避/每日窗口/pending 收尾时间），
        上限 QUEUE_POLL_INTERVAL 短轮询（顺带热加载配置）。
        主任务当天结束后只等支线任务的失败退避，没有则返回 False（正常结束）。"""
        now = datetime.now()
        if self._main_finished(tasks):
            # 主任务当天结束后：只要还有"启用且未判死"的任务，就按 QUEUE_POLL_INTERVAL
            # 轮询留守（护理 60s / 好友护理 120s / 每日支线到点重开 / 次日打工都靠它接力）。
            # 不能按 task.next_at 算“下一个执行点”——interval 任务的 next_at 只是退避
            # 下限，真实节奏还叠加任务 interval_seconds 与场景级节流（care_due /
            # friend_care_due）：前者会把"现在"当成执行点导致 1 秒自旋刷屏，后者的
            # 漏算会误判“没有任务了”直接退出——work_stop 打满 12 小时后每天必然走到
            # 该分支，实测曾把调度器整个关停（护理/踩踩/PK/次日冒险全部停摆）。
            if not any(tasks[k].cfg.enabled and not tasks[k].dead for k in order):
                log('冒险/学习/打工/雇佣好友都已达当天上限，结束')
                return False
            if (self._idle_logged_at is None
                    or (now - self._idle_logged_at).total_seconds() > 600):
                self._idle_logged_at = now
                log('主任务组当天已结束，调度器留守轮询（护理/支线/次日任务接续中）')
            sleep_interruptible(QUEUE_POLL_INTERVAL)
            return True
        future = []
        for key in order:
            task = tasks[key]
            cfg = task.cfg
            if not cfg.enabled:
                continue
            if not task.dead and task.next_at > now:
                future.append(task.next_at)
            if cfg.trigger == 'daily':
                # dead 的 daily 任务在下一个每日时间点复活，也算等待点
                nxt = self._next_daily_time(cfg.daily_times, now)
                if nxt:
                    future.append(nxt)
        # 主任务组 pending（进行中活动）的收尾时间也是等待点
        for scen in (self.adventure, self.school, self.hire_friend, self.work):
            if scen.pending is not None and scen.pending['until'] > now:
                future.append(scen.pending['until'])
        if future:
            delta = (min(future) - now).total_seconds()
            sleep_interruptible(min(max(1.0, delta), QUEUE_POLL_INTERVAL))
        else:
            sleep_interruptible(QUEUE_POLL_INTERVAL)
        return True


def run_test(name: str) -> None:
    """单模块测试：coins / recover 或 <school|work>.<方法名>（手机需已在对应界面）。"""
    if name == 'coins':
        sc = SchoolScenario()  # 任意场景实例，仅借用设备与主页面导航
        sc.ensure_main_page()
        coins = read_coins(sc.screen())
        log(f'金币数量: {coins if coins is not None else "识别失败"}')
        return
    if name == 'recover':
        # 异常恢复链路：adb reboot -> 启动 QQ -> 点 Q宠-* 入口回宠物页面
        sc = SchoolScenario()  # 任意场景实例，仅借用 adb 连接
        reenter_pet(sc.dev.adb)
        log('recover 测试完成')
        return
    if name == 'opener':
        # 模拟器：opener 一次性初始化 SDK 后 root am start 直开宠物主页（绕过空搜索入口）
        from src.opener import open_pet_page as _open
        cfg = load_config()
        _open(serial=cfg.adb.device_serial or None, adb_path=find_adb(cfg.adb.path))
        log('opener 测试完成：宠物主页已打开')
        return

    if name == 'career.check':
        # 职业树检查（不启动调度器；手机需能回宠物主页面）：
        # 主页面 → 出门 → 小镇 → 职业树，读三维 + 判定三条隐藏线是否解锁
        from src.career_watch import check_career_tree as _check, TARGETS_DEFAULT as _CT
        cfgc = load_config().career
        targets = [t.strip() for t in str(getattr(cfgc, 'careers', '') or '').split(',')
                   if t.strip()] or list(_CT)
        sc = SchoolScenario()
        sc.ensure_main_page()
        result = _check(sc, targets=targets, log=log)
        log(f'职业树检查: ok={result.get("ok")} reason={result.get("reason")} '
            f'attrs={result.get("attrs")} states={result.get("states")} '
            f'unlocks={result.get("unlocks")}')
        return

    scen_name, _, method = name.partition('.')
    scenarios = {'school': SchoolScenario, 'work': WorkScenario,
                 'adventure': AdventureScenario, 'care': CareScenario,
                 'visit': VisitScenario, 'touch': TouchScenario, 'pk': PKScenario,
                 'friend_care': FriendCareScenario, 'hire_friend': FriendHireScenario,
                 'gift_bag': GiftBagScenario, 'daily_gift': DailyGiftScenario,
                 'newyear_event': NewYearEventScenario}
    if scen_name not in scenarios or not method:
        raise ValueError(f'--test 参数无效: {name!r}，应为 coins / recover 或 school./work./adventure./care./friend_care. 开头的方法名')
    scen = scenarios[scen_name]()
    fn = getattr(scen, method, None)
    if not callable(fn):
        raise ValueError(f'{scen_name} 场景没有方法: {method!r}')
    log(f'单测 {name} ...')
    result = fn()
    log(f'{name} 返回: {result}')


#: 单实例登记文件（调度器自己写；仪表盘/GUI 靠它判"是否已在运行"，见 src/instance.py）
RUNNER_PID_FILE = PROJECT_ROOT / 'runs' / 'runner.pid'


def _acquire_single_instance() -> dict | None:
    """抢占调度器单实例位；已被别的活进程占着就返回它的信息（调用方报错退出）。"""
    return instance.acquire(RUNNER_PID_FILE, argv=sys.argv)


def run_scheduler(use_opener: bool, opener_serial: str | None = None,
                  skip_opener: bool = False) -> None:
    """按 config.yaml 的 runner.engine 选择调度引擎运行（控制台与 GUI 打包后的
    --runner 子进程共用，保证两边引擎一致）。"""
    # 单实例守卫放最前面：多开调度器会同时操作同一部手机（三个进程抢一部手机 → 页面/进度
    # 全乱），详见 src/instance.py 的说明（原仪表盘的判活方式依赖 ps，受限环境里会失效）。
    # --test 单测不走这里（run_test 分支），不会被守卫挡住。
    other = _acquire_single_instance()
    if other:
        log(f'已有调度器在运行（PID {other["pid"]}），本次启动直接退出 —— 防止多实例同时操作手机')
        raise SystemExit(2)
    atexit.register(instance.clear_pidfile, RUNNER_PID_FILE, os.getpid())
    engine = str(getattr(load_config().runner, 'engine', 'task_queue')).strip()
    if engine not in ('task_queue', 'legacy'):
        log(f'runner.engine 配置无效: {engine!r}，使用默认 task_queue')
        engine = 'task_queue'
    log(f'调度引擎: {engine}')
    if engine == 'task_queue':
        # 立刻把队列状态重置为"启动检查中"（带本次 PID）：否则重启后 GUI/仪表盘
        # 会继续读上一轮写的"上课（进行中）"，直到新进程跑完第一个任务才被覆盖
        mark_starting(os.getpid())
    # 模拟器模式标记：visit 等场景据此走 am start 好友入口分支（src/opener.py）
    opener.EMULATOR_MODE = use_opener
    runner_cls = TaskQueueRunner if engine == 'task_queue' else Runner
    runner_cls(use_opener=use_opener, opener_serial=opener_serial,
               skip_opener=skip_opener).run()


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser(description='统一执行器：按金币调度学习/打工')
    ap.add_argument('--test', metavar='TARGET',
                    help='单模块测试: coins / recover / opener 或 school.<方法名> / work.<方法名>')
    ap.add_argument('--emulator', action='store_true',
                    help='模拟器模式：用 qqpet-module-opener 打开宠物主页（绕过空搜索入口）')
    ap.add_argument('--no-emulator', action='store_true',
                    help='强制关闭模拟器模式（打包的模拟器版默认开启时用）')
    ap.add_argument('--emulator-device', metavar='SERIAL',
                    help='模拟器 ADB 地址（如 127.0.0.1:7555），默认用 config 的 adb.device_serial')
    ap.add_argument('--skip-opener', action='store_true',
                    help='宠物主页已打开（如 GUI 手动重启刚恢复完），启动时跳过 opener 打开')
    args = ap.parse_args()

    if args.test:
        # 单测也同步模拟器模式标记（visit 等场景走 am start 好友入口分支）
        opener.EMULATOR_MODE = args.emulator or (is_emulator_build() and not args.no_emulator)
        run_test(args.test)
    else:
        if args.emulator:
            use_opener = True
        elif args.no_emulator:
            use_opener = False
        else:
            use_opener = is_emulator_build()  # 打包的模拟器版默认开启
        try:
            run_scheduler(use_opener, args.emulator_device, skip_opener=args.skip_opener)
        except KeyboardInterrupt:
            log('手动停止')
            mark_stopped()  # 手动 Ctrl-C 停止：队列状态标"已停止"，别留"进行中"
        except SystemExit:
            # 调度器自身的退出语义（如主任务失败告警退出）：把队列状态标成"已停止"，
            # 否则 GUI/仪表盘还留着上一轮的"进行中"
            mark_stopped()
            raise
        except BaseException as e:  # noqa: BLE001 - 启动/运行期崩溃都要在日志里留痕
            # 顶层崩溃原先只把 traceback 写进 stderr（runs/runner_console.log），而仪表盘
            # "实时日志"读的是 runs/logs/<date>.log —— 手机上看不到任何崩溃原因，只能人肉
            # 翻文件（实测 09-23 00:14 启动失败排查踩过）。逐行 log 让每行都带时间戳。
            log(f'调度器异常退出: {type(e).__name__}: {e}')
            for tb_line in traceback.format_exc().rstrip().splitlines():
                log(f'  {tb_line}')
            mark_stopped()
            raise
        else:
            # 正常跑完退出（如任务全部结束）：同样别留"进行中"给界面
            mark_stopped()
