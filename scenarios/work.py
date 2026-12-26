"""打工场景。

流程（u2 控件/OCR 文字定位，分辨率无关）：
1. 主页面（main_sign）-> 点击 leave_home 出门
2. 出门后若正在上课/工作/冒险/被雇佣中（school_in / work_in / adventure_in / employed_in）
   -> 等待结束并退出，等完的课程/工作计入对应场景的当天次数，
      回主页面结束本轮，由执行器重新判断限制条件后再决定下一步
3. 点击 town 进入小镇
4. 点 back 重置默认地点，OCR 整屏文字找到配置的打工地点并点击进入；
   没进面板就回主页面重新进小镇再试
5. 把第一框拖到第三框归位（两次），按配置 work.duration 点击对应工作选择框
   （10分钟/45分钟/2小时 -> select_box_1/2/3）
6. 点击 work_outworker 进入雇佣好友界面（OCR 标题确认弹出）：
   - 默认自动选收益最高：读每行"金币+N%"挑加成最大的可雇行（列表不按加成排序，
     必须逐行读）；配置了 work.hire_name（宠物名/主人名，部分匹配）时优先雇该名字，
     不可雇时同样回落"收益最高"，加成都没读出才回落最上面一个（排除"被雇佣中"状态标签），
     点击日志附该行文字（谁被雇了一目了然）
   - 配了 work.hire_name 且开启 work.hire_wait（"等好友空闲再雇佣"）时：目标好友
     状态是"出门中/被雇佣中"（正忙着打工/学习）就先不换人——点他的头像进主页读
     剩余时间（hire 区域内倒计时，如 04:37），抛 TaskDeferred 延后到活动结束再回来雇
     （期间调度器去跑冒险/护理等其他任务，不原地干等）；状态"对方今天很累了"
     是当天不可雇，等待无意义，仍换收益最高的人；面板里找不到目标也回落收益最高
   - 没有可点按钮（当前页好友不可雇佣时不渲染按钮）-> 点工作面板顶部"智力"坐标
     关闭雇佣面板并确认弹层已关，回到打工面板由下一步点 work_start 直接开工（不雇佣）
7. 点击 work_start 开始工作，直到出现 work_in
8. 工作中按配置的检查间隔（schedule.check_interval）检查，直到出现 work_end，点击 quit 退出
9. 当天次数 +1 并持久化到 runs/work_progress.json（含 history 历史记录），
   回主页面重新开始

运行：python scenarios/work.py            （Ctrl+C 停止）
      python scenarios/work.py --times 5  （覆盖配置的每天打工次数，0 为不限）
"""

import os
import re
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.fatigue import mark_fatigue
from src.hire_quota import (
    add_hire,
    duration_minutes,
    is_full,
    is_tired_today,
    mark_tired_today,
    used_minutes,
)
from src.locators import LOCATORS, OCR_MIN_SCORE, locate_cached, see_bounds
from src.ocr import (find_text, ocr_fullscreen, ocr_texts,
                     parse_countdown_seconds, parse_panel_location)
from src.progress import (
    WORK_PROGRESS_FILE,
    count_cross,
    load_progress,
    log,
    log_history,
    record_work_finish,
    save_progress,
    set_current_work_duration,
)
from src.scenario import CLICK_INTERVAL, DeviceScenario, NAV_TIMEOUT, TaskDeferred

# 以下坐标均为 720x1280 参考坐标，运行时按当前分辨率自动换算
PROGRESS_FILE = WORK_PROGRESS_FILE

# 进入打工地点面板的最多重试次数（点空/页面加载慢时快速重试，不再长时间确认）
WORK_PLACE_ATTEMPTS = 3

# 打工时长/策略选择 -> 旧版 3 槽位兜底映射（智能策略在旧版 UI 上退回 45分钟/2小时）
DURATION_BOXES = {
    '最高单位金币': 'select_box_2',
    '最高工分效率': 'select_box_2',
    '最高单次金币': 'select_box_3',
    '10分钟': 'select_box_1',
    '45分钟': 'select_box_2',
    '2小时': 'select_box_3',
    '4小时': 'select_box_3',
}
WORK_DURATION_MINUTES = {'10分钟': 10, '45分钟': 45, '2小时': 120, '4小时': 240}
WORK_SMART_STRATEGIES = frozenset({'最高单位金币', '最高工分效率', '最高单次金币'})
WORK_REFRESH_MODES = ('仅无目标时长', '低品质免费刷新', '免费+刷新券刷橙红', '关闭')
QUALITY_RANK = {'': 0, '蓝': 1, '紫': 2, '橙': 3, '红': 4, '彩': 5}
HIGH_QUALITIES = frozenset({'橙', '红', '彩'})
V2_TICKET_REFRESH_MAX = 3  # 免费+刷新券模式单次开工最多消耗几张背包刷新券（防死循环）
# 新版宠物职业小镇地图 8 栋建筑的原生 content-desc（2026-12 真机实测）
TOWN_CAREER_DESCS = {
    '彩虹画室': 'career_1',
    '迷雾侦探所': 'career_2',
    '星尘魔法塔': 'career_3',
    '咕噜厨房': 'career_4',
    '竹影武馆': 'career_5',
    '云朵梦舍': 'career_6',
    '闪耀星屋': 'career_7',
    '风铃旅社': 'career_8',
}
_V2_NON_JOB_DESCS = frozenset({
    '返回', '图鉴', '职业树', '委托小手册', '免费刷新委托清单', '购买刷新券',
    '关闭', '提示', '雇佣', '开始打工', '打工中', '体力不足', '清洁不足',
    '照顾一下', '移除伙伴', '引导蒙层', '引导文案',
})
_V2_WORK_MIN_RE = re.compile(r'(\d{1,3})\s*(?<!工)分(?:钟)?')
_V2_WORK_HOUR_RE = re.compile(r'(\d+(?:\.\d+)?)\s*小时')
_V2_REWARD_PLUS_RE = re.compile(r'(?:[+＋]\s*(\d{1,6})|(\d{1,6})\s*[+＋])')
_V2_SHORT_DURATIONS = frozenset({10, 15, 20, 30, 45, 60, 90})


def _parse_v2_duration_mins(text: str) -> int | None:
    """从新版委托底部详情行解析时长分钟数（兼容丢「钟」、前导时钟图标「①」粘连成「145分钟」等 OCR 抖动）。"""
    flat = re.sub(r'\s+', '', text or '')
    if not flat or '工分' in flat:
        return None
    m = _V2_WORK_MIN_RE.search(flat)
    if m:
        v = int(m.group(1))
        # 时钟图标 ① 偶尔被 OCR 识别成数字 '1' 与两位数粘连（如 '145分钟' / '110分钟' / '160分钟'）
        if 100 <= v <= 199 and v not in (120, 180) and (v % 100) in _V2_SHORT_DURATIONS:
            v = v % 100
        if 5 <= v <= 480:
            return v
    mh = _V2_WORK_HOUR_RE.search(flat)
    if mh:
        v = int(float(mh.group(1)) * 60)
        if 5 <= v <= 480:
            return v
    return None


def _minutes_to_duration_label(mins: int) -> str:
    """实际委托分钟数 → 进度/配额持久化文案（如 120 → '2小时'，240 → '4小时'，45 → '45分钟'）。"""
    if mins == 120:
        return '2小时'
    if mins == 240:
        return '4小时'
    return f'{mins}分钟'


def classify_card_quality(screen, card: dict) -> str:
    """从新版委托卡左上角品质宝石的 HSV 色相识别品质（彩/红/橙/紫/蓝，未知返回 ''）。

    真机实测（1080×2412，云朵梦舍 + 风铃旅社）：
      - 裁切区域收紧到左上角 [0.02..0.13]，避免卡片底图蓝天渗入把红/彩宝石误判成蓝；
      - 彩钻（璀璨 5 档）含多种高饱和色相面：>= 3 个色相桶均有显著像素时判为「彩」；
      - 单色宝石：红(H<=8 或 H>=165) / 橙(9..28) / 蓝(95..125) / 紫(126..164)。
    """
    if screen is None or not hasattr(screen, 'shape'):
        return ''
    try:
        import cv2
        import numpy as np
        h_img, w_img = screen.shape[:2]
        x1, y1, x2, y2 = card['x1'], card['y1'], card['x2'], card['y2']
        cw, ch = x2 - x1, y2 - y1
        px1 = max(0, x1 + int(cw * 0.035))
        px2 = min(w_img, x1 + int(cw * 0.125))
        py1 = max(0, y1 + int(ch * 0.035))
        py2 = min(h_img, y1 + int(ch * 0.125))
        if px2 <= px1 or py2 <= py1:
            return ''
        patch = screen[py1:py2, px1:px2]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        mask = (hsv[:, :, 1] > 90) & (hsv[:, :, 2] > 90)
        hs = hsv[:, :, 0][mask]
        if len(hs) < 100:
            return ''
        buckets = {
            '红': int(np.sum((hs <= 8) | (hs >= 165))),
            '橙': int(np.sum((hs > 8) & (hs <= 28))),
            '蓝': int(np.sum((hs >= 95) & (hs <= 125))),
            '紫': int(np.sum((hs >= 126) & (hs < 165))),
        }
        green_cyan = int(np.sum((hs > 28) & (hs < 95)))
        rich_hues = sum(1 for c in (*buckets.values(), green_cyan) if c >= 45)
        if rich_hues >= 3 and len(hs) >= 250:
            return '彩'
        best_q, best_cnt = max(buckets.items(), key=lambda kv: kv[1])
        return best_q if best_cnt >= 100 else ''
    except Exception:  # noqa: BLE001 - 图像异常不影响选卡
        return ''


def choose_best_commission(
    cards_info: list[dict], target_mins: int | str = '最高单位金币'
) -> dict | None:
    """从新版职业小屋的 4 张随机委托卡里选最优一张（纯函数，便于离线单测）。

    cards_info: [{'idx', 'name', 'mins'(int|None), 'coins'(int|None),
                  'points'(int|None), 'quality'(str), ...}]
    target_mins 可传：
      - '最高单位金币'：按 金币/分钟 最大（同性价比按总金币、品质、顺序）
      - '最高工分效率'：按 工分/分钟 最大（读不到工分时回退 金币/分钟）
      - '最高单次金币'：按单次总金币最大
      - 固定时长（int 分钟数，或 '10分钟'/'45分钟'/'2小时'/'4小时'）：
        优先匹配目标时长里金币最高者；无精确匹配时选最接近目标时长且单位金币最高者。
    """
    if not cards_info:
        return None
    if isinstance(target_mins, str):
        if target_mins in WORK_DURATION_MINUTES:
            target_mins = WORK_DURATION_MINUTES[target_mins]
        elif target_mins == '最高单位金币':
            return max(
                cards_info,
                key=lambda c: (
                    (c.get('coins') or 0) / max(c.get('mins') or 9999, 1),
                    c.get('coins') or 0,
                    QUALITY_RANK.get(c.get('quality') or '', 0),
                    -c.get('idx', 0),
                ),
            )
        elif target_mins == '最高工分效率':
            has_pts = any((c.get('points') or 0) > 0 for c in cards_info)
            return max(
                cards_info,
                key=lambda c: (
                    ((c.get('points') or 0) if has_pts else (c.get('coins') or 0))
                    / max(c.get('mins') or 9999, 1),
                    (c.get('coins') or 0) / max(c.get('mins') or 9999, 1),
                    QUALITY_RANK.get(c.get('quality') or '', 0),
                    -c.get('idx', 0),
                ),
            )
        elif target_mins == '最高单次金币':
            return max(
                cards_info,
                key=lambda c: (
                    c.get('coins') or 0,
                    QUALITY_RANK.get(c.get('quality') or '', 0),
                    -c.get('idx', 0),
                ),
            )
        else:
            target_mins = 45

    exact = [c for c in cards_info if c.get('mins') == target_mins]
    if exact:
        return max(
            exact,
            key=lambda c: (
                c.get('coins') or 0,
                QUALITY_RANK.get(c.get('quality') or '', 0),
                -c.get('idx', 0),
            ),
        )
    valid = [c for c in cards_info if c.get('mins')]
    if not valid:
        return max(cards_info, key=lambda c: (c.get('coins') or 0, -c.get('idx', 0)))
    return min(
        valid,
        key=lambda c: (
            abs(c['mins'] - target_mins),
            -((c.get('coins') or 0) / max(c['mins'], 1)),
            c.get('idx', 0),
        ),
    )


def should_refresh_commissions(
    cards_info: list[dict], strategy: str, refresh_mode: str
) -> tuple[bool, str]:
    """根据当前 4 张卡、选卡策略与刷新模式，判断是否应该刷新委托列表。"""
    if not cards_info or refresh_mode == '关闭':
        return False, ''
    fixed_mins = WORK_DURATION_MINUTES.get(strategy)
    has_exact = (
        any(c.get('mins') == fixed_mins for c in cards_info)
        if fixed_mins is not None
        else True
    )
    if refresh_mode == '仅无目标时长':
        if fixed_mins is not None and not has_exact:
            return True, f'当前 4 张委托均非 {strategy}'
        return False, ''
    if refresh_mode in ('低品质免费刷新', '免费+刷新券刷橙红'):
        if fixed_mins is not None and not has_exact:
            return True, f'当前 4 张委托均非 {strategy}'
        pool = (
            [c for c in cards_info if c.get('mins') == fixed_mins]
            if fixed_mins is not None
            else cards_info
        )
        known_q = [c.get('quality') or '' for c in pool if c.get('quality')]
        if known_q and not any(q in HIGH_QUALITIES for q in known_q):
            return True, f'当前候选最高仅 {"/".join(sorted(set(known_q)))} 品质（无橙/红）'
        return False, ''
    return False, ''

# 雇佣面板"雇佣"按钮定位（按钮在每行右侧 x >= 屏宽一半）
EMPLOY_ROW_TOL = 90  # 同行文字（名字/主人）与"雇佣"按钮的最大 y 偏差，像素（实测行距约 195）

# ---- 等好友空闲再雇佣（work.hire_wait）----
# 面板行状态文字（canvas 自绘，只能 OCR；实测 1080×2412 状态在 x≈939）：
# "雇佣"=可雇 / "对方今天很累了"=今天不可雇（换人）/ "出门中"、"被雇佣中"=忙碌（可等）
HIRE_STATUS_TIRED = ('很累', '累了')
HIRE_STATUS_BUSY = ('出门', '被雇')
HIRE_FIND_SCROLLS = 6          # 面板里找目标好友时列表下拉次数上限（懒加载，目标常在下方）
HIRE_HOME_WAIT = 3.0           # 点头像进好友主页后的加载等待（秒）
HIRE_TIME_RETRIES = 3          # 好友主页倒计时读取重试次数
HIRE_WAIT_FALLBACK_SECONDS = 60  # 主页读不到剩余时间时的复测间隔（秒）
HIRE_WAIT_MARGIN_SECONDS = 5   # 剩余时间换算空闲时间点的余量（秒）
# 好友主页里倒计时是真实控件（content-desc 恰为 "04:37"），作为 OCR 失败的兜底
COUNTDOWN_DESC_RE = re.compile(r'\d{1,3}:\d{2}(?::\d{2})?')


def _is_employ_noise(text: str) -> bool:
    """雇佣行里的噪声文字（不算名字/主人）：名次数字、"上次雇佣"分组标题、
    "宠友列表"面板标题、"金币+N%"徽章、排行榜标题。

    注意：职业标签（如"入梦旅人"/"魔法学徒"）不在这里过滤——它常与宠物名连成
    一个 OCR 块（"张二狗入梦旅人"），过滤会把宠物名一起丢掉；名字匹配用子串，
    带上职业标签不影响命中。
    """
    t = re.sub(r'\s+', '', text or '')
    if not t or t.isdigit():
        return True
    return bool(_employ_row_bonus(t) is not None
                or '上次雇佣' in t or '宠友列表' in t
                or '金币' in t or '排行' in t)


def parse_employ_rows(items, avatars, buttons, width):
    """把雇佣面板的整屏 OCR 与控件树坐标组装成行（纯函数，便于离线回归）。

    items: 整屏 OCR [(text, x, y, score)]；avatars: 头像中心点（content-desc
    "访问宠物主页"，每行都有）；buttons: 雇佣按钮中心点（content-desc "雇佣"，
    不可雇的行没有该节点）；width: 屏宽。

    返回 [{'x','y','name','owner','text','status','status_xy','button'}]，按 y 排序。
    行的文字分布（实测 1080×2412，行距约 195）：左侧 x<0.6w = 名次数字/宠物名/
    职业标签/主人行；中部 0.55~0.7w = "金币+N%"徽章（不算状态）；右侧 x>0.75w =
    状态文字。"对方今天很累了"常被 OCR 拆成"对方今天很"+"累了"两块，按 y 拼接还原；
    宠物名与职业标签也可能被 OCR 并成一块（如"张二狗入梦旅人"），此时按整块返回。
    """
    left_max = int(width * 0.6)
    right_min = int(width * 0.75)
    rows = []
    for ax, ay in avatars:
        near = [(text.strip(), x, y, score) for text, x, y, score in items
                if abs(y - ay) <= EMPLOY_ROW_TOL and score >= OCR_MIN_SCORE and text.strip()]
        near.sort(key=lambda m: (m[2], m[1]))
        left = [(t, x) for t, x, _y, _s in near
                if x < left_max and not _is_employ_noise(t)]
        left.sort(key=lambda m: m[1])  # 按 x 从左到右：宠物名在最左，职业标签在其右
        right = [(t, x, y) for t, x, y, _s in near if x > right_min]
        btn = None
        if buttons:
            cand = min(buttons, key=lambda b: abs(b[1] - ay))
            btn = cand if abs(cand[1] - ay) <= EMPLOY_ROW_TOL else None
        if not left and not right and btn is None:
            continue  # 屏幕边缘被裁掉一半的空行（无文字/无按钮），跳过
        status_xy = (right[0][1], right[0][2]) if right else None
        names = [t for t, _x in left if not t.startswith('主人')]
        rows.append({
            'x': ax, 'y': ay,
            'name': names[0] if names else '',
            'owner': next((t for t, _x in left if t.startswith('主人')), ''),
            'text': ''.join(t for t, _x in left),
            'status': ''.join(t for t, _x, _y in right),
            'status_xy': status_xy,
            'button': btn,
        })
    rows.sort(key=lambda r: r['y'])
    return rows


def classify_hire_status(row) -> str:
    """行状态：'free' 可雇 / 'tired' 对方今天很累了 / 'busy' 出门中或被雇佣中 / 'unknown'。

    "被雇佣中"含"雇佣"二字，必须先判 busy 再判 free，否则会被当成可雇按钮。
    """
    text = re.sub(r'\s+', '', (row.get('status') or '') + (row.get('text') or ''))
    if any(k in text for k in HIRE_STATUS_TIRED):
        return 'tired'
    if any(k in text for k in HIRE_STATUS_BUSY):
        return 'busy'
    if row.get('button') is not None or '雇佣' in text:
        return 'free'
    return 'unknown'


def _normalize_hire_query(name: str) -> str:
    """把配置的雇佣目标名归一化用于子串匹配。

    好友底部轮播常把长昵称/带 emoji 的昵称截断成 '柠檬..' / '柠檬…'，
    而雇佣排行榜面板里不带省略号（如 '主人: 柠檬'）；去掉尾部省略号再比对，
    避免像 '柠檬..' 在面板里永远匹配不到。
    """
    raw = re.sub(r'\s+', '', name or '').lower()
    stripped = raw.rstrip('.。…')
    return stripped if len(stripped) >= 2 else raw


def pick_employ_button(items, width, prefer_name: str = ''):
    """从雇佣面板的整屏 OCR 结果里挑要点的"雇佣"按钮。

    items: [(text, x, y, score)] 整屏 OCR；width: 屏宽。
    prefer_name: 优先雇佣的名字（宠物名或主人名，去空格部分匹配）；空 = 自动选收益最高。

    返回 (button_x, button_y, row_text, mode, bonus) 或 None：
    - mode='name' ：配了名字且该行可雇（bonus 为 None）；
    - mode='bonus'：自动挑金币加成最高的可雇行（bonus = N）；并列取最上面一行；
    - mode='top'  ：加成都没读出来，回落最上面一个（bonus 为 None）；
    - 没有任何可点按钮 → None（调用方关闭面板直接开工）。
    """
    prefer = _normalize_hire_query(prefer_name)
    exact, fuzzy, name_hits = [], [], []
    for text, x, y, score in items:
        t = text.replace(' ', '')
        if score < OCR_MIN_SCORE:
            continue
        if prefer and x < width / 2 and prefer in t.lower():
            name_hits.append((x, y))
        if x < width * 0.72 or '雇佣' not in t:
            continue
        if '被雇佣' in t or '雇佣中' in t or '雇佣+' in t or '雇佣＋' in t:
            continue  # "被雇佣中"状态标签与底层委托面板的"雇佣+"入口，均不是雇佣行按钮
        (exact if t == '雇佣' else fuzzy).append((x, y, score))
    buttons = exact or fuzzy
    if not buttons:
        return None
    buttons.sort(key=lambda m: (m[1], m[0]))
    if name_hits:
        for _nx, ny in sorted(name_hits, key=lambda m: m[1]):
            near = [b for b in buttons if abs(b[1] - ny) <= EMPLOY_ROW_TOL]
            if near:
                b = min(near, key=lambda m: abs(m[1] - ny))
                return b[0], b[1], _employ_row_text(items, b[1], width), 'name', None
    # 自动选收益最高：逐按钮读同行"金币+N%"，挑最大；加成都读不出才回落最上面
    scored = []
    for b in buttons:
        bonus = _employ_row_bonus(_employ_row_text(items, b[1], width))
        if bonus is not None:
            scored.append((bonus, b))
    if scored:
        bonus, b = max(scored, key=lambda m: (m[0], -m[1][1]))
        return b[0], b[1], _employ_row_text(items, b[1], width), 'bonus', bonus
    b = buttons[0]
    return b[0], b[1], _employ_row_text(items, b[1], width), 'top', None


EMPLOY_BONUS_RE = re.compile(r'金币\s*[+＋]?\s*(\d{1,3})\s*%')
EMPLOY_ANY_BONUS_RE = re.compile(r'[+＋]\s*(\d{1,3})\s*%')


def _employ_row_bonus(row_text: str) -> int | None:
    """从雇佣行文字里解析金币加成 N（如"金币+22%"）；读不到返回 None。"""
    m = EMPLOY_BONUS_RE.search(row_text or '')
    if not m:
        m = EMPLOY_ANY_BONUS_RE.search(row_text or '')
    return int(m.group(1)) if m else None


def _employ_row_text(items, btn_y: int, width: int) -> str:
    """"雇佣"按钮同排、按钮左侧的文字拼接（名字/职业/金币+N%/主人），日志里看雇的是谁。

    "金币+N%"徽章在屏幕中右侧（x > width/2），所以采集窗口放宽到按钮左边
    （按钮和"出门中/很累了"等状态文字在更右侧，不会被带上）。
    """
    parts = sorted(((y, x, text.strip()) for text, x, y, score in items
                    if x < int(width * 0.85) and abs(y - btn_y) <= EMPLOY_ROW_TOL
                    and score >= OCR_MIN_SCORE and text.strip()),
                   key=lambda m: (m[0], m[1]))
    out, seen = [], set()
    for _y, _x, t in parts:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return ' '.join(out)


class WorkScenario(DeviceScenario):
    def __init__(self, dev=None):
        super().__init__(dev)
        self.location = self.cfg.work.location
        if not self.location:
            raise ValueError('config.yaml 中 work.location 未配置打工地点')
        self.duration = self.cfg.work.duration
        if self.duration not in DURATION_BOXES:
            raise ValueError(
                f'config.yaml 中 work.duration 配置无效: {self.duration!r}，'
                f'可选: {"/".join(DURATION_BOXES)}')
        self.refresh_mode = str(
            getattr(self.cfg.work, 'refresh_mode', '仅无目标时长') or '仅无目标时长')
        if self.refresh_mode not in WORK_REFRESH_MODES:
            self.refresh_mode = '仅无目标时长'
        self.times_per_day = self.cfg.work.times_per_day
        # employ_scroll_limit 保留配置兼容（旧流程下滑找雇佣按钮已移除，
        # 当前页没有雇佣按钮时直接关闭面板开工），runner 仍会赋值
        self.employ_scroll_limit = self.cfg.work.employ_scroll_limit
        # 优先雇佣的名字（宠物名/主人名，部分匹配）；空 = 自动选金币加成最高的可雇行
        self.hire_name = str(getattr(self.cfg.work, 'hire_name', '') or '').strip()
        # 等好友空闲再雇佣：目标好友"出门中/被雇佣中"时不换人，读剩余时间延后到结束
        self.hire_wait = bool(getattr(self.cfg.work, 'hire_wait', False))
        # 「等他空闲」时干什么（只在 hire_wait 开启时生效，设置页关着时置灰）：
        #   不做任何事情 = 原地等 / 去冒险 = 先让出调度器做别的（默认）/ 继续打工 = 不等
        self.hire_wait_action = str(
            getattr(self.cfg.work, 'hire_wait_action', '去冒险') or '去冒险')
        # ── 顺路雇好友（原「雇佣好友」任务已并入打工，不再是独立任务）──
        # 行为是固定的，**没有开关也没有策略选项**（用户明确不要"迷惑人的选项"）：
        #   配了 hire_name → 每次打工先去他家点 hire；CD 没好/他不在轮播里 → 直接去
        #   打工地点用面板挑人（不空等、不延后）；留空 → 完全不做这一步。
        # hire_daily_hours：每个好友每天最多被雇的时长（游戏机制，默认 4 小时；0 = 不限制）
        self.hire_daily_hours = float(getattr(self.cfg.work, 'hire_daily_hours', 4) or 0)
        # 本轮实际雇到的人（配额记账用；空 = 这次没雇，或雇的是面板自动挑的人）
        self._hired_name = ''
        # 本轮实际选中的委托时长文案（新版随机委托可能没有目标时长，结算与配额按实际值记）
        self._actual_duration = self.duration
        log(f'打工地点: {self.location}，打工时长: {self.duration}，每天打工次数: '
            f'{self.times_per_day if self.times_per_day else "不限"}'
            + (f'，优先雇佣: {self.hire_name}（先顺路去他家雇，CD 没好就直接打工）'
               if self.hire_name else '，雇佣策略: 面板自动选收益最高')
            + ('，忙就等好友空闲' if self.hire_wait and self.hire_name else '')
            + (f'，每人每天最多被雇 {self.hire_daily_hours:g} 小时'
               if self.hire_daily_hours > 0 else ''))

    # ---- 各阶段 ----

    def goto_town(self) -> str | None:
        """主页面 -> 出门 -> 进小镇。

        出门后若正在上课/工作中（上次中途停止），等待结束并退出、回主页面，
        返回等完的是哪种（'school' / 'work' / 'adventure' / 'employed'）——此时不再继续进小镇，
        由调用方/执行器重新判断限制条件后再决定下一步；正常情况返回 None。
        """
        self.leave_home()
        finished = self.wait_busy_end()
        if finished:
            self.ensure_main_page()
            return finished
        try:
            for attempt in range(1, NAV_TIMEOUT + 1):
                town = self.see('town')
                if town:
                    self.click(town[0], town[1])
                    time.sleep(CLICK_INTERVAL)
                    return None
                log(f'未找到 town 按钮，等待重试 ({attempt}/{NAV_TIMEOUT})')
                time.sleep(CLICK_INTERVAL)
            raise RuntimeError('出门后未找到 town 按钮')
        except RuntimeError:
            # 正在上课/冒险等时点小镇入口可能无响应，导航超时；
            # 屏幕早已稳定，重新检测一次进行中状态再下结论
            finished = self._recheck_busy_after_nav('前往小镇')
            if finished:
                return finished
            raise

    def _in_v2_work_panel(self, source=None) -> bool:
        """是否已在新版职业小屋委托面板内（左上角有「委托小手册」按钮）。"""
        if source is None:
            source = self.dev.hierarchy()
        return bool(
            self.dev.find_xpath('//*[@content-desc="委托小手册"]', source)
            or self.dev.find_xpath('//*[@content-desc="开始打工"]', source)
        )

    def select_place(self) -> None:
        """进入配置的打工地点面板（兼容新版职业小镇地图直选与旧版默认面板回退）。

        新版（outdoor v2）：点「职业小镇」或好友家「hire」后直接落在「宠物职业小镇」地图，
        直接按 career_1..8（或 OCR 地点名）点进目标建筑，省掉旧版 back 重置。
        若当前已在目标建筑面板内则直接使用；在错误建筑面板内则 back 回小镇地图重选。
        """
        source = self.dev.hierarchy()
        if not self.see('town_map', None, source):
            for _wait in range(1, 3):
                if self.is_correct_place_panel():
                    log(f'当前面板已是打工地点 {self.location}，直接使用')
                    return
                time.sleep(CLICK_INTERVAL)
        loc_norm = self.location.replace(' ', '')
        career_desc = TOWN_CAREER_DESCS.get(loc_norm)
        for attempt in range(1, WORK_PLACE_ATTEMPTS + 1):
            if attempt > 1:
                # 回主页面重新进小镇（干净状态）
                self.ensure_main_page()
                finished = self.goto_town()
                if finished:
                    raise RuntimeError(f'重新进入小镇时检测到进行中状态: {finished}')
            source = self.dev.hierarchy()
            # 不在小镇地图时（例如旧版自动停在别的建筑面板里）先 back 退回小镇地图
            if not self.see('town_map', None, source):
                if not self.go_back(source=source):
                    raise RuntimeError('未找到 back 按钮，无法重置打工地点')
                time.sleep(CLICK_INTERVAL)
                source = self.dev.hierarchy()
            clicked = False
            if career_desc:
                hit_xy = self.dev.find_xpath(f'//*[@content-desc="{career_desc}"]', source)
                if hit_xy:
                    log(f'小镇地图定位到 {self.location} ({career_desc}) {hit_xy}')
                    self.click(hit_xy[0], hit_xy[1])
                    clicked = True
            if not clicked:
                results = ocr_fullscreen(self.screen())
                hit = find_text(results, self.location)
                if not hit:
                    log(f'未识别到打工地点 {self.location}，回主页面重试 ({attempt}/{WORK_PLACE_ATTEMPTS})')
                    continue
                log(f'OCR 找到打工地点 {self.location} '
                    f'({hit[0]}, {hit[1]}, score={hit[2]:.2f})')
                self.click(hit[0], hit[1])
            # 等打工面板出现：新版委托面板或旧版选择框 + OCR 确认地点名
            entered = False
            for _wait in range(1, 4):
                time.sleep(CLICK_INTERVAL)
                cur_src = self.dev.hierarchy()
                if (self._in_v2_work_panel(cur_src) or self.see('select_box_1', None, cur_src)) \
                        and self.is_correct_place_panel():
                    entered = True
                    break
            if entered:
                return
            log(f'点击 {self.location} 后未出现打工面板，回主页面重试 ({attempt}/{WORK_PLACE_ATTEMPTS})')
        raise RuntimeError(f'多次未能进入打工地点面板: {self.location}')

    def panel_location(self, screen=None) -> str | None:
        """确认工作面板已打开，再读地点标签（兼容新版委托面板顶牌与旧版属性条下标签）。"""
        if screen is None:
            screen = self.screen()
        results = [row for row in ocr_fullscreen(screen) if row[3] >= OCR_MIN_SCORE]
        # ① 新版职业小屋委托面板：页面含「工作委托」/「开始打工」/「纪念卡」，
        #    建筑名在最顶部中央招牌（如云朵梦舍 / 风铃旅社，y < 0.22h 且居中）
        has_v2 = bool(
            find_text(results, '工作委托')
            or find_text(results, '开始打工')
            or find_text(results, '纪念卡')
        )
        if has_v2:
            try:
                from src.pet_avatar import capture_pet_from_outdoor_screen
                cta_hit = (
                    find_text(results, '开始打工')
                    or find_text(results, '打工中')
                    or find_text(results, '体力不足')
                    or find_text(results, '清洁不足')
                )
                capture_pet_from_outdoor_screen(screen, cta_cy=cta_hit[1] if cta_hit else None)
            except Exception:
                pass
            h, w = screen.shape[:2]
            cx = w / 2
            top_hits = []
            for text, x, y, score in results:
                t = text.replace(' ', '')
                if y <= h * 0.22 and abs(x - cx) <= w * 0.25:
                    if t in TOWN_CAREER_DESCS:
                        return t
                    if sum('\u4e00' <= ch <= '\u9fff' for ch in t) >= 2:
                        top_hits.append((y, abs(x - cx), t))
            if top_hits:
                top_hits.sort()
                return top_hits[0][2]
        # ② 旧版工作面板：属性条下方中央的地点标签
        # 地图上也有地点名；必须看到同帧的工作面板，不能依赖已缓存的选择框坐标。
        # 体力/清洁不足会替换开始按钮，此时仍可用工作详情确认面板，交给后续护理。
        has_start = find_text(results, '去打工')
        has_details = find_text(results, '工分') and (
            find_text(results, '用时') or find_text(results, '雇佣有额外加成'))
        if not has_start and not has_details:
            return None
        return parse_panel_location(results, screen_width=screen.shape[1])

    def is_correct_place_panel(self, screen=None) -> bool:
        """判断当前工作面板是不是配置的打工地点（OCR 地点名 == self.location）。"""
        loc = self.panel_location(screen)
        if loc is None:
            return False
        return loc == self.location.replace(' ', '')

    @staticmethod
    def _v2_job_cards(source) -> list[dict]:
        """提取新版职业小屋 2×2 委托卡按钮（带岗位名 content-desc），按从上到下、从左到右排序。"""
        if source is None:
            return []
        root = getattr(source, 'root', None)
        if root is None:
            return []
        cards: list[dict] = []
        for node in root.iter():
            desc = (node.get('content-desc') or '').strip()
            if not desc or desc in _V2_NON_JOB_DESCS:
                continue
            if desc.startswith(('pet_outdoor_', '纪念卡', '伙伴 ', 'career_', 'outdoor_v2_')):
                continue
            bm = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
            if not bm:
                continue
            x1, y1, x2, y2 = (int(bm.group(i)) for i in (1, 2, 3, 4))
            # 2×2 委托卡片区在屏幕中段（实测 1080×2412: y∈[838,1737], 宽 448, 高 433）
            if y1 < 750 or y2 > 1850 or (x2 - x1) < 250 or (y2 - y1) < 250:
                continue
            cards.append({
                'name': desc,
                'cx': (x1 + x2) // 2,
                'cy': (y1 + y2) // 2,
                'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
            })
        cards.sort(key=lambda c: (c['y1'] // 150, c['x1']))
        return cards

    def _read_v2_job_bottom(self, screen=None) -> tuple[int | None, int | None, int | None]:
        """读新版委托面板底部详情栏的 (时长分钟数, 预计金币, 预计工分)。"""
        if screen is None:
            screen = self.screen()
        h, w = screen.shape[:2]
        bot = screen[int(h * 0.78):]
        rows = ocr_texts(bot)
        mins: int | None = None
        reward_nums: list[tuple[int, int]] = []  # (x, value)
        for text, x, y, _s in sorted(rows, key=lambda r: (r[2], r[1])):
            flat = text.replace(' ', '')
            if mins is None and y < bot.shape[0] * 0.65:
                mins = _parse_v2_duration_mins(flat)
            # 底部「获得」区左侧第一个图标是金币（+414 / +2110），第二个是工分（+41 / 96+）
            if y >= bot.shape[0] * 0.5 and x <= w * 0.55:
                mp = _V2_REWARD_PLUS_RE.search(flat)
                if mp:
                    val = int(mp.group(1) or mp.group(2))
                    reward_nums.append((x, val))
        if mins is None:
            # 兜底：单行紧裁时长区再 OCR 一次（消除右侧体力/雇佣文字干扰）
            bh = bot.shape[0]
            dur_crop = bot[int(bh * 0.22):int(bh * 0.48), :int(w * 0.45)]
            for text, *_ in ocr_texts(dur_crop):
                mins = _parse_v2_duration_mins(text)
                if mins is not None:
                    break
        reward_nums.sort(key=lambda r: r[0])
        coins = reward_nums[0][1] if reward_nums else None
        points = reward_nums[1][1] if len(reward_nums) >= 2 else None
        return mins, coins, points

    def _scan_v2_commissions(self, source=None) -> tuple[list[dict], int]:
        """依次读取 4 张委托卡的时长、金币、工分与品质，返回 (cards_info, 当前选中的 idx)。"""
        if source is None:
            source = self.dev.hierarchy()
        cards = self._v2_job_cards(source)
        info: list[dict] = []
        selected_idx = 0
        first_screen = self.screen() if cards else None
        for idx, card in enumerate(cards):
            if idx > 0:
                self.click(card['cx'], card['cy'])
                time.sleep(0.7)
                selected_idx = idx
                cur_screen = self.screen()
            else:
                cur_screen = first_screen
            mins, coins, points = self._read_v2_job_bottom(cur_screen)
            quality = classify_card_quality(first_screen, card)
            info.append({
                **card,
                'idx': idx,
                'mins': mins,
                'coins': coins,
                'points': points,
                'quality': quality,
            })
        return info, selected_idx

    def _find_v2_ticket_refresh_btn(self, source=None) -> tuple[int, int] | None:
        """找背包刷新券的刷新按钮（绝不点「购买刷新券」）。"""
        if source is None:
            source = self.dev.hierarchy()
        root = getattr(source, 'root', None)
        if root is None:
            return None
        for node in root.iter():
            desc = (node.get('content-desc') or '').strip()
            if not desc or '购买' in desc or '免费' in desc:
                continue
            if '刷新' not in desc:
                continue
            bm = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
            if not bm:
                continue
            x1, y1, x2, y2 = (int(bm.group(i)) for i in (1, 2, 3, 4))
            return (x1 + x2) // 2, (y1 + y2) // 2
        return None

    def _try_v2_refresh(self, allow_ticket: bool, reason: str) -> bool:
        """执行一次新版委托列表刷新（优先今日免费，可选背包刷新券，绝不碰购买弹窗）。"""
        free_hit = self.see('work_free_refresh')
        if free_hit:
            log(f'{reason}，使用「今日免费刷新一次」')
            self.click(free_hit[0], free_hit[1])
            time.sleep(1.5)
            return True
        if not allow_ticket:
            return False
        src = self.dev.hierarchy()
        btn = self._find_v2_ticket_refresh_btn(src)
        if not btn:
            return False
        log(f'{reason}，使用背包刷新券 ({btn[0]}, {btn[1]})')
        self.click(btn[0], btn[1])
        time.sleep(1.3)
        # 安全护栏：万一点开了道具商城/购买弹窗，立即关闭绝不花钻
        check_src = self.dev.hierarchy()
        if check_src is not None and (
            self.see('prop_purchase_close', None, check_src)
            or any(
                '支付' in (n.get('content-desc') or '')
                for n in getattr(check_src, 'root', []) or []
            )
        ):
            log('委托刷新: 检测到购买弹窗，立即关闭绝不消费')
            self.go_back()
            time.sleep(0.8)
            return False
        return True

    def _select_job_v2(self, open_employ: bool = True, source=None) -> None:
        """新版职业小屋选委托：扫描 4 张随机委托，按配置策略（最高单位金币/工分/单次或固定时长）挑最优。"""
        info, selected_idx = self._scan_v2_commissions(source)
        if not info:
            # 读不到卡片节点时直接沿用默认已选中的第一张
            mins, coins, _pts = self._read_v2_job_bottom()
            self._actual_duration = _minutes_to_duration_label(mins) if mins else (
                self.duration if self.duration in WORK_DURATION_MINUTES else '45分钟'
            )
            set_current_work_duration(self._actual_duration)
            log(f'委托选卡（默认首卡）: 时长 {self._actual_duration}'
                + (f'，金币+{coins}' if coins else ''))
        else:
            allow_ticket = self.refresh_mode == '免费+刷新券刷橙红'
            max_refreshes = (1 + V2_TICKET_REFRESH_MAX) if allow_ticket else 1
            for _ in range(max_refreshes):
                need_refresh, reason = should_refresh_commissions(
                    info, self.duration, self.refresh_mode)
                if not need_refresh:
                    break
                if not self._try_v2_refresh(allow_ticket=allow_ticket, reason=reason):
                    break
                info, selected_idx = self._scan_v2_commissions()
            best = choose_best_commission(info, self.duration)
            assert best is not None
            if best['idx'] != selected_idx:
                self.click(best['cx'], best['cy'])
                time.sleep(0.7)
            actual_mins = best.get('mins')
            self._actual_duration = (
                _minutes_to_duration_label(actual_mins) if actual_mins else (
                    self.duration if self.duration in WORK_DURATION_MINUTES else '45分钟'
                )
            )
            set_current_work_duration(self._actual_duration)
            summary = ' / '.join(
                f"{c.get('quality') or ''}{c['name']}"
                f"({c['mins'] or '?'}分/{c['coins'] or '?'}金"
                + (f"/{c['points']}工分" if c.get('points') else '') + ')'
                for c in info
            )
            log(f'委托清单: {summary}')
            rate = (
                f", {(best['coins'] / actual_mins):.2f}金/分"
                if best.get('coins') and actual_mins
                else ''
            )
            log(f"选定委托[{self.duration}]: 「{best.get('quality') or ''}{best['name']}」"
                f"({self._actual_duration}"
                + (f", 金币+{best['coins']}" if best.get('coins') else '')
                + (f", 工分+{best['points']}" if best.get('points') else '')
                + f'{rate})')

        if not open_employ:
            return
        cur_src = self.dev.hierarchy()
        if self.see('work_partner', None, cur_src):
            log('当前委托已附带雇佣伙伴，跳过打开雇佣面板')
            return
        self._open_employ_panel(cur_src)

    def select_job(self, open_employ: bool = True) -> None:
        """选工作委托并打开雇佣面板：新版走 2×2 委托卡品质/时长优选，旧版走三栏轮播。"""
        source = self.dev.hierarchy()
        if self._in_v2_work_panel(source):
            self._select_job_v2(open_employ=open_employ, source=source)
            return
        # 旧版三栏轮播回退
        self.reset_select_boxes(source=source)
        self._actual_duration = self.duration
        set_current_work_duration(self.duration)
        box = DURATION_BOXES[self.duration]
        hit = self.see(box, source=source)
        if not hit:
            raise RuntimeError(f'未定位到工作选择框: {box}')
        time.sleep(CLICK_INTERVAL)
        self.click(hit[0], hit[1])
        if not open_employ:
            return
        # work_outworker 是独立按钮，不依赖选框结果，点完直接进雇佣面板
        self._open_employ_panel(source)

    # ---- 顺路雇好友（原「雇佣好友」任务并入打工）----

    def _work_via_friend_hire(self) -> bool:
        """走"去好友家雇他 → 直接进打工面板开工"这条路径。

        好友导航与 CD 经验全部复用 FriendHireScenario（同一个类，只是不再独立调度）。
        **收尾/计数登记在本实例上**——pending 必须在 runner 持有的场景实例里，
        否则调度器收尾时看不到，活动结束就不会计数。

        返回 True = 这次已开工并处理完收尾（本轮结束）；False = 没走通，
        落回普通打工路径（雇好友只是打工的附加步骤，不该让主任务因此失败）。
        """
        from scenarios.hire_friend import FriendHireScenario

        hire = FriendHireScenario(self.dev)
        log(f'顺路雇好友: 去「{self.hire_name}」家看看能不能雇')
        try:
            hire.ensure_main_page()
            try:
                hire.goto_friend_home(self.hire_name)
            except RuntimeError as e:
                if '未找到' in str(e):
                    log(f'好友轮播里没有「{self.hire_name}」，改走面板路径')
                    self.ensure_main_page()
                    return False
                raise
            # 好友家 hire 还在 CD 里时怎么办，跟「等他空闲」用同一个选项（work.hire_wait_action）：
            #   不做任何事情 → 'wait'（原地等 CD 走完）/ 去冒险 → 'defer'（交给调度层到点再来）
            #   继续打工 → 'panel'（回主页面走普通打工）
            policy = {'不做任何事情': 'wait', '去冒险': 'defer',
                      '继续打工': 'panel'}.get(self.hire_wait_action, 'defer')
            note = (f'打工要雇的「{self.hire_name}」还在雇佣 CD，先去冒险；到点回去雇他'
                    if self.hire_wait_action == '去冒险' else '')
            if not hire.wait_hire_ready(policy, prefer='adventure', note=note):
                log('好友家 hire 还在 CD 中，这次直接去打工（不空等）')
                self.ensure_main_page()
                return False
            hire._enter_work_panel()      # 点 hire → 等打工面板出现（弹窗处理也在里面）
        except TaskDeferred:
            # 防御：TaskDeferred 是 Exception 的子类，若被下面的"降级落回面板"吞掉，
            # 延后语义就失效了（踩过：CD 没好却直接去打工，日志写着"没走通…落回面板路径"）。
            # 现在的流程不再产生 defer（CD 没好就是落回面板），这里只保证语义不被误吞。
            raise
        except Exception as e:  # noqa: BLE001 - 这条支路失败一律降级，不拖垮打工
            log(f'好友家雇佣没走通（{e}），落回面板路径')
            try:
                self.ensure_main_page()
            except Exception:
                pass
            return False

        # 已经在打工面板上了：后面完全按打工流程走（**不再进面板雇人**——已经雇好了）。
        # 注意 select_job 必须传 open_employ=False：它默认还会点 work_outworker 进雇佣
        # 面板，而此刻面板里的"雇佣好友"按钮已被"已雇佣"顶掉 → 找不到就抛异常
        # （2026-09-30 实报：告警"打工 恢复后重试仍失败: 未找到雇佣好友按钮"）
        self._hired_name = self.hire_name
        self.select_place()
        if self._screen_has_fatigue():
            mark_fatigue('work')
            log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                '是否停止由调度层按合计时长分层判定）')
        self.select_job(open_employ=False)
        if not self._has_work_start():
            self._recover_work_start()
        if not self._has_work_start():
            log('未回到工作面板，重新进入打工地点再选一次')
            self.select_place()
            self.select_job(open_employ=False)
        self._start_work()
        log('已开始雇佣打工（好友家路径），等待结束...')
        if self.defer_wait:
            deferred = self.defer_busy_end(
                'work_in', 'work_end', self._count_work_and_hire,
                '雇佣打工', encourage=True)
            if deferred:
                on_v2 = bool(self.see('prop_v2_help'))
                self.apply_session_items('work', on_active_sheet=on_v2)
            self.ensure_main_page()
            return True
        self.wait_work_end()
        today, done, history = load_progress(PROGRESS_FILE)
        done += 1
        save_progress(PROGRESS_FILE, today, done, history)
        record_work_finish()
        log(f'已完成第 {done} 次打工（好友家雇佣路径）')
        self._record_hire_usage()
        return True

    def _count_work_and_hire(self) -> None:
        """延时收尾的计数：一次打工 + 把这次雇佣记进好友当日配额。"""
        count_cross('work')
        self._record_hire_usage()

    def _record_hire_usage(self) -> None:
        """把这次打工记到"雇了谁"的当天配额（每人每天 hire_daily_hours 小时，游戏机制）。

        只记**配置的目标名**：面板路径自动挑的人身份不可靠（行文字里可能带"金币+6%"），
        记错会把配额算到别人头上，所以那种情况 `_hired_name` 是空的、不记账。
        """
        name, limit = self._hired_name, self.hire_daily_hours
        if not name or limit <= 0:
            return
        total = add_hire(name, duration_minutes(self._actual_duration or self.duration), log)
        if total >= limit * 60:
            log(f'{name} 今天已被雇到 {total} 分钟（上限 {limit:g} 小时），'
                f'接下来不再雇他，改走面板挑别人')

    def _open_employ_panel(self, source=None) -> None:
        """点 work_outworker 进雇佣面板；点击后用 OCR 标题确认面板弹出。

        work_outworker 位置固定且有 cache：首次命中后直接复用缓存点；
        source 传 select_job 共享的控件树快照时，首次也只用这一次 dump。
        """
        target = self.see('work_outworker', source=source)
        if not target:
            raise RuntimeError('未找到雇佣好友按钮')
        self.click(target[0], target[1])
        for _wait in range(1, 4):
            time.sleep(CLICK_INTERVAL)
            if self._employ_panel_open():
                log('选择雇佣好友: 雇佣面板已弹出')
                return
        raise RuntimeError('点击雇佣好友后雇佣面板未弹出')

    def hire_friend(self) -> None:
        """雇佣好友：自动选金币加成最高的可雇行（配了 work.hire_name 则优先该名字，
        不可雇时回落收益最高），加成都读不出才回落最上面一个；都没有则关闭雇佣页面直接开工。

        配了 work.hire_name 且开启 work.hire_wait 时（"等好友空闲再雇佣"）：
        目标好友在面板里的状态是"出门中/被雇佣中"（正忙着打工/学习）就先不换人——
        点他的头像进主页读剩余时间，抛 TaskDeferred 延后到活动结束再回来雇佣
        （期间调度器去跑冒险/护理等其他任务，不原地干等）；状态"对方今天很累了"
        是当天不可雇，等待无意义，按老逻辑换收益最高的人。

        当前页好友不可雇佣时列表不渲染雇佣按钮（纯图片/无按钮）：OCR 检测一次
        没有可点按钮就直接关闭雇佣面板，由 run() 点 work_start 直接开工。
        点击时日志附该行文字（谁被雇了一目了然）。
        """
        skip_target = bool(
            self.hire_name
            and (is_tired_today(self.hire_name)
                 or (self.hire_daily_hours > 0 and is_full(self.hire_name, self.hire_daily_hours)))
        )
        if self.hire_wait and self.hire_name and not skip_target:
            self._hire_target_or_wait()
            return
        screen = self.screen()
        prefer = '' if skip_target else self.hire_name
        picked = pick_employ_button(ocr_fullscreen(screen), screen.shape[1], prefer)
        if not picked:
            log('未找到雇佣按钮，直接关闭雇佣页面')
            self._close_employ_panel()
            return
        bx, by, row_text, mode, bonus = picked
        # 配额记账：只有"真雇到配置里那个人"才算他今天的账
        # （自动挑的人身份不可靠——行文字里还混着"金币+6%"，记错就把配额算到别人头上）
        self._hired_name = self.hire_name if mode == 'name' else ''
        if mode == 'name':
            prefix = f'优先雇佣「{self.hire_name}」'
        elif mode == 'bonus':
            prefix = f'自动选收益最高（金币+{bonus}%）'
        elif self.hire_name:
            prefix = f'优先雇佣「{self.hire_name}」不可雇，回落最上面'
        else:
            prefix = '加成未读出，回落最上面'
        desc = f' ({bx}, {by})' + (f' [{row_text}]' if row_text else '')
        log(f'{prefix}，点击{desc}')
        self.click(bx, by)
        time.sleep(CLICK_INTERVAL)

    # ---- 等好友空闲再雇佣（work.hire_wait）----

    def employ_rows(self):
        """读当前雇佣面板的所有行（整屏 OCR + 控件树头像/按钮坐标）。

        兼容旧版（头像有 content-desc="访问宠物主页"）与新版（弹窗去掉了头像 desc，
        改由 OCR "主人"行推导每行坐标，且过滤掉底层委托面板 x<0.72w 的「雇佣+」按钮）。
        """
        screen = self.screen()
        width = screen.shape[1]
        items = ocr_fullscreen(screen)
        source = self.dev.hierarchy()
        avatars = self.dev.find_xpath_all(LOCATORS['employ_avatar']['xpath'][0], source)
        raw_buttons = self.dev.find_xpath_all(LOCATORS['employ']['xpath'][0], source)
        # 雇佣弹窗里每行的「雇佣」按钮靠最右侧（x >= 0.72w），过滤底层委托面板的「雇佣+」
        buttons = [b for b in raw_buttons if b[0] >= int(width * 0.72)]
        if not avatars:
            # 新版雇佣弹窗不再暴露「访问宠物主页」节点：用「主人」行 y 坐标聚类生成行锚点
            ax = int(width * 0.2)
            ys: list[int] = []
            for text, x, y, score in sorted(items, key=lambda m: m[2]):
                if score >= OCR_MIN_SCORE and x < int(width * 0.6) and y > 960 \
                        and text.strip().startswith('主人'):
                    if not ys or abs(y - ys[-1]) > EMPLOY_ROW_TOL:
                        ys.append(y)
            avatars = [(ax, y) for y in ys]
        return parse_employ_rows(items, avatars, buttons, width), items

    def _find_employ_row(self, name: str):
        """在雇佣面板里找目标好友所在行（列表懒加载，必要时向下滚动）。

        匹配宠物名或主人名（去空格及尾部省略号后部分匹配，同 work.hire_name 语义）。
        返回 (row, kind)：kind='free'/'tired'/'busy'/'unknown'；找不到返回 (None, None)。
        同时把本次滚动次数记在 self._employ_scrolls，供回落收益最高时滚回顶部。
        """
        target_name = _normalize_hire_query(name)
        self._employ_scrolls = 0
        for attempt in range(1, HIRE_FIND_SCROLLS + 1):
            rows, _items = self.employ_rows()
            for row in rows:
                hay = re.sub(r'\s+', '', f"{row['name']}{row['owner']}{row['text']}").lower()
                if target_name and target_name in hay:
                    return row, classify_hire_status(row)
            if attempt < HIRE_FIND_SCROLLS:
                log(f'雇佣面板本屏没有「{name}」，向下滚动查找 ({attempt}/{HIRE_FIND_SCROLLS})')
                w, h = self.dev.window_size()
                self.dev.swipe(w // 2, int(h * 0.82), w // 2, int(h * 0.42), duration=0.4)
                self._employ_scrolls += 1
                time.sleep(CLICK_INTERVAL)
        return None, None

    def read_friend_busy_seconds(self) -> int | None:
        """在好友主页读忙碌剩余时间（当前页必须是好友宠物页）。

        好友正忙着打工/学习时，主页 hire 按钮位置显示倒计时（实测形如 04:37，
        逐秒递减，归零后变成"雇佣"）。先按 hire 控件 range 裁图 OCR（快），
        OCR 读不到时最后再用控件树兜底（dump 一次 1~4s，只做一次）。
        识别不到返回 None（调用方按兜底间隔复测）。
        """
        for attempt in range(1, HIRE_TIME_RETRIES + 1):
            bounds = see_bounds(self.dev, 'hire')
            if bounds:
                x1, y1, x2, y2 = bounds
                crop = self.screen()[y1:y2, x1:x2]
                for text, *_ in ocr_texts(crop):
                    secs = parse_countdown_seconds(text)
                    if secs is not None:
                        return secs
            if attempt < HIRE_TIME_RETRIES:
                time.sleep(1.0)
        # OCR 三次都读不到：控件树兜底（倒计时是 hire 内的真实控件）
        for desc in self._countdown_descs():
            secs = parse_countdown_seconds(desc)
            if secs is not None:
                return secs
        return None

    def _countdown_descs(self) -> list[str]:
        """控件树里 hire 按钮内 content-desc 恰为倒计时（如 04:32）的节点文字。

        好友主页的忙碌倒计时是真实控件（hire 节点内的 TextView，content-desc 就是
        倒计时文本，实测 bounds 在 hire 范围内）——OCR 读不到时用它兜底；
        限定 hire 子树，避免误取页面上别处的倒计时。
        """
        source = self.dev.hierarchy()
        if source is None:
            return []
        out = []
        for e in source.find_elements('//*[@content-desc="hire"]//*[@content-desc]'):
            desc = str((e.attrib or {}).get('content-desc') or '').strip()
            if COUNTDOWN_DESC_RE.fullmatch(desc):
                out.append(desc)
        return out

    def _friend_busy_until(self, row) -> datetime:
        """读好友忙碌剩余时间，返回空闲时间点。

        旧版点头像直接进好友主页读 hire 倒计时；新版雇佣弹窗点头像不再跳转主页，
        识别到未跳转时改走兜底间隔复测（不误关当前流程）。
        """
        log(f'「{self.hire_name}」{row["status"] or "忙碌中"}，尝试进主页读剩余时间')
        self.click(row['x'], row['y'])
        time.sleep(HIRE_HOME_WAIT)
        if self._employ_panel_open():
            log(f'新版雇佣弹窗点头像不跳转好友主页，{HIRE_WAIT_FALLBACK_SECONDS} 秒后复测')
            return datetime.now() + timedelta(seconds=HIRE_WAIT_FALLBACK_SECONDS)
        secs = self.read_friend_busy_seconds()
        # 退回雇佣面板（实测 back 一次即回面板，面板仍在原滚动位置附近）
        self.go_back()
        time.sleep(CLICK_INTERVAL)
        if secs is None:
            log(f'未读到忙碌剩余时间，{HIRE_WAIT_FALLBACK_SECONDS} 秒后复测')
            return datetime.now() + timedelta(seconds=HIRE_WAIT_FALLBACK_SECONDS)
        until = datetime.now() + timedelta(seconds=secs + HIRE_WAIT_MARGIN_SECONDS)
        mins, s = divmod(secs, 60)
        log(f'好友忙碌剩余 {mins} 分 {s} 秒，延后到 {until:%H:%M:%S} 再雇佣')
        return until

    def _sleep_until(self, until: datetime) -> None:
        """原地睡到 until（切片睡眠：不会一次睡死太久，便于中断/暂停信号响应）。"""
        while True:
            left = (until - datetime.now()).total_seconds()
            if left <= 0:
                return
            time.sleep(min(left, 15))

    def _hire_target_or_wait(self) -> None:
        """等好友空闲再雇佣：目标忙（出门中/被雇佣中）时按 `work.hire_wait_action` 决定等待期干什么。

        - 目标是"雇佣"（可雇）：直接点掉；
        - 目标"对方今天很累了"：当天不可雇，换收益最高的人（等也没用）；
        - 目标"出门中/被雇佣中"：按配置 ——
            「不做任何事情」原地等到他能雇为止再点（不释放调度器）；
            「去冒险」读剩余时间抛 TaskDeferred（调度层到点再回来雇）；
            「继续打工」不等，直接换收益最高的人；
        - 目标状态没读出来且没有雇佣按钮：按忙碌处理（宁可等，不擅自换人）；
        - 面板里没有目标：回落老逻辑（收益最高），日志说明。
        """
        while True:
            row, kind = self._find_employ_row(self.hire_name)
            if row is not None and kind == 'free':
                btn = row['button'] or (row['x'], row['y'])
                log(f'优先雇佣「{self.hire_name}」可雇 [{row["text"]}]，点击 {btn}')
                self.click(btn[0], btn[1])
                time.sleep(CLICK_INTERVAL)
                self._hired_name = self.hire_name   # 配额记账用
                return
            if row is not None and kind in ('busy', 'unknown'):
                if kind == 'unknown':
                    log(f'「{self.hire_name}」状态未识别到且没有雇佣按钮，按忙碌处理（不换人）')
                until = self._friend_busy_until(row)
                left_min = max(1, round((until - datetime.now()).total_seconds() / 60))
                if self.hire_wait_action == '不做任何事情':
                    log(f'想雇的「{self.hire_name}」正{row["status"] or "忙碌"}，'
                        f'原地等约 {left_min} 分钟（配置：不做任何事情）')
                    try:
                        self._close_employ_panel()
                    except Exception as e:
                        log(f'等待前关闭雇佣面板失败（忽略）: {e}')
                    self._sleep_until(until)
                    log('预计空闲时间到，重新打开雇佣面板再试')
                    self._open_employ_panel()
                    continue                      # 回到循环顶部重读状态（对方可能还没空）
                if self.hire_wait_action == '继续打工':
                    log(f'想雇的「{self.hire_name}」正{row["status"] or "忙碌"}，'
                        f'配置是「继续打工」→ 不等了，改换收益最高的人')
                    break                         # 落到下面的回落选人
                # 默认「去冒险」：让出调度器，并**要求它优先去冒险**（prefer），到点再回来雇。
                # note 是给仪表盘的一句话说明（"冒险中"下面那行）
                busy = row['status'] or '忙碌'
                try:
                    self._close_employ_panel()
                except Exception as e:
                    log(f'延后前关闭雇佣面板失败（忽略）: {e}')
                raise TaskDeferred(
                    until, f'想雇的「{self.hire_name}」正{busy}（配置：先去冒险，等到空闲再雇）',
                    prefer='adventure',
                    note=f'打工要雇的「{self.hire_name}」正{busy}，先去冒险；到点回去雇他')
            if row is not None:
                log(f'优先雇佣「{self.hire_name}」{row["status"]}（今天不可雇），等也没用，换收益最高的人')
                mark_tired_today(self.hire_name, log)
            else:
                log(f'雇佣面板里没找到「{self.hire_name}」，回落收益最高的人')
            break
        # 若查找目标时已向下滚过列表，当前屏底部全是"很累/出门中"且无雇佣按钮；
        # 必须回到列表顶部再选收益最高的人。
        # 注意：新版雇佣弹窗是底部抽屉，下拉手势到顶后会把整个弹窗拖关掉（2026-12 真机实测踩坑），
        # 因此改为显式关闭再重开雇佣面板——100% 回到首屏顶部且绝不误关弹窗。
        scrolls = getattr(self, '_employ_scrolls', 0)
        if scrolls > 0:
            log(f'雇佣列表已下拉 {scrolls} 次，重开雇佣面板回到顶部再选收益最高的人')
            self._close_employ_panel()
            self._open_employ_panel()
        # 回落选人只要整屏 OCR（不必再 dump 控件树）
        screen = self.screen()
        items = ocr_fullscreen(screen)
        picked = pick_employ_button(items, screen.shape[1], '')
        if not picked:
            log('未找到雇佣按钮，直接关闭雇佣页面')
            self._close_employ_panel()
            return
        bx, by, row_text, _mode, bonus = picked
        log(f'改雇收益最高（金币+{bonus}%） ({bx}, {by})' + (f' [{row_text}]' if row_text else ''))
        self.click(bx, by)
        time.sleep(CLICK_INTERVAL)

    def _employ_panel_open(self) -> bool:
        """雇佣排行榜面板是否还开着：整屏 OCR 检测标题"宠友雇佣加成排行榜"。

        OCR 约 0.5s，比 dump 控件树（4s+）快得多；关闭后标题消失即判已关。
        """
        try:
            results = ocr_fullscreen(self.screen())
            return find_text(results, '宠友雇佣加成排行榜') is not None
        except Exception as e:
            log(f'雇佣面板标题 OCR 失败，按未关闭处理: {e}')
            return True

    def _close_employ_panel(self, max_tries: int = 3) -> None:
        """关闭雇佣面板：新版点右上角 ×（content-desc="关闭"），旧版回退点顶部"智力"坐标。"""
        for attempt in range(1, max_tries + 1):
            close = self.see('employ_close')
            if close:
                log(f'点击关闭按钮关闭雇佣页面 ({close[0]}, {close[1]})，尝试 {attempt}/{max_tries}')
                self.click(close[0], close[1])
                time.sleep(CLICK_INTERVAL)
                if not self._employ_panel_open():
                    log('雇佣页面已关闭')
                    return
                continue
            results = ocr_fullscreen(self.screen())
            hit = find_text(results, '智力')
            if hit:
                log(f'点击"智力"关闭雇佣页面 ({hit[0]}, {hit[1]})，尝试 {attempt}/{max_tries}')
                self.click(hit[0], hit[1])
                time.sleep(CLICK_INTERVAL)
                if not self._employ_panel_open():
                    log('雇佣页面已关闭')
                    return
                continue
            log(f'未找到关闭按钮或"智力"坐标，尝试返回键 ({attempt}/{max_tries})')
            self.go_back()
            time.sleep(CLICK_INTERVAL)
            if not self._employ_panel_open():
                log('雇佣页面已关闭')
                return
        raise RuntimeError(f'点击 {max_tries} 次仍未关闭雇佣页面')

    def _recover_work_start(self) -> None:
        """work_start 未出现（被"去照顾一下"弹窗挡住）时的恢复流程。

        点"去照顾一下" -> 一键护理（含"支付并护理"确认）-> back 回工作面板，
        之后 work_start 应重新出现。
        """
        care = self.see('go_care')
        if care:
            log(f'检测到"去照顾一下"，点击 ({care[0]}, {care[1]})')
            self.click(care[0], care[1])
            time.sleep(CLICK_INTERVAL)
        else:
            log('未找到"去照顾一下"按钮，跳过护理恢复')
            return
        hit = self.see('one_click_care')
        if hit:
            self.click(hit[0], hit[1])
            time.sleep(CLICK_INTERVAL)
            pay = self.see('one_click_pay')
            if pay:
                log('检测到"支付并护理"，点击确认')
                self.click(pay[0], pay[1])
                time.sleep(CLICK_INTERVAL)
        else:
            log('未找到一键护理按钮')
        if self.go_back():
            log('已返回工作面板')
            time.sleep(CLICK_INTERVAL)
        else:
            log('未找到 back 按钮')

    def _has_work_start(self) -> bool:
        """工作面板是否有"开始打工"/"去打工"按钮：整屏 OCR（约 0.5s），比 dump 控件树快。"""
        results = ocr_fullscreen(self.screen())
        return bool(find_text(results, '开始打工') or find_text(results, '去打工'))

    def _start_work(self) -> None:
        """点"开始打工"/"去打工"开始工作，确认已开始（打工中/工作中/正在打工）或按钮消失。"""
        clicked = False
        for attempt in range(1, 4):
            # 点"开始打工"前先检体力/清洁不足（新版按钮直接变「体力不足」/「清洁不足」，
            # 旧版为弹窗）：命中回主页面按配置护理一次并抛 StatBlocked 重试
            source = self.dev.hierarchy()
            self.handle_low_stat_dialog(source)
            if self.see('work_in', None, source):
                log('开始工作: 已出现 work_in')
                return
            results = ocr_fullscreen(self.screen())
            if find_text(results, '正在打工') or find_text(results, '工作中') or find_text(results, '打工中'):
                log('开始工作: 已出现 work_in')
                return
            target = find_text(results, '开始打工') or find_text(results, '去打工')
            if target:
                log(f'开始工作: 点击开始按钮 ({target[0]}, {target[1]})')
                self.click(target[0], target[1])
                clicked = True
                time.sleep(CLICK_INTERVAL)
                continue
            if clicked:
                log('开始工作: work_start 已消失，进入下一阶段')
                return
            if attempt == 1 or attempt == 3:
                log(f'开始工作: 未找到 work_start，等待重试 ({attempt}/3)')
            time.sleep(CLICK_INTERVAL)
        raise RuntimeError('开始工作: 重试 3 次仍未出现 work_in')

    def wait_work_end(self) -> None:
        """等待 work_end 出现并点击 quit 退出；等待期间点"鼓励宠物"。"""
        self.wait_end('work_in', 'work_end', encourage=True)

    def run(self, max_times: int | None = None, max_rounds: int = 0) -> bool:
        """max_times: 当天打工次数上限，0 表示不限；None 表示用配置值。
        max_rounds: 最多跑多少轮后返回，0 为不限（供执行器逐轮调度）。
        返回本次调用是否完成了至少一次打工。
        """
        if max_times is None:
            max_times = self.times_per_day
        today, done, history = load_progress(PROGRESS_FILE)
        log_history(history, today)
        start_done = done
        if max_times and done >= max_times:
            log(f'今天已打工满 {max_times} 次，无需再打工')
            return False
        round_no = 0
        while True:
            round_no += 1
            log(f'===== 第 {round_no} 轮 =====')
            self.ensure_main_page()
            self._hired_name = ''
            # ── 顺路雇好友：先去指定好友家点 hire（原「雇佣好友」任务并入打工）──
            # 没配 hire_name 就跳过；今天配额满了、或机会不成立，一律落回普通打工路径
            # ——**不空等、不延后**（行为固定，没有策略选项）。
            if self.hire_name:
                limit = self.hire_daily_hours
                if is_tired_today(self.hire_name):
                    log(f'{self.hire_name} 今天已标记"很累了"（当天不可再雇）→ 直接走面板挑收益最高的人')
                elif limit > 0 and is_full(self.hire_name, limit):
                    log(f'{self.hire_name} 今天已被雇 {used_minutes(self.hire_name)} 分钟'
                        f'（上限 {limit:g} 小时），再雇也没收益 → 走面板挑别人')
                elif self._work_via_friend_hire():
                    return True
            finished = self.goto_town()
            if finished:
                if self.pending is not None:
                    # 延时收尾模式：出门检测到的进行中活动已登记 pending，计数由
                    # finish_pending 收尾时统一进行（on_finish），本地不再计数，
                    # 本轮直接结束
                    return True
                if finished == 'work':
                    # 出门时等完了一次上次未结束的工作，计入当天次数 + 打工时长
                    done += 1
                    save_progress(PROGRESS_FILE, today, done, history)
                    record_work_finish()
                    log(f'已完成第 {done} 次打工' + (f' / 目标 {max_times} 次' if max_times else ''))
                    if max_times and done >= max_times:
                        log('达到当天打工次数，结束')
                        return True
                elif finished != 'employed':
                    # 出门时等完的是别的活动（上课/冒险），计入对应次数
                    # （被雇佣在召回点 quit 时已计数）
                    count_cross(finished)
                # 等完了一次活动，计数已变化，本轮结束，
                # 回主页面交由执行器重新判断限制条件
                if max_rounds and round_no >= max_rounds:
                    return True
                log('本轮结束，回主页面重新开始')
                continue
            self.select_place()
            if self._screen_has_fatigue():
                # 游戏疲劳提示：只记录，不据此处拦停——是否停止打工由调度层按
                # 合计时长分层判定（第一层 8~12h 仍可继续，第二层 >=12h 才禁止）
                mark_fatigue('work')
                log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                    '是否停止由调度层按合计时长分层判定）')
            self.select_job()
            self.hire_friend()
            # work_start 没出现时，先处理"去照顾一下"弹窗（护理 + back 回工作面板）
            if not self._has_work_start():
                # 新版体力/清洁不足会把底部按钮直接变成「体力不足」/「清洁不足」，
                # 先走 handle_low_stat_dialog（按配置护理方式回主页护理并重试），
                # 旧版「去照顾一下」弹窗再回落 _recover_work_start
                self.handle_low_stat_dialog()
                self._recover_work_start()
            # work_start 仍未出现（面板没加载出来/被关闭等）：重进打工地点再选一次，
            # 避免白等 3 次后直接重启设备；仍失败才交给上层重启恢复
            if not self._has_work_start():
                log('未回到工作面板，重新进入打工地点再选一次')
                self.select_place()
                self.select_job()
                self.hire_friend()
            self._start_work()
            log('已开始工作，等待结束...')
            if self.defer_wait:
                # 延时收尾：登记 pending（到点由调度器 finish_pending 收尾计数，
                # 本地 done 不再自增）后回主页面，本轮直接结束
                deferred = self.defer_busy_end(
                    'work_in', 'work_end',
                    lambda: count_cross('work'), '打工', encourage=True)
                if deferred:
                    # 打工已经在跑：趁还停在新版进行中卡片页顺手用 1 个道具
                    on_v2 = bool(self.see('prop_v2_help'))
                    self.apply_session_items('work', on_active_sheet=on_v2)
                self.ensure_main_page()
                return True
            self.wait_work_end()
            done += 1
            save_progress(PROGRESS_FILE, today, done, history)
            record_work_finish()
            log(f'已完成第 {done} 次打工' + (f' / 目标 {max_times} 次' if max_times else ''))
            if max_times and done >= max_times:
                log('达到当天打工次数，结束')
                return done > start_done
            if max_rounds and round_no >= max_rounds:
                log(f'已跑完 {max_rounds} 轮，返回')
                return done > start_done
            log('本轮结束，回主页面重新开始')


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser(description='打工场景')
    ap.add_argument('--times', type=int, default=None,
                    help='当天打工次数上限，0 为不限；不指定则读 config.yaml 的 work.times_per_day')
    args = ap.parse_args()

    try:
        WorkScenario().run(max_times=args.times)
    except KeyboardInterrupt:
        log('手动停止')
