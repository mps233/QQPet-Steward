"""「新年圆梦 · 好事发生」限时活动自动化场景（2027-01-01 ~ 2027-01-08）。

2027-01-01 真机（1080x2412）实测与官方活动规则完整链路：

入口：主页面右上角「装扮」正下方图标「好事发生」（content-desc="元旦活动"）。
活动结束后入口消失：主页面未找到入口时静默跳过、返回 False（不触发重启恢复）。

四大模块中适配零消费、纯收益的三块（好运商城 99 星币/钻石抽奖默认不自动消费）：
  1. 签到分享（右侧竖签 content-desc="签到分享"）：
     - 每日签到（+5 元气值）：弹窗右下按钮（已签态 content-desc="已领取"；未签态点击即领）；
     - 每日首次分享（+5 元气值）：左下按钮 content-desc="立即分享"（分享后按钮仍保持红底
       可点，靠本地按日进度防重复分享，走公共 QQ 选人链路 pick_and_send_qq_share）；
     - 元气值档位奖励（第 1~11 档，需 5~80 元气）：横向滑动扫描，凡未含「已领取」且
       未含「未解锁/待解锁」的档位直接点击领取并关闭奖励弹窗。
  2. 每日任务领奖（日历卡轮播，每日 4 个任务，0 点刷新、不自动发奖）：
     - 节点 desc 形如「完成 1 次出门打工，领取奖励」/「…，去完成」/「…，已领取」；
     - 按钮 desc 为「立即领取」/「去完成」/「已完成去抽奖」；
     - 点击「立即领取」弹通用全屏遮罩「关闭奖励弹窗」后轮播会自动切到下一张卡；
     - 轮播遍历全部任务，把所有「立即领取」逐个领完。
  3. 7 日小事限定课程 + 礼盒领奖（第 1~7 天限定课，每节 30 分钟、1 课时即结课）：
     - 卡片按钮 desc：「第N天，去完成按钮」/「第N天，待解锁按钮」/ 可领态 / 已完成态；
     - 巡检时扫描可领的第 3 日好礼（元气滤镜面饰）与 7/7 圆梦礼盒（绵羊抱抱帽 + 50 星币），
       并把当前已解锁未完成的限定课列表持久化到 `runs/newyear_event_progress.json`；
     - 当宠物主任务空闲且开启 `newyear_event.auto_course` 时，调度器优先调
       `run_special_course(school_scen=...)`：从活动页点「第N天，去完成按钮」直达学园并自动
       高亮选中该限定课 → 点击「去学习」进入正常 30 分钟上课（复用 `school` 场景的延时收尾、
       鼓励、道具与结算记账链路；下课后立刻唤醒本任务领取每日任务 100 星币与阶段礼盒）。
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from src.config import PROJECT_ROOT
from src.locators import ocr_screen
from src.progress import (
    count_cross,
    log,
    set_current_school_course,
    set_current_school_duration,
)
from src.qq_share import (
    find_return_to_pet,
    find_share_reward_dismiss,
    iter_xml_nodes,
    pick_and_send_qq_share,
)
from src.scenario import DeviceScenario, StatBlocked

NEWYEAR_EVENT_PROGRESS_FILE = PROJECT_ROOT / 'runs' / 'newyear_event_progress.json'

# 等待活动页/弹窗渲染的超时（秒）
PAGE_WAIT = 6.0
MODAL_WAIT = 5.0
REWARD_WAIT = 4.0
SCHOOL_JUMP_WAIT = 6.0
START_CLASS_WAIT = 8.0
SHARE_PICKER_WAIT = 5
SHARE_BACK_WAIT = 8
# 每日任务轮播最多翻页次数（官方固定 4 个任务，留余量防循环）
MAX_TASK_CAROUSEL_STEPS = 8
# 单轮巡检最多自动抽几次（99 星币/抽，防异常死循环）
MAX_DRAWS_PER_RUN = 10
DRAW_COST_STAR_COINS = 99
# 每日抽奖任务「参与 2 次抽奖」（+40 星币）需同一天抽满 2 次（198 星币）才能拿到返利
DRAW_TASK_COUNT = 2
DRAW_BATCH_COST = DRAW_COST_STAR_COINS * DRAW_TASK_COUNT
# 本期「新年圆梦 · 好事发生」最后一天：最后一天才清完不足 198 的零散 99 星币，其余日子留给次日凑满 198
EVENT_LAST_DATE = '2027-01-08'
DRAW_CONFIRM_WAIT = 4.0
DRAW_RESULT_WAIT = 8.0
# 限定课启动失败（如金币不足 / 忙碌中）后的退避秒数
COURSE_DEFER_SECONDS = 1800

_TIER_RE = re.compile(r'^第(\d+)档[，,](.+)$')
_DAY_CARD_RE = re.compile(r'^第(\d+)天[，,](.+)$')
_DAY_BTN_RE = re.compile(r'^第(\d+)天[，,](.+?)按钮$')
_ENERGY_RE = re.compile(r'我的元气值\s*(\d+)')
_DURATION_MIN_RE = re.compile(r'(\d+)\s*分钟')


# =====================================================================
# 进度持久化（按自然日自动重置）
# =====================================================================

def _today_str(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime('%Y-%m-%d')


def _empty_state(today: str) -> dict:
    return {
        'date': today,
        'checked_in': False,
        'shared': False,
        'energy': None,
        'star_coins': None,
        'pending_courses': [],
        'need_daily_study': False,
        'need_daily_work': False,
        'need_daily_draw': False,
        'other_daily_todo': False,
        'draws_today': 0,
        'course_deferred_until': 0.0,
        'all_daily_tasks_claimed': False,
        'day3_gift_checked': False,
        'dream_box_claimed': False,
        'event_absent_date': '',
    }


def load_event_state(now: datetime | None = None) -> dict:
    """读取当日活动状态；跨天保留 `day3_gift_checked` / `dream_box_claimed`，其余当日清零。"""
    today = _today_str(now)
    base = _empty_state(today)
    try:
        if not NEWYEAR_EVENT_PROGRESS_FILE.exists():
            return base
        raw = json.loads(NEWYEAR_EVENT_PROGRESS_FILE.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return base
    except Exception:
        return base
    if raw.get('date') == today:
        merged = dict(base)
        merged.update(raw)
        if not isinstance(merged.get('pending_courses'), list):
            merged['pending_courses'] = []
        return merged
    # 跨天：保留跨日状态（礼盒是否已领），清空当日签到/分享/每日任务/退避
    base['day3_gift_checked'] = bool(raw.get('day3_gift_checked', False))
    base['dream_box_claimed'] = bool(raw.get('dream_box_claimed', False))
    return base


def save_event_state(state: dict) -> None:
    """原子写活动进度文件。"""
    NEWYEAR_EVENT_PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = NEWYEAR_EVENT_PROGRESS_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, NEWYEAR_EVENT_PROGRESS_FILE)


def mark_course_finished_in_state(course_name: str) -> None:
    """限定课结课后从 pending_courses 中移除对应项。"""
    st = load_event_state()
    pending = [c for c in st.get('pending_courses') or [] if c != course_name]
    if len(pending) != len(st.get('pending_courses') or []):
        st['pending_courses'] = pending
        save_event_state(st)


# =====================================================================
# 纯 XML 解析工具（便于离线单元测试）
# =====================================================================

def _center(bounds: tuple[int, int, int, int]) -> tuple[int, int]:
    x1, y1, x2, y2 = bounds
    return (x1 + x2) // 2, (y1 + y2) // 2


def find_node_by_desc(
    xml: str,
    target: str,
    *,
    exact: bool = True,
) -> tuple[str, tuple[int, int], tuple[int, int, int, int]] | None:
    """按 content-desc 找节点，返回 `(desc, (cx, cy), bounds)`。"""
    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        if (exact and desc == target) or (not exact and target in desc):
            return (desc, _center(bounds), bounds)
    return None


def find_event_entry(xml: str, w: int, h: int) -> tuple[int, int] | None:
    """在主页面右侧找「好事发生」入口（content-desc="元旦活动"）。"""
    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        if desc == '元旦活动' or '好事发生' in desc or '新年圆梦' in desc:
            cx, cy = _center(bounds)
            if cx >= w * 0.65 and h * 0.08 <= cy <= h * 0.45:
                return (cx, cy)
    return None


def is_event_page(xml: str) -> bool:
    """判断当前是否在「好事发生」活动页（底部「新年小事」/「好运商城」或「签到分享」）。"""
    hits = 0
    for _node, _text, desc, _bounds in iter_xml_nodes(xml):
        if desc in ('新年小事', '好运商城', '签到分享', '活动规则'):
            hits += 1
            if hits >= 2:
                return True
    return False


def is_checkin_modal_open(xml: str) -> bool:
    """判断「签到分享」弹窗是否处于打开状态。"""
    for _node, _text, desc, _bounds in iter_xml_nodes(xml):
        if (desc == '签到分享弹窗蒙层' or desc == '立即分享'
                or '首次分享' in desc or _TIER_RE.match(desc)):
            return True
    return False


def parse_checkin_modal(xml: str, w: int, h: int) -> dict:
    """解析「签到分享」弹窗：返回分享按钮/待领分享元气按钮/是否已分享、签到按钮状态、元气档位列表、关闭按钮。

    实测（2027-01-01/02 1080x2412）：
      - 左侧分享按钮 bounds=[146,1587][529,1706] 三态流转：
        1. 未分享：desc="首次分享得5元气值"（点击拉起 QQ 选人页）；
        2. 分享完成后待领元气：desc="立即领取"（黄底红点，需再点一次才真正 +5 元气值）；
        3. 已领完今日分享元气：desc="立即分享"（可继续分享但不再给元气值）。
      - 右侧签到按钮 bounds=[551,1587][934,1706]：
        未签到前 desc="领取今日元气值"，已签到后变为 desc="已领取"。
    """
    share_pt: tuple[int, int] | None = None
    share_desc = ''
    share_claim_pt: tuple[int, int] | None = None
    share_claim_desc = ''
    shared_today = False
    checkin_btn: tuple[str, tuple[int, int]] | None = None
    checked_in = False
    close_pt: tuple[int, int] | None = None
    tiers: list[dict] = []

    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        x1, y1, x2, y2 = bounds
        cx, cy = _center(bounds)

        if desc == '关闭' and (x2 - x1) < w * 0.25 and (y2 - y1) < h * 0.15:
            close_pt = (cx, cy)
            continue

        # 左下角分享/领取分享元气按钮（x2 <= 0.52w, y∈[0.58h, 0.78h], 宽>=0.22w）
        if (x2 <= int(w * 0.52) and int(h * 0.58) <= cy <= int(h * 0.78)
                and (x2 - x1) >= int(w * 0.22)):
            if '分享' in desc:
                share_pt = (cx, cy)
                share_desc = desc
                # 「首次分享得5元气值」= 今日未拿分享元气；「立即分享」= 今日已领完分享元气
                shared_today = ('首次' not in desc and '元气' not in desc and '得' not in desc)
                continue
            if any(k in desc for k in ('领取', '领')) and '已领' not in desc:
                # 分享成功后左侧按钮变为黄底红点「立即领取」，需点击才真正发放 +5 元气值
                share_claim_pt = (cx, cy)
                share_claim_desc = desc
                shared_today = False
                continue

        # 档位节点：「第1档，需5元气，已领取」/「第3档，需15元气，未解锁」/「…，可领取」
        m_tier = _TIER_RE.match(desc)
        if m_tier:
            idx = int(m_tier.group(1))
            tail = m_tier.group(2)
            if '已领' in tail:
                state = 'claimed'
            elif '未解锁' in tail or '待解锁' in tail:
                state = 'locked'
            else:
                state = 'claimable'
            visible = (x2 - x1) >= int(w * 0.06) and int(w * 0.12) <= cx <= int(w * 0.88)
            tiers.append({
                'index': idx,
                'desc': desc,
                'state': state,
                'pt': (cx, cy),
                'bounds': bounds,
                'visible': visible,
            })
            continue

        # 右下角签到按钮（与分享按钮同行，位于右半边 y∈[0.58h, 0.78h], x1>=0.48w）
        if x1 >= int(w * 0.48) and int(h * 0.58) <= cy <= int(h * 0.78) and (x2 - x1) >= int(w * 0.22):
            if '已领' in desc or '已签' in desc:
                checked_in = True
                checkin_btn = (desc, (cx, cy))
            elif any(k in desc for k in ('签到', '领取', '领')):
                checkin_btn = (desc, (cx, cy))

    return {
        'share_pt': share_pt,
        'share_desc': share_desc,
        'share_claim_pt': share_claim_pt,
        'share_claim_desc': share_claim_desc,
        'shared_today': shared_today,
        'checkin_btn': checkin_btn,
        'checked_in': checked_in,
        'tiers': tiers,
        'close_pt': close_pt,
    }


def parse_daily_task_card(xml: str, w: int, h: int) -> dict | None:
    """解析活动主页日历区当前展示的每日任务卡片。

    实测节点（1080x2412）：
      - 卡片容器：`FrameLayout desc="完成 1 次出门打工，领取奖励" bounds=[10,651][737,1201]`
      - 底部按钮：`Button desc="立即领取" / "去完成" / "已完成去抽奖" bounds=[124,1050][624,1151]`
      - 翻页箭头：`上一个任务` / `下一个任务`
    """
    card_desc = ''
    btn_desc = ''
    btn_pt: tuple[int, int] | None = None
    next_pt: tuple[int, int] | None = None

    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        x1, y1, x2, y2 = bounds
        cx, cy = _center(bounds)
        if desc == '下一个任务':
            next_pt = (cx, cy)
            continue
        if desc == '上一个任务':
            continue
        # 日历卡区域：左侧 0..0.72w，中部 0.25h..0.52h
        if x2 > int(w * 0.75) or y1 < int(h * 0.24) or y2 > int(h * 0.54):
            continue
        bw, bh = x2 - x1, y2 - y1
        if bw >= int(w * 0.55) and bh >= int(h * 0.16):
            card_desc = desc
        elif bw >= int(w * 0.35) and y1 >= int(h * 0.40) and bh <= int(h * 0.08):
            btn_desc = desc
            btn_pt = (cx, cy)

    if not card_desc and not btn_desc:
        return None

    # 从卡片 desc 去掉尾部状态段，提取稳定任务标题（如「完成 1 次出门打工」）
    title = re.split(r'[，,]', card_desc, maxsplit=1)[0].strip() if card_desc else btn_desc
    if btn_desc == '立即领取' or ('领取奖励' in card_desc and '已领取' not in card_desc):
        state = 'claimable'
    elif '已领取' in card_desc or '已完成' in card_desc or '已完成' in btn_desc or btn_desc == '已领取':
        state = 'claimed'
    else:
        state = 'todo'

    return {
        'title': title,
        'card_desc': card_desc,
        'btn_desc': btn_desc,
        'btn_pt': btn_pt,
        'next_pt': next_pt,
        'state': state,
    }


def parse_seven_day_grid(xml: str, w: int, h: int) -> dict:
    """解析活动主页下半区「做 7 日小事 · 领圆梦礼盒」。

    返回：
      - days: list[{day, desc, course_name, state('todo'|'locked'|'claimable'|'done'), btn_pt}]
      - day3_gift: {desc, pt, claimable} | None
      - dream_box: {desc, pt, done_count, total_count, claimable, claimed} | None
    """
    days_by_num: dict[int, dict] = {}
    day3_gift: dict | None = None
    dream_box: dict | None = None

    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        cx, cy = _center(bounds)
        if cy < int(h * 0.50) or cy > int(h * 0.90):
            continue

        if '第3日好礼' in desc:
            claimable = ('领取' in desc or '可领' in desc) and '已领' not in desc
            day3_gift = {
                'desc': desc,
                'pt': (cx, cy),
                'claimable': claimable,
                'claimed': '已领' in desc,
            }
            continue

        if '圆梦礼盒' in desc:
            pm = re.search(r'(\d+)\s*/\s*(\d+)', desc)
            done_c = int(pm.group(1)) if pm else 0
            total_c = int(pm.group(2)) if pm else 7
            claimed = '已领' in desc
            claimable = (not claimed) and (
                (total_c > 0 and done_c >= total_c)
                or '领取' in desc
                or '可领' in desc
            )
            dream_box = {
                'desc': desc,
                'pt': (cx, cy),
                'done_count': done_c,
                'total_count': total_c,
                'claimable': claimable,
                'claimed': claimed,
            }
            continue

        m_btn = _DAY_BTN_RE.match(desc)
        if m_btn:
            day_num = int(m_btn.group(1))
            action = m_btn.group(2).strip()
            entry = days_by_num.setdefault(day_num, {
                'day': day_num, 'desc': '', 'course_name': f'第{day_num}天限定课',
                'state': 'locked', 'btn_pt': (cx, cy),
            })
            entry['btn_pt'] = (cx, cy)
            entry['btn_desc'] = desc
            if ('领取' in action or '可领' in action) and '已领' not in action:
                entry['state'] = 'claimable'
            elif '去完成' in action:
                entry['state'] = 'todo'
            elif '待解锁' in action or '未解锁' in action:
                entry['state'] = 'locked'
            elif '已完成' in action or '已领' in action:
                entry['state'] = 'done'
            continue

        m_card = _DAY_CARD_RE.match(desc)
        if m_card:
            day_num = int(m_card.group(1))
            body = m_card.group(2)
            entry = days_by_num.setdefault(day_num, {
                'day': day_num, 'desc': desc, 'course_name': f'第{day_num}天限定课',
                'state': 'locked', 'btn_pt': (cx, cy),
            })
            if not entry.get('desc'):
                entry['desc'] = desc
            # 提取课程名：「解锁新年广播操课程图鉴，去完成」/「完成做份新年早餐课程，待解锁」
            cm = re.search(r'(?:解锁|完成)(.+?)(?:课程图鉴|课程)', body)
            if cm:
                entry['course_name'] = cm.group(1).strip()
            # 若按钮尚未覆盖状态，从卡片文案兜底推导
            if 'btn_desc' not in entry:
                if ('领取' in body or '可领' in body) and '已领' not in body:
                    entry['state'] = 'claimable'
                elif '去完成' in body:
                    entry['state'] = 'todo'
                elif '待解锁' in body or '未解锁' in body:
                    entry['state'] = 'locked'
                elif '已完成' in body or '已领' in body:
                    entry['state'] = 'done'

    days = [days_by_num[k] for k in sorted(days_by_num)]
    return {'days': days, 'day3_gift': day3_gift, 'dream_box': dream_box}


def find_reward_dismiss_point(xml: str, w: int, h: int) -> tuple[int, int] | None:
    """找活动领奖弹窗的关闭点（通用「关闭奖励弹窗」/「点击空白处退出」/ 抽奖结果「恭喜获得」关闭钮）。"""
    has_congrats = False
    small_close: tuple[int, int] | None = None
    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if desc == '关闭奖励弹窗':
            # 全屏遮罩，点下沿空白区关闭（同 daily_gift._dismiss_reward_popup）
            return (w // 2, int(h * 0.83))
        if desc == '恭喜获得':
            has_congrats = True
        elif desc == '关闭':
            x1, y1, x2, y2 = bounds
            if (x2 - x1) < w * 0.25 and (y2 - y1) < h * 0.15:
                small_close = _center(bounds)
    if has_congrats and small_close is not None:
        return small_close
    pt = find_share_reward_dismiss(xml)
    if pt is not None:
        return pt
    return None


def parse_shop_draw_button(xml: str, w: int, h: int) -> tuple[int, int] | None:
    """在好运商城找「99星币1抽」按钮（严格排除「99钻石1抽」与右半屏按钮）。"""
    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc or '钻石' in desc:
            continue
        if desc == '99星币1抽' or ('星币' in desc and '抽' in desc):
            cx, cy = _center(bounds)
            if cx <= int(w * 0.52) and int(h * 0.65) <= cy <= int(h * 0.90):
                return (cx, cy)
    return None


def parse_draw_confirm_dialog(xml: str, w: int, h: int) -> dict | None:
    """解析好运商城「确认订单」弹窗（星币支付确认）。

    实测节点（1080x2412）：
      - 勾选框：CheckBox desc="未同意《好运商店抽奖活动规则》" → 点击后变为 "已同意《好运商店抽奖活动规则》"
      - 支付按钮：Button desc="99星币 支付"（绝不认含「钻石」的支付按钮！）
      - 关闭按钮：Button desc="关闭" bounds=[972,1694][1037,1759]
    """
    checkbox_pt: tuple[int, int] | None = None
    agreed = False
    pay_pt: tuple[int, int] | None = None
    pay_desc = ''
    close_pt: tuple[int, int] | None = None
    has_order_cue = False

    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        x1, y1, x2, y2 = bounds
        cx, cy = _center(bounds)
        if '好运商店抽奖活动规则' in desc or desc == '好运抽奖':
            has_order_cue = True
        if '未同意' in desc and '规则' in desc:
            checkbox_pt = (cx, cy)
            agreed = False
            has_order_cue = True
        elif '已同意' in desc and '规则' in desc:
            checkbox_pt = (cx, cy)
            agreed = True
            has_order_cue = True
        elif '支付' in desc and '星币' in desc and '钻石' not in desc:
            pay_pt = (cx, cy)
            pay_desc = desc
            has_order_cue = True
        elif desc == '关闭' and (x2 - x1) < w * 0.20 and (y2 - y1) < h * 0.10 and y1 >= int(h * 0.55):
            close_pt = (cx, cy)

    if not has_order_cue:
        return None
    return {
        'checkbox_pt': checkbox_pt,
        'agreed': agreed,
        'pay_pt': pay_pt,
        'pay_desc': pay_desc,
        'close_pt': close_pt,
    }


def parse_draw_result_modal(xml: str, w: int, h: int) -> dict | None:
    """解析抽奖结果弹窗（恭喜获得 + 奖品名 + 关闭按钮，或通用「关闭奖励弹窗」）。"""
    has_congrats = False
    prize = ''
    close_pt: tuple[int, int] | None = None
    for _node, _text, desc, bounds in iter_xml_nodes(xml):
        if not desc:
            continue
        x1, y1, x2, y2 = bounds
        cx, cy = _center(bounds)
        if desc == '关闭奖励弹窗':
            return {'prize': prize, 'close_pt': (w // 2, int(h * 0.83))}
        if desc == '恭喜获得':
            has_congrats = True
        elif desc.startswith('·') and desc.endswith('·'):
            prize = desc.strip('·').strip()
        elif desc == '关闭' and (x2 - x1) < w * 0.25 and (y2 - y1) < h * 0.15:
            close_pt = (cx, cy)
    if has_congrats and close_pt is not None:
        return {'prize': prize, 'close_pt': close_pt}
    return None


# =====================================================================
# 场景类
# =====================================================================

class NewYearEventScenario(DeviceScenario):
    """「新年圆梦 · 好事发生」元旦限时活动场景。"""

    def __init__(self, dev=None):
        super().__init__(dev)
        self.last_run_at: datetime | None = None

    def _event_cfg(self):
        return getattr(self.cfg, 'newyear_event', None)

    def _resolve_share_target(self) -> str:
        """分享对象优先级：newyear_event.share_target > daily_share > gift_bag。"""
        ev = self._event_cfg()
        ds = getattr(self.cfg, 'daily_share', None)
        gb = getattr(self.cfg, 'gift_bag', None)
        for cand in (
            getattr(ev, 'share_target', '') if ev else '',
            getattr(ds, 'share_target', '') if ds else '',
            getattr(gb, 'share_target', '') if gb else '',
        ):
            s = (cand or '').strip()
            if s:
                return s
        return ''

    def _dismiss_reward_popup(self, wait_seconds: float = REWARD_WAIT) -> bool:
        """等待并关闭「恭喜获得」全屏奖励遮罩，返回是否关闭过。"""
        w, h = self.dev.window_size()
        deadline = time.time() + max(0.5, wait_seconds)
        dismissed = False
        while time.time() < deadline:
            xml = self.dev.d.dump_hierarchy()
            pt = find_reward_dismiss_point(xml, w, h)
            if pt is not None:
                self.click(*pt)
                dismissed = True
                time.sleep(0.8)
                # 再确认一层是否还有连续弹层
                xml2 = self.dev.d.dump_hierarchy()
                if find_reward_dismiss_point(xml2, w, h) is None:
                    return True
                continue
            if dismissed:
                return True
            time.sleep(0.5)
        return dismissed

    def _open_event_page(self) -> bool:
        """从主页面点击右侧「好事发生」入口进入活动页；主页面无入口返回 False。"""
        w, h = self.dev.window_size()
        xml = self.dev.d.dump_hierarchy()
        if is_event_page(xml):
            return True
        entry = find_event_entry(xml, w, h)
        if entry is None:
            # OCR 兜底（防止 content-desc 改名）
            hit = self.see('newyear_event_entry')
            if hit and hit[0] >= w * 0.65 and hit[1] <= h * 0.45:
                entry = (hit[0], hit[1])
        if entry is None:
            return False

        log(f'好事发生: 点击主页面活动入口 ({entry[0]}, {entry[1]})')
        self.click(*entry)
        deadline = time.time() + PAGE_WAIT
        while time.time() < deadline:
            time.sleep(0.8)
            xml2 = self.dev.d.dump_hierarchy()
            if is_event_page(xml2):
                # 确保在「新年小事」页签
                tab = find_node_by_desc(xml2, '新年小事', exact=True)
                if tab and find_node_by_desc(xml2, '99星币1抽', exact=True):
                    self.click(*tab[1])
                    time.sleep(0.8)
                return True
        raise RuntimeError('好事发生: 点击活动入口后未进入活动页面')

    def _leave_event_page(self) -> None:
        """从活动页/弹窗逐层退回主页面。"""
        w, h = self.dev.window_size()
        for _ in range(4):
            try:
                if self.see('main_sign'):
                    return
            except Exception:  # noqa: BLE001
                pass
            xml = self.dev.d.dump_hierarchy()
            pt = find_reward_dismiss_point(xml, w, h)
            if pt is not None:
                self.click(*pt)
                time.sleep(0.6)
                continue
            if is_checkin_modal_open(xml):
                cl = find_node_by_desc(xml, '关闭', exact=True)
                if cl:
                    self.click(*cl[1])
                    time.sleep(0.6)
                    continue
            back_btn = find_node_by_desc(xml, '返回', exact=True)
            if back_btn:
                self.click(*back_btn[1])
            else:
                self.go_back()
            time.sleep(1.0)
        try:
            self.ensure_main_page()
        except Exception as e:  # noqa: BLE001
            log(f'好事发生: 收尾回主页面失败: {e}')

    # ---- 1. 签到分享 ----

    def _do_checkin_share(self, state: dict) -> dict:
        """打开「签到分享」弹窗：每日签到 + 每日首次分享 + 领取全部已解锁元气档位。"""
        w, h = self.dev.window_size()
        xml = self.dev.d.dump_hierarchy()
        btn = find_node_by_desc(xml, '签到分享', exact=True)
        if not btn:
            log('好事发生: 活动页未找到「签到分享」入口，跳过')
            return {'checked_in': state.get('checked_in', False),
                    'shared': state.get('shared', False), 'tiers_claimed': 0}

        log(f'好事发生: 打开签到分享 ({btn[1][0]}, {btn[1][1]})')
        self.click(*btn[1])
        opened = False
        deadline = time.time() + MODAL_WAIT
        while time.time() < deadline:
            time.sleep(0.7)
            xml = self.dev.d.dump_hierarchy()
            if is_checkin_modal_open(xml):
                opened = True
                break
        if not opened:
            log('好事发生: 签到分享弹窗未弹出，跳过')
            return {'checked_in': state.get('checked_in', False),
                    'shared': state.get('shared', False), 'tiers_claimed': 0}

        tiers_claimed = 0
        try:
            info = parse_checkin_modal(xml, w, h)
            # 1) 每日签到
            if info['checked_in']:
                state['checked_in'] = True
            elif info['checkin_btn'] is not None:
                label, pt = info['checkin_btn']
                log(f'好事发生: 签到分享点击「{label}」({pt[0]}, {pt[1]})')
                self.click(*pt)
                time.sleep(1.0)
                self._dismiss_reward_popup(wait_seconds=2.5)
                xml = self.dev.d.dump_hierarchy()
                info = parse_checkin_modal(xml, w, h)
                state['checked_in'] = bool(info['checked_in']) or True
                save_event_state(state)

            def _claim_share_energy(cur_xml: str, cur_info: dict) -> tuple[str, dict, bool]:
                """左侧按钮处于「立即领取」态时点击领取 +5 元气值。"""
                if cur_info.get('share_claim_pt') is None:
                    return cur_xml, cur_info, False
                pt = cur_info['share_claim_pt']
                lbl = cur_info.get('share_claim_desc') or '立即领取'
                log(f'好事发生: 签到分享点击左侧「{lbl}」领取分享元气值 ({pt[0]}, {pt[1]})')
                self.click(*pt)
                time.sleep(1.0)
                self._dismiss_reward_popup(wait_seconds=2.5)
                new_xml = self.dev.d.dump_hierarchy()
                new_info = parse_checkin_modal(new_xml, w, h)
                state['shared'] = bool(new_info['shared_today']) or (new_info.get('share_claim_pt') is None)
                save_event_state(state)
                return new_xml, new_info, True

            # 2) 每日首次分享：未分享「首次分享得5元气值」→ 分享后变「立即领取」→ 领取后变「立即分享」
            if info.get('share_claim_pt') is not None:
                # 已分享过但尚未点「立即领取」：无论 state['shared'] 是否为真都先领掉（无重复发消息风险）
                xml, info, _ = _claim_share_energy(xml, info)
            elif info['shared_today']:
                state['shared'] = True
            elif not state.get('shared'):
                target = self._resolve_share_target()
                if not target:
                    log('好事发生: 未配置分享对象（可在好事发生/每日分享/福袋设置），跳过每日分享')
                elif info['share_pt'] is not None:
                    log(f'好事发生: 签到分享点击「{info["share_desc"] or "首次分享"}」，准备分享给「{target}」')
                    self.click(*info['share_pt'])
                    picker_opened = False
                    for _ in range(SHARE_PICKER_WAIT):
                        time.sleep(1.0)
                        xml = self.dev.d.dump_hierarchy()
                        if not is_checkin_modal_open(xml):
                            picker_opened = True
                            break
                    if picker_opened:
                        sent, _early = pick_and_send_qq_share(
                            self,
                            xml,
                            target,
                            log_prefix='好事发生: 签到分享 ',
                            is_back_fn=lambda cur_xml: is_checkin_modal_open(cur_xml) or is_event_page(cur_xml),
                            sleep_fn=time.sleep,
                        )
                        if sent:
                            for _ in range(SHARE_BACK_WAIT):
                                time.sleep(0.8)
                                xml = self.dev.d.dump_hierarchy()
                                ret_pt = find_return_to_pet(xml)
                                if ret_pt is not None:
                                    self.click(*ret_pt)
                                    continue
                                if is_checkin_modal_open(xml) or is_event_page(xml):
                                    break
                            self._dismiss_reward_popup(wait_seconds=1.5)
                            log(f'好事发生: 签到分享已分享给「{target}」')
                            # 若分享后退回活动主页，先重开弹窗以便点「立即领取」拿 +5 元气值
                            xml = self.dev.d.dump_hierarchy()
                            if not is_checkin_modal_open(xml) and is_event_page(xml):
                                rebtn = find_node_by_desc(xml, '签到分享', exact=True)
                                if rebtn:
                                    self.click(*rebtn[1])
                                    time.sleep(1.2)
                                    xml = self.dev.d.dump_hierarchy()
                            # 实测：分享返回后左侧按钮变为黄底红点「立即领取」，需点击才发放 +5 元气值
                            for _ in range(3):
                                info = parse_checkin_modal(xml, w, h)
                                if info.get('share_claim_pt') is not None or info['shared_today']:
                                    break
                                time.sleep(0.8)
                                xml = self.dev.d.dump_hierarchy()
                            if info.get('share_claim_pt') is not None:
                                xml, info, _ = _claim_share_energy(xml, info)
                            else:
                                state['shared'] = bool(info['shared_today']) or ('首次' not in (info.get('share_desc') or ''))
                                save_event_state(state)
                        else:
                            log('好事发生: 签到分享未完成发送，本次不标记已分享')
                    else:
                        log('好事发生: 点击分享按钮未拉起 QQ 选人页，跳过')
                else:
                    log('好事发生: 签到分享弹窗未找到左侧分享按钮，跳过每日分享')

            # 若分享后退到了活动主页，重开弹窗以领取刚解锁的元气档位
            xml = self.dev.d.dump_hierarchy()
            if not is_checkin_modal_open(xml) and is_event_page(xml):
                rebtn = find_node_by_desc(xml, '签到分享', exact=True)
                if rebtn:
                    self.click(*rebtn[1])
                    time.sleep(1.2)
                    xml = self.dev.d.dump_hierarchy()

            # OCR 记录当前元气值（纯展示/日志）
            try:
                ocr_txt = ' '.join(t for t, *_ in ocr_screen(self.screen()))
                em = _ENERGY_RE.search(ocr_txt)
                if em:
                    state['energy'] = int(em.group(1))
            except Exception:
                pass

            # 3) 横向扫描第 1~11 档，领取所有可领档位
            tiers_claimed = self._claim_checkin_tiers(w, h)
            save_event_state(state)
        finally:
            xml_end = self.dev.d.dump_hierarchy()
            if is_checkin_modal_open(xml_end):
                info_end = parse_checkin_modal(xml_end, w, h)
                if info_end['close_pt'] is not None:
                    self.click(*info_end['close_pt'])
                    time.sleep(0.8)
                else:
                    self.go_back()
                    time.sleep(0.8)

        return {
            'checked_in': bool(state.get('checked_in')),
            'shared': bool(state.get('shared')),
            'tiers_claimed': tiers_claimed,
        }

    def _claim_checkin_tiers(self, w: int, h: int) -> int:
        """在签到分享弹窗里扫描并领取所有「可领取」元气档位（最多左滑 3 屏）。"""
        claimed = 0
        tried_indices: set[int] = set()
        for scroll_idx in range(4):
            xml = self.dev.d.dump_hierarchy()
            if not is_checkin_modal_open(xml):
                break
            info = parse_checkin_modal(xml, w, h)
            claimable = [
                t for t in info['tiers']
                if t['state'] == 'claimable' and t['visible'] and t['index'] not in tried_indices
            ]
            while claimable:
                t = claimable[0]
                tried_indices.add(t['index'])
                log(f'好事发生: 领取元气档位「{t["desc"]}」({t["pt"][0]}, {t["pt"][1]})')
                self.click(*t['pt'])
                time.sleep(1.0)
                self._dismiss_reward_popup(wait_seconds=3.0)
                claimed += 1
                xml = self.dev.d.dump_hierarchy()
                if not is_checkin_modal_open(xml):
                    return claimed
                info = parse_checkin_modal(xml, w, h)
                claimable = [
                    x for x in info['tiers']
                    if x['state'] == 'claimable' and x['visible'] and x['index'] not in tried_indices
                ]
            # 如果当前已看到「未解锁」档位（档位按元气递增），后面全未解锁，无需再左滑
            if any(t['state'] == 'locked' for t in info['tiers']):
                break
            if scroll_idx < 3 and info['tiers']:
                row_y = info['tiers'][0]['pt'][1]
                self.dev.drag(int(w * 0.84), row_y, int(w * 0.18), row_y, 0.35)
                time.sleep(0.7)
        return claimed

    # ---- 2. 每日任务轮播领奖 ----

    def _claim_daily_tasks(self, state: dict | None = None) -> tuple[int, bool, dict[str, str]]:
        """遍历每日任务轮播，领取所有「立即领取」奖励并记录未完成任务类型。

        返回 `(本次领取数, 是否全部每日任务均已领取, {任务标题: 状态})`。
        """
        w, h = self.dev.window_size()
        claimed = 0
        seen_states: dict[str, str] = {}

        for _step in range(MAX_TASK_CAROUSEL_STEPS):
            xml = self.dev.d.dump_hierarchy()
            card = parse_daily_task_card(xml, w, h)
            if card is None:
                break
            title = card['title']
            tstate = card['state']

            if tstate == 'claimable' and card['btn_pt'] is not None:
                log(f'好事发生: 领取每日任务奖励「{title}」({card["btn_pt"][0]}, {card["btn_pt"][1]})')
                self.click(*card['btn_pt'])
                time.sleep(1.0)
                self._dismiss_reward_popup(wait_seconds=REWARD_WAIT)
                claimed += 1
                seen_states[title] = 'claimed'
                # 实测：领完后轮播会自动切到下一张卡，直接重读当前卡而不点「下一个任务」
                continue

            already_seen = title in seen_states
            seen_states[title] = tstate
            if already_seen and len(seen_states) >= 2:
                break
            if card['next_pt'] is None:
                break
            self.click(*card['next_pt'])
            time.sleep(0.75)

        all_claimed = bool(seen_states) and all(v == 'claimed' for v in seen_states.values())
        if state is not None and seen_states:
            todo_titles = [k for k, v in seen_states.items() if v == 'todo']
            state['need_daily_study'] = any(('上课' in t or '课程' in t) for t in todo_titles)
            state['need_daily_work'] = any('打工' in t for t in todo_titles)
            state['need_daily_draw'] = any('抽奖' in t for t in todo_titles)
            state['other_daily_todo'] = any('抽奖' not in t for t in todo_titles)
            state['all_daily_tasks_claimed'] = all_claimed
        if seen_states:
            summary = ', '.join(f'{k}:{v}' for k, v in seen_states.items())
            log(f'好事发生: 每日任务扫描完毕（本次领 {claimed} 项；{summary}）')
        return claimed, all_claimed, seen_states

    # ---- 2.5 好运商城星币自动抽奖（仅用 99 星币 1 抽，绝不碰钻石）----

    @staticmethod
    def plan_star_coin_draws(
        state: dict,
        *,
        today_str: str | None = None,
    ) -> tuple[bool, int, int, str]:
        """按「每日参与 2 次抽奖（+40 星币）」规则决定本轮是否抽奖与门槛。

        返回 `(should_check, min_coins_required, max_draws, reason)`：
          - 非最后一天：
            1) 当日抽奖任务已完成（`need_daily_draw=False`）→ 不抽，把星币留给明天凑满 198；
            2) 当日抽奖任务未完成（`need_daily_draw=True`）→ 必须凑满剩余次数 × 99（默认 198）
               才开抽，且本轮最多抽满所需次数（默认 2 次），多余星币留给明天。
          - 活动最后一天（`today >= EVENT_LAST_DATE`）：
            优先先凑满 198 完成最后一天 2 抽返 40 星币；当日其余产星币渠道已全部完成或抽奖任务
            已领完后，再按 99/抽清完所有剩余星币，避免活动结束过期浪费。
        """
        today = today_str or _today_str()
        is_last_day = today >= EVENT_LAST_DATE
        need_draw = bool(state.get('need_daily_draw'))
        draws_today = max(0, int(state.get('draws_today') or 0))

        if need_draw:
            rem = max(1, DRAW_TASK_COUNT - draws_today)
            need_coins = rem * DRAW_COST_STAR_COINS
            no_more_sources = (
                bool(state.get('checked_in'))
                and not bool(state.get('other_daily_todo'))
                and not bool(state.get('pending_courses'))
            )
            if is_last_day and no_more_sources:
                return (True, DRAW_COST_STAR_COINS, MAX_DRAWS_PER_RUN, '活动最后一天清理剩余星币')
            return (
                True,
                need_coins,
                rem,
                f'需凑满 {need_coins} 星币连抽 {rem} 次以完成今日「参与 2 次抽奖」任务',
            )

        if is_last_day:
            return (True, DRAW_COST_STAR_COINS, MAX_DRAWS_PER_RUN, '活动最后一天清理剩余星币')
        return (False, DRAW_BATCH_COST, 0, '今日抽奖任务已完成，保留星币留待明日凑满 198 再抽')

    def _read_star_coins(self, xml: str | None = None) -> int | None:
        """读取顶部「星币」胶囊里的当前星币余额（依次尝试右 2/3、整胶囊与白字掩膜 OCR）。"""
        if xml is None:
            xml = self.dev.d.dump_hierarchy()
        star = find_node_by_desc(xml, '星币', exact=True)
        if not star:
            return None
        x1, y1, x2, y2 = star[2]
        scr = self.screen()
        if scr is None:
            return None
        sh, sw = scr.shape[:2]
        cx1 = max(0, x1 + (x2 - x1) // 3)
        cx2 = min(sw, x2)
        cy1 = max(0, y1)
        cy2 = min(sh, y2)
        if cy2 <= cy1 or cx2 <= cx1:
            return None
        import cv2
        from src.ocr import ocr_texts
        crops = [scr[cy1:cy2, cx1:cx2], scr[cy1:cy2, max(0, x1):cx2]]
        # 兜底：提取胶囊内高亮度白字（在好运商城蓝天背景上置信度 ~1.0）
        pad_crop = scr[max(0, cy1 - 8):min(sh, cy2 + 8), cx1:min(sw, cx2 + 8)]
        if pad_crop.size > 0:
            hsv = cv2.cvtColor(pad_crop, cv2.COLOR_RGB2HSV)
            mask = ((hsv[:, :, 2] >= 200) & (hsv[:, :, 1] <= 60)).astype('uint8') * 255
            crops.append(cv2.cvtColor(255 - mask, cv2.COLOR_GRAY2RGB))
        for crop in crops:
            if crop.size == 0:
                continue
            for txt, *_ in ocr_texts(crop):
                m = re.search(r'(\d+)', txt.replace(' ', ''))
                if m:
                    return int(m.group(1))
        return None

    def _do_star_coin_draws(
        self,
        state: dict,
        *,
        today_str: str | None = None,
        force_shop_check: bool = False,
    ) -> int:
        """按 198 星币成对凑单策略在好运商城自动执行「99星币1抽」（绝不使用钻石）。

        - 常规日：当日「参与 2 次抽奖」未完成且星币 >= 198（或已抽 1 次时 >= 99）才开抽，
          抽满 2 次立刻停手领 40 星币返利；已完成当日抽奖任务则攒币留待明日凑满 198。
        - 活动最后一天：完成 2 抽返利后按 99/抽清完剩余星币，避免过期浪费。
        - 注：「新年小事」页顶部为浅色木梁背景，白字星币偶发 OCR 为空；若未读到或刚领完
          奖励（`force_shop_check`），切到「好运商城」（蓝天背景，置信度 1.0）再准确读余额。
        """
        should_check, min_coins, max_draws, reason = self.plan_star_coin_draws(
            state, today_str=today_str,
        )
        if not should_check or max_draws <= 0:
            log(f'好事发生: {reason}')
            return 0

        w, h = self.dev.window_size()
        xml = self.dev.d.dump_hierarchy()
        coins = self._read_star_coins(xml)
        if coins is not None:
            state['star_coins'] = coins
            if coins < min_coins and not force_shop_check:
                log(f'好事发生: 当前星币 {coins} < {min_coins}（{reason}），暂不抽奖')
                return 0

        # 切换到「好运商城」页签
        shop_tab = find_node_by_desc(xml, '好运商城', exact=True)
        if not shop_tab:
            log('好事发生: 未找到「好运商城」页签，跳过自动抽奖')
            return 0
        log(f'好事发生: 切到「好运商城」核对星币并自动抽奖（预读余额: {coins}，门槛: {min_coins}，上限: {max_draws} 抽）')
        self.click(*shop_tab[1])
        time.sleep(1.2)

        draws = 0
        try:
            while draws < max_draws:
                xml = self.dev.d.dump_hierarchy()
                cur_coins = self._read_star_coins(xml)
                if cur_coins is not None:
                    state['star_coins'] = cur_coins
                # 首抽前必须满足整批门槛（默认 198），已开抽后只需满足单抽 99 完成本批
                need_now = min_coins if draws == 0 else DRAW_COST_STAR_COINS
                if cur_coins is None or cur_coins < need_now:
                    log(f'好事发生: 剩余星币 {cur_coins} < {need_now}（{reason}），停止抽奖')
                    break

                draw_btn = parse_shop_draw_button(xml, w, h)
                if draw_btn is None:
                    log('好事发生: 好运商城未找到「99星币1抽」按钮，停止抽奖')
                    break

                log(f'好事发生: 点击「99星币1抽」({draw_btn[0]}, {draw_btn[1]})（余额 {cur_coins} 星币）')
                self.click(*draw_btn)

                # 等「确认订单」弹窗出现
                dialog = None
                deadline = time.time() + DRAW_CONFIRM_WAIT
                while time.time() < deadline:
                    time.sleep(0.6)
                    xml = self.dev.d.dump_hierarchy()
                    dialog = parse_draw_confirm_dialog(xml, w, h)
                    if dialog is not None:
                        break
                if dialog is None:
                    log('好事发生: 点击「99星币1抽」后未出现星币确认订单弹窗，停止抽奖')
                    break

                # 安全核验：必须是星币支付按钮（绝不点钻石支付）
                if dialog['pay_pt'] is None:
                    log('好事发生: 确认订单弹窗未找到星币支付按钮（安全中止，绝不用钻石）')
                    if dialog['close_pt'] is not None:
                        self.click(*dialog['close_pt'])
                        time.sleep(0.6)
                    break

                # 勾选「同意《好运商店抽奖活动规则》」
                if not dialog['agreed'] and dialog['checkbox_pt'] is not None:
                    self.click(*dialog['checkbox_pt'])
                    time.sleep(0.6)
                    xml = self.dev.d.dump_hierarchy()
                    dialog = parse_draw_confirm_dialog(xml, w, h)
                    if dialog is None or not dialog['agreed'] or dialog['pay_pt'] is None:
                        log('好事发生: 未能勾选抽奖规则同意框，关闭订单并停止抽奖')
                        if dialog and dialog['close_pt'] is not None:
                            self.click(*dialog['close_pt'])
                            time.sleep(0.6)
                        break

                log(f'好事发生: 确认「{dialog["pay_desc"]}」({dialog["pay_pt"][0]}, {dialog["pay_pt"][1]})')
                self.click(*dialog['pay_pt'])

                # 等抽奖结果弹窗并关闭
                result = None
                deadline = time.time() + DRAW_RESULT_WAIT
                while time.time() < deadline:
                    time.sleep(0.8)
                    xml = self.dev.d.dump_hierarchy()
                    result = parse_draw_result_modal(xml, w, h)
                    if result is not None:
                        break
                if result is None:
                    log('好事发生: 支付后未识别到抽奖结果弹窗，停止继续抽')
                    break

                draws += 1
                state['draws_today'] = max(0, int(state.get('draws_today') or 0)) + 1
                save_event_state(state)
                prize_label = f'「{result["prize"]}」' if result['prize'] else '奖励'
                log(f'好事发生: 第 {draws} 抽获得 {prize_label}，关闭结果弹窗')
                self.click(*result['close_pt'])
                time.sleep(1.0)
        finally:
            # 切回「新年小事」页签，便于后续复扫每日任务（领「参与 2 次抽奖」40 星币）
            xml_back = self.dev.d.dump_hierarchy()
            # 兜底关闭可能残留的确认弹窗/结果弹窗
            res_left = parse_draw_result_modal(xml_back, w, h)
            if res_left is not None:
                self.click(*res_left['close_pt'])
                time.sleep(0.8)
                xml_back = self.dev.d.dump_hierarchy()
            dlg_left = parse_draw_confirm_dialog(xml_back, w, h)
            if dlg_left is not None and dlg_left['close_pt'] is not None:
                self.click(*dlg_left['close_pt'])
                time.sleep(0.8)
                xml_back = self.dev.d.dump_hierarchy()
            home_tab = find_node_by_desc(xml_back, '新年小事', exact=True)
            if home_tab is not None:
                self.click(*home_tab[1])
                time.sleep(1.0)
        return draws

    # ---- 3. 7 日小事领奖与未完成限定课记录 ----

    def _scan_seven_day_grid(self, state: dict, claim_milestone: bool = True) -> dict:
        """扫描 7 日小事区：领取可领阶段奖/第3日好礼/圆梦礼盒，并记录未完成限定课。"""
        w, h = self.dev.window_size()
        xml = self.dev.d.dump_hierarchy()
        grid = parse_seven_day_grid(xml, w, h)
        claimed = 0

        if claim_milestone:
            # 1) 单日卡片本身变为可领态
            for d in grid['days']:
                if d['state'] == 'claimable':
                    log(f'好事发生: 领取第 {d["day"]} 天小事奖励「{d["course_name"]}」')
                    self.click(*d['btn_pt'])
                    time.sleep(1.0)
                    self._dismiss_reward_popup(wait_seconds=REWARD_WAIT)
                    claimed += 1

            # 2) 第 3 日好礼（元气滤镜面饰）
            day3 = next((d for d in grid['days'] if d['day'] == 3), None)
            d3_gift = grid['day3_gift']
            if d3_gift and (
                d3_gift['claimable']
                or (day3 is not None and day3['state'] == 'done'
                    and not d3_gift['claimed'] and not state.get('day3_gift_checked'))
            ):
                log(f'好事发生: 点击「{d3_gift["desc"]}」领取第 3 日好礼')
                self.click(*d3_gift['pt'])
                time.sleep(1.0)
                if self._dismiss_reward_popup(wait_seconds=3.0):
                    claimed += 1
                else:
                    # 可能是预览弹窗：关掉即可
                    xml_after = self.dev.d.dump_hierarchy()
                    cl = find_node_by_desc(xml_after, '关闭', exact=True)
                    if cl:
                        self.click(*cl[1])
                        time.sleep(0.6)
                state['day3_gift_checked'] = True

            # 3) 7/7 圆梦礼盒（绵羊抱抱帽 + 50 星币）
            box = grid['dream_box']
            if box and box['claimable'] and not state.get('dream_box_claimed'):
                log(f'好事发生: 点击「{box["desc"]}」领取圆梦礼盒')
                self.click(*box['pt'])
                time.sleep(1.0)
                if self._dismiss_reward_popup(wait_seconds=3.5):
                    claimed += 1
                    state['dream_box_claimed'] = True
                else:
                    xml_after = self.dev.d.dump_hierarchy()
                    cl = find_node_by_desc(xml_after, '关闭', exact=True)
                    if cl:
                        self.click(*cl[1])
                        time.sleep(0.6)

            if claimed:
                xml = self.dev.d.dump_hierarchy()
                grid = parse_seven_day_grid(xml, w, h)

        pending_courses = [d['course_name'] for d in grid['days'] if d['state'] == 'todo']
        state['pending_courses'] = pending_courses
        if pending_courses:
            log(f'好事发生: 发现待完成的新年限定课: {", ".join(pending_courses)}')
        else:
            log('好事发生: 当前已解锁的 7 日小事限定课均已完成')
        return {'claimed': claimed, 'pending_courses': pending_courses, 'grid': grid}

    # ---- 4. 主任务空闲时：直达上限定课 ----

    def has_pending_course(self) -> bool:
        """本地进度里是否有已解锁未完成的新年限定课且未在退避中。"""
        st = load_event_state()
        if st.get('event_absent_date') == _today_str():
            return False
        if not st.get('pending_courses'):
            return False
        defer_until = float(st.get('course_deferred_until') or 0.0)
        return time.time() >= defer_until

    def daily_task_need(self) -> tuple[bool, bool]:
        """返回 `(是否需要优先打工, 是否需要优先学习)` 以完成今日「好事发生」每日任务。"""
        st = load_event_state()
        if st.get('event_absent_date') == _today_str():
            return False, False
        return bool(st.get('need_daily_work')), bool(st.get('need_daily_study'))

    def run_special_course(
        self,
        school_scen: DeviceScenario | None = None,
        on_course_finish: Callable[[str], None] | None = None,
    ) -> bool:
        """从活动页点「第N天，去完成按钮」直达学园并开始 30 分钟限定课。

        参数：
          - school_scen: 传入调度器的 `self.school`，开课成功后把 pending 登记在
            `school_scen` 上，完全复用主任务组的延时收尾/鼓励/道具/结算链路。
          - on_course_finish: 课程结算后的额外回调（如立即唤醒 `newyear_event` 领奖）。
        返回 True 表示成功开课（已进入课堂并登记 pending 或已等完）；
        返回 False 表示当前无课可上或暂无法开课（不阻断正常主任务）。
        """
        st = load_event_state()
        self.ensure_main_page()
        if not self._open_event_page():
            st['event_absent_date'] = _today_str()
            st['pending_courses'] = []
            save_event_state(st)
            log('好事发生: 主页面未找到活动入口，取消限定课安排')
            return False

        w, h = self.dev.window_size()
        xml = self.dev.d.dump_hierarchy()
        grid = parse_seven_day_grid(xml, w, h)
        todo_days = [d for d in grid['days'] if d['state'] == 'todo']
        if not todo_days:
            st['pending_courses'] = []
            save_event_state(st)
            log('好事发生: 7 日小事已无待完成限定课')
            self._leave_event_page()
            return False

        target_day = todo_days[0]
        course_name = target_day['course_name']
        log(f'好事发生: 前往第 {target_day["day"]} 天限定课「{course_name}」'
            f' ({target_day["btn_pt"][0]}, {target_day["btn_pt"][1]})')
        self.click(*target_day['btn_pt'])

        # 等待跳转到学园选课页（出现 智力/力量/魅力 页签或 去学习/打工中/学习中）
        jumped = False
        deadline = time.time() + SCHOOL_JUMP_WAIT
        school_xml = ''
        while time.time() < deadline:
            time.sleep(0.8)
            school_xml = self.dev.d.dump_hierarchy()
            if (find_node_by_desc(school_xml, '智力', exact=True)
                    or find_node_by_desc(school_xml, '去学习', exact=True)
                    or find_node_by_desc(school_xml, '学习中', exact=True)):
                jumped = True
                break
        if not jumped:
            log('好事发生: 点击「去完成」后未进入学园选课页，延后重试')
            st['course_deferred_until'] = time.time() + COURSE_DEFER_SECONDS
            save_event_state(st)
            self._leave_event_page()
            return False

        # 检查是否忙碌中（打工中 / 学习中 / 冒险中）
        for busy_desc in ('打工中', '学习中', '冒险中', '被雇佣中'):
            if find_node_by_desc(school_xml, busy_desc, exact=True):
                log(f'好事发生: 宠物当前处于「{busy_desc}」，暂缓限定课')
                st['course_deferred_until'] = time.time() + 300
                save_event_state(st)
                self._leave_event_page()
                return False

        # 检查体力/清洁不足
        low_energy = find_node_by_desc(school_xml, '你的宠物体力不足，请回家补充体力', exact=True)
        low_clean = find_node_by_desc(school_xml, '你的宠物清洁值不足，请回家洗澡', exact=True)
        care_cta = (find_node_by_desc(school_xml, '照顾一下', exact=True)
                    or find_node_by_desc(school_xml, '去照顾一下', exact=True))
        if low_energy or low_clean or care_cta:
            reason = '体力不足' if low_energy else ('清洁不足' if low_clean else '需照顾一下')
            log(f'好事发生: 上限定课前{reason}，回主页面护理后重试')
            self._leave_event_page()
            self.care_once()
            raise StatBlocked(f'好事发生限定课{reason}')

        start_hit = find_node_by_desc(school_xml, '去学习', exact=True)
        if not start_hit:
            # 可能是「进阶学习」（已结课）或未选中
            if find_node_by_desc(school_xml, '进阶学习', exact=True):
                log(f'好事发生: 限定课「{course_name}」底部显示「进阶学习」（已结课），更新进度')
                mark_course_finished_in_state(course_name)
            else:
                log(f'好事发生: 学园页未找到「去学习」按钮，延后 {COURSE_DEFER_SECONDS // 60} 分钟再试')
                st['course_deferred_until'] = time.time() + COURSE_DEFER_SECONDS
                save_event_state(st)
            self._leave_event_page()
            return False

        # 从底部详情读取实际分钟数（官方规则固定 30 分钟，读不到按 30 分钟兜底）
        mins = 30
        try:
            scr = self.screen()
            bot_ocr = ' '.join(t for t, _x, y, _s in ocr_screen(scr) if y >= int(h * 0.78))
            mm = _DURATION_MIN_RE.search(bot_ocr)
            if mm:
                val = int(mm.group(1))
                if 5 <= val <= 240:
                    mins = val
        except Exception:
            pass

        log(f'好事发生: 点击「去学习」开始限定课「{course_name}」（{mins}分钟）')
        self.click(*start_hit[1])

        # 等待进入上课状态（school_in）
        entered = False
        deadline = time.time() + START_CLASS_WAIT
        while time.time() < deadline:
            time.sleep(0.8)
            if self.see('school_in'):
                entered = True
                break
            # 再检查一次弹窗/体力不足
            cur_xml = self.dev.d.dump_hierarchy()
            if (find_node_by_desc(cur_xml, '你的宠物体力不足，请回家补充体力', exact=True)
                    or find_node_by_desc(cur_xml, '你的宠物清洁值不足，请回家洗澡', exact=True)):
                self._leave_event_page()
                self.care_once()
                raise StatBlocked('好事发生限定课状态不足')
        if not entered:
            log(f'好事发生: 点击「去学习」后未进入上课（可能金币不足或受限），延后 {COURSE_DEFER_SECONDS // 60} 分钟')
            st['course_deferred_until'] = time.time() + COURSE_DEFER_SECONDS
            save_event_state(st)
            self._leave_event_page()
            return False

        set_current_school_duration(f'{mins}分钟')
        set_current_school_course(course_name, '新年好事', '短课', False)

        def _finish_cb() -> None:
            count_cross('school')
            mark_course_finished_in_state(course_name)
            if on_course_finish is not None:
                on_course_finish(course_name)

        host = school_scen if school_scen is not None else self
        if getattr(host, 'defer_wait', False):
            deferred = host.defer_busy_end(
                'school_in', 'school_end', _finish_cb, f'新年课:{course_name}', encourage=True,
            )
            if deferred:
                on_v2 = bool(host.see('prop_v2_help'))
                host.apply_session_items('study', on_active_sheet=on_v2)
            host.ensure_main_page()
        else:
            self.wait_end('school_in', 'school_end', encourage=True)
            _finish_cb()
            self.ensure_main_page()

        log(f'好事发生: 已安排限定课「{course_name}」')
        return True

    # ---- 任务入口 ----

    def run(self, max_times: int | None = None, max_rounds: int = 0) -> bool:
        """巡检「好事发生」活动页：签到分享 + 每日任务领奖 + 7日小事礼盒 & 待上课扫描。

        返回值语义（TaskQueueRunner）：
          - False：主页面无活动入口（已结束）或今日全部可做事项已收口，当天不再空跑；
          - True：今日仍有未完成的每日任务/待上限定课，按 `interval_seconds` 定期复查领奖。
        """
        self.last_run_at = datetime.now()
        ev = self._event_cfg()
        if ev is not None and not ev.enabled:
            return False

        log('好事发生: 开始巡检活动页')
        self.ensure_main_page()
        state = load_event_state()

        if not self._open_event_page():
            state['event_absent_date'] = _today_str()
            state['pending_courses'] = []
            save_event_state(state)
            log('好事发生: 主页面未找到「好事发生」入口（活动未开启或已结束），今日跳过')
            return False

        state['event_absent_date'] = ''
        all_daily_claimed = False
        pending_courses: list[str] = []
        tiers_claimed = 0
        daily_claimed = 0
        try:
            if ev is None or ev.checkin_share:
                cs_res = self._do_checkin_share(state)
                tiers_claimed = int(cs_res.get('tiers_claimed') or 0)
            if ev is None or ev.claim_daily_tasks:
                daily_claimed, all_daily_claimed, _states = self._claim_daily_tasks(state)
            grid_res = self._scan_seven_day_grid(
                state,
                claim_milestone=(ev is None or ev.claim_milestone),
            )
            pending_courses = grid_res['pending_courses']
            # 好运商城星币自动抽奖（凑满 198 星币连抽 2 次以拿「参与 2 次抽奖 +40 星币」，绝不碰钻石）：
            # 抽完切回「新年小事」顺手领 40 星币；最后一天再把剩余 >=99 星币清完
            if ev is not None and getattr(ev, 'auto_draw', False):
                draws = self._do_star_coin_draws(
                    state,
                    force_shop_check=(tiers_claimed > 0 or daily_claimed > 0),
                )
                if draws > 0 and (ev is None or ev.claim_daily_tasks):
                    _c2, all_daily_claimed, _s2 = self._claim_daily_tasks(state)
                    # 常规日这里会直接因「今日抽奖任务已完成」保留余额留给明天；最后一天自动清完余币
                    if _c2 > 0:
                        self._do_star_coin_draws(state, force_shop_check=True)
            save_event_state(state)
        finally:
            self._leave_event_page()

        # 若今天签到、分享（或未配分享对象）、全部每日任务、当前限定课都已完成，今天收工；
        # 或者今天只剩「参与 2 次抽奖」且当前星币不足 198（其余产星币途径均已做完），也不必空轮询
        share_done_or_unconfigured = bool(state.get('shared')) or not self._resolve_share_target()
        if state.get('checked_in') and share_done_or_unconfigured and not pending_courses:
            if all_daily_claimed:
                log('好事发生: 今日签到分享、每日任务与限定课已全部完成（当天不再巡检）')
                return False
            if (not state.get('other_daily_todo')
                    and state.get('need_daily_draw')
                    and state.get('star_coins') is not None):
                _chk, need_coins, _mx, _rsn = self.plan_star_coin_draws(state)
                if int(state['star_coins']) < need_coins:
                    log(f'好事发生: 今日其余任务已全完成，星币 {state["star_coins"]} < {need_coins}，攒币留待明日凑满再抽（今日收工）')
                    return False
        log('好事发生: 本轮巡检完成（后续定时复查每日任务与礼盒领奖）')
        return True
