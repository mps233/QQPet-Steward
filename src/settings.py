"""config.yaml 读写（ruamel 往返模式，保留注释和格式），供设置页面使用。"""
from __future__ import annotations

from datetime import datetime

import os
import yaml
from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, LiteralScalarString

from .config import CONFIG_FILE, MAIN_TASK_KEYS, TASK_KEYS

_yaml = YAML()  # 默认 round-trip，保留注释

# 打工地点可选列表（设置页下拉 + 校验共用，新增地图时在这里加）
WORK_LOCATIONS = ('风铃旅社', '彩虹画室', '迷雾侦探所', '星尘魔法塔',
                  '咕噜厨房', '竹影武馆', '云朵梦舍', '闪耀星屋')

# 各配置项默认值：设置页校验不通过时恢复
DEFAULTS = {
    'adb.path': 'resources/scrcpy-win64/adb.exe',
    'adb.device_serial': '',
    'gui.theme': '跟随系统',
    'gui.mirror': True,
    'control.method': 'injectInputEvent',
    'emulator.type': 'auto',
    'emulator.name': '',
    'emulator.path': '',
    'emulator.device_spoof': False,
    'school.attribute': '力量',
    'school.duration': '短课',
    'school.strategy': '收益优先',
    'school.times_per_day': 0,
    'work.location': '风铃旅社',
    'work.times_per_day': 0,
    'work.employ_scroll_limit': 5,
    'work.hire_name': '',
    'work.hire_wait': False,
    'work.hire_wait_action': '去冒险',
    'work.hire_daily_hours': 4,
    'schedule.coin_threshold': 2000,
    # 合计停止点：设置页只暴露一个「合计满则停止」，保存时三键写同一个值
    # （dashboard.py 的 apply_settings → stop_total_keys），默认 = 合计满 12 小时全停
    'schedule.daily_hour_limit': 12,
    'schedule.work_stop_hours': 12,
    'schedule.study_quota_hours': 8,
    'schedule.work_quota_hours': 8,
    'schedule.efficiency_tier1_hours': 8,
    'schedule.efficiency_tier2_hours': 12,
    'schedule.check_interval': 8,
    'schedule.main_page_checks': 1,
    'schedule.back_method': '系统返回',
    'schedule.encourage_times': 10,
    'schedule.quiet_enabled': False,
    'schedule.quiet_range': '01:00-07:30',
    'schedule.quiet_jitter_min': 0,
    'schedule.task_jitter_max': 0,
    'adventure.times_per_day': 1,
    'adventure.start_time': '08:00',
    'adventure.skip_bad_weather': False,
    'adventure.batch': 12,
    'adventure.type': '附近走走',
    'visit.times_per_day': 10,
    'visit.start_time': '00:01',
    # 摸摸：每个好友按住宠物抚摸几秒（只摸有火花的好友，碰到没火花的就停止）
    'touch.pet_seconds': 3,
    'pk.times_per_day': 15,
    'pk.start_time': '00:01',
    'pk.only_names': '',
    'pk.skip_names': '',
    'pk.max_level': 0,
    'pk.helper_names': '',
    'pk.helper_fallback': False,
    'friend_care.enabled': False,
    # 时间段 HH:MM-HH:MM；起止相同（00:00-00:00）= 跨零点 = 全天
    'friend_care.time_range': '00:00-00:00',
    'gift_bag.time_range': '00:00-00:00',
    'gift_bag.interval_seconds': 1800,
    'gift_bag.interval_max_seconds': 0,
    'gift_bag.share_double': False,
    'gift_bag.share_target': '',
    'daily_share.enabled': False,
    'daily_share.share_target': '',
    'newyear_event.enabled': True,
    'newyear_event.interval_seconds': 1800,
    'newyear_event.checkin_share': True,
    'newyear_event.share_target': '',
    'newyear_event.claim_daily_tasks': True,
    'newyear_event.complete_daily_tasks': True,
    'newyear_event.auto_course': True,
    'newyear_event.claim_milestone': True,
    'newyear_event.auto_draw': True,
    # 学习/打工时用道具（衣橱里「使用道具可提升表现」那一栏）：默认关，
    # 道具不可再生，不该默认替用户烧掉；每次会话只用 1 个，-1 = 用完
    'items.enabled': False,
    'items.study_per_day': 1,
    'items.work_per_day': 1,
    'items.hourglass_enabled': False,
    'items.hourglass_threshold': 80,
    # 学习/打工结算页顺手看广告领额外奖励（学习「广告任务 · 高钙奶 +1」或旧版打工「看视频 +N」）
    'schedule.claim_ad_bonus': True,
    'friend_care.friend_name': '',
    'friend_care.method': 'ocr检测',
    'friend_care.interval_seconds': 60,
    'hire_friend.enabled': False,
    'hire_friend.time_range': '19:31-23:59',
    'hire_friend.interval_seconds': 5,
    'hire_friend.friend_name': '',
    'hire_friend.times_per_day': 8,
    'runner.engine': 'task_queue',
    'tasks.order': 'daily_gift>newyear_event>care>gift_bag>visit>touch>pk>school>work>adventure',
    'tasks.main_order': 'school>hire_friend>adventure>work',
    'tasks.failure_interval': 1800,
    'care.energy_threshold': 60,
    'care.clean_threshold': 60,
    'care.method': '一键护理',
    'care.interval_seconds': 60,
    'care.interval_max_seconds': 0,
    'care.only_before_main': False,
    'care.exchange_count': 20,
    'work.duration': '45分钟',
    'work.refresh_mode': '仅无目标时长',
    'employed.enabled': False,
    'employed.time_range': '19:31-23:59',
    'employed.interval_seconds': 60,
    'employed.action': '立刻召回',
    'recover.emulator_restart_cmd': '',
    'notify.win_toast': True,
    'notify.onepush_config': '',
    # 飞书群机器人 / Telegram Bot（设置页"通知"组可填，支持「测试通知」按钮）
    'notify.feishu_enabled': False,
    'notify.feishu_webhook': '',
    'notify.feishu_secret': '',
    'notify.feishu_access_token': '',
    'notify.telegram_enabled': False,
    'notify.telegram_token': '',
    'notify.telegram_chat_id': '',
    # ---- TG 控制机器人（反向通道：在 TG 里改设置 / 查状态 / 启停调度器）----
    'tgbot.enabled': False,
    'tgbot.token': '',
    'tgbot.allowed_chats': '',
    'tgbot.llm_enabled': False,
    # OpenAI 兼容接口：不带 /chat/completions（src/tg_bot.py 自己拼）
    'tgbot.llm_base_url': '',
    'tgbot.llm_model': '',
    'tgbot.llm_api_key': '',
    'tgbot.llm_max_steps': 6,
    'notify.career_notify': True,
    # 完成类事件通知
    'notify.quota_done': True,
    'notify.event_notify': True,
    'notify.error_notify': True,
    'career.watch': True,
    'career.stop_study_on_unlock': True,
    'career.check_interval_min': 60,
    'career.careers': '武术家,梦境旅人,大明星',
}


def validate_field(key: str, value):
    """校验单个配置项，返回 (是否通过, 修正后的值)；不通过时给出默认值。"""
    default = DEFAULTS.get(key)
    if key in ('adventure.start_time', 'visit.start_time', 'pk.start_time'):
        try:
            datetime.strptime(str(value), '%H:%M')
            # 必须带引号写回：9:00 不带引号会被 YAML 1.1 解析成整数 540
            return True, DoubleQuotedScalarString(str(value))
        except ValueError:
            return False, DoubleQuotedScalarString(str(default))
    if key == 'work.location':
        return (True, value) if value in WORK_LOCATIONS else (False, default)
    if key == 'school.attribute':
        return (True, value) if value in ('力量', '智力', '魅力') else (False, default)
    if key == 'school.duration':
        # 只区分短课/长课（按卡位选，不绑定具体分钟数：初级 10/30、高级 30/90…）。
        # 兼容旧值（10分钟=短课，其余分钟数=长课）——见 progress.course_kind
        from .progress import course_kind
        return (True, value) if course_kind(value) else (False, default)
    if key == 'school.strategy':
        return (True, value) if value in ('收益优先', '结课图鉴优先', '跨学园补图鉴') else (False, default)
    if key == 'work.duration':
        return (
            (True, value)
            if value in ('最高单位金币', '最高工分效率', '最高单次金币',
                         '10分钟', '45分钟', '2小时', '4小时')
            else (False, default)
        )
    if key == 'work.refresh_mode':
        return (
            (True, value)
            if value in ('仅无目标时长', '低品质免费刷新', '免费+刷新券刷橙红', '关闭')
            else (False, default)
        )
    if key == 'adventure.type':
        return (True, value) if value in ('附近走走', '诗和远方') else (False, default)
    if key == 'care.method' or key == 'friend_care.method':
        return (True, value) if value in ('ocr检测', '一键护理') else (False, default)
    if key == 'employed.action':
        if value in ('等到25/75（小于45min）', '等到25/75', '立刻召回', '让利雇主（不召回）'):
            return True, value
        return False, default
    if key in ('friend_care.time_range', 'gift_bag.time_range',
               'employed.time_range', 'hire_friend.time_range',
               'schedule.quiet_range'):
        # 时间段 HH:MM-HH:MM；起止相同 = 跨零点 = 全天
        try:
            start_s, end_s = str(value).split('-', 1)
            datetime.strptime(start_s.strip(), '%H:%M')
            datetime.strptime(end_s.strip(), '%H:%M')
            # 必须带引号写回：9:00 不带引号会被 YAML 1.1 解析成整数 540
            return True, DoubleQuotedScalarString(str(value))
        except ValueError:
            return False, DoubleQuotedScalarString(str(default))
    if key in ('friend_care.friend_name', 'hire_friend.friend_name', 'work.hire_name',
               'gift_bag.share_target', 'daily_share.share_target',
               'pk.only_names', 'pk.skip_names', 'pk.helper_names', 'career.careers'):
        return True, str(value).strip()
    if key == 'pk.max_level':
        # 0 = 不限；-1 = 只打等级比自己低的（动态读取自己等级）；-2 = 只打比雇佣打手低的
        # （读 helper_names 第一个的等级）；>0 = 只打等级 ≤ N；-1/-2 没有可打时兜底任意等级
        try:
            return (True, value) if int(value) >= -2 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key in ('friend_care.enabled', 'hire_friend.enabled', 'employed.enabled',
               'gift_bag.share_double', 'daily_share.enabled',
               'schedule.quiet_enabled', 'care.only_before_main',
               'schedule.claim_ad_bonus', 'items.enabled', 'items.hourglass_enabled',
               'pk.helper_fallback', 'work.hire_wait'):
        return (True, value) if isinstance(value, bool) else (False, default)
    if key == 'work.hire_wait_action':
        # 「等他空闲」时干什么（只在 work.hire_wait 开启时生效）
        return ((True, value) if value in ('不做任何事情', '去冒险', '继续打工')
                else (False, default))
    if key == 'work.hire_daily_hours':
        # 每个好友每天最多被雇几小时（游戏机制 4 小时）；0 = 不限制
        try:
            return (True, value) if float(value) >= 0 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'runner.engine':
        return (True, value) if value in ('task_queue', 'legacy') else (False, default)
    if key == 'control.method':
        return (True, value) if value in ('injectInputEvent', 'minitouch') else (False, default)
    if key == 'gui.theme':
        return (True, value) if value in ('跟随系统', '深色', '浅色') else (False, default)
    if key == 'emulator.type':
        from .emulator import EMULATOR_TYPES
        return (True, value) if value in ('auto', *EMULATOR_TYPES) else (False, default)
    if key in ('emulator.name', 'emulator.path'):
        return True, str(value).strip()
    if key in ('adb.path', 'adb.device_serial'):
        # adb.path 留空 = 自动探测（find_adb 依次试 PATH / Homebrew / Android SDK /
        # 随包 scrcpy 自带）；device_serial 留空 = 用第一台在线设备。两者都只是字符串，
        # 不做存在性校验——用户可能先填路径、设备后插上（改完需重启调度器才生效）。
        return True, str(value).strip()
    if key == 'tasks.order':
        keys = [k.strip() for k in str(value).split('>') if k.strip()]
        if keys and all(k in TASK_KEYS for k in keys):
            return True, '>'.join(keys)
        return False, default
    if key == 'tasks.main_order':
        # 主任务组内优先级：只需要求非空且都是主任务名；没列出的按默认顺序兜底
        keys = [k.strip() for k in str(value).split('>') if k.strip()]
        if keys and all(k in MAIN_TASK_KEYS for k in keys):
            return True, '>'.join(keys)
        return False, default
    if key in ('care.energy_threshold', 'care.clean_threshold'):
        return (True, value) if 0 <= int(value) <= 100 else (False, default)
    if key in ('items.study_per_day', 'items.work_per_day'):
        # 每天用几个：0 = 不用；N = 当天最多 N 个；-1 = 用完（每节课 1 个直到库存空）
        try:
            return (True, value) if int(value) >= -1 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'items.hourglass_threshold':
        try:
            v = int(value)
            return (True, v) if 0 <= v <= 100 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'care.exchange_count':
        # 补货数量 1~99（游戏弹窗允许的上限 99）
        try:
            return (True, value) if 1 <= int(value) <= 99 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'touch.pet_seconds':
        # 每个好友抚摸几秒：至少 1 秒，最多 10 秒（更长只是同一姿势多拖几轮）
        try:
            return (True, value) if 1 <= int(value) <= 10 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'schedule.back_method':
        return (True, value) if value in ('返回图标', '系统返回') else (False, default)
    if key == 'tasks.failure_interval':
        # 失败重试间隔至少 1 秒（0 会变成无间隔连续重试死循环）
        try:
            return (True, value) if int(value) >= 1 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'schedule.work_stop_hours':
        # 0 = 不限；上限 24 小时（一天最长）
        try:
            return (True, value) if 0 <= int(value) <= 24 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key in ('schedule.study_quota_hours', 'schedule.work_quota_hours',
               'schedule.efficiency_tier1_hours', 'schedule.efficiency_tier2_hours'):
        # 配额/效率档门槛：0..24 小时（配额 0 = 今天不做该项；效率档 0 = 该档禁用）
        try:
            return (True, value) if 0 <= int(value) <= 24 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key in ('schedule.check_interval', 'schedule.main_page_checks'):
        # 检查间隔至少 1 秒 / 检测次数至少 1 次（0 会变成无间隔死循环或不设防点 back）
        try:
            return (True, value) if int(value) >= 1 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'schedule.quiet_jitter_min':
        try:
            v = int(value)
            return (True, v) if 0 <= v <= 120 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'schedule.task_jitter_max':
        try:
            v = int(value)
            return (True, v) if 0 <= v <= 600 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key in ('care.interval_max_seconds', 'gift_bag.interval_max_seconds'):
        try:
            v = int(value)
            return (True, v) if 0 <= v <= 86400 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key in ('employed.interval_seconds', 'hire_friend.interval_seconds',
               'care.interval_seconds', 'gift_bag.interval_seconds',
               'friend_care.interval_seconds', 'newyear_event.interval_seconds'):
        # 调度间隔至少 1 秒（0 会变成无间隔连续调度）
        try:
            return (True, value) if int(value) >= 1 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'notify.win_toast' or key == 'adventure.skip_bad_weather' \
            or key == 'emulator.device_spoof' or key == 'gui.mirror' \
            or key in ('career.watch', 'career.stop_study_on_unlock',
                       'newyear_event.enabled', 'newyear_event.checkin_share',
                       'newyear_event.claim_daily_tasks', 'newyear_event.complete_daily_tasks',
                       'newyear_event.auto_course', 'newyear_event.claim_milestone',
                       'newyear_event.auto_draw',
                       'notify.feishu_enabled', 'notify.telegram_enabled',
                       'notify.career_notify', 'notify.quota_done',
                       'notify.event_notify', 'notify.error_notify',
                       'tgbot.enabled', 'tgbot.llm_enabled'):
        return (True, value) if isinstance(value, bool) else (False, default)
    if key == 'notify.feishu_webhook':
        # 飞书群机器人 webhook：留空，或必须是 open.feishu.cn / open.larksuite.com 的 https 地址
        text = str(value).strip()
        if not text:
            return True, ''
        from urllib.parse import urlparse
        url = urlparse(text)
        ok = (url.scheme == 'https'
              and url.hostname in ('open.feishu.cn', 'open.larksuite.com')
              and not url.username and not url.password
              and url.path.startswith('/open-apis/bot/v2/hook/'))
        return (True, text) if ok else (False, default)
    if key in ('notify.feishu_secret', 'notify.feishu_access_token',
               'notify.telegram_token', 'notify.telegram_chat_id'):
        # 凭据类：去掉首尾空白即可（token 里可能含冒号，chat_id 可能是负数）
        return True, str(value).strip()
    if key == 'tgbot.llm_base_url':
        # 留空 = 不配自然语言；填了必须是 http(s) 地址。**容忍误带 /chat/completions 结尾**
        # （用户从各家的示例里复制最容易带上它）——统一砍掉，代码里只拼一次。
        text = str(value).strip().rstrip('/')
        if not text:
            return True, ''
        from urllib.parse import urlparse
        url = urlparse(text)
        if not (url.scheme in ('http', 'https') and url.hostname):
            return False, default
        if text.endswith('/chat/completions'):
            text = text[:-len('/chat/completions')].rstrip('/')
        return True, text
    if key in ('tgbot.token', 'tgbot.llm_api_key'):
        # 凭据类：去掉首尾空白即可（token 里含冒号，不要做额外校验）
        return True, str(value).strip()
    if key == 'tgbot.llm_model':
        return True, str(value).strip()
    if key == 'tgbot.allowed_chats':
        # 逗号/空白分隔的 chat id（私聊是正数、群是 -100 开头的负数），只做格式归一
        import re as _re
        parts = [p for p in _re.split(r'[,，;；\s]+', str(value)) if p]
        for p in parts:
            if not _re.fullmatch(r'-?\d{3,}', p):
                return False, default
        return True, ','.join(parts)
    if key == 'tgbot.llm_max_steps':
        # 单轮工具调用上限：1..20（0 会让模型一步都走不了）
        try:
            return (True, value) if 1 <= int(value) <= 20 else (False, default)
        except (TypeError, ValueError):
            return False, default
    if key == 'notify.onepush_config':
        # OnePush 推送配置（YAML，支持多行）：留空，或能解析出含 provider 的字典
        text = str(value).strip()
        if not text:
            return True, ''
        try:
            cfg = yaml.safe_load(text)
        except yaml.YAMLError:
            return False, default
        if not (isinstance(cfg, dict) and cfg.get('provider')):
            return False, default
        # 多行用块样式写回（保留换行可读性），单行仍用带引号标量
        if '\n' in text:
            return True, LiteralScalarString(text)
        return True, DoubleQuotedScalarString(text)
    # 其余整数字段（次数/阈值/系数）非负即可，空字符串不允许
    if isinstance(DEFAULTS.get(key), int):
        try:
            return (True, value) if int(value) >= 0 else (False, default)
        except (TypeError, ValueError):
            return False, default
    return True, value


def load_raw():
    """读取 config.yaml 为可修改的映射对象（保留注释）。"""
    with open(CONFIG_FILE, encoding='utf-8') as f:
        return _yaml.load(f) or {}


def save_raw(data) -> None:
    """写回 config.yaml（保留原有注释和格式）。

    **原子写**：调度器每轮调度前都会重读这个文件（runner.reload_config），
    裸 `open(w)` 存在"截断后未写完"的窗口 —— 那时调度器读到的可能是半截 YAML，
    表现为"改了设置却提示读取失败"。见 docs/review/07-进程间契约.md S2。
    """
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        _yaml.dump(data, f)
    os.replace(tmp, CONFIG_FILE)


def set_value(data, dotted_key: str, value) -> None:
    """按点路径写值，中间层级不存在则创建。"""
    parts = dotted_key.split('.')
    cur = data
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value
