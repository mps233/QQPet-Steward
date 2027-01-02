"""配置加载：config.yaml，以及 adb 路径定位。

路径规划（兼顾 PyInstaller 打包）：
- APP_ROOT：可写数据根目录；QQPET_DATA_DIR 可覆盖，macOS 打包版默认使用用户应用数据目录。
  config.yaml、runs/（进度、日志）都放在这里。
- RESOURCE_ROOT：只读资源根目录。打包后是 PyInstaller 解压目录（sys._MEIPASS），
  scrcpy-win64/ 等随包资源从这里读；APP_ROOT 下存在同名资源时优先使用，
  方便用户不重新打包直接替换。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml


def _app_root() -> Path:
    override = os.environ.get("QQPET_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):  # PyInstaller 打包后
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "QQPetCopilot"
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = _app_root()
RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
PROJECT_ROOT = APP_ROOT  # 兼容旧引用

CONFIG_FILE = APP_ROOT / "config.yaml"


def resource_path(rel: str | Path) -> Path:
    """定位资源。

    源码运行：项目根下（resources/ 等）存在则用，否则随包资源；
    打包运行：exe 旁的 runs/（可写数据目录）下放同名资源即可覆盖随包资源
    （如 runs/resources/scrcpy-win64/、runs/resources/frida-server/），无需重新打包。
    """
    rel = Path(rel)
    if rel.is_absolute():
        return rel
    if getattr(sys, "frozen", False):
        local = APP_ROOT / "runs" / rel
        return local if local.exists() else RESOURCE_ROOT / rel
    local = APP_ROOT / rel
    return local if local.exists() else RESOURCE_ROOT / rel


# adb 的常见安装位置（Windows / macOS）
_COMMON_ADB_PATHS = [
    r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe",
    r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe",
    r"C:\platform-tools\adb.exe",
    r"D:\platform-tools\adb.exe",
    r"C:\Android\platform-tools\adb.exe",
    r"C:\Program Files (x86)\Android\android-sdk\platform-tools\adb.exe",
    # macOS：Homebrew / Android Studio 默认 SDK
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    "~/Library/Android/sdk/platform-tools/adb",
]


@dataclass
class AdbConfig:
    path: str = ""
    device_serial: str = ""


@dataclass
class EmulatorConfig:
    # 模拟器类型：auto 自动探测，或 src/emulator.py 的 EMULATOR_TYPES 之一
    # （serial 匹配到多个实例时用于消歧，ALAS EmulatorInfo 同）
    type: str = "auto"
    # 实例名称（留空自动探测）
    name: str = ""
    # 模拟器安装路径（留空自动探测）
    path: str = ""
    # MuMu 机型伪装（opener ensure_device_spoof，需 Root）：改写 app 级机型映射
    # 让 QQ 以真机身份运行；默认关闭，门禁 MMKV 补丁已翻转过的设备无需开启
    device_spoof: bool = False


@dataclass
class ControlConfig:
    # 控制方案：injectInputEvent（uiautomator2 d.touch，走 u2 server 事件注入，默认）/
    # minitouch（openstf minitouch socket 本地直发触摸事件，模拟器上 d.click 不可靠时更稳）
    method: str = "injectInputEvent"


@dataclass
class SchoolConfig:
    # 属性点课程：力量 / 智力 / 魅力
    attribute: str = "力量"
    # 课时档位：短课 / 长课（各学园实际时长不同：初级 10/30、中级 20/60、高级 30/90、进修 45/135）
    duration: str = "短课"
    # 选课策略：收益优先（同档优先紫边隐藏职业高收益课，未解锁自动选普通课） /
    #          结课图鉴优先（先逐门刷满当前阶段同档未结课拿结课证书） /
    #          跨学园补图鉴（从初级1年级起跨学园/跨年级/跨三属性与长短课补齐未结课证书，全满自动回最高学园收益优先）
    strategy: str = "收益优先"
    # 每天学习次数上限，0 为不限
    times_per_day: int = 0


@dataclass
class WorkConfig:
    # 打工地点（OCR 文字匹配），如：风铃旅社 / 星尘魔法塔 / 彩虹画室
    location: str = "风铃旅社"
    # 打工选卡策略 / 时长偏好（打工与雇佣好友共用）：
    #   智能策略：最高单位金币（按 金币/分钟 挑性价比最高）/ 最高工分效率（按 工分/分钟）/
    #             最高单次金币（挑总金币最高大单）
    #   固定偏好：10分钟 / 45分钟 / 2小时 / 4小时（新版随机委托无目标时长时按最接近兜底）
    duration: str = "45分钟"
    # 新版工作委托刷新策略：
    #   仅无目标时长     = 固定时长在 4 张卡里没命中时用掉每日免费刷新（默认，兼容旧行为）
    #   低品质免费刷新   = 4 张卡全蓝/紫（或无目标时长）时用掉每日免费刷新，绝不碰刷新券
    #   免费+刷新券刷橙红 = 先用每日免费刷新，仍无橙/红卡时可用背包刷新券（单轮最多 3 张，绝不花钻买）
    #   关闭            = 不刷新委托
    refresh_mode: str = "仅无目标时长"
    # 每天打工次数上限，0 为不限
    times_per_day: int = 0
    # 已不再使用：旧流程"下滑找雇佣按钮"已移除（当前页没有雇佣按钮时直接关闭面板开工），
    # 保留字段仅为兼容已有 config.yaml
    employ_scroll_limit: int = 5
    # 想雇的那个好友（宠物名/主人名，部分匹配）。**配了就先顺路去他家点 hire**
    # （原「雇佣好友」任务已并入打工，不再是独立任务）：雇到就直接进打工面板开工；
    # CD 没好、或他不在好友轮播里 → 照常去打工地点用面板挑人，**不空等也不延后**。
    # 留空 = 不做这一步，每次都在面板里自动挑金币加成最高的。
    hire_name: str = ""
    # 等好友空闲再雇佣：hire_name 指定好友在雇佣面板里"出门中/被雇佣中"（正忙着
    # 打工/学习）时不换人——点头像进主页读剩余时间，延后到好友空闲再雇佣
    # （期间调度器跑其他任务）；"对方今天很累了"是当天不可雇，等待无意义仍换人
    hire_wait: bool = False
    # **「等他空闲」时干什么**（只有 hire_wait 开启时才生效；设置页在关着时会置灰）：
    # 想雇的那个好友正忙着 / 还在雇佣 CD 里的时候，这段等待期怎么办：
    #   「不做任何事情」= 原地等（占着调度器，不做别的）
    #   「去冒险」      = 先让出调度器去做别的（冒险等任务），到点再回来雇（默认）
    #   「继续打工」    = 不等了，直接去打工地点用面板挑人
    hire_wait_action: str = "去冒险"
    # 每个好友每天最多被雇的时长（小时，游戏机制）：满了就不再雇他（再雇也没收益）。
    # 0 = 不限制（不记账）
    hire_daily_hours: float = 4.0


@dataclass
class ScheduleConfig:
    # 金币阈值：金币 >= 该值优先学习，低于则先打工赚够再学习
    coin_threshold: int = 2000
    # ===== 合计停止点（学习+打工合计满则停）=====
    # 三个键都在 runner 里各判一处，且都按"学习+打工合计"计（不区分是哪一项）：
    #   daily_hour_limit       合计满则停学习（仍可打工，直到 work_stop_hours）
    #   work_stop_hours        合计满则停打工
    #   efficiency_tier2_hours 合计满则两项全停（转冒险）
    # 仪表盘设置页只暴露**一个**「合计满则停止」，保存时三键写同一个值
    #（dashboard.py 的 stop_total_hours / apply_settings）；手改 config.yaml 仍可
    # 分开设（例如 8/12/12 = "学满 8h 后继续吃 25% 档打工到 12h"）。0 = 不限。
    daily_hour_limit: int = 12
    work_stop_hours: int = 12
    # 今日学习/打工配额（小时，0 = 今天不做该项）——当天想怎么花掉共享的总预算：
    #   study_quota=8, work_quota=0 → 只学习；0/8 → 只打工；4/4 → 各 4 小时自动切换。
    # 与合计停止点（daily_hour_limit / work_stop_hours，都按"学习+打工合计"计）是
    # AND 关系：配额先到就切另一项，合计到点则两项一起停（转冒险）。
    # 默认 8/8 = 两项都不额外限制（等价于只看合计停止点，兼容旧配置）。
    study_quota_hours: int = 8
    work_quota_hours: int = 8
    # 收益效率档门槛（小时，游戏机制，用户实测确认）：学习+打工合计达到门槛后
    # 当日收益效率降档——>8h 降到 25%、>12h 降到 10%。仅用于界面/日志展示当前档位
    # 与"距下一档还有多久"，不影响是否继续跑（跑不跑由配额与合计停止点决定）。
    # **不是设置项**：仪表盘设置页只在卡片里把这两个数写成说明文字，不给输入框
    #（tier2 还会被「合计满则停止」写同一个值，见 dashboard.apply_settings）。
    efficiency_tier1_hours: int = 8
    efficiency_tier2_hours: int = 12
    # 旧版字段（仅兼容老 config.yaml + 首次运行迁移用，不再参与调度、不进设置页）：
    # school_factor / work_factor 按"每节/每次的分钟数"把老进度次数换算成已学习/工作时长；
    # daily_point_limit 已废弃，仅保留让老配置能正常解析
    school_factor: int = 20
    work_factor: int = 45
    daily_point_limit: int = 0
    # 进行中状态（上课/打工/冒险/被雇佣）的统一检查间隔（秒）
    check_interval: int = 8
    # 鼓励次数：在学习/打工进行中页面快速点击"鼓励宠物"按钮的次数，0 为不鼓励
    # （非阻塞调度在登记 pending 离开进行中页面前就地点击；结算页没有该按钮）
    encourage_times: int = 10
    # 主页面检测次数：连续这么多次识别不到主页面标志（金币胶囊）才允许点 back
    # （主页面点 back 会退出游戏；默认 1 = 识别不到立即点 back，即原逻辑）
    main_page_checks: int = 1
    # 返回方式：系统返回（Android 返回键，默认）/ 返回图标（定位游戏内 back 按钮点击）
    back_method: str = "系统返回"
    # 每次打工（含雇佣好友打工）结束时，在结算页上顺手领「看视频 +N」金币补贴：
    # 打工的结算页标题就是「工资明细」，上面带着那个入口（带「限时补贴」角标），
    # 不点就白丢。领取流程见 src/ad_bonus.py（挂载点见
    # DeviceScenario.claim_settlement_ad_bonus，在点 quit 收尾之前）
    claim_ad_bonus: bool = True
    # 定时休眠（Quiet Hours）：休眠时段内暂停所有自动操作，到点自动唤醒
    quiet_enabled: bool = False
    quiet_range: str = "01:00-07:30"
    # 休眠起止随机偏移上限（分钟，0 = 准点；如填 15 则入睡与唤醒各自在 0~15 分钟内随机取一个）
    quiet_jitter_min: int = 0
    # 任务间隔随机延迟上限（秒，0 = 不加；如填 30 则每轮任务间隔在 0~30 秒内随机浮动）
    task_jitter_max: int = 0


@dataclass
class AdventureConfig:
    # 每天冒险次数，0 为不冒险
    times_per_day: int = 1
    # 冒险调度时间（HH:MM），到达后优先冒险
    start_time: str = "08:00"
    # 开始冒险后检测冒险详情框：出现"天色不对"就点召回->确认召回，计入一次冒险
    skip_bad_weather: bool = False
    # 一轮连跑的冒险次数（跑满后回主页面）
    batch: int = 12
    # 冒险类型（2026-09 更新后准备页可选）：附近走走（约45秒）/ 诗和远方（约2小时）
    type: str = "附近走走"


@dataclass
class CareConfig:
    # 护理方式：ocr检测（读宠物状态，低于阈值手动喂食/洗澡）/ 一键护理（直接点主页面的一键护理按钮）
    method: str = "一键护理"
    # 体力阈值：低于则喂食到达标。
    # 官方默认同值：判定式 `100 - 体力 >= hungerDiff`，默认 hungerDiff=40 → 阈值 60
    # （证据：qqpet_assets/kuikly_analysis/FIELDS_CARE.md，反编译 t6/a.java:951-952）
    energy_threshold: int = 60
    # 清洁阈值：低于则洗澡到达标。官方默认 `100 - 清洁 >= cleanDiff(40)` → 60（同上）
    clean_threshold: int = 60
    # 护理间隔（秒）：距上次护理检查至少间隔这么久才再次检查
    interval_seconds: int = 60
    # 护理间隔随机上限（秒，0 = 固定间隔；大于 interval_seconds 时在 [下限, 上限] 内随机取）
    interval_max_seconds: int = 0
    # 仅在学习/打工/冒险等主任务开始前检查护理（开启后空闲期不再定时点开状态面板）
    only_before_main: bool = False
    # 补货数量：饼干/香皂不足时一次金币购买多少个（兑换食物/购买洗澡道具弹窗里改成该数量）
    exchange_count: int = 20


@dataclass
class VisitConfig:
    # 每天踩踩次数，0 为不踩
    times_per_day: int = 10
    # 踩踩调度时间（HH:MM），到达后开始处理
    start_time: str = "00:01"


@dataclass
class TouchConfig:
    # 摸摸：只摸有火花的好友，遇到没有火花（待重燃）的好友就停止。
    # 每个好友按住宠物来回抚摸的秒数；金币彩蛋由服务端按火花关系随机下发。
    pet_seconds: int = 3


@dataclass
class PkConfig:
    # 每天 PK 次数，0 为不 PK；每个好友可 PK 3 次，打完自动切换下一个好友
    times_per_day: int = 15
    # PK 调度时间（HH:MM），到达后开始处理
    start_time: str = "00:01"
    # PK 目标过滤：只打这些好友（玩家昵称或宠物名，逗号分隔，部分匹配）；空 = 不限
    only_names: str = ""
    # PK 目标过滤：跳过这些好友（玩家昵称或宠物名，逗号分隔，部分匹配）；空 = 不跳过
    skip_names: str = ""
    # PK 目标过滤：只打等级 ≤ N 的好友宠物（0 = 不限；-1 = 只打等级比自己低的，没有可打的时兜底打任意等级）
    max_level: int = 0
    # PK 打手（保镖）：只雇这些好友的宠物代打（宠物名/主人名，逗号分隔，按优先级）；空 = 不自动管理
    helper_names: str = ""
    # PK 打手兜底：名单里的都不可雇（被雇佣中/不可雇佣/已达上限）时，
    # 自动雇「宠友列表」里战力最高的可雇宠物
    helper_fallback: bool = False


@dataclass
class FriendCareConfig:
    # 启用好友护理开关
    enabled: bool = False
    # 好友护理时间段（HH:MM-HH:MM，支持跨零点）：**默认 00:00-00:00 = 全天**
    #（起止相同视为跨零点，覆盖含 23:59:59 的每一秒；写 08:00-23:59 会漏掉最后一分钟）
    time_range: str = "00:00-00:00"
    # 护理好友名称（好友列表 content-desc "好友 xxx" 里匹配）
    friend_name: str = ""
    # 护理好友方式：ocr检测（读好友状态面板，体力/清洁护理到 90）/ 一键护理（点好友页的一键护理按钮）
    method: str = "ocr检测"
    # 调度间隔（秒）：每次调度只做一次护理巡检，距上次巡检至少间隔这么久才再次调度
    interval_seconds: int = 60


@dataclass
class HireFriendConfig:
    # 雇佣好友开关
    enabled: bool = False
    # 雇佣好友时间段（HH:MM-HH:MM，支持跨零点）：时间段内才调度雇佣
    time_range: str = "19:31-23:59"
    # 调度间隔（秒）：距上次调度雇佣至少间隔这么久才再次调度（收尾后快速接下一轮）
    interval_seconds: int = 5
    # 雇佣好友名称（好友列表 content-desc "好友 xxx" 里匹配）
    friend_name: str = ""
    # 每天雇佣好友次数，0 为不雇佣
    times_per_day: int = 8


@dataclass
class GiftBagConfig:
    # 福袋开关：遍历好友家，领取系着绳结的福袋（敞口/无袋跳过；非好友不领）
    enabled: bool = True
    # 扫描时间段（HH:MM-HH:MM，支持跨零点）：**默认 00:00-00:00 = 全天**
    time_range: str = "00:00-00:00"
    # 扫描间隔（秒）：距上次扫描完成至少间隔这么久才再次扫描
    interval_seconds: int = 1800
    # 扫描间隔随机上限（秒，0 = 固定间隔；大于 interval_seconds 时在 [下限, 上限] 内随机取）
    interval_max_seconds: int = 0
    # 领完福袋后是否点击「分享金币翻倍」分享给指定对象拿双倍奖励（默认关闭，防止误发）
    share_double: bool = False
    # 分享对象（QQ 好友昵称/备注、群聊名或「我的电脑」；留空即使开启也不发送）
    share_target: str = ""


@dataclass
class DailyShareConfig:
    # 每日分享领金币（主页面左侧第 2 个橙色纸飞机「分享」按钮，并入「每日福利」每天跑一次）
    enabled: bool = False
    # 分享对象（QQ 好友昵称/备注、群聊名或「我的电脑」；留空自动复用 gift_bag.share_target）
    share_target: str = ""


@dataclass
class NewYearEventConfig:
    # 「新年圆梦 · 好事发生」元旦限时活动（2027-01-01 ~ 2027-01-08，主页面右侧「元旦活动」入口）
    enabled: bool = True
    # 活动巡检间隔（秒）：定时进活动页领每日任务星币/签到分享/阶段礼盒（默认 1800 秒 = 30 分钟）
    interval_seconds: int = 1800
    # 签到分享：每日自动签到（+5元气）+ 每日首次分享（+5元气）+ 领取已解锁的元气档位奖励
    checkin_share: bool = True
    # 分享对象（QQ 好友/群聊/我的电脑；留空自动依次复用 daily_share / gift_bag 分享对象）
    share_target: str = ""
    # 每日任务：轮播自动领取已完成的每日任务星币奖励（打工/上课/抽奖等）
    claim_daily_tasks: bool = True
    # 每日任务优先完成：有未完成的每日任务（如累计上课 4 次、完成 1 次打工）时，
    # 在配额/金币允许的前提下临时优先调度对应学习/打工任务，直到当日任务全部完成
    complete_daily_tasks: bool = True
    # 7日限定课程：有已解锁未完成的「新年好事」限定课且宠物空闲时，优先自动去上这节 30 分钟限定课
    auto_course: bool = True
    # 7日小事礼盒：自动领取第 3 日好礼（元气滤镜面饰）与 7/7 圆梦礼盒（绵羊抱抱帽+50星币）
    claim_milestone: bool = True
    # 好运商城自动抽奖：星币 >= 99 时自动执行「99星币1抽」（仅用星币，绝不使用钻石）
    auto_draw: bool = True


@dataclass
class ItemsConfig:
    """学习/打工开始时自动用道具（衣橱里「使用道具可提升表现」那一栏）。

    每次上课 / 每次打工各用 **1 个**（游戏按课时给上限，如 45 分钟课 45 杯；
    这里只点 1 下，不刷满）。`*_per_day` 是**当天上限**：
      N  = 当天最多 N 个，用满就停
      -1 = 用完：不限每天，每节课/每次打工各 1 个，直到库存见底
      0  = 不用（等同总开关关掉，但保留逐项关闭的能力）
    """

    # 总开关：默认关 —— 道具是不可再生资源，默认不该替用户烧掉
    enabled: bool = False
    # 每天学习最多用几个（-1 = 用完）
    study_per_day: int = 1
    # 每天打工最多用几个（-1 = 用完）
    work_per_day: int = 1
    # 晨光沙漏自动加速（独立于高钙奶/咖啡总开关：沙漏免费随时间自动恢复充能、上限 100，
    # 且加速不计入每日 8 小时疲劳累计时长）
    hourglass_enabled: bool = False
    # 沙漏保留下限（0..100）：当前库存高于该值时，在学习/打工开始后自动消耗超出部分加速
    # （如设 80，满 100 时消耗 20 次 -20 分钟防溢出浪费；设 0 = 尽量用完）
    hourglass_threshold: int = 80


@dataclass
class CareerConfig:
    # 隐藏职业解锁哨兵：每节课结算后读职业树，监控目标职业线（默认三条隐藏线）
    # 是否解锁；解锁时记录事件并（可选）自动停止学习
    watch: bool = True
    # 发现解锁后自动停止学习（关闭 tasks.school.enabled）
    stop_study_on_unlock: bool = True
    # 兜底检查间隔（分钟）：除每节课结算后检查外，每隔这么久也检查一次；0 = 只每节课后查
    check_interval_min: int = 60
    # 监控的目标职业线（逗号分隔）
    careers: str = "武术家,梦境旅人,大明星"


# 任务队列调度的任务键（tasks.order 里可配置的任务名）
# **hire_friend 已并入 work**：打工流程里会"先顺路去指定好友家点 hire，CD 就绪就
# 走那条路直接开工"（见 scenarios/work.py 的 _work_via_friend_hire），不再作为独立
# 任务——否则它会和打工抢同一份工时预算，任务列表里也重复显示同一件事。
# **friend_care 已并入 care**：护理任务每轮检查完自己之后，若好友护理到点就顺路去
# 一趟（见 scenarios/runner.py 的 _friend_care_round）；它自己的开关/时间段/间隔/
# 好友名都在 friend_care 段里原样保留，所以"单独开关"照旧生效。
TASK_KEYS = ('care', 'daily_gift', 'newyear_event', 'adventure', 'visit', 'touch', 'pk', 'gift_bag',
             'school', 'work')
# 主任务组：冒险/学习/打工互斥（共用"出门-进行中"一条线，不能同时做），
# 由 TaskQueueRunner 按 tasks.main_order 统一调度。雇好友已并入打工，不再是独立主任务。
MAIN_TASK_KEYS = ('adventure', 'school', 'work')


@dataclass
class TaskItemConfig:
    # 单个任务的调度设置（config.yaml 的 tasks.<任务名> 段）
    enabled: bool = True
    # trigger: interval=按间隔秒数 / daily=按每日时间点列表（到点打开一个执行窗口）
    trigger: str = "interval"
    interval_seconds: int = 60
    daily_times: list = field(default_factory=list)  # HH:MM 列表
    # 允许执行的时间窗（HH:MM:SS-HH:MM:SS）
    enabled_time_range: str = "00:00:00-23:59:59"
    # 成功/失败后距下次执行的最小间隔（秒）
    success_interval: int = 60
    failure_interval: int = 1800


@dataclass
class TasksConfig:
    # 执行顺序（> 分隔，越靠前越优先）；不在 order 里的任务不调度
    order: str = "daily_gift>newyear_event>care>gift_bag>visit>touch>pk>school>work>adventure"
    # 主任务组（冒险/学习/打工/雇佣好友，互斥）组内优先级（> 分隔，越靠前越优先）；
    # 没列出的主任务按默认顺序兜底排最后
    main_order: str = "school>hire_friend>adventure>work"
    # 所有任务统一的失败重试间隔（秒）：设置页"任务失败重试间隔"，
    # 覆盖各任务的 failure_interval（只保留这一个入口，避免界面改不到/漏改）
    failure_interval: int = 1800
    care: TaskItemConfig = field(default_factory=TaskItemConfig)
    # 每日福利：衣橱 → 道具 → 免费礼包 + 看广告礼包（每天一次）
    daily_gift: TaskItemConfig = field(default_factory=TaskItemConfig)
    # 新年圆梦 · 好事发生限时活动（定时巡检领奖 + 空闲优先上 7 日限定课）
    newyear_event: TaskItemConfig = field(default_factory=TaskItemConfig)
    adventure: TaskItemConfig = field(default_factory=TaskItemConfig)
    visit: TaskItemConfig = field(default_factory=TaskItemConfig)
    touch: TaskItemConfig = field(default_factory=TaskItemConfig)
    pk: TaskItemConfig = field(default_factory=TaskItemConfig)
    hire_friend: TaskItemConfig = field(default_factory=TaskItemConfig)
    friend_care: TaskItemConfig = field(default_factory=TaskItemConfig)
    gift_bag: TaskItemConfig = field(default_factory=TaskItemConfig)
    school: TaskItemConfig = field(default_factory=TaskItemConfig)
    work: TaskItemConfig = field(default_factory=TaskItemConfig)


@dataclass
class RunnerConfig:
    # 调度引擎：task_queue（任务队列调度，默认）/ legacy（老主循环调度）
    engine: str = "task_queue"


@dataclass
class RecoverConfig:
    # 异常恢复方式：重启设备（adb reboot，彻底）/ 重启游戏（只强停并重开 QQ，快）
    method: str = "重启设备"
    # 模拟器重启命令（模拟器模式"重启设备"用）：MuMu 等模拟器不支持 adb reboot
    # （会把 adb 服务卡死），配了该命令则改为执行它重启模拟器整机；留空自动探测
    # MuMu 实例分步停/启（src/emulator.py），探测不到才回退 adb reboot。
    # 例（MuMu 12）："D:/Netease/MuMu Player 12/shell/MuMuManager.exe" control -v 0 restart
    emulator_restart_cmd: str = ""


@dataclass
class EmployedConfig:
    # 被雇佣开关：开启后按时间段+检查间隔出门检查是否被雇佣中
    enabled: bool = False
    # 被雇佣时间段（HH:MM-HH:MM，支持跨零点）：时间段内定时检查，
    # 且主任务（冒险/学习/打工/雇佣好友）不触发
    time_range: str = "19:31-23:59"
    # 被雇佣检查间隔（秒）：距上次检查至少间隔这么久才再次出门检查
    interval_seconds: int = 60
    # 被雇佣后处理：新版雇佣规则已取消 25/75 分摊（双方均享最高金币加成，不再按召回进度分摊），
    # 推荐按需求二选一：立刻召回（把宠物叫回来继续自己的安排）/ 让利雇主（不召回）（小号工具人）；
    # 等到25/75 / 等到25/75（小于45min）仅保留兼容旧配置。
    action: str = "立刻召回"


@dataclass
class NotifyConfig:
    # 场景多次重试仍失败时的告警：Windows 桌面 Toast 通知
    win_toast: bool = True
    # OnePush 推送配置（YAML，支持多行），如 {provider: bark, key: xxx}；留空不推送
    onepush_config: str = ""
    # ---- 飞书群机器人（自定义机器人 webhook）----
    feishu_enabled: bool = False
    # 形如 https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx
    feishu_webhook: str = ""
    # 机器人"加签"密钥（安全设置选"签名校验"时必填；选"自定义关键词"可留空）
    feishu_secret: str = ""
    # 图片上传需应用 access token；群机器人 webhook 本身不能用于上传鉴权
    feishu_access_token: str = ""
    # ---- Telegram Bot ----
    telegram_enabled: bool = False
    # @BotFather 给的 token，形如 123456789:AAE...
    telegram_token: str = ""
    # 目标会话 id：私聊=你的用户 id（数字）；群/频道=-100xxxxxxxxxx
    telegram_chat_id: str = ""
    # ---- 职业解锁通知 ----
    # 隐藏职业解锁时是否用上面已启用的渠道推送（含树页截图）
    career_notify: bool = True
    # ---- 完成类事件通知 ----
    # 日内收益汇总：学习+打工当天都跑完时推「收工总账」（各跑多久 + 各自收益），
    # 到 23:59 推「冒险日报」（当天冒险总次数与总金币）。关掉后两条都不发。
    quota_done: bool = True
    # 事件类通知总开关（关掉后 quota_done 等"完成"类通知一律不发；告警不受影响）
    event_notify: bool = True
    # ---- 错误/降级通知 ----
    # "出错了但没崩、静默降级"时推送（同类错误按指纹限频，默认 30 分钟一次）。
    # 典型场景：配置读取失败后一直沿用旧配置 → 界面改什么都不生效。
    error_notify: bool = True


@dataclass
class TgBotConfig:
    """Telegram 控制机器人（反向通道：不在电脑前也能改设置、查状态、启停调度器）。

    **与 notify 段的区别**：notify 是单向推送（程序往外发）；这里是双向 ——
    仪表盘起一个后台线程长轮询 `getUpdates`，把收到的指令解析成对 config.yaml
    的改动、状态查询与调度器操作。指令确定性执行；自由文本可交给 OpenAI 兼容
    接口的模型做 tool calling（`llm_enabled` 开关，关掉则纯指令模式、零模型请求）。

    没配 token 且 notify.telegram_token 也为空时，整个模块不启动、不发任何请求。
    """

    # 总开关：关掉后不轮询（后台线程不启动），已有的 TG 推送不受影响
    enabled: bool = False
    # 机器人 token。留空则复用 notify.telegram_token（同一个 bot 既能通知又能控制）
    token: str = ""
    # 允许操作的 chat id，逗号分隔。**留空则只认 notify.telegram_chat_id**。
    # 非白名单 chat 发来的一律静默忽略：token 泄露时这是唯一闸门。
    allowed_chats: str = ""
    # ---- 自然语言层（OpenAI 兼容接口）----
    # 关掉 = 纯指令模式（/set /get /status /start ...），不发任何模型请求
    llm_enabled: bool = False
    # 形如 https://api.deepseek.com/v1 —— **不带** /chat/completions，代码自己拼
    llm_base_url: str = ""
    # 模型名，如 deepseek-chat / gpt-4o-mini / qwen-plus
    llm_model: str = ""
    llm_api_key: str = ""
    # 单轮工具调用上限：模型可能连续调多个工具，超了强制收尾（防死循环烧钱）
    llm_max_steps: int = 6


@dataclass
class GuiConfig:
    # 界面主题：跟随系统 / 深色 / 浅色（仅 GUI 用，调度器不读）
    theme: str = "跟随系统"
    # 画面镜像开关（主页工具栏，开关状态持久化；仅 GUI 用）
    mirror: bool = True


@dataclass
class Config:
    adb: AdbConfig = field(default_factory=AdbConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    emulator: EmulatorConfig = field(default_factory=EmulatorConfig)
    gui: GuiConfig = field(default_factory=GuiConfig)
    school: SchoolConfig = field(default_factory=SchoolConfig)
    work: WorkConfig = field(default_factory=WorkConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    adventure: AdventureConfig = field(default_factory=AdventureConfig)
    care: CareConfig = field(default_factory=CareConfig)
    visit: VisitConfig = field(default_factory=VisitConfig)
    touch: TouchConfig = field(default_factory=TouchConfig)
    pk: PkConfig = field(default_factory=PkConfig)
    friend_care: FriendCareConfig = field(default_factory=FriendCareConfig)
    gift_bag: GiftBagConfig = field(default_factory=GiftBagConfig)
    daily_share: DailyShareConfig = field(default_factory=DailyShareConfig)
    newyear_event: NewYearEventConfig = field(default_factory=NewYearEventConfig)
    items: ItemsConfig = field(default_factory=ItemsConfig)
    hire_friend: HireFriendConfig = field(default_factory=HireFriendConfig)
    employed: EmployedConfig = field(default_factory=EmployedConfig)
    career: CareerConfig = field(default_factory=CareerConfig)
    runner: RunnerConfig = field(default_factory=RunnerConfig)
    tasks: TasksConfig = field(default_factory=TasksConfig)
    recover: RecoverConfig = field(default_factory=RecoverConfig)
    notify: NotifyConfig = field(default_factory=NotifyConfig)
    tgbot: TgBotConfig = field(default_factory=TgBotConfig)


def find_adb(configured_path: str = "") -> str:
    """按 配置路径 -> 随包 adb -> PATH -> 常见目录 的顺序定位 adb。"""
    candidates = []
    if configured_path:
        # 相对路径优先取 APP_ROOT（用户自定义），其次随包资源
        p = Path(configured_path)
        candidates.append(str(p if p.is_absolute() else resource_path(p)))
    adb_name = "adb.exe" if os.name == "nt" else "adb"
    candidates.append(str(resource_path(Path("resources/platform-tools") / adb_name)))
    # 随包 scrcpy 自带的 adb 兜底：配置路径失效时仍可用（如 exe 连同旧 config.yaml
    # 拷到别的电脑——配置里是指向原机器的路径/旧相对路径，本机靠 PATH 兜住没暴露）
    bundled = str(resource_path('resources/scrcpy-win64/adb.exe'))
    if bundled not in candidates:
        candidates.append(bundled)
    which = shutil.which("adb")
    if which:
        candidates.append(which)
    for raw in _COMMON_ADB_PATHS:
        candidates.append(os.path.expanduser(os.path.expandvars(raw)))

    for path in candidates:
        if path and Path(path).is_file():
            return str(Path(path))
    raise FileNotFoundError(
        "找不到 adb。请安装 platform-tools，并在 config.yaml 的 adb.path 中填写 adb 完整路径"
        "（macOS 可用 brew install android-platform-tools 安装）。"
    )


def _hire_friend_raw(raw: dict) -> dict:
    """HireFriendConfig 的参数字典：把「优先雇佣」接进雇佣好友的目标列表。

    work.hire_name（设置页「优先雇佣」）与 hire_friend.friend_name 语义一致 —— 都支持
    宠物名/主人名部分匹配；而 friend_name 本身已支持逗号/顿号分隔的多个备选
    （scenarios/hire_friend.py 的 run() 按序取第一个能找到的）。这里把 hire_name 排到
    最前、其余项留作备选，于是"想雇谁"只需在设置页配一次「优先雇佣」，雇佣好友任务
    自动跟随（实测踩过：优先雇佣配了喵帕斯～，雇佣好友却按 friend_name 去了柠檬..家，
    而 friend_name 在仪表盘设置页没有入口，只能手改 config.yaml）。
    """
    hf = {k: v for k, v in (raw.get("hire_friend", {}) or {}).items()
          if k in HireFriendConfig.__dataclass_fields__}
    pref = str((raw.get("work", {}) or {}).get("hire_name") or "").strip()
    if pref:
        alts = [s.strip() for s in re.split(r'[，,、;；]',
                                            str(hf.get("friend_name") or "")) if s.strip()]
        hf["friend_name"] = "，".join([pref] + [a for a in alts if a != pref])
    return hf


def load_config(config_path: str | Path | None = None) -> Config:
    path = Path(config_path) if config_path else CONFIG_FILE
    if not path.is_file():
        # 打包后首次运行：把随包默认配置复制到 exe 旁，便于用户修改
        for name in ('config.yaml', 'config.example.yaml'):
            bundled = RESOURCE_ROOT / name
            if bundled.is_file() and bundled.resolve() != path.resolve():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(bundled, path)
                break
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    raw_tasks = raw.get("tasks", {}) or {}
    tasks = TasksConfig()
    if raw_tasks.get("order"):
        tasks.order = str(raw_tasks["order"])
    if raw_tasks.get("main_order"):
        tasks.main_order = str(raw_tasks["main_order"])
    for key in TASK_KEYS:
        item = raw_tasks.get(key)
        if isinstance(item, dict):
            # 过滤掉未知键，防止 YAML 里多写的键让 dataclass 构造报错
            valid = {k: v for k, v in item.items() if k in TaskItemConfig.__dataclass_fields__}
            setattr(tasks, key, TaskItemConfig(**valid))
    # 统一失败重试间隔：tasks.failure_interval（设置页"任务失败重试间隔"）覆盖所有任务，
    # 不再单独配置各任务的 failure_interval
    if raw_tasks.get("failure_interval") is not None:
        tasks.failure_interval = int(raw_tasks["failure_interval"])
    for key in TASK_KEYS:
        getattr(tasks, key).failure_interval = tasks.failure_interval
    return Config(
        adb=AdbConfig(**raw.get("adb", {})),
        control=ControlConfig(
            **{k: v for k, v in (raw.get("control", {}) or {}).items()
               if k in ControlConfig.__dataclass_fields__}),
        emulator=EmulatorConfig(**{k: v for k, v in (raw.get("emulator", {}) or {}).items()
                                   if k in EmulatorConfig.__dataclass_fields__}),
        gui=GuiConfig(**{k: v for k, v in (raw.get("gui", {}) or {}).items()
                         if k in GuiConfig.__dataclass_fields__}),
        school=SchoolConfig(**raw.get("school", {})),
        work=WorkConfig(**{k: v for k, v in (raw.get("work", {}) or {}).items()
                           if k in WorkConfig.__dataclass_fields__}),
        schedule=ScheduleConfig(
            **{k: v for k, v in (raw.get("schedule", {}) or {}).items()
               if k in ScheduleConfig.__dataclass_fields__}),
        adventure=AdventureConfig(**raw.get("adventure", {})),
        care=CareConfig(
            **{k: v for k, v in (raw.get("care", {}) or {}).items()
               if k in CareConfig.__dataclass_fields__}),
        visit=VisitConfig(**raw.get("visit", {})),
        touch=TouchConfig(**{k: v for k, v in (raw.get("touch", {}) or {}).items()
                             if k in TouchConfig.__dataclass_fields__}),
        pk=PkConfig(**raw.get("pk", {})),
        friend_care=FriendCareConfig(**raw.get("friend_care", {})),
        gift_bag=GiftBagConfig(
            **{k: v for k, v in (raw.get("gift_bag", {}) or {}).items()
               if k in GiftBagConfig.__dataclass_fields__}),
        daily_share=DailyShareConfig(
            **{k: v for k, v in (raw.get("daily_share", {}) or {}).items()
               if k in DailyShareConfig.__dataclass_fields__}),
        newyear_event=NewYearEventConfig(
            **{k: v for k, v in (raw.get("newyear_event", {}) or {}).items()
               if k in NewYearEventConfig.__dataclass_fields__}),
        # 只认已知字段：老 config.yaml 没有 items 段时全走默认值
        items=ItemsConfig(**{k: v for k, v in (raw.get("items", {}) or {}).items()
                             if k in ItemsConfig.__dataclass_fields__}),
        hire_friend=HireFriendConfig(**_hire_friend_raw(raw)),
        employed=EmployedConfig(**raw.get("employed", {})),
        career=CareerConfig(**{k: v for k, v in (raw.get("career", {}) or {}).items()
                               if k in CareerConfig.__dataclass_fields__}),
        runner=RunnerConfig(**{k: v for k, v in (raw.get("runner", {}) or {}).items()
                               if k in RunnerConfig.__dataclass_fields__}),
        tasks=tasks,
        recover=RecoverConfig(**raw.get("recover", {})),
        notify=NotifyConfig(**raw.get("notify", {})),
        tgbot=TgBotConfig(**{k: v for k, v in (raw.get("tgbot", {}) or {}).items()
                             if k in TgBotConfig.__dataclass_fields__}),
    )


def is_emulator_build() -> bool:
    """是否为打包的模拟器版（build.py --emulator 内置 emulator_mode.txt 标记）。

    模拟器版 exe 启动后默认开启模拟器模式（opener 一次性初始化 + am start 直开宠物主页）；
    普通版/源码运行时为 False，可用 --emulator / --no-emulator 命令行参数覆盖。
    """
    if not getattr(sys, "frozen", False):
        return False
    return (RESOURCE_ROOT / "emulator_mode.txt").is_file()
