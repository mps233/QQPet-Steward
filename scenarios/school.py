"""学校上课场景。

流程（u2 控件/OCR 文字定位，分辨率无关）：
1. 主页面（main_sign="出门"）-> 点击 leave_home 出门
2. 出门后若正在上课/工作/冒险/被雇佣中（school_in / work_in / adventure_in / employed_in）
   -> 等待结束并退出，等完的课程/工作计入对应场景的当天次数，
      回主页面结束本轮，由执行器重新判断限制条件后再决定下一步
3. 每 1 秒点击一次 school，直到出现 school_start 按钮；
   若出现毕业标志（"去找同学玩"——毕业时学校面板没有"去上课"），
   点"关闭"再点两次 back 回主页面，重新进学校选择下一阶段课程
4. 选课：先 OCR 上半屏识别学园阶段（初级/中级学园课程顺序固定为
   力量/智力/魅力；高级学园固定为 魅力/力量/智力；进修学院固定为 力量/魅力/智力，
   每次上课前重新判断。阶段**只认选课面板标题**——同屏还有顶部状态栏的旧学园名
   与地图建筑名，见 _detect_stage 注释），
   再把轮播归位到第一页，按 school.duration 选课：短课直接点对应框；
   长课先前滑 3 张越过短课区再点同一框位置，点后按详情面板核对"奖励<属性>+N"
   （只核对属性：数值随年级抬升不能硬比），并读「用时:XX分钟」得到**实际时长**
   （结算按它，不预设档位表）；不通过归位重试一次
5. 点击 school_start，直到页面出现 school_in 标志（进入上课）
6. 上课中：按配置的检查间隔（schedule.check_interval）检查，直到出现 school_end 标志
7. 点击 quit 结束，当天已学次数 +1 并持久化到 runs/school_progress.json
   （含 history 字段按日期保存每天的学习次数，跨天自动归档）
8. 一轮只上一节课就返回（供执行器逐节判断金币）；没有更多课程时结束

运行：python scenarios/school.py            （Ctrl+C 停止）
      python scenarios/school.py --times 5  （覆盖配置的每天学习次数，0 为不限）
"""

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.fatigue import mark_fatigue
from src.ocr import ocr_texts
from src.progress import (
    SCHOOL_PROGRESS_FILE,
    LONG_COURSE as LONG_COURSE_IMPORT,
    SHORT_COURSE as SHORT_COURSE_IMPORT,
    count_cross,
    course_kind as course_kind_import,
    load_progress,
    log,
    log_history,
    record_study_finish,
    save_progress,
    set_current_school,
    set_current_school_course,
    set_current_school_duration,
)
from src.scenario import CLICK_INTERVAL, DeviceScenario, NAV_TIMEOUT

# 属性点 -> 三栏选择框定位名（力量/智力/魅力 对应第一/二/三框；初级/中级学园用）
ATTRIBUTE_COURSES = {
    '力量': 'select_box_1',
    '智力': 'select_box_2',
    '魅力': 'select_box_3',
}

# 高级学园的课程顺序固定为 魅力/力量/智力（与初级/中级不同，
# 选课前需 OCR 上半屏识别学园阶段来决定点哪个框）
ADVANCED_ATTRIBUTE_COURSES = {
    '魅力': 'select_box_1',
    '力量': 'select_box_2',
    '智力': 'select_box_3',
}
# 进修学院的课程顺序固定为 力量/魅力/智力（与高级学园不同）
INSTITUTE_ATTRIBUTE_COURSES = {
    '力量': 'select_box_1',
    '魅力': 'select_box_2',
    '智力': 'select_box_3',
}
ADVANCED_STAGES = ('高级学园', '进修学院')

# 课时档位（school.duration）：**按档位选，不绑定具体分钟数**——
# 短课 / 长课在各学园的具体分钟数不同（初级 10/30、高级 30/90、进修 45/135…），
# 所以配置只说"要短课还是长课"，实际时长由选课后的详情面板读出来（见
# read_course_duration / _read_v2_bottom_detail），学院升级后无需改配置。
SHORT_COURSE = SHORT_COURSE_IMPORT
LONG_COURSE = LONG_COURSE_IMPORT
DURATION_CHOICES = (SHORT_COURSE, LONG_COURSE)
# 别名：course_kind 从 src.progress 导入（与 settings 校验共用同一份归一化逻辑）
course_kind = course_kind_import
# 学习科目可选值：三属性（力量 / 智力 / 魅力）
ATTRIBUTE_CHOICES = ('力量', '智力', '魅力')
# 新版学园选课策略：
# - 收益优先：同档内优先选单次奖励最高的课（如紫边隐藏职业专属课，属性/学分高 20%~25%）；
#   未解锁隐藏职业时普通课奖励相同，自动按“未结课优先 → 卡0进阶重修”执行。
# - 结课图鉴优先：先把当前阶段同档所有未结课逐门上满拿结课证书（未结课里优先高收益专属课），
#   全结课后再重修最高收益的课。
# - 跨学园补图鉴：从低到高（初级1年级→中级→高级→进修）自动跨学园、跨年级、跨三属性与长短课
#   逐门补齐全部未结课证书；全补完后自动回最高已解锁学园按「收益优先」上课。
STRATEGY_REWARD = '收益优先'
STRATEGY_CATALOG = '结课图鉴优先'
STRATEGY_CROSS_CATALOG = '跨学园补图鉴'
STRATEGY_CHOICES = (STRATEGY_REWARD, STRATEGY_CATALOG, STRATEGY_CROSS_CATALOG)
V2_TAB_ORDER = ('智力', '力量', '魅力')
SCHOOL_CATALOG_DONE_FILE = Path(SCHOOL_PROGRESS_FILE).parent / 'school_catalog_done.json'


def _parse_bounds_str(bounds: str | None) -> tuple[int, int, int, int] | None:
    m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', bounds or '')
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def load_catalog_done() -> dict:
    """读取跨学园补图鉴已完成缓存（runs/school_catalog_done.json）。"""
    empty = {'done_grades': {}, 'done_academies': []}
    try:
        if not SCHOOL_CATALOG_DONE_FILE.exists():
            return empty
        raw = json.loads(SCHOOL_CATALOG_DONE_FILE.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return empty
        dg_raw = raw.get('done_grades')
        done_grades: dict[str, list[int]] = {}
        if isinstance(dg_raw, dict):
            for k, v in dg_raw.items():
                if isinstance(k, str) and isinstance(v, list):
                    done_grades[k] = sorted({int(i) for i in v if isinstance(i, int) or str(i).isdigit()})
        da_raw = raw.get('done_academies')
        done_academies = [str(x) for x in da_raw if isinstance(x, str)] if isinstance(da_raw, list) else []
        return {'done_grades': done_grades, 'done_academies': done_academies}
    except Exception:
        return empty


def save_catalog_done(state: dict) -> None:
    """原子写入跨学园补图鉴已完成缓存。"""
    SCHOOL_CATALOG_DONE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SCHOOL_CATALOG_DONE_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, SCHOOL_CATALOG_DONE_FILE)


def mark_catalog_grade_done(stage: str, grade_idx: int) -> None:
    state = load_catalog_done()
    cur = set(state['done_grades'].get(stage, []))
    if grade_idx in cur:
        return
    cur.add(grade_idx)
    state['done_grades'][stage] = sorted(cur)
    save_catalog_done(state)


def mark_catalog_academy_done(stage: str) -> None:
    state = load_catalog_done()
    if stage in state['done_academies']:
        return
    state['done_academies'].append(stage)
    save_catalog_done(state)


def choose_best_v2_catalog_course(candidates: list[dict]) -> dict | None:
    """跨学园补图鉴选课：忽略短/长档限制，挑未结课且未锁的最短课时（靠前优先）。"""
    avail = [c for c in candidates if not c.get('completed') and not c.get('locked')]
    if not avail:
        return None
    return min(
        avail,
        key=lambda c: (
            c['mins'] if c.get('mins') is not None else 9999,
            c.get('idx', 0),
        ),
    )


def _find_v2_grade_dropdown_trigger(source, screen_w: int, screen_h: int) -> tuple[int, int]:
    """在选课面板顶部黑板区定位年级/阶段下拉触发按钮坐标（分辨率无关）。"""
    root = getattr(source, 'root', None)
    if root is not None:
        for node in root.iter():
            b = _parse_bounds_str(node.get('bounds'))
            if not b:
                continue
            x1, y1, x2, y2 = b
            if (0.10 * screen_w <= x1 <= 0.28 * screen_w
                    and 0.72 * screen_w <= x2 <= 0.90 * screen_w
                    and 0.08 * screen_h <= y1 <= 0.16 * screen_h
                    and 0.16 * screen_h <= y2 <= 0.24 * screen_h):
                imgs = [c for c in node if (c.get('class') or '').endswith('ImageView')]
                if len(imgs) >= 3:
                    # 最后一个 ImageView 通常是标题右侧的圆圈下拉箭头
                    last_b = _parse_bounds_str(imgs[-1].get('bounds'))
                    if last_b:
                        lw, lh = last_b[2] - last_b[0], last_b[3] - last_b[1]
                        if 0 < lw <= int(screen_w * 0.12) and 0 < lh <= int(screen_h * 0.06):
                            return (last_b[0] + last_b[2]) // 2, (last_b[1] + last_b[3]) // 2
                    return (x1 + x2) // 2, (y1 + y2) // 2
    return int(screen_w * 0.58), int(screen_h * 0.155)


def _parse_v2_grade_dropdown(source, screen_w: int, screen_h: int) -> list[dict]:
    """解析新版学园黑板下拉弹窗里的全部年级/阶段格子。

    实测结构：下拉弹窗打开时，存在一个全屏 Button[content-desc="返回"] 遮罩，
    紧随其后的同级容器为下拉面板；每个年级格子是一个宽 20%~35%w、高 3%~6%h 的
    FrameLayout——已解锁格子仅含 1 个文字 FrameLayout，未解锁格子额外含 1 个锁 ImageView。
    """
    root = getattr(source, 'root', None)
    if root is None:
        return []
    row_unit = max(40, int(screen_h * 0.025))
    for parent in root.iter():
        children = list(parent)
        mask_idx = None
        for idx, ch in enumerate(children):
            if ch.get('content-desc') != '返回':
                continue
            mb = _parse_bounds_str(ch.get('bounds'))
            if mb and (mb[2] - mb[0]) >= int(screen_w * 0.9) and (mb[3] - mb[1]) >= int(screen_h * 0.9):
                mask_idx = idx
                break
        if mask_idx is None:
            continue
        for sib in children[mask_idx + 1:]:
            sb = _parse_bounds_str(sib.get('bounds'))
            if not sb or (sb[2] - sb[0]) < int(screen_w * 0.6):
                continue
            items: list[dict] = []
            seen_bounds: set[tuple[int, int, int, int]] = set()
            for node in sib.iter():
                nb = _parse_bounds_str(node.get('bounds'))
                if not nb or nb in seen_bounds:
                    continue
                x1, y1, x2, y2 = nb
                nw, nh = x2 - x1, y2 - y1
                if not (int(screen_w * 0.18) <= nw <= int(screen_w * 0.36)
                        and int(screen_h * 0.03) <= nh <= int(screen_h * 0.07)):
                    continue
                sub = list(node)
                if 1 <= len(sub) <= 2 and any((c.get('class') or '').endswith('FrameLayout') for c in sub):
                    locked = any((c.get('class') or '').endswith('ImageView') for c in sub)
                    seen_bounds.add(nb)
                    items.append({
                        'bounds': nb,
                        'center': ((x1 + x2) // 2, (y1 + y2) // 2),
                        'locked': locked,
                    })
            if items:
                items.sort(key=lambda it: (it['bounds'][1] // row_unit, it['bounds'][0]))
                for i, it in enumerate(items):
                    it['idx'] = i
                return items
    return []


def choose_best_v2_course(
    candidates: list[dict],
    target_kind: str,
    strategy: str = STRATEGY_REWARD,
) -> dict | None:
    """从新版宠物学园已扫描课程列表里按档位与策略挑最优课程。

    每条 candidate 含 idx / mins / completed / name / reward / scrolled。
    未解锁隐藏职业时所有同档普通课 reward 相同，两种策略都会自然退化为
    “逐门刷满未结课 → 全结课后重修首张”，完全自适应。
    """
    if not candidates:
        return None
    timed = [c for c in candidates if c.get('mins') is not None]
    if timed:
        target_m = (
            min(c['mins'] for c in timed)
            if target_kind == SHORT_COURSE
            else max(c['mins'] for c in timed)
        )
        pool = [c for c in timed if c['mins'] == target_m]
    else:
        pool = list(candidates)

    if strategy == STRATEGY_CATALOG:
        # 结课图鉴优先：未结课优先 → 奖励高优先 → 靠前优先
        return min(
            pool,
            key=lambda c: (
                1 if c.get('completed') else 0,
                -(c.get('reward') or 0),
                c.get('idx', 0),
            ),
        )
    # 收益优先（默认）：奖励高优先（吃满紫边隐藏职业专属课）→ 未结课优先 → 靠前优先
    return min(
        pool,
        key=lambda c: (
            -(c.get('reward') or 0),
            1 if c.get('completed') else 0,
            c.get('idx', 0),
        ),
    )
# 面板标题识别规则（在选课页检测）：
# - 初级/中级/高级学园：形如"初级学园 5年级"（年级可省略）
# - 进修学院：形如"进修学院 研修生12" / "进修学院 研修生Ⅰ"，真实 OCR 常把编号
#   （Ⅰ/Ⅱ 等罗马数字实际ocr可能出现缺读）（如"进修学院研修生"），
#   所以只要求"进修学院"出现即可，"研修生"可选
# 新版宠物学园地图的 4 栋建筑（从高到低尝试，自动进最高已解锁学园）
ACADEMY_DESCS = (
    ('academy_4', '进修学院'),
    ('academy_3', '高级学园'),
    ('academy_2', '中级学园'),
    ('academy_1', '初级学园'),
)
# 从低到高顺序（跨学园补图鉴用：初级 1 年级 → 中级 → 高级 → 进修）
ACADEMY_DESCS_ASC = tuple(reversed(ACADEMY_DESCS))
# 新版学园底部详情栏时长正则：图标后直接跟 "45分钟" / "135分钟" / "1小时"（无"用时:"前缀）
_V2_DURATION_MIN_RE = re.compile(r'(\d{1,3})\s*分钟')
_V2_DURATION_HOUR_RE = re.compile(r'(\d+(?:\.\d+)?)\s*小时')

_STAGE_RE = re.compile(
    r'(初级学园|中级学园|高级学园)(?:\s*[\d一二三四五六七八九十]+\s*年级)?'
    r'|(进修学院)(?:\s*(?:研修生|大学者))?')
# **带年级后缀**的标题（如"中级学园1年级"）——只有选课面板标题长这样；
# 地图上的学校名（"中级学园"）、顶部状态栏（"初级学园✓"）都没有年级。
# 实测踩坑（2026-09-15 升中级后）：页面同时出现
#   y=50 "初级学园"（顶部状态栏，是已毕业的旧学园）
#   y=527 "中级学园"（地图）
#   y=1071 "中级学园1年级"（选课面板标题 ← 这才是当前学园）
# 取第一个匹配会命中"初级学园"，导致阶段判定错误（属性→选框映射会用错顺序）。
_STAGE_TITLE_RE = re.compile(
    r'(初级学园|中级学园|高级学园)\s*[\d一二三四五六七八九十]+\s*年级')
# **进修学院的面板标题**：旧版"进修学院 研修生I"，新版"进修学院 / 大学者 III"。
_INSTITUTE_TITLE_RE = re.compile(r'进修学院\s*(?:研修生|大学者)|大学者\s*[IⅠⅡⅢⅣⅤV0-9]+')

PROGRESS_FILE = SCHOOL_PROGRESS_FILE


class SchoolScenario(DeviceScenario):
    def __init__(self, dev=None):
        super().__init__(dev)
        self.attribute = self.cfg.school.attribute
        if self.attribute not in ATTRIBUTE_CHOICES:
            raise ValueError(
                f'config.yaml 中 school.attribute 配置无效: {self.attribute!r}，'
                f'可选: {"/".join(ATTRIBUTE_CHOICES)}'
            )
        # 课时档位：只区分"短课/长课"（按卡位选），不绑定具体分钟数——
        # 各学园时长不同（初级 10/30、高级 30/90…），实际时长选课后从面板读出
        self.duration = course_kind(self.cfg.school.duration)
        if not self.duration:
            raise ValueError(
                f'config.yaml 中 school.duration 配置无效: {self.cfg.school.duration!r}，'
                f'应为 {"/".join(DURATION_CHOICES)}（短课=卡1-3，长课=卡4-6）'
            )
        self.strategy = getattr(self.cfg.school, 'strategy', STRATEGY_REWARD) or STRATEGY_REWARD
        if self.strategy not in STRATEGY_CHOICES:
            self.strategy = STRATEGY_REWARD
        # 最近一次选课前识别到的学园阶段（resolve_course_box 里更新，供选卡参考）
        self._stage: str | None = None
        # 本次选课目标档位（select_course 里确定），
        # 供选课走哪条路径与结算回退用
        self._session_kind = self.duration
        # 详情面板实际读到的课时时长（read_course_duration）：各学园档位不同
        # （初级 10/30、高级 30/90…），结算以实际值为准，读不到才按档位回退估计
        self._detected_duration: str | None = None
        self.times_per_day = self.cfg.school.times_per_day
        # 毕业处理防循环标志：关闭毕业面板后重新进学校仍出现毕业标志时抛异常，
        # 走重试链而不是无限"毕业->回主页面->再进"空转；成功看到 school_start 时重置
        self._graduated_once = False
        log(f'学习科目: {self.attribute}，课时档位: {self.duration}'
            f'（{"卡1-3 短课" if self.duration == SHORT_COURSE else "卡4-6 长课"}），'
            f'每天学习次数: {self.times_per_day if self.times_per_day else "不限"}')

    # ---- 各阶段 ----

    def _in_v2_school_panel(self, source=None) -> bool:
        """是否已在新版宠物学园选课面板内（顶部有智力/力量/魅力三页签）。"""
        if source is None:
            source = self.dev.hierarchy()
        return bool(
            self.see('school_tab_智力', None, source)
            and self.see('school_tab_力量', None, source)
            and self.see('school_tab_魅力', None, source)
        )

    def _enter_academy_by_desc(self, desc: str, name: str, source=None) -> bool:
        """在宠物学园地图页点击指定学园建筑，成功进入选课面板返回 True。"""
        if source is None:
            source = self.dev.hierarchy()
        hit = self.dev.find_xpath(f'//*[@content-desc="{desc}"]', source)
        if not hit:
            return False
        log(f'宠物学园地图: 尝试进入「{name}」({desc})')
        self.click(hit[0], hit[1])
        time.sleep(1.5)
        after = self.dev.hierarchy()
        if self._in_v2_school_panel(after) or self.see('school_start', None, after):
            log(f'已进入「{name}」选课面板')
            self._stage = name
            set_current_school(name)
            return True
        return False

    def _enter_highest_academy(self, source=None) -> bool:
        """在宠物学园地图页按 进修学院→高级→中级→初级 顺序点进最高已解锁学园。"""
        if source is None:
            source = self.dev.hierarchy()
        for desc, name in ACADEMY_DESCS:
            if self._enter_academy_by_desc(desc, name, source):
                return True
            # 若仍停在学园地图说明该学园尚未解锁，继续试下一档
            source = self.dev.hierarchy()
        return False

    def _enter_first_pending_academy(self, source=None) -> bool:
        """跨学园补图鉴：在地图页按 初级→中级→高级→进修 跳过已完成学园，进入首个待补学园。"""
        done_academies = set(load_catalog_done().get('done_academies', []))
        if source is None:
            source = self.dev.hierarchy()
        for desc, name in ACADEMY_DESCS_ASC:
            if name in done_academies:
                continue
            if self._enter_academy_by_desc(desc, name, source):
                return True
            source = self.dev.hierarchy()
        return self._enter_highest_academy(source)

    def _return_to_school_map(self) -> bool:
        """从学园选课面板返回「宠物学园地图」（含 academy_1..4）。

        实测选课页点一次返回会退到「出门大地图」，需再点 study 进「宠物学园地图」。
        """
        for _ in range(5):
            src = self.dev.hierarchy()
            if self.see('school_map', None, src) and (
                self.dev.find_xpath('//*[@content-desc="academy_1"]', src)
                or self.dev.find_xpath('//*[@content-desc="academy_4"]', src)
            ):
                return True
            if self._in_v2_school_panel(src):
                self.go_back()
                time.sleep(1.2)
                continue
            school = self.see('school', None, src)
            if school:
                self.click(school[0], school[1])
                time.sleep(1.5)
                continue
            self.go_back()
            time.sleep(1.2)
        src = self.dev.hierarchy()
        return bool(self.see('school_map', None, src))

    def goto_school(self) -> str | None:
        """主页面 -> 出门 -> 宠物学园地图 -> 最高已解锁学园选课面板（兼容旧版直进面板）。

        出门后若正在上课/工作/冒险/被雇佣中（上次中途停止），等待结束并退出、回主页面，
        返回等完的是哪种（'school' / 'work' / 'adventure' / 'employed'）——此时不再继续进学校，
        由调用方/执行器重新判断限制条件后再决定下一步；
        学校面板出现毕业标志（"去找同学玩"，没有"去上课"）时，点"关闭"再点两次 back
        回主页面，返回 'graduated'，由 run() 重新进学校选择下一阶段课程；
        正常情况返回 None。
        """
        self.leave_home()
        finished = self.wait_busy_end()
        if finished:
            self.ensure_main_page()
            return finished
        try:
            clicked = False
            for attempt in range(1, NAV_TIMEOUT + 1):
                source = self.dev.hierarchy()
                if self._in_v2_school_panel(source) or self.see('school_start', None, source):
                    # 游戏疲劳提示：只**记录**（供调度层按账本分层判定），不据此拦停——
                    # 游戏在 8h/12h 的文案相同分不出层，第一层（8~12h）本就该允许继续学
                    if self._screen_has_fatigue():
                        mark_fatigue('school')
                        log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                            '是否停止由调度层按合计时长分层判定）')
                    self._graduated_once = False
                    return None
                if self.see('school_map', None, source):
                    entered = (
                        self._enter_first_pending_academy(source)
                        if getattr(self, 'strategy', STRATEGY_REWARD) == STRATEGY_CROSS_CATALOG
                        else self._enter_highest_academy(source)
                    )
                    if entered:
                        if self._screen_has_fatigue():
                            mark_fatigue('school')
                            log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                                '是否停止由调度层按合计时长分层判定）')
                        self._graduated_once = False
                        return None
                    log(f'宠物学园地图: 未能进入任何已解锁学园 ({attempt}/{NAV_TIMEOUT})')
                    time.sleep(CLICK_INTERVAL)
                    continue
                # 体力/清洁不足时提示条会顶掉 school_start（旧版弹窗）：同帧检测护理重试
                self.handle_low_stat_dialog(source)
                if self.see('school_graduated', None, source):
                    if self._graduated_once:
                        raise RuntimeError('毕业面板关闭后重新进学校仍出现毕业标志')
                    self._graduated_once = True
                    self._close_graduation()
                    return 'graduated'
                school = self.see('school', None, source)
                if school:
                    self.click(school[0], school[1])
                    clicked = True
                elif clicked:
                    # 学校气泡点完消失但面板标志没识别到：已进入面板，继续选课。
                    # 这里同样只记录疲劳提示，不拦停（见上面 school_start 处说明）
                    if self._screen_has_fatigue():
                        mark_fatigue('school')
                        log('检测到游戏疲劳提示"学习/打工太久"（已记录，'
                            '是否停止由调度层按合计时长分层判定）')
                    log('前往学校: school 已消失，进入选课')
                    return None
                else:
                    log(f'前往学校: 未找到 school，等待重试 ({attempt}/{NAV_TIMEOUT})')
                time.sleep(CLICK_INTERVAL)
            raise RuntimeError(f'前往学校: 重试 {NAV_TIMEOUT} 次仍未出现 school_start')
        except RuntimeError:
            # 正在打工/冒险等时点学校入口不会进入选课面板，导航必然超时；
            # 屏幕早已稳定，重新检测一次进行中状态再下结论
            finished = self._recheck_busy_after_nav('前往学校')
            if finished:
                return finished
            raise

    def _close_graduation(self) -> None:
        """毕业面板：点"关闭"按钮，再点两次 back 回主页面。"""
        log('检测到毕业标志（去找同学玩），点关闭并回主页面重新进学校')
        close = self.see('school_graduate_close')
        if not close:
            raise RuntimeError('毕业面板未找到"关闭"按钮')
        self.click(close[0], close[1])
        time.sleep(CLICK_INTERVAL)
        for _ in range(2):
            if not self.go_back():
                raise RuntimeError('毕业面板关闭后未找到 back 按钮')
            time.sleep(CLICK_INTERVAL)

    # 旧版轮播：卡 1-3 = 短课（力量/智力/魅力）、卡 4-6 = 长课。
    # 长课 = 从第一页再前滑这么多张（3 张短课之后就是长课区）。
    LONG_COURSE_DRAG_STEPS = 3

    @staticmethod
    def _v2_course_cards(source) -> list[tuple[int, int, int, int]]:
        """提取新版宠物学园课程网格 RecyclerView 中所有课程卡的 bounds，按从上到下、从左到右排序。"""
        if source is None:
            return []
        root = getattr(source, 'root', None)
        if root is None:
            return []
        best: list[tuple[int, int, int, int]] = []
        for node in root.iter():
            cls = node.get('class') or str(node.tag or '')
            if not cls.endswith('RecyclerView'):
                continue
            bm = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
            if not bm:
                continue
            rx1, ry1, rx2, ry2 = (int(bm.group(i)) for i in (1, 2, 3, 4))
            # 课程网格占中段大区域（排除底部奖励小列表 RecyclerView）
            if ry2 - ry1 < 400 or rx2 - rx1 < 600:
                continue
            # RecyclerView -> FrameLayout(容器) -> FrameLayout(各课程卡)
            cards: list[tuple[int, int, int, int]] = []
            for child in node:
                for card in child:
                    cm = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', card.get('bounds') or '')
                    if not cm:
                        continue
                    x1, y1, x2, y2 = (int(cm.group(i)) for i in (1, 2, 3, 4))
                    if x2 - x1 >= 120 and y2 - y1 >= 200:
                        cards.append((x1, y1, x2, y2))
            if len(cards) > len(best):
                best = cards
        best.sort(key=lambda b: (b[1] // 100, b[0]))
        return best

    def _read_v2_bottom_detail(self, screen=None, source=None) -> tuple[int | None, bool, str, int | None]:
        """读取新版选课面板底部详情栏：(时长分钟数, 是否已结课, 课程名, 奖励数值)。"""
        if screen is None:
            screen = self.screen()
        h, w = screen.shape[:2]
        bot = screen[int(h * 0.78):]
        rows = ocr_texts(bot)
        mins: int | None = None
        completed = False
        name = ''
        rewards: list[int] = []
        for t, x, y, _s in sorted(rows, key=lambda r: (r[2], r[1])):
            flat = t.replace(' ', '')
            if '已结课' in flat or '进阶学习' in flat:
                completed = True
            if mins is None:
                m = _V2_DURATION_MIN_RE.search(flat)
                if m:
                    v = int(m.group(1))
                    if self.DURATION_MIN <= v <= self.DURATION_MAX:
                        mins = v
                else:
                    mh = _V2_DURATION_HOUR_RE.search(flat)
                    if mh:
                        v = int(float(mh.group(1)) * 60)
                        if self.DURATION_MIN <= v <= self.DURATION_MAX:
                            mins = v
            if (not name and y < bot.shape[0] * 0.35
                    and any('\u4e00' <= ch <= '\u9fff' for ch in flat)
                    and not any(k in flat for k in ('已完成', '已结课', '课时', '分钟', '小时', '获得'))):
                name = flat
            # 奖励区在底部下半段左侧（排除消耗行的 "-N" 与右侧按钮）
            if y >= bot.shape[0] * 0.45 and x < w * 0.65:
                for rm in re.findall(r'[+＋](\d{1,4})', flat):
                    val = int(rm)
                    if val > 0:
                        rewards.append(val)
        if source is not None and not completed:
            if self.dev.find_xpath('//*[@content-desc="进阶学习"]', source):
                completed = True
        try:
            from src.pet_avatar import capture_pet_from_outdoor_screen
            cta_cy = None
            bot_y0 = int(h * 0.78)
            for t, _x, y, _s in rows:
                flat = t.replace(' ', '')
                if any(k in flat for k in ('去学习', '学习中', '进阶学习', '体力不足', '清洁不足')):
                    cta_cy = bot_y0 + y
                    break
            capture_pet_from_outdoor_screen(screen, cta_cy=cta_cy)
        except Exception:
            pass
        reward = max(rewards) if rewards else None
        return mins, completed, name, reward

    def _v2_card_is_locked(self, screen=None, source=None) -> bool:
        """判断当前选中的新版课程卡是否被锁定（例如需解锁隐藏职业）。"""
        if source is not None:
            for desc in ('去学习', '进阶学习', '学习中', '照顾一下', '去照顾一下'):
                if self.dev.find_xpath(f'//*[@content-desc="{desc}"]', source):
                    return False
        if screen is None:
            screen = self.screen()
        h = screen.shape[0]
        rows = ocr_texts(screen[int(h * 0.78):])
        joined = ''.join(t.replace(' ', '') for t, *_ in rows)
        if any(k in joined for k in ('去学习', '进阶学习', '学习中', '体力不足', '清洁不足', '照顾一下')):
            return False
        return any(k in joined for k in ('未解锁', '需解锁', '暂未解锁', '暂未开放', '解锁后'))

    def _open_v2_grade_dropdown(self, source=None) -> list[dict]:
        """点击黑板标题下拉按钮并解析年级/阶段列表；失败时点黑板中心重试一次。"""
        screen = self.screen()
        h, w = screen.shape[:2]
        if source is None:
            source = self.dev.hierarchy()
        tx, ty = _find_v2_grade_dropdown_trigger(source, w, h)
        for cx, cy in ((tx, ty), (w // 2, int(h * 0.155))):
            self.click(cx, cy)
            time.sleep(0.8)
            dd_src = self.dev.hierarchy()
            items = _parse_v2_grade_dropdown(dd_src, w, h)
            if items:
                return items
        return []

    def _close_v2_grade_dropdown(self) -> None:
        """若黑板下拉弹窗仍开着，点击下方遮罩空白处关闭。"""
        screen = self.screen()
        h, w = screen.shape[:2]
        src = self.dev.hierarchy()
        if _parse_v2_grade_dropdown(src, w, h):
            self.click(w // 2, int(h * 0.88))
            time.sleep(0.6)

    def _scan_v2_tab_for_uncompleted(
        self,
        tab_attr: str,
        academy_name: str,
        grade_idx: int,
    ) -> tuple[bool, bool]:
        """在当前年级切换到指定属性页签，扫描全部课程（含短课、长课与下滑行）找未结课。

        返回 (是否已选中未结课开课, 本页签是否成功扫描到课程)。
        短路优化：前排短课一旦出现未结课，切到更长时长前即停扫并直接选中，避免每节都扫完全页。
        """
        src = self.dev.hierarchy()
        tab_hit = self.see(f'school_tab_{tab_attr}', None, src)
        if not tab_hit:
            return False, False
        self.click(tab_hit[0], tab_hit[1])
        time.sleep(0.85)

        src = self.dev.hierarchy()
        cards = self._v2_course_cards(src)
        if not cards:
            scr = self.screen()
            mins, completed, name, rew = self._read_v2_bottom_detail(screen=scr, source=src)
            locked = self._v2_card_is_locked(screen=scr, source=src)
            if mins is None and not name:
                return False, False
            if not completed and not locked:
                self._commit_v2_catalog_selection(
                    academy_name, grade_idx, tab_attr,
                    {'idx': 0, 'mins': mins, 'completed': False, 'name': name, 'reward': rew},
                    SHORT_COURSE,
                )
                return True, True
            return False, True

        # 显式点第 0 张卡建立基线
        c0x1, c0y1, c0x2, c0y2 = cards[0]
        self.click((c0x1 + c0x2) // 2, (c0y1 + c0y2) // 2)
        time.sleep(0.5)
        cur_src = self.dev.hierarchy()
        cur_scr = self.screen()
        mins0, done0, name0, rew0 = self._read_v2_bottom_detail(screen=cur_scr, source=cur_src)
        locked0 = self._v2_card_is_locked(screen=cur_scr, source=cur_src)
        candidates: list[dict] = [{
            'idx': 0, 'mins': mins0, 'completed': done0, 'locked': locked0,
            'name': name0, 'reward': rew0, 'scrolled': False, 'bounds': cards[0],
        }]
        picked_key = (False, 0)
        scrolled = False
        seen_names = {name0} if name0 else set()

        # 卡 0 本身就是未结课短课：直接选它，无需继续点后面
        if not done0 and not locked0:
            self._commit_v2_catalog_selection(
                academy_name, grade_idx, tab_attr, candidates[0], SHORT_COURSE,
            )
            return True, True

        for idx in range(1, len(cards)):
            x1, y1, x2, y2 = cards[idx]
            self.click((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(0.5)
            picked_key = (False, idx)
            cur_src = self.dev.hierarchy()
            cur_scr = self.screen()
            m, d, n, r = self._read_v2_bottom_detail(screen=cur_scr, source=cur_src)
            lk = self._v2_card_is_locked(screen=cur_scr, source=cur_src)
            if n:
                seen_names.add(n)
            cand = {
                'idx': idx, 'mins': m, 'completed': d, 'locked': lk,
                'name': n, 'reward': r, 'scrolled': False, 'bounds': cards[idx],
            }
            candidates.append(cand)
            if not d and not lk:
                kind = (
                    LONG_COURSE
                    if (m is not None and mins0 is not None and m > mins0)
                    else SHORT_COURSE
                )
                self._commit_v2_catalog_selection(academy_name, grade_idx, tab_attr, cand, kind)
                return True, True

        # 首屏 6 张全结课/锁定，若满 6 张再下滑一屏查第 3 行（如紫边职业专属课）
        if len(cards) >= 6:
            gx1 = min(b[0] for b in cards)
            gy1 = min(b[1] for b in cards)
            gx2 = max(b[2] for b in cards)
            gy2 = max(b[3] for b in cards)
            gcx = (gx1 + gx2) // 2
            before_scr = self.screen()
            before_mid = tuple(t for t, _, _, _ in ocr_texts(before_scr[gy1:gy2]))
            self.dev.drag(gcx, gy2 - 80, gcx, gy1 + 80, 0.5)
            time.sleep(0.65)
            after_scr = self.screen()
            after_mid = tuple(t for t, _, _, _ in ocr_texts(after_scr[gy1:gy2]))
            if after_mid != before_mid:
                scrolled = True
                cards_after = self._v2_course_cards(self.dev.hierarchy())
                if cards_after:
                    max_row = max(b[1] // 100 for b in cards_after)
                    bottom_cards = [b for b in cards_after if b[1] // 100 == max_row]
                    for offset, b in enumerate(bottom_cards):
                        x1, y1, x2, y2 = b
                        self.click((x1 + x2) // 2, (y1 + y2) // 2)
                        time.sleep(0.5)
                        extra_idx = len(cards) + offset
                        picked_key = (True, extra_idx)
                        cur_src = self.dev.hierarchy()
                        cur_scr = self.screen()
                        m, d, n, r = self._read_v2_bottom_detail(screen=cur_scr, source=cur_src)
                        lk = self._v2_card_is_locked(screen=cur_scr, source=cur_src)
                        if n and n in seen_names:
                            continue
                        if n:
                            seen_names.add(n)
                        cand = {
                            'idx': extra_idx, 'mins': m, 'completed': d, 'locked': lk,
                            'name': n, 'reward': r, 'scrolled': True, 'bounds': b,
                        }
                        candidates.append(cand)

        best = choose_best_v2_catalog_course(candidates)
        if not best:
            return False, True

        target_key = (bool(best.get('scrolled')), best['idx'])
        if scrolled and not best.get('scrolled'):
            gx1 = min(b[0] for b in cards)
            gy1 = min(b[1] for b in cards)
            gx2 = max(b[2] for b in cards)
            gy2 = max(b[3] for b in cards)
            gcx = (gx1 + gx2) // 2
            self.dev.drag(gcx, gy1 + 80, gcx, gy2 - 80, 0.5)
            time.sleep(0.65)
            x1, y1, x2, y2 = best['bounds']
            self.click((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(0.5)
        elif picked_key != target_key:
            x1, y1, x2, y2 = best['bounds']
            self.click((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(0.5)

        timed_mins = [c['mins'] for c in candidates if c.get('mins') is not None]
        kind = (
            LONG_COURSE
            if (timed_mins and best.get('mins') is not None and best['mins'] > min(timed_mins))
            else SHORT_COURSE
        )
        self._commit_v2_catalog_selection(academy_name, grade_idx, tab_attr, best, kind)
        return True, True

    def _commit_v2_catalog_selection(
        self,
        academy_name: str,
        grade_idx: int,
        tab_attr: str,
        best: dict,
        kind: str,
    ) -> None:
        """落地跨学园补图鉴的选中课程状态与体力/清洁校验。"""
        self._stage = academy_name
        self._session_kind = kind
        if best.get('mins'):
            self._detected_duration = f"{best['mins']}分钟"
        best_label = best.get('name') or f"卡{best.get('idx', 0) + 1}"
        rew_tag = f"，奖励+{best['reward']}" if best.get('reward') else ''
        log(f"跨学园补图鉴选课: [{academy_name} 第{grade_idx + 1}阶 · {tab_attr}] "
            f"{best_label}，档位 {kind}，实际时长 {self._effective_duration()}{rew_tag}")
        set_current_school(academy_name)
        set_current_school_duration(self._effective_duration())
        if best.get('name'):
            set_current_school_course(best['name'], tab_attr, kind, False)
        self.handle_low_stat_dialog()

    def _scan_v2_grade_all_tabs(self, academy_name: str, grade_idx: int) -> tuple[bool, bool]:
        """扫描当前年级的全部属性页签（智/力/魅），返回 (是否选中未结课, 是否三页签均完整扫描)。"""
        scanned_tabs = 0
        for tab_attr in V2_TAB_ORDER:
            picked, ok = self._scan_v2_tab_for_uncompleted(tab_attr, academy_name, grade_idx)
            if picked:
                return True, True
            if ok:
                scanned_tabs += 1
        return False, scanned_tabs == len(V2_TAB_ORDER)

    def _select_course_v2_cross_catalog(self, source=None) -> None:
        """跨学园补图鉴：从初级 1 年级起按 低→高 逐学园/逐年级/逐属性补齐未结课证书。

        全部已解锁学园的未结课均补完后，自动切回最高已解锁学园按「收益优先」上课。
        """
        done_state = load_catalog_done()
        done_academies = set(done_state.get('done_academies', []))
        done_grades: dict[str, set[int]] = {
            k: set(v) for k, v in (done_state.get('done_grades') or {}).items()
        }

        if not self._stage:
            screen = self.screen()
            stage = self._detect_stage(ocr_texts(screen[: screen.shape[0] // 2]))
            if stage:
                self._stage = stage

        pending_academies = [
            (desc, name) for desc, name in ACADEMY_DESCS_ASC if name not in done_academies
        ]
        log(f'跨学园补图鉴: 待查学园 {[name for _, name in pending_academies]}'
            + (f'（已完成跳过: {sorted(done_academies)}）' if done_academies else ''))

        for idx_ac, (desc, academy_name) in enumerate(pending_academies):
            if self._stage != academy_name:
                if not self._return_to_school_map():
                    log('跨学园补图鉴: 未能返回宠物学园地图，按当前学园兜底选课')
                    self._select_course_v2(source=self.dev.hierarchy(), override_strategy=STRATEGY_REWARD)
                    return
                if not self._enter_academy_by_desc(desc, academy_name):
                    log(f'跨学园补图鉴: 「{academy_name}」尚未解锁，结束向高学园扫描')
                    break

            dd_items = self._open_v2_grade_dropdown()
            if not dd_items:
                # 兼容点不开下拉框的情况：至少扫描当前年级
                picked, _all_ok = self._scan_v2_grade_all_tabs(academy_name, 0)
                if picked:
                    return
                continue

            unlocked = [it for it in dd_items if not it['locked']]
            has_locked = any(it['locked'] for it in dd_items)
            done_set = done_grades.setdefault(academy_name, set())
            dd_open = True

            for it in unlocked:
                g_idx = it['idx']
                if g_idx in done_set:
                    continue
                if not dd_open:
                    reopened = self._open_v2_grade_dropdown()
                    target = next((x for x in reopened if x['idx'] == g_idx and not x['locked']), None)
                    if not target:
                        break
                    it = target
                cx, cy = it['center']
                log(f'跨学园补图鉴: 切换到「{academy_name}」第 {g_idx + 1} 阶')
                self.click(cx, cy)
                time.sleep(1.1)
                dd_open = False

                picked, all_ok = self._scan_v2_grade_all_tabs(academy_name, g_idx)
                if picked:
                    return
                if all_ok:
                    done_set.add(g_idx)
                    mark_catalog_grade_done(academy_name, g_idx)
                    log(f'跨学园补图鉴: 「{academy_name}」第 {g_idx + 1} 阶全部可学课程已结课，记入缓存')

            if dd_open:
                self._close_v2_grade_dropdown()

            if unlocked and all(it['idx'] in done_set for it in unlocked) and not has_locked:
                done_academies.add(academy_name)
                mark_catalog_academy_done(academy_name)
                log(f'跨学园补图鉴: 「{academy_name}」全部年级均已结课，后续跳过该学园')

        # 全部已解锁学园的未结课均已补完：切回最高已解锁学园按「收益优先」继续挂机
        log('跨学园补图鉴: 全部已解锁学园的未结课均已补完，自动切回最高学园按「收益优先」上课')
        if self._return_to_school_map():
            self._enter_highest_academy()
        self._select_course_v2(source=self.dev.hierarchy(), override_strategy=STRATEGY_REWARD)

    def _select_course_v2(self, source=None, override_strategy: str | None = None) -> None:
        """新版宠物学园选课：切属性页签（智力/力量/魅力）→ 扫网格卡片（长课含下滑第 7 张隐藏职业课）按策略挑课。"""
        strategy = override_strategy or getattr(self, 'strategy', STRATEGY_REWARD) or STRATEGY_REWARD
        if strategy == STRATEGY_CROSS_CATALOG:
            self._select_course_v2_cross_catalog(source)
            return
        screen = self.screen()
        stage = self._detect_stage(ocr_texts(screen[: screen.shape[0] // 2]))
        if stage:
            self._stage = stage
            set_current_school(stage)
        tab_attr = self.attribute
        self._session_kind = self.duration
        tab_hit = self.see(f'school_tab_{tab_attr}', None, source)
        if not tab_hit:
            raise RuntimeError(f'新版宠物学园未找到「{tab_attr}」属性页签')
        log(f'新版宠物学园({self._stage or "未知"}): 切换到「{tab_attr}」页签（策略: {strategy}）')
        self.click(tab_hit[0], tab_hit[1])
        time.sleep(1.0)

        source = self.dev.hierarchy()
        cards = self._v2_course_cards(source)
        if not cards:
            # 只有 1 张或结构读不到时直接用默认已选中的第一张
            mins, completed, name, _rew = self._read_v2_bottom_detail(source=source)
            if mins:
                self._detected_duration = f'{mins}分钟'
            log(f'选课（默认首卡）: {name or tab_attr}，时长 {self._effective_duration()}'
                + ('（已结课重修）' if completed else ''))
            set_current_school_duration(self._effective_duration())
            if name:
                set_current_school_course(name, tab_attr, self.duration, completed)
            self.handle_low_stat_dialog(source)
            return

        # 切页签后游戏可能记忆上次选中的卡（不一定是第 0 张），显式点第 0 张确保基线准确
        c0x1, c0y1, c0x2, c0y2 = cards[0]
        self.click((c0x1 + c0x2) // 2, (c0y1 + c0y2) // 2)
        time.sleep(0.55)
        cur_src = self.dev.hierarchy()
        mins0, done0, name0, rew0 = self._read_v2_bottom_detail(source=cur_src)
        candidates: list[dict] = [{
            'idx': 0, 'mins': mins0, 'completed': done0, 'name': name0,
            'reward': rew0, 'scrolled': False, 'bounds': cards[0],
        }]
        picked_key = (False, 0)
        scrolled = False

        if self.duration == SHORT_COURSE:
            # 短课排在网格前段（各学园 1~3 门），扫同档短课，遇到更长时长立刻停止
            for idx in range(1, len(cards)):
                x1, y1, x2, y2 = cards[idx]
                self.click((x1 + x2) // 2, (y1 + y2) // 2)
                time.sleep(0.55)
                picked_key = (False, idx)
                cur_src = self.dev.hierarchy()
                m, d, n, r = self._read_v2_bottom_detail(source=cur_src)
                if m is not None and mins0 is not None and m > mins0:
                    break
                candidates.append({
                    'idx': idx, 'mins': m, 'completed': d, 'name': n,
                    'reward': r, 'scrolled': False, 'bounds': cards[idx],
                })
        else:
            # 长课：扫完首屏其余卡（含中级第 6 张隐藏职业专属课）
            seen_names = {name0} if name0 else set()
            for idx in range(1, len(cards)):
                x1, y1, x2, y2 = cards[idx]
                self.click((x1 + x2) // 2, (y1 + y2) // 2)
                time.sleep(0.55)
                picked_key = (False, idx)
                cur_src = self.dev.hierarchy()
                m, d, n, r = self._read_v2_bottom_detail(source=cur_src)
                if n:
                    seen_names.add(n)
                candidates.append({
                    'idx': idx, 'mins': m, 'completed': d, 'name': n,
                    'reward': r, 'scrolled': False, 'bounds': cards[idx],
                })

            # 若首屏已满 6 张（如高级学园 3短+3长+第7张紫边职业专属课），顺手下滑一屏看有无第 3 行
            if len(cards) >= 6:
                gx1 = min(b[0] for b in cards)
                gy1 = min(b[1] for b in cards)
                gx2 = max(b[2] for b in cards)
                gy2 = max(b[3] for b in cards)
                gcx = (gx1 + gx2) // 2
                before_scr = self.screen()
                before_mid = tuple(t for t, _, _, _ in ocr_texts(before_scr[gy1:gy2]))
                self.dev.drag(gcx, gy2 - 80, gcx, gy1 + 80, 0.5)
                time.sleep(0.65)
                after_scr = self.screen()
                after_mid = tuple(t for t, _, _, _ in ocr_texts(after_scr[gy1:gy2]))
                if after_mid != before_mid:
                    scrolled = True
                    cards_after = self._v2_course_cards(self.dev.hierarchy())
                    if cards_after:
                        max_row = max(b[1] // 100 for b in cards_after)
                        bottom_cards = [b for b in cards_after if b[1] // 100 == max_row]
                        for offset, b in enumerate(bottom_cards):
                            x1, y1, x2, y2 = b
                            self.click((x1 + x2) // 2, (y1 + y2) // 2)
                            time.sleep(0.55)
                            extra_idx = len(cards) + offset
                            picked_key = (True, extra_idx)
                            cur_src = self.dev.hierarchy()
                            m, d, n, r = self._read_v2_bottom_detail(source=cur_src)
                            if n and n in seen_names:
                                continue
                            if n:
                                seen_names.add(n)
                            candidates.append({
                                'idx': extra_idx, 'mins': m, 'completed': d, 'name': n,
                                'reward': r, 'scrolled': True, 'bounds': b,
                            })

        best = choose_best_v2_course(candidates, self.duration, strategy) or candidates[0]
        target_key = (bool(best['scrolled']), best['idx'])

        if scrolled and not best['scrolled']:
            gx1 = min(b[0] for b in cards)
            gy1 = min(b[1] for b in cards)
            gx2 = max(b[2] for b in cards)
            gy2 = max(b[3] for b in cards)
            gcx = (gx1 + gx2) // 2
            self.dev.drag(gcx, gy1 + 80, gcx, gy2 - 80, 0.5)
            time.sleep(0.65)
            x1, y1, x2, y2 = best['bounds']
            self.click((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(0.55)
        elif picked_key != target_key:
            x1, y1, x2, y2 = best['bounds']
            self.click((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(0.55)

        if best['mins']:
            self._detected_duration = f"{best['mins']}分钟"
        best_label = best['name'] or f"卡{best['idx'] + 1}"
        rew_tag = f"，奖励+{best['reward']}" if best.get('reward') else ''
        log(f"选课完成: [{tab_attr}] {best_label}，"
            f"档位 {self.duration}，实际时长 {self._effective_duration()}{rew_tag}"
            + ('（已结课重修）' if best['completed'] else ''))
        set_current_school_duration(self._effective_duration())
        if best['name']:
            set_current_school_course(best['name'], tab_attr, self.duration, bool(best['completed']))
        # 选定具体课程后再检体力/清洁不足（不同档位消耗不同）
        self.handle_low_stat_dialog()

    def select_course(self) -> None:
        """选课：新版宠物学园走属性页签 + 课程网格（_select_course_v2）；旧版保留 6 卡轮播逻辑。"""
        source = self.dev.hierarchy()
        if self._in_v2_school_panel(source):
            self._select_course_v2(source)
            return
        box = self.resolve_course_box()
        kind = self.duration
        self._session_kind = kind
        if not box:
            raise RuntimeError(f'未解析到课程选择框（{self.attribute}），本轮放弃')
        for attempt in (1, 2):
            self.reset_select_boxes(drags=3)
            if kind == LONG_COURSE:
                # 前滑 3 张越过短课区，落到长课区（卡 4-6 与卡 1-3 同序，故选框位置不变）
                for _ in range(self.LONG_COURSE_DRAG_STEPS):
                    self._drag_card_step()
                time.sleep(CLICK_INTERVAL)
            log(f'选择课程: {self.attribute} {kind} ({box})')
            hit = self.see(box)
            if not hit:
                log(f'未定位到课程选择框: {box}')
                continue
            time.sleep(CLICK_INTERVAL)
            self.click(hit[0], hit[1])
            if self.verify_course_selected():
                set_current_school_duration(self._effective_duration())
                return
            log('选课核对未通过，归位重试' if attempt == 1 else '选课核对仍未通过')
        raise RuntimeError(
            f'选课核对未通过（{kind} {self.attribute}，阶段 {self._stage!r}），本轮放弃')

    def _effective_duration(self) -> str:
        """本次结算用的课时时长文案：优先详情面板实际读到的值（各学园时长不同：
        初级 10/30、高级 30/90…），读不到才回退一个保守估计（按档位取常识值）。

        注意：结算调用方（record_study_finish）支持任意 "N分钟"，所以这里只需
        给文案；确实读不到时用 10/30 分钟兜底（下一节课就会被真实值纠正）。
        """
        d = self._detected_duration
        if d:
            return d
        fallback = '10分钟' if self._session_kind == SHORT_COURSE else '30分钟'
        log(f'详情面板未读到实际时长，按 {self._session_kind} 回退估计 {fallback} 结算')
        return fallback
    def _drag_card_step(self) -> None:
        """慢速小步前滑约 1 张卡（332px；慢拖惯性小、步进稳定，实测 1 步 1 张）。"""
        self.dev.drag(920, 1336, 588, 1336, 0.8)

    # 详情面板的"用时:XX分钟"标签。**要求标签后紧跟冒号**再是数字——
    # 早期用 (?:用时|时长|时间)\D{0,4}(\d+) 放宽匹配，会把同屏别的行（如
    # "上课时间 10:00"）也吃进来，故收紧为必须带冒号。
    DURATION_RE = re.compile(r'(?:用时|时长)[：:]\s*(\d+)\s*分钟')
    # 「用时:1小时」形式（中级学园实测有此档，=60 分钟）
    DURATION_HOUR_RE = re.compile(r'(?:用时|时长)[：:]\s*(\d+(?:\.\d+)?)\s*小时')
    # 课时时长的**合理性区间**（分钟）：只用于挡 OCR 明显读错的值（如把 10 读成
    # 1000），**不是档位白名单**——各学园档位不同且会变：初级 10/30、中级 20/60（实测
    # 2026-09-15：中级课程卡片显示"用时:20分钟"/"用时:1小时"）、高级疑似 30/90。
    # 所以只要落在 5~180 分钟内就接受，不再枚举具体档位。
    DURATION_MIN, DURATION_MAX = 5, 180

    def read_course_duration(self, results=None) -> str | None:
        """从课程详情面板读**实际课时时长**，返回 "N分钟"；读不到返回 None。

        各学园的课时档位不同且会变（初级 10/30、中级 20/60、高级疑似 30/90…），
        所以不预设档位表，直接读面板上的「用时:XX分钟」/「用时:X小时」标签。
        **只认这个标签**——曾用"学分反推"兜底，但学分与档位并非线性、各学院也不同，
        外推完全不准确，故已移除。读不到/超出合理区间时返回 None，由调用方按档位回退。

        每次命中都记日志（含原文），便于事后核对是否符合该学园的实际档位。
        """
        if results is None:
            results = ocr_texts(self.screen())
        for t, *_ in results:
            flat = t.replace(' ', '')
            mins = None
            m = self.DURATION_RE.search(flat)
            if m:
                mins = int(m.group(1))
            else:
                # 「用时:1小时」——中级学园实测有此档（=60分钟）
                m = self.DURATION_HOUR_RE.search(flat)
                if m:
                    mins = int(float(m.group(1)) * 60)
            if mins is None:
                continue
            if not (self.DURATION_MIN <= mins <= self.DURATION_MAX):
                log(f'课时时长读取: 忽略明显异常值 {mins}分钟（原文 {t[:40]!r}），'
                    '改用档位估计')
                continue
            log(f'课时时长读取: {mins}分钟（原文 {t[:40]!r}）')
            return f'{mins}分钟'
        return None

    def verify_course_selected(self) -> bool:
        """核对详情面板与所选课程一致：奖励属性一致 + 数值存在即可。

        注意：学园**年级会抬升奖励数值**（实测 1年级 10分钟课 = 智力+2，
        升到 2年级后同一张课 = 智力+4）——不能按固定数字比对，否则年级一变
        就误报"与预期奖励不符"，把主任务告警退出（2026-09-13 凌晨踩坑）。
        学分不做校验（曾按"学分+10=10分钟课/+25=30分钟课"软核对，但各学园档位
        不同、且 OCR 会把"+25"读成"③"之类的错值，只会误判失败）；
        实际时长改由 read_course_duration 读详情面板的「用时:XX分钟」。
        OCR 会把"+5点"读成"+50"等，所以只取首位数字；偶尔拆行，按相邻行合并后再匹配。
        """
        time.sleep(0.5)
        results = ocr_texts(self.screen())
        for t, x, y, _ in results:
            if '奖励' not in t or not (1400 < y < 2200):
                continue
            band = ''.join(tt.replace(' ', '') for tt, xx, yy, _ in results
                           if abs(yy - y) <= 70)
            m = re.search(r'奖励(力量|智力|魅力)[+＋]?(\d)', band)
            ok = bool(m) and m.group(1) == self.attribute
            if ok:
                # 只核对"奖励属性是否与所选科目一致"；实际时长从面板读（见上）
                actual = self.read_course_duration(results)
                if actual:
                    self._detected_duration = actual
                    log(f'选课核对通过: {self.attribute} {self._session_kind}，'
                        f'面板实际时长 {actual}')
                else:
                    log(f'选课核对通过: {self.attribute} {self._session_kind}'
                        f'（面板未读到实际时长，将按档位回退估计）')
                return True
            log(f'选课核对: 详情显示 {band[:60]!r}，奖励属性不符')
            return False
        log('选课核对: 详情面板未找到"奖励"行')
        return False


    def resolve_course_box(self) -> str:
        """OCR 上半屏识别学园阶段，返回该点哪个课程选择框。

        初级/中级学园课程顺序固定 力量/智力/魅力 -> 第一/二/三框；
        高级学园固定 魅力/力量/智力；进修学院固定 力量/魅力/智力。
        识别不到阶段回退默认顺序（初级/中级的 力量/智力/魅力）。
        """
        screen = self.screen()
        results = ocr_texts(screen[: screen.shape[0] // 2])
        stage = self._detect_stage(results)
        self._stage = stage
        if stage:
            # 学习开始时把当前学园持久化到 school_progress.json（不一致才更新；
            # 结算时长以"课时时长"（duration 字段）为准，学园仅作旧会话兜底）
            set_current_school(stage)
        if stage == '进修学院':
            box = INSTITUTE_ATTRIBUTE_COURSES[self.attribute]
            log(f'学园阶段: {stage}，课程顺序 力量/魅力/智力，{self.attribute} -> {box}')
            return box
        if stage in ADVANCED_STAGES:
            box = ADVANCED_ATTRIBUTE_COURSES[self.attribute]
            log(f'学园阶段: {stage}，课程顺序 魅力/力量/智力，{self.attribute} -> {box}')
            return box
        box = ATTRIBUTE_COURSES[self.attribute]
        log(f'学园阶段: {stage or "未识别"}，课程顺序 力量/智力/魅力，{self.attribute} -> {box}')
        return box

    @staticmethod
    def _detect_stage(results: list[tuple[str, int, int, float]]) -> str | None:
        """从上半屏 OCR 结果里识别学园阶段，返回匹配到的阶段名或 None。

        **只认"选课面板标题"**，因为页面上同时出现的其它同名文本都是陷阱：
        - 顶部状态栏的"高级学园✓"= 已毕业的旧学园（不是当前在读的）；
        - 地图上的建筑名"进修学院"（没有"研修生"后缀）；
        - 地图/气泡上的"宠物学园"等无关文本。

        判据按可靠度排序：
        ① 带年级的标题（"中级学园1年级"）——只有面板标题长这样；
        ② 带"研修生"的进修学院标题（"进修学院研修生I"）；
        ③ 实在都没有才退回宽松匹配，此时**取 OCR 结果里 y 最大的那个**
           （面板标题总在页面下方，状态栏在最上方）——不能取第一个命中，
           2026-10-17 就是这么把进修学院误判成高级学园、点错课导致告警退出的。
        """
        texts = [t.replace(' ', '') for t, *_ in results]
        # ① 先找带年级的面板标题（唯一能确定"当前正在读哪个学园"的判据）
        for text in texts:
            m = _STAGE_TITLE_RE.search(text)
            if m:
                return m.group(1)
        # ② 进修学院的面板标题必定带"研修生"（地图建筑名没有）
        for text in texts:
            if _INSTITUTE_TITLE_RE.search(text):
                return '进修学院'
        # ③ 宽松兜底：优先取位置最靠下的命中（状态栏在最上方，面板标题在下方）
        hits = []
        for text, _x, y, _s in results:
            m = _STAGE_RE.search(text.replace(' ', ''))
            if m:
                hits.append((y, m.group(1) or m.group(2)))
        if hits:
            return max(hits)[1]
        m = _STAGE_RE.search(''.join(texts))
        return (m.group(1) or m.group(2)) if m else None

    def wait_class_end(self) -> bool:
        """等待下课并点击 quit。返回 True 表示还能继续学。"""
        self.wait_end('school_in', 'school_end', encourage=True)
        again = self.see('school_start')
        if again:
            log('还可以继续学习')
            return True
        log('没有 school_start 了，返回主页面')
        return False

    def attend_class(self) -> bool:
        """选课 -> 开始学习 -> 等待下课 -> quit。返回 True 表示还能继续学。"""
        self.select_course()
        self.click_until_gone_or_see('school_start', 'school_in', '开始学习')
        log('已进入课堂，等待下课...')
        if self.defer_wait:
            # 延时收尾：进行中登记 pending（到点由调度器 finish_pending 收尾）或
            # 已结束原地收尾，然后回主页面；计数统一走 on_finish（count_cross），
            # 本地 learned 不再自增，防止重复计数
            deferred = self.defer_busy_end(
                'school_in', 'school_end',
                lambda: count_cross('school'), '上课', encourage=True)
            if deferred:
                # 课上起来了：趁还停在新版进行中卡片页顺手用 1 个道具（旧版会自动回主页再出门）
                on_v2 = bool(self.see('prop_v2_help'))
                self.apply_session_items('study', on_active_sheet=on_v2)
            self.ensure_main_page()
            return False
        return self.wait_class_end()

    def run(self, max_times: int | None = None, max_rounds: int = 0) -> bool:
        """max_times: 当天学习次数上限，0 表示不限；None 表示用配置值。
        max_rounds: 最多跑多少轮后返回，0 为不限。
        一轮 = 回主页面进学校上一节课，课后返回主页面（供执行器逐节判断金币）。
        返回本次调用是否完成了至少一次学习。
        """
        if max_times is None:
            max_times = self.times_per_day
        today, learned, history = load_progress(PROGRESS_FILE)
        log_history(history, today)
        start_learned = learned
        if max_times and learned >= max_times:
            log(f'今天已学满 {max_times} 次，无需再学')
            return False
        round_no = 0
        while True:
            round_no += 1
            log(f'===== 第 {round_no} 轮 =====')
            self.ensure_main_page()
            finished = self.goto_school()
            if finished:
                if finished == 'graduated':
                    # 毕业面板已关闭并回主页面：不计数也不算一轮（毕业不是上课），
                    # 立即重新进学校选下一阶段课程，不等下一轮调度（否则要等
                    # success_interval 才重试）；防循环由 goto_school 的
                    # _graduated_once 保证（连续毕业抛异常走重试链）
                    log('毕业处理完成，重新进学校')
                    continue
                if self.pending is not None:
                    # 延时收尾模式：出门检测到的进行中活动已登记 pending，计数由
                    # finish_pending 收尾时统一进行（on_finish），本地不再计数，
                    # 本轮直接结束
                    return True
                if finished == 'school':
                    # 出门时等完了一节上次未结束的课，计入当天次数 + 学习时长
                    learned += 1
                    save_progress(PROGRESS_FILE, today, learned, history)
                    record_study_finish()
                    log(f'已完成第 {learned} 次学习' + (f' / 目标 {max_times} 次' if max_times else ''))
                    if max_times and learned >= max_times:
                        log('达到当天学习次数，结束')
                        return True
                elif finished != 'employed':
                    # 出门时等完的是别的活动（打工/冒险），计入对应次数
                    # （被雇佣在召回点 quit 时已计数）
                    count_cross(finished)
                # 等完了一次活动，计数已变化，本轮结束，
                # 回主页面交由执行器重新判断限制条件
                if max_rounds and round_no >= max_rounds:
                    return True
                log('本轮结束，回主页面重新开始')
                continue
            cont = self.attend_class()
            if self.defer_wait:
                # 延时收尾模式：计数在 pending 收尾时统一进行，本轮直接结束
                return True
            learned += 1
            save_progress(PROGRESS_FILE, today, learned, history)
            record_study_finish()
            log(f'已完成第 {learned} 次学习' + (f' / 目标 {max_times} 次' if max_times else ''))
            if max_times and learned >= max_times:
                log('达到当天学习次数，结束')
                return learned > start_learned
            if not cont:
                log('本次没有更多课程了')
            if max_rounds and round_no >= max_rounds:
                log(f'已跑完 {max_rounds} 轮，返回')
                return learned > start_learned
            log('本轮结束，回主页面重新开始')


if __name__ == '__main__':
    import argparse

    ap = argparse.ArgumentParser(description='学校上课场景')
    ap.add_argument('--times', type=int, default=None,
                    help='当天学习次数上限，0 为不限；不指定则读 config.yaml 的 school.times_per_day')
    args = ap.parse_args()

    try:
        SchoolScenario().run(max_times=args.times)
    except KeyboardInterrupt:
        log('手动停止')
