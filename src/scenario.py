"""场景基类：设备连接、截图、u2/OCR 定位点击、通用导航。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Callable

from . import items
from .ad_bonus import claim_ad_bonus
from .config import find_adb, load_config
from .locators import LOCATORS, ocr_screen
from .locators import see as locate
from .locators import see_all as locate_all
from .ocr import (ocr_fullscreen, ocr_texts, parse_activity_remaining,
                  parse_employed_ratio, parse_employed_remaining)
from .progress import (
    HIRE_FRIEND_PROGRESS_FILE,
    count_cross,
    increment_progress,
    log,
)
from .u2dev import U2Device


# ---- 账号受限 / 疑似外挂提示检测 ----
_RESTRICTION_RECOVER_RE = re.compile(
    r'(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?\s*'
    r'(\d{1,2})\s*[:：]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?'
)


class AccountRestricted(RuntimeError):
    """检测到 QQ 宠物「疑似存在外挂行为 / 暂时无法使用宠物」账号受限弹窗。

    一旦触发，调度器必须立刻告警并停机（绝不重试、绝不重启设备），避免继续请求加重风控。
    """

    def __init__(self, raw_text: str, recover_at: str = ''):
        self.raw_text = raw_text.strip()
        self.recover_at = recover_at.strip()
        msg = f'检测到账号受限提示: {self.raw_text}'
        if self.recover_at and self.recover_at not in self.raw_text:
            msg += f'（预计恢复时间: {self.recover_at}）'
        super().__init__(msg)


def _extract_restriction_recover_at(text: str) -> str:
    m = _RESTRICTION_RECOVER_RE.search(text)
    if not m:
        return ''
    y, mo, d, hh, mm, ss = m.groups()
    if ss is not None:
        return f'{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(hh):02d}:{int(mm):02d}:{int(ss):02d}'
    return f'{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(hh):02d}:{int(mm):02d}'


def detect_account_restriction(texts=None, source=None, xml: str | None = None) -> tuple[str, str] | None:
    """从控件树（PageSource / XML）或 OCR 文本中检测账号受限/外挂提示弹窗。

    命中返回 `(excerpt, recover_at)`，未命中返回 None。
    """
    pieces: list[str] = []
    if source is not None and getattr(source, 'root', None) is not None:
        try:
            for node in source.root.iter():
                for attr in ('text', 'content-desc'):
                    val = (node.get(attr) or '').strip()
                    if val:
                        pieces.append(val)
        except Exception:  # noqa: BLE001
            pass
    if xml:
        for attr in ('text', 'content-desc'):
            for m in re.finditer(rf'{attr}="([^"]+)"', xml):
                val = m.group(1).strip()
                if val:
                    pieces.append(val)
    if texts:
        for t in texts:
            val = str(t).strip()
            if val:
                pieces.append(val)
    if not pieces:
        return None

    joined_space = ' '.join(pieces)
    compact = re.sub(r'\s+', '', joined_space)
    matched = (
        '外挂行为' in compact
        or '疑似存在外挂' in compact
        or '使用外挂' in compact
        or '暂时无法使用宠物' in compact
        or ('账号' in compact and '异常' in compact
            and any(k in compact for k in ('暂时无法使用', '限制使用', '自动恢复')))
    )
    if not matched:
        return None

    recover_at = _extract_restriction_recover_at(joined_space)
    # 挑出包含提示主体的原文片段，避免把整页无关控件文本都塞进告警通知
    relevant = [p for p in pieces if any(
        k in re.sub(r'\s+', '', p)
        for k in ('外挂', '暂时无法使用', '自动恢复', '限制使用', '异常')
    )]
    excerpt = ' '.join(dict.fromkeys(relevant)) if relevant else joined_space[:160]
    return excerpt[:200], recover_at


# ---- 冒险实时记录（仪表盘的"今日实时"数据源） ----
def record_adventure_live(texts) -> None:
    """把一次冒险结算记入 runs/adventure_live.jsonl。

    金币数 = 结算页"主人"之后、"分享"之前的纯数字（无数字 = 0，没中奖）；
    sig 优先取故事里的日期时间（每条结算唯一），与文件最后一条相同则跳过（去重）。
    记录失败仅忽略，绝不影响调度主流程。
    """
    try:
        toks = [str(t).strip() for t in texts]
        if '分享' not in toks:
            return
        i = toks.index('分享')
        start = 0
        for j, t in enumerate(toks[:i]):
            if t.startswith('主人'):
                start = j + 1
        nums = [int(t) for t in toks[start:i] if re.fullmatch(r'\d{1,4}', t)]
        coins = nums[-1] if nums else 0
        dt = next((t for t in toks
                   if re.search(r'\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}', t)), '')
        sig = dt or hashlib.md5('\n'.join(toks).encode('utf-8')).hexdigest()[:12]
        path = os.path.join(os.path.dirname(HIRE_FRIEND_PROGRESS_FILE),
                            'adventure_live.jsonl')
        try:
            with open(path, encoding='utf-8') as f:
                last = f.readlines()[-1]
            if json.loads(last).get('sig') == sig:
                return  # 同一结算页被重复检测，跳过
        except Exception:
            pass
        rec = {'ts': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
               'coins': coins, 'sig': sig, 'settle': toks}
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        log(f'冒险结算已记录: +{coins} 金币')
    except Exception:
        pass


# ---- 学习/打工结算收益记录（仪表盘"收益记录"页数据源） ----
SESSION_REWARD_FILE = os.path.join(os.path.dirname(HIRE_FRIEND_PROGRESS_FILE),
                                   'session_rewards.jsonl')
# 结算页自带的日期时间（= 这次活动的开始时间，每条结算唯一，天然适合当去重签名）。
# 打工页实测是 `2026 / 09 /27 11:44`（斜杠两侧带空格），必须容忍空格——
# 第一版写死 `\d{4}/\d{1,2}/\d{1,2}` 没匹配上，sig 退化成了内容 md5（实测踩坑）
_REWARD_DATE_RE = re.compile(r'\d{4}\s*/\s*\d{1,2}\s*/\s*\d{1,2}\s+\d{1,2}\s*:\s*\d{2}')
_REWARD_CREDIT_RE = re.compile(r'学分\s*[+＋]?\s*(\d{1,3})')
# 行首的项目符号会被 OCR 读进 token（实测 '+课程障碍挑战课' '+学分+5'），
# 所以允许开头有非文字符号，但**标签必须在开头**——不能用 search 乱找，
# 否则结算页正文（"影响了课堂成绩。"）会被当成字段行
_LEAD_JUNK = r'^[^\w\u4e00-\u9fff]*'
_REWARD_ATTR_RE = re.compile(_LEAD_JUNK + r'(力量|智力|魅力)\s*[+＋]?\s*(\d{1,3})$')
_REWARD_COURSE_RE = re.compile(_LEAD_JUNK + r'(课程|科目|地点)\s*[:：]?\s*(.+)$')
# 打工结算页（实测结构，见 parse_session_reward docstring）
_REWARD_COIN_RE = re.compile(r'(?:金币|工资|报酬|收入)\s*[+＋]?\s*(\d{1,6})')
_REWARD_WP_RE = re.compile(r'工分\s*[+＋]?\s*(\d{1,4})')
# 广告加成金币：官方文案是「看视频获得N金币」（客户端 v5/g0.java 硬编码），
# 实测 OCR 读成「看视频+10」。它是一笔**独立**收益，不带"金币"标签，
# 所以 _REWARD_COIN_RE 不会命中它 —— 单列一个字段，别漏记也别混进 coins。
# 证据：qqpet_assets/kuikly_analysis/FIELDS_REWARD.md
_REWARD_AD_RE = re.compile(r'看视频[^0-9\n]{0,8}[+＋]?\s*(\d{1,6})')
# 岗位行："武馆教学助理(10分钟)" → 岗位名 + 本次档位
_REWARD_JOB_RE = re.compile(r'^(.+?)\s*[（(]\s*(\d+\s*分钟)\s*[)）]$')
# 工资构成行："本金22，雇佣加成6"（说明这次有没有雇到人、加成多少）
_REWARD_PAY_RE = re.compile(r'本金|加成')
# 工资构成行的**兜底形态**：官方把这一行的标题「本金 / 限时补贴 / 基础工资…」由**服务端下发**
# （`IncomeExpenseItem.title`，证据见 qqpet_assets/kuikly_analysis/FIELDS_REWARD.md），
# 客户端不硬编码 —— 换词就失配（实测新版结算页已出现「基础工资36」，不含"本金/加成"）。
# 所以具体词没命中时退一步：认「中文标签 + 数字」的整行，并排除已知的标签行与日期/岗位行。
_REWARD_PAYGEN_RE = re.compile(
    r'^(?!.*(?:金币|工分|学分|力量|智力|魅力|看视频|奖励|成绩|主人|姓名))'
    r'[^\d:：/]{2,12}\d{1,6}$')
# 结算页头部的宠物名 / 主人名（实测 token："姓名杨萌萌" "主人 Serena"）：
# 姓名行无空格、主人行常有空格，冒号与空白都容忍，值必须非空（多宠/多号时区分归属）
_REWARD_PET_RE = re.compile(_LEAD_JUNK + r'(?:姓名|宠物名|昵称)\s*[:：]?\s*(\S.*)$')
_REWARD_OWNER_RE = re.compile(_LEAD_JUNK + r'主人\s*[:：]?\s*(\S.*)$')
# 新版被雇佣打工结算页照片气泡里会带「雇主：杨萌萌」+「主人：Serena」，
# 用于区分“我被别人雇佣了”（hired_by）与“我雇佣了别人”（无「雇主：」前缀，如「嘻嘻 / 主人：Yoke」）
_REWARD_EMPLOYER_RE = re.compile(_LEAD_JUNK + r'雇主\s*[:：]\s*(\S.*)$')
# "小提示"那段说明（疲惫等原因）的终止锚点：撞到已知标题就不再往下吃
_REWARD_NOTE_STOP = ('教师评语', '打工总结', '分享', '继续学习', '继续打工', '继续冒险',
                     '宠物成绩单', '工资明细', '小提示')
# 打工总结里的雇佣对象。**两种句式语义相反，必须分开**（实测 102 条打工记录：
# 正向 83 条、反向 4 条、互斥无冲突，合计恰好等于"有雇佣加成"的 87 条）：
#   正向「我雇佣了张二狗（主人：柠檬）」= 我雇了别人，加成归我
#   反向「我被张二狗（主人：柠檬）雇佣了」= 别人雇了我，加成被对方拿走
# （反向的语境是「主人未及时赶到，加成部分被对方拿走了很多」）
# 名字可能带非结构符号（实测有「喵帕斯~」），所以只排除结构符；
# 主人名实测有「四月南檐上雨」这类长名，给到 20 字符。
_REWARD_HIRE_RE = re.compile(
    r'我(雇佣了|被)([^（）()，。！？!?]{1,12})[（(]\s*主人\s*[:：]\s*([^）)]{1,20})[）)]')
# 结算页固定标题词：定位宠物名/新版课程名与岗位名时不能把它们当成名称
_REWARD_TITLE_WORDS = ('成绩', '宠物成绩单', '工资明细', '打工总结', '教师评语',
                       '小提示', '分享', '内容由AI生成', '恭喜完成', '恭喜亮成',
                       '本次获得', '再学一次', '再次打工', '非常好', '结课图鉴')
_NEW_SETTLE_BADGE_SKIP = frozenset(_REWARD_TITLE_WORDS)


def _extract_new_settle_title(toks: list[str]) -> str:
    """新版结算页（恭喜完成 / 2026/12/26 10:06 / <课程或岗位名> / 本次获得）：
    提取日期之后、'本次获得'之前的徽章名（如 '基础跨栏' / '整理义卖摊'）。"""
    di = next((i for i, t in enumerate(toks) if _REWARD_DATE_RE.search(t)), -1)
    if di < 0:
        return ''
    end = next((i for i, t in enumerate(toks[di + 1:], di + 1) if '本次获得' in t), len(toks))
    for t in toks[di + 1:end]:
        s = t.strip()
        if (2 <= len(s) <= 16 and s not in _NEW_SETTLE_BADGE_SKIP
                and not re.fullmatch(r'[A-D][+＋]?', s)
                and not re.fullmatch(r'[\d\s:：/+-]+', s)
                and any('\u4e00' <= ch <= '\u9fff' for ch in s)):
            return s
    return ''


def parse_session_reward(kind: str, texts) -> dict:
    """从结算页 OCR 文案里抽收益字段。

    学习结算页（"教师评语"，实测）：
        宠物成绩单 / 成绩 A+ / 姓名 / 主人 / 课程 障碍挑战课 / 学分 +5
        两个徽章："学分+5" "力量+5" / "疲惫，收益减少" / 教师评语正文 / 分享·继续学习
    打工结算页（"工资明细"+页面下方"打工总结"，实测 2026-09-27）：
        武馆教学助理(10分钟) / 大字 +28 / 本金22，雇佣加成6 / 限时补贴 /
        工分+3 / 金币+28 / 看视频+10 / 疲惫，收益减少 / 分享·继续打工
        打工总结正文里另有**雇佣对象**：「我雇佣了张二狗（主人：柠檬）」
        （正向，我雇了别人）或「我被张二狗（主人：柠檬）雇佣了」
        （反向，别人雇了我、加成被对方拿走）。
      → 金币取**带"金币"标签的那个数**（页面上还有裸的 "+28" 和 "看视频+10"，
        不能乱认数字）；工分另记；岗位名与档位、工资构成、雇佣对象一起存下来。

    只认"能确定"的字段，认不出一律留空/None，不猜。
    """
    toks = [str(t).strip() for t in texts]
    out = {'credits': None, 'attrs': {}, 'course': '', 'grade': '',
           'coins': None, 'tired': False,
           'workpoints': None, 'job': '', 'job_duration': '', 'pay_detail': '',
           'pet': '', 'owner': '', 'note': '', 'ad_coins': None,
           'hired_pet': '', 'hired_owner': '', 'hired_by': '', 'hired_by_owner': ''}
    gi = next((i for i, t in enumerate(toks) if '成绩' in t), -1)
    is_v2_settle = any(k in t for t in toks for k in ('本次获得', '再学一次', '再次打工'))
    has_v2_ad_task = is_v2_settle and any('广告任务' in t for t in toks)
    for i, t in enumerate(toks):
        if not out['course']:
            m = _REWARD_COURSE_RE.match(t)
            if m:
                out['course'] = m.group(2).strip()
        if out['credits'] is None:
            m = _REWARD_CREDIT_RE.search(t)
            if m:
                out['credits'] = int(m.group(1))
        m = _REWARD_ATTR_RE.match(t)
        if m:
            out['attrs'][m.group(1)] = int(m.group(2))
        m = _REWARD_COIN_RE.search(t)
        if m:
            if out['coins'] is None:
                out['coins'] = int(m.group(1))
            elif kind == 'work' and has_v2_ad_task and out['ad_coins'] is None:
                # 新版打工结算页"广告任务"卡片的奖励写成第二个「金币+N」（不带"看视频"前缀）
                out['ad_coins'] = int(m.group(1))
        # 岗位 / 工分 / 工资构成是**打工页专有**字段：学习页只解析课程·学分·属性，
        # 万一两页出现同形文案也不互相污染
        if kind == 'work':
            if out['workpoints'] is None:
                m = _REWARD_WP_RE.search(t)
                if m:
                    out['workpoints'] = int(m.group(1))
            if not out['job']:
                m = _REWARD_JOB_RE.match(t)
                if m:
                    out['job'] = m.group(1).strip()
                    out['job_duration'] = m.group(2).replace(' ', '')
            if not out['pay_detail'] and _REWARD_PAY_RE.search(t):
                out['pay_detail'] = t
        # 广告加成金币（"看视频+10" / "看视频获得10金币"）：独立一笔，别混进 coins
        if out['ad_coins'] is None:
            m = _REWARD_AD_RE.search(t)
            if m:
                out['ad_coins'] = int(m.group(1))
        # 宠物名 / 主人名（结算页头部；多宠或多号时用来区分这条记录归谁）
        if not out['pet']:
            m = _REWARD_PET_RE.match(t)
            if m and 1 <= len(m.group(1).strip()) <= 16:
                out['pet'] = m.group(1).strip()
        if not out['owner']:
            m = _REWARD_OWNER_RE.match(t)
            if m and 1 <= len(m.group(1).strip()) <= 16:
                out['owner'] = m.group(1).strip()
        # 雇佣对象（只在打工页解析；学习页没有这段文案）
        if kind == 'work' and not out['hired_pet'] and not out['hired_by']:
            m = _REWARD_HIRE_RE.search(t)
            if m:
                verb, who, owner = m.group(1), m.group(2).strip(), m.group(3).strip()
                if verb == '雇佣了':                 # 我雇了别人
                    out['hired_pet'], out['hired_owner'] = who, owner
                else:                                # 我被别人雇了
                    out['hired_by'], out['hired_by_owner'] = who, owner
        if '疲惫' in t or '收益减少' in t:
            out['tired'] = True
    # 成绩等级：只在"成绩"那一行附近取（单字母 token 满地都是，不能全屏乱认）；
    # 新版学习结算页没有"成绩"前缀，但有"本次获得"/"再学一次"且照片右下角有独立 A+/A/B+ 印章。
    # 注意别用 \b 切中文——'绩A' 之间 \w 到 \w 没有词边界，实测切不出来。
    if gi >= 0:
        for t in toks[gi:gi + 3]:
            s = t.replace('成绩', '').strip(' :：|')
            m = re.fullmatch(r'([A-D][+＋]?)', s) if len(s) <= 3 else None
            if m:
                out['grade'] = m.group(1)
                break
    elif kind == 'school' and any(k in t for t in toks for k in ('本次获得', '再学一次')):
        for t in toks:
            m = re.fullmatch(r'([A-D][+＋]?)', t.strip())
            if m:
                out['grade'] = m.group(1)
                break
    # 新版学习/打工结算页：课程/岗位名直接印在照片左上角徽章（无"课程:"或"(10分钟)"后缀）
    if is_v2_settle:
        if kind == 'school' and not out['course']:
            out['course'] = _extract_new_settle_title(toks)
        elif kind == 'work' and not out['job']:
            out['job'] = _extract_new_settle_title(toks)
    # "小提示"那段（疲惫等原因）：锚点之后连着吃几项，撞到已知标题就停。
    # 这段比 tired 布尔值更能说明"为什么收益少"，原文入库便于回头核对。
    ni = next((i for i, t in enumerate(toks) if t in ('小提示', '提示')), -1)
    if ni >= 0:
        parts = []
        for t in toks[ni + 1:ni + 4]:
            s = t.strip()
            if not s or any(k in s for k in _REWARD_NOTE_STOP):
                break
            parts.append(s)
        out['note'] = ''.join(parts)[:120]
    # 新版打工结算页的「宠物名 / 主人：XXX」角标展示的是**雇佣关系对方**（单人打工不显示）：
    #   - 自己雇别人：气泡写「嘻嘻」+「主人：Yoke」（无「雇主：」前缀）→ hired_pet / hired_owner
    #   - 被别人雇佣：气泡写「雇主：杨萌萌」+「主人：Serena」→ hired_by / hired_by_owner
    # 不能当成自己的 pet/owner，更不能把紧跟在日期后面的岗位名（如"破解幻境迷宫"）误认成宠物名。
    di = next((i for i, t in enumerate(toks) if _REWARD_DATE_RE.search(t)), -1)
    oi = next((i for i, t in enumerate(toks) if _REWARD_OWNER_RE.match(t)), -1)
    if is_v2_settle and kind == 'work' and oi >= 0 and not out['hired_owner'] and not out['hired_by']:
        partner_owner = out['owner']
        out['owner'] = ''
        start = di + 1 if 0 <= di < oi else max(0, oi - 3)
        employer = ''
        partner_pet = ''
        for t in reversed(toks[start:oi]):
            s = t.strip()
            em = _REWARD_EMPLOYER_RE.match(s)
            if em:
                employer = em.group(1).strip().rstrip(' >›»')
                break
            if (1 <= len(s) <= 16 and s not in _REWARD_TITLE_WORDS
                    and s != out['job']
                    and not re.fullmatch(r'\d+', s)
                    and re.fullmatch(r'[\w\u4e00-\u9fff·]+', s)):
                partner_pet = s
                break
        if employer:
            out['hired_by'] = employer
            out['hired_by_owner'] = partner_owner
        else:
            out['hired_pet'] = partner_pet
            out['hired_owner'] = partner_owner
    # 老版打工页的宠物名**没有"姓名"标签**（实测结构：工资明细 / 日期 / 杨萌萌 / 主人: Serena /
    # 岗位行 …），所以标签没命中时兜底取"日期行之后、主人行之前"的那一项；
    # 只收短昵称形态并排除结算页固定标题词和岗位/课程名，防止把标题当成宠物名。
    elif not out['pet']:
        if 0 <= di < oi:
            for t in toks[di + 1:oi]:
                s = t.strip()
                if (1 <= len(s) <= 16 and s not in _REWARD_TITLE_WORDS
                        and s not in (out['job'], out['course'])
                        and not re.fullmatch(r'\d+', s)
                        and re.fullmatch(r'[\w\u4e00-\u9fff·]+', s)):
                    out['pet'] = s
                    break
    # 雇佣对象兜底：结算文案**会跨 token 断行**（OCR 按视觉行切分，实测
    # 「我雇佣了莫须有（主人：放肆的青春诠释了悲」＋「伤）。…」把主人名劈成两半），
    # 单 token 匹配会整条失配。所以按"打工总结"起点做**相邻 2~3 项窗口合并**再匹配，
    # 命中即停。只在单 token 没命中时做（正常情况零成本）。
    if kind == 'work' and not out['hired_pet'] and not out['hired_by']:
        si = next((i for i, t in enumerate(toks) if '打工总结' in t), -1)
        window = toks[si + 1:si + 11] if si >= 0 else toks
        m = None
        for i in range(len(window)):
            for span in (2, 3):
                joined = ''.join(window[i:i + span])
                m = _REWARD_HIRE_RE.search(joined)
                if m:
                    break
            if m:
                break
        if m:
            verb, who, owner = m.group(1), m.group(2).strip(), m.group(3).strip()
            if verb == '雇佣了':
                out['hired_pet'], out['hired_owner'] = who, owner
            else:
                out['hired_by'], out['hired_by_owner'] = who, owner
    # 工资构成行兜底（只在具体词没命中时用）：认「标签+数字」整行，供服务端换标题时不至于全丢
    if kind == 'work' and not out['pay_detail']:
        for t in toks:
            if _REWARD_PAYGEN_RE.match(t.strip()):
                out['pay_detail'] = t.strip()
                break
    return out


def _reward_sig_seen(sig: str) -> bool:
    """sig 是否已在文件末尾出现过 —— 同一张结算页会被多条收尾路径（非阻塞收尾 /
    阻塞等待 / 出门兜底检测）看到，靠它去重。只读文件尾部，文件长了也不慢。"""
    try:
        with open(SESSION_REWARD_FILE, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 16384))
            tail = f.read().decode('utf-8', 'ignore').splitlines()
    except OSError:
        return False
    for line in tail[-40:]:
        try:
            if json.loads(line).get('sig') == sig:
                return True
        except Exception:
            continue
    return False


def record_session_reward(kind: str, texts, extra: dict | None = None) -> None:
    """把一次学习/打工结算记入 runs/session_rewards.jsonl（仪表盘收益记录页的数据源）。

    kind: 'school' / 'work'；extra 可放调用方已知的上下文（如打工地点）。
    结算页标题互斥（教师评语=学习 / 打工总结=打工），标题对不上就整条丢弃——
    调用方有的是靠"分享"按钮 xpath 判定的（不知类型），不能让打工页记成学习。
    同一结算页重复检测按 sig 去重。记录失败仅忽略，绝不影响调度主流程。
    """
    try:
        toks = [str(t).strip() for t in texts]
        if kind == 'school' and any(('打工总结' in t or '再次打工' in t) for t in toks):
            return
        if kind == 'work' and any(('教师评语' in t or '再学一次' in t) for t in toks):
            return
        sig = next((t for t in toks if _REWARD_DATE_RE.search(t)), '')
        if not sig:
            sig = hashlib.md5('\n'.join(toks).encode('utf-8')).hexdigest()[:12]
        if _reward_sig_seen(sig):
            return
        parsed = parse_session_reward(kind, toks)
        rec = {'ts': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'kind': kind,
               'sig': sig, 'tokens': toks, **(extra or {}), **parsed}
        with open(SESSION_REWARD_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        bits = []
        if parsed['course']:
            bits.append(parsed['course'])
        if parsed['job']:
            bits.append(parsed['job'] + (f"({parsed['job_duration']})"
                                         if parsed['job_duration'] else ''))
        if parsed['credits'] is not None:
            bits.append(f"学分+{parsed['credits']}")
        for k, v in parsed['attrs'].items():
            bits.append(f'{k}+{v}')
        if parsed['coins'] is not None:
            bits.append(f"金币+{parsed['coins']}"
                        + (f"（{parsed['pay_detail']}）" if parsed['pay_detail'] else ''))
        if parsed['workpoints'] is not None:
            bits.append(f"工分+{parsed['workpoints']}")
        if parsed['ad_coins'] is not None:
            bits.append(f"看视频+{parsed['ad_coins']}")
        if parsed['tired']:
            bits.append('疲惫(收益减少)')
        who = parsed['pet'] + (f" / {parsed['owner']}" if parsed['owner'] else '')
        log(f"{'学习' if kind == 'school' else '打工'}结算已记录: "
            + ('、'.join(bits) or '未解析出收益字段（原始文案已存，待补规则）')
            + (f"（{who}）" if who else ''))
    except Exception:
        pass


# ---- 可调参数 ----
CLICK_INTERVAL = 1.0       # 连续点击/重试间隔（秒）
NAV_TIMEOUT = 10           # 单个阶段最多重试次数，超过认为卡死抛异常
MAIN_PAGE_ATTEMPTS = 10    # 回主页面最多尝试次数（识别 main_sign / 点 back）
# 新版 QQ（9.3.6x）兼容：3D 主页从独立 Activity（打工/学习面板等）返回时要 1~2 秒
# 重新渲染，back 后先等再检查，避免没等到主页就连环按退把宠物模块整个退回桌面；
# 连续 back 未回主页时改用官方 scheme 重开宠物页兜底（详见 ensure_main_page）
BACK_SETTLE_SECONDS = 2.0      # 每次 back 后等页面渲染的秒数
# 新版出门玩法层级更深（主页面 → 出门 → 职业小镇/宠物学园 → 建筑面板 → 进行中卡片，共 4 层），
# 需 5 次连续 back 仍未回主页再触发 scheme 重开，避免正常 4 次返回被误重开
SCHEME_FALLBACK_BACKS = 5      # 连续 back 达到该次数仍未回主页 → scheme 重开
SCHEME_REOPEN_WAIT = 20.0      # scheme 重开后等主页面渲染的超时（秒）
BUSY_GATE_ATTEMPTS = 2     # 出门后进行中状态的检测次数（活动面板加载有几秒延迟）
LEAVE_HOME_ATTEMPTS = 3    # 点击出门失败（点完 main_sign 仍在主页面）时的重试次数
WAIT_LOG_INTERVAL = 300.0  # 长等待期间的心跳日志间隔（秒），避免每轮检测刷屏
ENCOURAGE_LOG_INTERVAL = 300.0  # "鼓励宠物"点击日志节流间隔（秒）：按钮每 ~12s 出现，避免刷屏
EMPLOYED_MAX_WAIT_MINUTES = 45  # 被雇佣"等到25/75（小于45min）"：面板剩余时间超过该值立即召回
# "让利雇主（不召回）"模式下其它任务撞上被雇佣：**读不到剩余时间时**的兜底延后分钟数。
# 能读到屏幕倒计时就用"实际剩余 + 15 秒余量"（见 wait_employed_back）——写死 30 分钟
# 会让宠物早回来了、调度器还在等到点，表现为"明明空闲却不干活"（用户实报）。
YIELD_DEFER_MINUTES = 30
DEFER_DETECTION_ATTEMPTS = 3    # 延时收尾模式判定进行中/结束状态的检测次数
DEFER_FALLBACK_SECONDS = 15     # OCR 识别不到剩余时间时的兜底重估间隔（秒）：
# 原本 60s 会让一开始的收尾预估多等近 1 分钟（用户实测收尾偏晚），
# 缩短后尽早复查，OCR 通常下一轮就能读到真实剩余并收敛到准确收尾时间
DEFER_END_MARGIN_SECONDS = 1    # 剩余时间换算收尾时间点时加的余量（秒）
FINISH_DETECTION_ATTEMPTS = 5   # finish_pending 出门后检测结算页/进行中状态的重试次数


class TaskDeferred(Exception):
    """任务主动要求延后调度：到 until 时间再执行（如雇佣好友时发现宠物
    正在打工/学习/冒险/被雇佣中，按剩余时间延后）。与 ScenarioFailed 的
    失败退避语义不同，调度层需单独捕获。"""

    def __init__(self, until: datetime, reason: str = '', prefer: str = '',
                 note: str = ''):
        super().__init__(reason or f'延后到 {until:%H:%M:%S}')
        self.until = until
        # 人类可读的延后原因（如"想雇的「墨瞳」正打工中，不换人，等到空闲再雇"）。
        # 调度层把它写进队列状态，仪表盘的"等待中"下面直接显示这句 —— 别只留 until，
        # 否则界面只能说"等待下一项任务"（用户实报"这太宽泛了"）。
        self.reason = reason or f'延后到 {until:%H:%M:%S}'
        # 让路期间希望调度器**优先**去做哪个任务（任务键，如 'adventure'）：
        # 调度层收到后会让它插到主任务组最前（"去冒险"这个选项要的就是这个语义）；
        # 它当下不可执行时忽略并记日志，退回正常顺序。
        self.prefer = prefer
        # 给仪表盘显示的一句话说明（"为什么现在在做那件事"），例如
        # "打工要雇的「柠檬..」正忙，先去冒险；到点回去雇他"。
        self.note = note


class StatBlocked(Exception):
    """开始任务（点 *_start）时体力/清洁不足弹窗：handle_low_stat_dialog 已回
    主页面护理一次，调度器应重试当前任务一次（不算失败、不重启）。与
    TaskDeferred（延后）、ScenarioFailed（失败退避）语义不同：护理已完成，
    立即重试当前任务。"""


# 点 *_start 开始上课/打工/冒险/PK 时，体力/清洁不足弹窗（content-desc 整句，u2 定位）
LOW_STAT_DIALOGS = {
    'pet_low_energy': '你的宠物体力不足，请回家补充体力',
    'pet_low_clean': '你的宠物清洁值不足，请回家洗澡',
}


class DeviceScenario:
    """各场景共用：截图、u2 控件/OCR 文字定位、点击/拖动、回主页面。"""

    def __init__(self, dev: U2Device | None = None):
        self.cfg = load_config()
        if dev is None:
            dev = U2Device(find_adb(self.cfg.adb.path), self.cfg.adb.device_serial)
        self.dev = dev
        # 延时收尾模式（任务队列调度器对主任务开启）：进行中不阻塞等待，
        # OCR 剩余时间登记 self.pending 后先回主页面调度其他任务，到点由
        # finish_pending() 收尾计数。legacy 引擎保持 False（原阻塞等待）。
        self.defer_wait = False
        self.pending = None  # dict: in_name/end_name/until(datetime)/on_finish/desc/encourage
        # "回主页面护理一次"的回调，由调度器注入（见 care_once）。
        # **为什么是注入而不是直接 import**：护理的实现在 scenarios/care.py，
        # 而 care.py 顶层 import src.scenario —— 直接在这里 import 会形成
        # src ↔ scenarios 的 import 环，导致 `import src.scenario` 连带拉起整个
        # scenarios 包、src/ 无法独立加载与单测（见 docs/review/06-后端架构拆分.md A 节）。
        self.care_fn: Callable[[], None] | None = None

    def screen(self):
        return self.dev.screenshot()

    @property
    def check_interval(self) -> float:
        """进行中状态（上课/打工/冒险/被雇佣）的统一检查间隔（秒），
        配置 schedule.check_interval。"""
        return float(self.cfg.schedule.check_interval)

    def see(self, name: str, screen=None, source=None):
        """当前屏幕是否能看到名为 name 的元素，返回 (x, y, score) 或 None。

        一轮检测多个元素时应共享同一个 screen / source（截图和控件树快照），
        避免每次调用都重新截图、重新 dump 控件树。
        """
        return locate(self.dev, name, screen, source)

    def snapshot(self):
        """抓一轮检测用的快照：(屏幕截图, 控件树快照)。"""
        return self.screen(), self.dev.hierarchy()

    def see_all(self, name: str, screen=None):
        """定位 name 的所有命中（OCR 多点），按从上到下排序。"""
        return locate_all(self.dev, name, screen)

    # ---- 游戏疲劳提示（"学习/打工太久"） ----

    # 学园课程面板 / 打工面板底部的疲劳提示（含玩家手动游玩时间，工具账本之外的
    # 权威信号）："提示：我今天学习/打工太久，要学不进去啦（本次…）"，
    # 打工面板同句、结尾是"要干不动啦"。OCR 偶读成"千不动"，关键词取"太久"稳。
    FATIGUE_KEYS = ('学习/打工太久', '打工太久')

    def _screen_has_fatigue(self, screen=None) -> bool:
        """当前屏幕是否是疲劳提示态（面板底部有"我今天学习/打工太久"提示行）。"""
        if screen is None:
            screen = self.screen()
        try:
            texts = ocr_fullscreen(screen)
        except Exception:
            return False
        return any(k in t for t, *_ in texts for k in self.FATIGUE_KEYS)

    def click(self, x: int, y: int) -> None:
        log(f'点击 ({x}, {y})')
        self.dev.click(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> None:
        """按 720x1280 参考坐标拖动（内部换算到当前分辨率）。"""
        ax1, ay1 = self.dev.rel(x1, y1)
        ax2, ay2 = self.dev.rel(x2, y2)
        log(f'拖动 ({ax1}, {ay1}) -> ({ax2}, {ay2})')
        self.dev.swipe(ax1, ay1, ax2, ay2)

    def click_until_gone_or_see(self, click_name: str, wait_name: str, stage: str,
                                max_attempts: int = NAV_TIMEOUT) -> None:
        """点击 click_name，直到看见 wait_name；点击后 click_name 消失也视为已跳转。

        max_attempts: 最多重试次数，默认 NAV_TIMEOUT；某些"开始"转换失败率高、
        拖时间，调用方可以传小一点（如打工 work_start 传 3）。

        wait_name 纯 OCR（adventure_in/school_in/work_in）时先点后查：先查会每轮
        现截图+整屏 OCR（~1 秒）拖慢点击，这类"开始"转换改为点击目标在就只管点、
        目标消失（页面已跳转）才查 wait。其余 wait（xpath/u2，如 visit）仍先查——
        便宜，且避免 click_name 过度匹配时漏判"已进入目标状态"而一直重复点击
        （如 visit_friends 会匹配到好友列表里的"好友"按钮）。
        """
        wait_ocr_only = not any(LOCATORS.get(wait_name, {}).get(k)
                                for k in ('xpath', 'xpath_ocr', 'u2'))
        clicked = False
        for attempt in range(1, max_attempts + 1):
            # 只抓控件树快照，截图按需懒加载（see 内部 OCR 需要时才截）
            source = self.dev.hierarchy()
            if click_name.endswith('_start') or wait_name.endswith('_start'):
                # 体力/清洁不足时提示条会替换开始按钮：识别/等待 _start 的同时同帧
                # 检测，命中则回主页面护理一次并抛 StatBlocked，由调度器重试当前
                # 任务（见 handle_low_stat_dialog）。等待 _start 出现的阶段也要检测
                # （wait_name 端）：提示条顶掉开始按钮时可能还没点过 _start
                # （如"前往冒险"阶段等 adventure_start），只查 click_name 会漏判
                # 直到导航超时
                self.handle_low_stat_dialog(source)
            target = self.see(click_name, None, source)
            if target and wait_ocr_only:
                # OCR wait：点击目标在就只管点，避免每轮截图+OCR 拖慢点击。
                # 但点击目标可能一直残留/被误匹配（如"开始"按钮在下一页仍在
                # 控件树里）：从第二次起先查 OCR wait，已进入状态就直接返回，
                # 否则会一直重复点击直到超时（见冒险"开始冒险"反复点开始、
                # adventure_in 却早已出现）
                if attempt >= 2:
                    hit = self.see(wait_name, None, source)
                    if hit:
                        log(f'{stage}: 已出现 {wait_name} (score={hit[2]:.2f})')
                        return
                self.click(target[0], target[1])
                clicked = True
                time.sleep(CLICK_INTERVAL)
                continue
            hit = self.see(wait_name, None, source)
            if hit:
                log(f'{stage}: 已出现 {wait_name} (score={hit[2]:.2f})')
                return
            if target:
                self.click(target[0], target[1])
                clicked = True
            elif clicked:
                # 按钮点完消失但下一页标志还没识别到：说明页面已跳转，
                # 不能因为下一页 XPath/OCR 未命中而一直重复等待
                log(f'{stage}: {click_name} 已消失，进入下一阶段')
                return
            else:
                if attempt == 1 or attempt == max_attempts:
                    log(f'{stage}: 未找到 {click_name}，等待重试 ({attempt}/{max_attempts})')
            time.sleep(CLICK_INTERVAL)
        raise RuntimeError(f'{stage}: 重试 {max_attempts} 次仍未出现 {wait_name}')

    def go_back(self, screen=None, source=None) -> bool:
        """按配置的返回方式（schedule.back_method）回退一页，返回是否执行了返回。

        - 系统返回：直接按 Android 返回键（dev.d.press('back')），始终返回 True；
        - 返回图标（默认）：定位游戏内 back 按钮点击；找不到返回 False，
          由调用方决定重试/放弃（避免页面不在预期时误按系统返回退过头）。
        """
        method = getattr(getattr(self.cfg, 'schedule', None), 'back_method', '系统返回')
        if method == '系统返回':
            self.dev.d.press('back')
            return True
        hit = self.see('back', screen, source)
        if not hit:
            return False
        self.click(hit[0], hit[1])
        return True

    def check_account_restriction(self, screen=None, source=None,
                                  *, ocr_if_needed: bool = False) -> None:
        """检测当前画面是否弹出账号受限/疑似外挂提示；命中立刻抛 AccountRestricted。"""
        hit = None
        if source is not None:
            hit = detect_account_restriction(source=source)
        elif not ocr_if_needed:
            try:
                source = self.dev.hierarchy()
            except Exception:  # noqa: BLE001
                source = None
            if source is not None:
                hit = detect_account_restriction(source=source)
        if hit is None and ocr_if_needed:
            if source is None:
                try:
                    source = self.dev.hierarchy()
                except Exception:  # noqa: BLE001
                    source = None
                if source is not None:
                    hit = detect_account_restriction(source=source)
            if hit is None:
                try:
                    img = screen if screen is not None else self.screen()
                    texts = [t for t, *_ in ocr_screen(img)]
                    hit = detect_account_restriction(texts=texts)
                except Exception:  # noqa: BLE001
                    hit = None
        if hit is not None:
            excerpt, recover_at = hit
            raise AccountRestricted(excerpt, recover_at)

    def ensure_main_page(self):
        """确认在主页面；不在则点 back 直到回来，返回主页面控件树快照。

        识别不到 main_sign（金币胶囊，只有自己主页面有，好友宠物页没有）时，
        连续 schedule.main_page_checks 次（默认 1 = 立即点 back）识别都失败
        才允许点 back（主页面点 back 会退出游戏，需要宽限防识别抖动误退）。
        返回的 source 可直接给同一个页面上的后续 XPath 定位复用。

        新版 QQ（9.3.6x）兼容：3D 主页从独立 Activity（打工/学习面板
        QPublicFragmentActivity 等）返回时要 1~2 秒重新渲染，back 后先等
        BACK_SETTLE_SECONDS 再检查；连续 SCHEME_FALLBACK_BACKS 次 back 仍未回
        主页时，说明 back 可能已把宠物模块整个退回关闭（不再冒险继续按退），
        改用官方 scheme 重新打开宠物页兜底。
        """
        checks = max(1, int(getattr(self.cfg.schedule, 'main_page_checks', 1) or 1))
        max_attempts = MAIN_PAGE_ATTEMPTS * checks
        misses = 0
        back_count = 0
        scheme_tries = 0
        for attempt in range(1, max_attempts + 1):
            screen, source = self.snapshot()
            # 优先查控件树（~1ms）：系统原生 AlertDialog 弹窗盖在宠物页上方时，
            # 底层 main_sign 仍可能存在，必须在返回或继续操作前立刻熔断。
            self.check_account_restriction(source=source)
            hit = self.see('main_sign', screen, source)
            if hit:
                log(f'已在主页面 (score={hit[2]:.2f})')
                return source
            # 未命中主页面时补一次 OCR 兜底（防止受限提示绘在自绘层/WebView 里）
            self.check_account_restriction(screen=screen, source=source, ocr_if_needed=True)
            misses += 1
            if misses < checks:
                # 未达检测次数：等一下重新识别（页面可能还在加载/识别抖动）
                time.sleep(CLICK_INTERVAL)
                continue
            misses = 0
            if back_count >= SCHEME_FALLBACK_BACKS and scheme_tries < 2:
                # 连按返回仍没回来：改用官方 scheme 重开宠物页（打开成功会
                # 等主页渲染并返回 True），最多兜底 2 次避免超时循环。
                # ⚠️ **结算页上不发 scheme**：scheme 会把当前页整个替换掉，而结算页
                # 上挂着收益记录与计数（调用方靠 finish_pending/_detect_settlement 收尾），
                # 一跳这次结算就丢了。是结算页就继续走 back 逻辑，由调用方去收尾。
                # （2026-09-28 实测：scheme 到主页在真机 5 种起始状态 5/5 成立，
                #   但结算页这个例外必须挡住。）
                if self._is_settlement_screen(screen, source):
                    log('当前是结算页，跳过 scheme 兜底（避免把这次结算跳过去）')
                else:
                    scheme_tries += 1
                    if self.reopen_pet_by_scheme():
                        back_count = 0
                        continue
            if self.go_back(screen, source):
                back_count += 1
                log('未识别到主页面'
                    + (f'（连续 {checks} 次）' if checks > 1 else '')
                    + '，执行返回')
                time.sleep(BACK_SETTLE_SECONDS)   # 等 3D 主页重新渲染，别连环按退
                continue
            if attempt == 1 or attempt == max_attempts:
                log(f'未识别到主页面也找不到 back，等待重试 ({attempt}/{max_attempts})')
            time.sleep(CLICK_INTERVAL)
        raise RuntimeError('无法回到主页面')

    def _is_settlement_screen(self, screen, source) -> bool:
        """只判定"当前是不是结算页"，**不做任何收尾动作**（纯查询，无副作用）。

        与 `_detect_settlement()` 的区别：后者会顺手记收益、计雇佣好友次数（有副作用），
        这里只回答"是/不是"——给 `ensure_main_page` 的 scheme 兜底当刹车用：
        结算页上一发 scheme，这次结算（收益记录 + 计数）就整个丢了。

        判据取结算页自带的文案与按钮（三个页面共用）：
        学习「教师评语」、打工「打工总结」、三类页面都有「分享」按钮（adventure_end）。
        """
        try:
            texts = [t for t, *_ in ocr_screen(screen)]
        except Exception:  # noqa: BLE001 —— 判不出来就当不是，不影响原流程
            return False
        if any(k in t for t in texts for k in (
                '教师评语', '打工总结', '再学一次', '再次打工', '本次获得')):
            return True
        try:
            return bool(self.see('adventure_end', screen, source))
        except Exception:  # noqa: BLE001
            return False

    def reopen_pet_by_scheme(self) -> bool:
        """官方 scheme 重新打开宠物主页并等渲染（“回主页面”的最可靠兜底）。

        适用场景：back 未生效、或 back 已把宠物模块整个退回关闭（新版 QQ 从
        主页按返回会直接退出宠物页的行为），继续按 back 只会一路退回系统桌面。
        普通 shell 即可跳转（JumpActivity，无需 root），真机/macOS 同样适用。
        返回是否已回到主页面；失败只记日志，由调用方决定下一步。
        """
        try:
            from .opener import _open_pet_via_scheme
        except Exception as e:  # 导入失败不致命，交回调用方继续走 back 逻辑
            log(f'scheme 重开不可用（导入失败）: {e}')
            return False
        adb_path = getattr(self.dev.adb, 'adb', '') or find_adb(self.cfg.adb.path)
        serial = getattr(self.dev.adb, 'serial', '') or self.cfg.adb.device_serial
        try:
            log('连续返回未回到主页面，改用官方 scheme 重新打开宠物页')
            _open_pet_via_scheme(adb_path, serial)
        except Exception as e:
            log(f'scheme 打开宠物页失败: {e}')
            return False
        deadline = time.monotonic() + SCHEME_REOPEN_WAIT
        while time.monotonic() < deadline:
            time.sleep(1.5)
            try:
                screen, source = self.snapshot()
                hit = self.see('main_sign', screen, source)
                if hit:
                    log(f'scheme 重开成功，已在主页面 (score={hit[2]:.2f})')
                    return True
            except Exception:
                continue
        log('scheme 重开后在超时时间内仍未识别到主页面')
        return False

    def handle_low_stat_dialog(self, source=None) -> None:
        """点 *_start 开始任务时，同时检测"体力/清洁不足"弹窗（content-desc 整句）。

        命中：点 back 关掉弹窗 -> 回主页面 -> 护理一次（同调度器的护理检查）-> 抛
        StatBlocked，由调度器 run_one 捕获后立即重试当前任务一次（不算失败、不重启）。
        未命中返回 None，调用方继续原流程。
        """
        if source is None:
            source = self.dev.hierarchy()
        for key, desc in LOW_STAT_DIALOGS.items():
            hit = self.see(key, None, source)
            if not hit:
                continue
            log(f'检测到"{desc}"弹窗，回主页面护理一次后重试当前任务')
            # 弹窗可能盖住主页面元素（main_sign 在弹窗下层仍可能被 xpath 命中，
            # 直接 ensure_main_page 会误判已在主页面），先点一次 back 关掉弹窗
            self.go_back(None, source)
            time.sleep(CLICK_INTERVAL)
            self.ensure_main_page()
            self.care_once()
            raise StatBlocked()

    def care_once(self) -> None:
        """主页面执行一次护理检查（体力/清洁不足则喂食/洗澡，或一键护理）。

        具体实现在 scenarios/care.py，由调度器在构造场景时通过 `care_fn` 注入
        （见 __init__ 的说明）—— 本类刻意**不** import scenarios.care，
        否则会形成 import 环。
        """
        if self.care_fn is None:
            log('care_once: 未注入护理回调，跳过（应由调度器构造场景时传入 care_fn）')
            return
        self.care_fn()

    def reset_select_boxes(self, drags: int = 2, source=None) -> None:
        """学习/工作三栏选择框归位：从第一框中心拖到第三框中心 drags 次。

        轮播有多个选择框（打工 4 个、学园 7 个），xpath 只认可见 3 个；
        drags 是回到第一页所需的拖动次数（打工 2 次、学园 3 次）。
        刚进面板时选择框可能还在加载，先重试等第一/三框都出现再归位，
        避免只查一次没查到就抛异常（页面加载慢/点进去还在转场）。
        """
        first = third = None
        source = None
        for attempt in range(1, 4):
            # select_box_N 由容器 bounds 推导：容器 cache 后秒回，
            # 未缓存时第一个 see 会 dump 一次并把容器 bounds 缓存，后续秒回
            first = self.see('select_box_1', source=source)
            third = self.see('select_box_3', source=source)
            if first and third:
                break
            if source is None:
                source = self.dev.hierarchy()  # 容器未命中：抓一次快照供推导
            if attempt == 1 or attempt == 3:
                log(f'未定位到选择框，等待加载 ({attempt}/3)')
            time.sleep(CLICK_INTERVAL)
        if not (first and third):
            raise RuntimeError('未定位到选择框，无法归位')
        for i in range(drags):
            log(f'选择框归位拖动 ({first[0]}, {first[1]}) -> ({third[0]}, {third[1]})')
            self.dev.drag(first[0], first[1], third[0], third[1])
            if i < drags - 1:  # sleep 只在两次拖动之间，最后一次拖完不再多等
                time.sleep(0.3)

    def leave_home(self) -> None:
        """主页面点击出门（OCR 定位"出门"，识别不到由注册表用参考坐标兜底）。

        点完检测一次 main_sign（金币胶囊，只有主页面有）：仍识别到 = 还在主页面 =
        点击失败/没生效，重试点击；最多 LEAVE_HOME_ATTEMPTS 次仍失败抛异常，
        由调用方走回主页面重试/恢复链路。"""
        for attempt in range(1, LEAVE_HOME_ATTEMPTS + 1):
            hit = self.see('leave_home')
            if hit:
                self.click(hit[0], hit[1])
            else:
                log(f'未定位到"出门"按钮（{attempt}/{LEAVE_HOME_ATTEMPTS}）')
            time.sleep(CLICK_INTERVAL)
            # 出门成功 = 主页面标志消失；还在主页面说明没点中/没生效
            if not self.see('main_sign'):
                return
            # 页面切换动画可能让 main_sign 短暂残留，多等一轮再判定
            time.sleep(CLICK_INTERVAL)
            if not self.see('main_sign'):
                return
            log(f'点击出门后仍在主页面，重试点击出门（{attempt}/{LEAVE_HOME_ATTEMPTS}）')
        raise RuntimeError(f'点击出门 {LEAVE_HOME_ATTEMPTS} 次后仍停留在主页面')

    def _dismiss_cert_popup(self, screen=None, source=None) -> bool:
        """关闭新版学习最后一节结课时弹出的「恭喜结课」纪念卡（点击空白处退出）。"""
        hit = self.see('course_cert_popup', screen, source)
        if not hit:
            return False
        log('检测到结课纪念卡弹窗，点击空白处关闭')
        w, h = self.dev.window_size()
        self.click(w // 2, int(h * 0.92))
        time.sleep(CLICK_INTERVAL)
        return True

    def _exit_settlement(self, screen=None, source=None, label: str = '') -> None:
        """退出结算页：旧版点 quit（content-desc="返回"），新版结算页返回箭头无 desc，
        回落 go_back() / Android 系统返回键。"""
        quit_hit = self.see('quit', screen, source)
        if quit_hit:
            self.click(quit_hit[0], quit_hit[1])
            time.sleep(CLICK_INTERVAL)
            return
        if self.go_back(screen, source):
            time.sleep(CLICK_INTERVAL)
            return
        if hasattr(self, 'dev') and hasattr(self.dev, 'd'):
            log(f'{label + ": " if label else ""}未找到 quit 按钮，使用系统返回退出结算页')
            self.dev.d.press('back')
            time.sleep(CLICK_INTERVAL)
        else:
            log(f'{label + ": " if label else ""}未找到 quit 按钮，直接返回')

    def wait_end(self, in_name: str, end_name: str, check_interval: float | None = None,
                 encourage: bool = False) -> None:
        """等待 end_name 出现并点 quit 退出，期间点 in_name 画面防设备休眠。

        encourage=True 时每轮顺带检测"鼓励宠物"按钮（d(description="鼓励宠物")），
        出现就点一下（学习等待期间提升心情/互动收益）；检测到结束标志后、点 quit 前
        再按 schedule.encourage_times 快速点够鼓励次数（非阻塞调度的鼓励主要靠
        defer_busy_end/_defer_busy 登记 pending 时在进行中页面就地点击，结算页没有该按钮）。
        check_interval=None 时用统一配置 schedule.check_interval。
        """
        if check_interval is None:
            check_interval = self.check_interval
        last_log_at = 0.0
        last_encourage_log = 0.0
        while True:
            screen, source = self.snapshot()
            if end_name == 'school_end' and self._dismiss_cert_popup(screen, source):
                continue
            hit = self.see(end_name, screen, source)
            if hit:
                log(f'检测到结束标志 {end_name} (score={hit[2]:.2f})')
                # 阻塞等待路径也走结算页（school_end/work_end 都是"分享"按钮），
                # 顺手记一次收益（与 finish_pending 同一条 jsonl，靠 sig 去重）
                if end_name in ('school_end', 'work_end'):
                    record_session_reward(
                        'school' if end_name == 'school_end' else 'work',
                        [t for t, *_ in ocr_screen(screen)])
                    # 学习/打工结算页顺手领广告奖励（学习「广告任务 · 高钙奶 +1」或旧版打工「看视频 +N」）
                    self.claim_settlement_ad_bonus('（等待结束）')
                break
            cur = self.see(in_name, screen, source)
            if cur:
                self.dev.click(cur[0], cur[1])  # 防休眠点击不记日志
            if encourage:
                enc = self.see('encourage_pet', screen, source)
                if enc:
                    # 静默点击；日志按 ENCOURAGE_LOG_INTERVAL 节流（按钮每 ~12s 出现一次）
                    self.dev.click(enc[0], enc[1])
                    now = time.monotonic()
                    if now - last_encourage_log >= ENCOURAGE_LOG_INTERVAL:
                        log(f'检测到"鼓励宠物"，点击 ({enc[0]}, {enc[1]})')
                        last_encourage_log = now
            now = time.monotonic()
            if now - last_log_at >= WAIT_LOG_INTERVAL:
                log('仍在进行中...')
                last_log_at = now
            time.sleep(check_interval)
        if encourage:
            # 结束前再快速点够鼓励次数（等待期间已逐次点过，补一轮无妨；
            # 非阻塞调度的鼓励主要靠 defer_busy_end/_defer_busy 登记 pending 时
            # 在进行中页面就地点击）
            self._encourage_burst()
        self._exit_settlement()

    def see_employed_sign(self, screen):
        """被雇佣召回标志：面板分成比例行"雇佣者 x% 被雇佣者 y%"，
        仅 x<=25 且 y>=75（宠物分成最高的终态，方向不能反）时命中，
        返回 (x, y, score) 或 None。"""
        return parse_employed_ratio(ocr_screen(screen))

    def see_employed_remaining(self, screen):
        """被雇佣面板剩余时间：兼容旧版「剩余 00:44:00」与新版「工作中 2:32:55」/「制作中 09:02」，
        OCR 解析返回 (剩余秒数, x, y, score) 或 None（解析不到由调用方回退到只等分成比例）。"""
        return parse_activity_remaining(ocr_screen(screen))

    def employed_recall_ready(self, screen) -> bool:
        """单次判定被雇佣是否到召回时机（不等待）：
        让利雇主（不召回）小号工具人模式——主动不召回，宠物留在雇主（大号）那儿
        继续打工、收益归雇主方（召回早了反而掐断这轮打工时间），永远不判定召回；
        立刻召回 总是召回；等到25/75（小于45min）剩余时间 >45 分钟直接召回；
        其余方式都在分成比例到"雇佣者<=25% 被雇佣者>=75%"终态时召回。"""
        action = getattr(self.cfg.employed, 'action', '等到25/75')
        if action == '让利雇主（不召回）':
            return False
        if action == '立刻召回':
            log('按配置"立刻召回"被雇佣宠物')
            return True
        if action == '等到25/75（小于45min）':
            rem = self.see_employed_remaining(screen)
            if rem is not None:
                secs, _x, _y, _score = rem
                if secs > EMPLOYED_MAX_WAIT_MINUTES * 60:
                    h, m, ss = secs // 3600, (secs % 3600) // 60, secs % 60
                    log(f'剩余时间 {h:02d}:{m:02d}:{ss:02d}'
                        f'（>{EMPLOYED_MAX_WAIT_MINUTES} 分钟），立即召回')
                    return True
        sign = self.see_employed_sign(screen)
        if sign:
            log(f'检测到召回标志（分成比例终态） (score={sign[2]:.2f})')
            return True
        return False

    def _recall_employed(self) -> None:
        """召回被雇佣宠物：点"现在召回"，处理确认按钮，等 employed_end 点 quit 并计数。"""
        # 召回：先点"现在召回"，再处理可能弹出的确认按钮
        for attempt in range(1, NAV_TIMEOUT + 1):
            # 先查确认按钮：召回点击后 confirm 可能延迟弹出，
            # 此时 come_back 已消失，只查 come_back 会永远等不到
            # 两个按钮都是自绘 OCR 定位，不需要控件树快照，只截图
            screen = self.screen()
            confirm = self.see('employed_come_back_confirm', screen)
            if confirm:
                self.click(confirm[0], confirm[1])
                time.sleep(CLICK_INTERVAL)
                break
            back = self.see('employed_come_back', screen)
            if back:
                self.click(back[0], back[1])
            else:
                if attempt == 1 or attempt == NAV_TIMEOUT:
                    log(f'未找到召回/确认按钮，重试 ({attempt}/{NAV_TIMEOUT})')
            time.sleep(CLICK_INTERVAL)
        else:
            raise RuntimeError('出现召回标志但召回/确认按钮未找到')
        # 确认后等待结束界面（新版即打工结算页：可能带「广告任务 · 金币 +N」），
        # 先记结算收益并顺手领广告奖励，再用通用退出逻辑离场并计数。
        end_screen = None
        end_source = None
        for attempt in range(1, NAV_TIMEOUT + 1):
            screen, source = self.snapshot()
            end = self.see('employed_end', screen, source)
            if end:
                log(f'检测到被雇佣结束标志 employed_end (score={end[2]:.2f})')
                end_screen, end_source = screen, source
                break
            if attempt == 1 or attempt == NAV_TIMEOUT:
                log(f'等待 employed_end 出现 ({attempt}/{NAV_TIMEOUT})')
            time.sleep(CLICK_INTERVAL)
        else:
            raise RuntimeError('召回确认后未出现 employed_end')
        try:
            record_session_reward('work', [t for t, *_ in ocr_screen(end_screen)])
        except Exception:
            pass
        got = self.claim_settlement_ad_bonus('（被雇佣召回）')
        if got:
            self._exit_settlement(label='被雇佣召回')
        else:
            self._exit_settlement(end_screen, end_source, label='被雇佣召回')
        count_cross('employed')  # 退出结算页就计数

    def wait_employed_back(self, check_interval: float | None = None) -> None:
        """被雇佣中：按配置 employed.action 决定召回时机（阻塞等到召回条件满足）。

        等到25/75：分成比例到"雇佣者<=25% 被雇佣者>=75%"（宠物分成最高终态）
        才点 employed_come_back 提前召回；
        让利雇主（不召回）：小号工具人模式，不做任何召回（宠物继续打工、收益归雇主方），
        撞上被雇佣的其它任务直接延后重试（raise TaskDeferred）；
        等到25/75（小于45min）：同左，但面板剩余时间 > EMPLOYED_MAX_WAIT_MINUTES
        分钟时不等比例直接召回（剩余 <=45 分钟才继续等到25/75）；
        立刻召回：进面板直接点"现在召回"。
        召回后点 employed_come_back_confirm 确认，等 employed_end 出现点 quit 退出并计数。
        check_interval=None 时用统一配置 schedule.check_interval。
        """
        if getattr(self.cfg.employed, 'action', '') == '让利雇主（不召回）':
            # 让利模式不召回：宠物要留在雇主（大号）那儿继续打工——其它任务撞上
            # 被雇佣时不能阻塞等待（等召回 = 永不满足），直接延后重试。
            # **延后时长按屏幕上真实的"剩余 HH:MM:SS"**：早先写死 YIELD_DEFER_MINUTES
            # （30 分钟）会出现"宠物早回来了、调度器还在等到点"的空转——用户实报
            # "明明空闲了却不打工"，日志里就是被排到 30 分钟后。读不到才用固定值兜底。
            secs: int | None = None
            try:
                secs = self._log_employed_eta(self.screen())
            except Exception:
                secs = None
            if secs and secs > 0:
                wait = int(secs) + 15   # 留 15 秒余量，免得踩在结算/切页的缝上
                note = (f'宠物被雇佣中（让利模式不召回），'
                        f'约 {max(1, round(wait / 60))} 分钟后再试')
            else:
                wait = YIELD_DEFER_MINUTES * 60
                note = (f'宠物被雇佣中（让利模式不召回），{YIELD_DEFER_MINUTES} 分钟后再试'
                        f'（未识别到剩余时间，按兜底）')
            raise TaskDeferred(datetime.now() + timedelta(seconds=wait), note)
        if check_interval is None:
            check_interval = self.check_interval
        last_log_at = 0.0
        eta_logged = False
        while True:
            # 本循环全是 OCR 定位（剩余时间/分成比例/被雇佣中），
            # 不需要控件树快照（dump 一次 1~4s），只截图即可
            screen = self.screen()
            if self.employed_recall_ready(screen):
                break
            if not eta_logged:
                eta_logged = True
                try:
                    self._log_employed_eta(screen)
                except Exception:
                    pass
            # 点击一次被雇佣画面防止设备休眠
            cur = self.see('employed_in', screen)
            if cur:
                self.dev.click(cur[0], cur[1])  # 防休眠点击不记日志
            now = time.monotonic()
            if now - last_log_at >= WAIT_LOG_INTERVAL:
                log('仍在被雇佣中...')
                last_log_at = now
            time.sleep(check_interval)
        self._recall_employed()

    def _detect_work_partner(self, source=None) -> str:
        """识别新版进行中卡片上的伙伴/雇主宠物名（XML `content-desc="伙伴 <宠物名>"`）。
        无伙伴（独自打工）或老版界面返回空串。"""
        try:
            if source is None:
                dev = getattr(self, 'dev', None)
                if dev is None or not hasattr(dev, 'hierarchy'):
                    return ''
                source = dev.hierarchy()
            if source is None:
                return ''
            root = getattr(source, 'root', source)
            if isinstance(root, str):
                import xml.etree.ElementTree as ET
                root = ET.fromstring(root)
            if not hasattr(root, 'iter'):
                return ''
            for el in root.iter():
                desc = (el.attrib.get('content-desc') or '').strip()
                if desc.startswith('伙伴 ') or desc.startswith('伙伴：'):
                    name = desc[3:].strip()
                    if name:
                        return name
        except Exception:
            pass
        return ''

    def _log_employed_eta(self, screen) -> int | None:
        """读取被雇佣剩余时间并写一条供仪表盘 `work_eta()` 消费的进行中登记日志。"""
        secs = self.read_remaining_seconds(screen)
        if secs and secs > 0:
            employer = self._detect_work_partner()
            until = datetime.now() + timedelta(seconds=secs + DEFER_END_MARGIN_SECONDS)
            emp_hint = f'（雇主 {employer}）' if employer else ''
            log(f'检测到正在被雇佣{emp_hint}，预计 {secs} 秒后结束（{until:%H:%M:%S} 收尾）')
        return secs

    def read_remaining_seconds(self, screen=None) -> int | None:
        """OCR 整屏剩余时间倒计时（兼容旧版「剩余 HH:MM:SS」与新版「工作中 44:59」/「制作中 10:00」），
        返回剩余秒数或 None。"""
        if screen is None:
            screen = self.screen()
        rem = parse_activity_remaining(ocr_screen(screen))
        return rem[0] if rem else None

    def detect_busy_remaining(self, attempts: int = BUSY_GATE_ATTEMPTS) -> tuple[str, int] | None:
        """出门检测宠物是否正在打工/学习/冒险/被雇佣中（不等待、不收尾）：
        命中进行中状态则 OCR 剩余时间，返回 (kind, 剩余秒数)；OCR 不到
        剩余时间按 DEFER_FALLBACK_SECONDS 兜底。四种状态都未命中返回 None。
        用于雇佣好友等场景在出发前主动延后，与 wait_busy_end 的阻塞等待互补。
        调用前需已在主页面（内部直接 leave_home）。
        """
        self.leave_home()
        time.sleep(0.5)  # 出门后活动面板有几秒加载延迟
        # 被雇佣优先于打工/学习：新版被雇佣卡片标题带「（被雇佣中）」，但底层面板仍带
        # content-desc="打工中"，卡片倒计时也可能写「制作中/工作中」；
        # 打工优先于学习：新版手工类打工（如缝补帆布包）卡片也写「制作中」，但底层带
        # content-desc="打工中"，正常学习页不会匹配 work_in。
        signs = {'employed_in': 'employed', 'work_in': 'work',
                 'school_in': 'school', 'adventure_in': 'adventure'}
        for attempt in range(1, attempts + 1):
            screen = self.screen()
            for sign, kind in signs.items():
                if self.see(sign, screen):
                    secs = self.read_remaining_seconds(screen)
                    if secs is None:
                        secs = DEFER_FALLBACK_SECONDS
                        log(f'检测到{kind}进行中，未识别到剩余时间，按兜底 {secs} 秒延后')
                    return kind, secs
            if attempt < attempts:
                time.sleep(0.5)
        return None

    def defer_busy_end(self, in_name: str, end_name: str, on_finish, desc: str,
                       encourage: bool = False) -> bool:
        """延时收尾（非阻塞等待）：检测到进行中就 OCR 剩余时间登记 pending，
        返回 True（调用方回主页面，到点由 finish_pending() 收尾计数）；
        检测到已结束则原地走 wait_end 收尾并 on_finish() 计数，返回 False；
        两种状态都检测不到抛 RuntimeError（页面异常，走场景重试）。

        OCR 识别不到剩余时间按 DEFER_FALLBACK_SECONDS 兜底，避免卡死。
        """
        for attempt in range(1, DEFER_DETECTION_ATTEMPTS + 1):
            screen, source = self.snapshot()
            if self.see(end_name, screen, source):
                log(f'{desc}: 已出现结束标志 {end_name}，直接收尾')
                self.wait_end(in_name, end_name, self.check_interval, encourage)
                on_finish()
                return False
            if self.see(in_name, screen, source):
                if encourage:
                    # 鼓励按钮只在进行中页面常驻（结算页没有），登记 pending 离开前就地点击
                    self._encourage_burst()
                secs = self.read_remaining_seconds(screen)
                if secs is None:
                    secs = DEFER_FALLBACK_SECONDS
                    log(f'{desc}: 未识别到剩余时间，按兜底 {secs} 秒后再来收尾')
                partner_hint = ''
                if in_name == 'work_in' and desc in ('打工', '雇佣打工', '独自打工'):
                    partner = self._detect_work_partner(source)
                    if partner:
                        desc = '雇佣打工'
                        partner_hint = f'（伙伴 {partner}）'
                    elif desc == '打工':
                        desc = '独自打工'
                until = datetime.now() + timedelta(seconds=secs + DEFER_END_MARGIN_SECONDS)
                self.pending = {'in_name': in_name, 'end_name': end_name, 'until': until,
                                'on_finish': on_finish, 'desc': desc, 'encourage': encourage}
                log(f'{desc}: 进行中{partner_hint}，预计 {secs} 秒后结束（{until:%H:%M:%S} 收尾），先调度其他任务')
                return True
            if attempt < DEFER_DETECTION_ATTEMPTS:
                time.sleep(CLICK_INTERVAL)
        raise RuntimeError(f'{desc}: 未检测到进行中或结束状态')

    def _encourage_burst(self) -> None:
        """在"鼓励宠物"按钮可见的页面上快速点击 schedule.encourage_times 次。

        按钮在学习/打工进行中页面常驻，结算页实测没有（日志连续 0/50），
        所以非阻塞调度（defer_wait）在登记 pending（正停在进行中页面）时就地点击；
        结算页路径保留调用兜底。按钮不是一直渲染，每轮 see 不到就短等重试，
        最多 times*3 轮防卡死。
        """
        times = int(getattr(self.cfg.schedule, 'encourage_times', 0) or 0)
        if times <= 0:
            return
        clicked = 0
        # 先找旧版/地图气泡上的"鼓励宠物"按钮（位置固定，找到后单轮连点不再重查）
        hit = None
        for _ in range(2):
            hit = self.see('encourage_pet')
            if hit:
                break
            time.sleep(0.1)
        if hit:
            x, y = hit[0], hit[1]
        elif self.see('prop_v2_help'):
            # 新版进行中卡片（outdoor v2）：没有独立"鼓励宠物"按钮，
            # 直接摸卡片右上角宠物头像（位于「工作中/制作中 MM:SS」上方）
            x, y = self.dev.rel(570, 530)
            try:
                screen = self.screen()
                h, w = screen.shape[:2]
                rem = parse_activity_remaining(ocr_screen(screen))
                if rem is not None:
                    # 自己宠物在卡片最右侧（有伙伴时伙伴在左、自己在右）
                    x = max(rem[1], int(w * 0.78))
                    y = max(int(h * 0.35), rem[2] - int(h * 0.055))
            except Exception:
                pass
        else:
            log(f'鼓励宠物: 未找到按钮，跳过（0/{times} 次）')
            return
        for _ in range(times):
            self.click(x, y)
            clicked += 1
            time.sleep(0.1)  # 点击间隔（快速连点）
        log(f'鼓励宠物: 快速点击 {clicked}/{times} 次')

    # 用道具这一步的总预算（秒）。上课/打工刚开始就做，离 pending 收尾还很久，
    # 这点时间顶不到调度器的收尾窗口；超时就放弃本次使用，绝不拖住主流程。
    APPLY_ITEMS_TIMEOUT = 30

    def _wait_prop(self, finder, deadline: float, timeout: float):
        """在 deadline 内轮询 finder()，找到就返回，超时返回 None。"""
        end = min(deadline, time.monotonic() + timeout)
        while time.monotonic() < end:
            hit = finder()
            if hit:
                return hit
            time.sleep(0.6)
        return None

    def _use_v2_session_item(self, kind: str, label: str, cfg, source) -> bool | None:
        """新版进行中卡片（outdoor v2）直出道具栏（outdoor_v2_prop_N）。

        返回 True（用掉 1 个）/ False（卡片有新版道具栏但库存全为 0）/ None（非新版页面，回落旧逻辑）。
        绝不点击库存为 0 的槽位（点 0 库存会弹钻石购买页）。
        """
        v2_slots = items.v2_prop_slots(source)
        if not v2_slots:
            return None
        screen = self.screen()
        if not hasattr(screen, 'shape'):
            return None
        chosen = None
        chosen_stock = None
        for slot in v2_slots:
            x1, y1, x2, y2 = slot['x1'], slot['y1'], slot['x2'], slot['y2']
            # 只裁图标区域（上方 75%，排除底部 '+500金币' 效果文字）读库存数字
            crop_y2 = y1 + max(1, int((y2 - y1) * 0.75))
            crop = screen[y1:crop_y2, x1:x2]
            stock = items.parse_v2_slot_stock([t for t, *_ in ocr_texts(crop)])
            if stock is not None and stock > 0:
                chosen = slot
                chosen_stock = stock
                break
        if chosen is None:
            log(f'道具: 新版道具栏所有道具库存均为 0（或无法识别库存），跳过本次')
            return False
        log(f'道具: 点击新版道具槽 {chosen["desc"]} ({chosen["cx"]}, {chosen["cy"]})'
            f'，当前库存 {chosen_stock}')
        self.click(chosen['cx'], chosen['cy'])
        time.sleep(1.2)
        after_screen = self.screen()
        if hasattr(after_screen, 'shape'):
            x1, y1, x2, y2 = chosen['x1'], chosen['y1'], chosen['x2'], chosen['y2']
            crop_y2 = y1 + max(1, int((y2 - y1) * 0.75))
            after_stock = items.parse_v2_slot_stock(
                [t for t, *_ in ocr_texts(after_screen[y1:crop_y2, x1:x2])])
            if after_stock is not None and after_stock >= chosen_stock:
                log(f'道具: 点完库存未减少（{chosen_stock} → {after_stock}）：'
                    '可能已达本次会话使用上限，跳过')
                return False
            if after_stock is not None:
                log(f'道具: 使用成功，库存 {chosen_stock} → {after_stock}')
        items.record_use(kind, chosen['desc'])
        _day, counts = items.load_usage()
        limit = items.daily_limit(cfg, kind)
        log(f'道具: 今天{label}已用 {counts.get(kind, 0)} 个'
            + (f'（上限 {limit}）' if limit > 0 else '（用完为止）'))
        return True

    def _use_v2_hourglass(self, label: str, cfg, source=None) -> int:
        """新版进行中卡片上的「晨光沙漏」防溢出自动加速（免费自动充能、不计入 8h 疲劳）。

        返回本次实际消耗次数；消耗后若已登记 pending 会同步缩短 pending['until']。
        """
        if not bool(getattr(cfg, 'hourglass_enabled', False)):
            return 0
        if source is None:
            source = self.dev.hierarchy()
        slot = items.v2_hourglass_slot(source)
        if not slot:
            return 0
        screen = self.screen()
        if not hasattr(screen, 'shape'):
            return 0
        x1, y1, x2, y2 = slot['x1'], slot['y1'], slot['x2'], slot['y2']
        crop_y2 = y1 + max(1, int((y2 - y1) * 0.75))
        stock = items.parse_v2_slot_stock(
            [t for t, *_ in ocr_texts(screen[y1:crop_y2, x1:x2])])
        threshold = int(getattr(cfg, 'hourglass_threshold', 80) or 0)
        rem_secs = self.read_remaining_seconds(screen)
        taps = items.compute_hourglass_taps(stock, threshold, rem_secs)
        if taps <= 0:
            if stock is not None:
                log(f'沙漏: 当前库存 {stock}（保留下限 {threshold}，剩余 '
                    f'{(rem_secs // 60) if rem_secs else "?"} 分），本次不加速')
            return 0
        log(f'沙漏: {label}开始自动加速（库存 {stock} > 保留下限 {threshold}，计划点击 {taps} 次）')
        clicked = 0
        for _ in range(taps):
            self.click(slot['cx'], slot['cy'])
            clicked += 1
            time.sleep(0.45)
        time.sleep(0.8)
        after_screen = self.screen()
        after_stock = None
        new_rem = None
        if hasattr(after_screen, 'shape'):
            after_stock = items.parse_v2_slot_stock(
                [t for t, *_ in ocr_texts(after_screen[y1:crop_y2, x1:x2])])
            new_rem = self.read_remaining_seconds(after_screen)
        actual_used = (
            max(0, stock - after_stock)
            if (stock is not None and after_stock is not None)
            else clicked
        )
        if self.pending is not None and (actual_used > 0 or new_rem is not None):
            if new_rem is not None and new_rem > 0:
                self.pending['until'] = datetime.now() + timedelta(
                    seconds=new_rem + DEFER_END_MARGIN_SECONDS)
            elif actual_used > 0:
                self.pending['until'] = max(
                    datetime.now() + timedelta(seconds=10),
                    self.pending['until'] - timedelta(seconds=actual_used * 60),
                )
        log(f'沙漏: {label}加速完成，点击 {clicked} 次'
            + (f'（库存 {stock} → {after_stock}）' if after_stock is not None else '')
            + (f'，新收尾时间 {self.pending["until"]:%H:%M:%S}' if self.pending else ''))
        return actual_used

    def apply_session_items(self, kind: str, on_active_sheet: bool = False) -> bool:
        """上课/打工开始后，用 1 个道具提升表现 + 可选晨光沙漏防溢出加速（见 src/items.py）。

        kind: 'study' | 'work'（学习/打工能用的道具不一样，账也分开记）。
        on_active_sheet=True 表示当前已停在新版进行中卡片页，无需先回主页面再出门。

        兼容两套入口：
        - 新版（outdoor v2）：进行中卡片底部直出 `outdoor_v2_prop_N` 与晨光沙漏；
        - 旧版：出门页活动卡片上的 `prop_card_add`（+）→ 道具面板 → 点居中槽。

        **这个方法绝不抛异常**：调用方紧接着就要把 pending 交给调度器收尾，
        用道具失败只该少喝一杯奶，不该让这一节课/这次打工失败或走恢复链路。
        """
        cfg = self.cfg.items
        want_prop, why = items.can_use(cfg, kind)
        want_hg = bool(getattr(cfg, 'hourglass_enabled', False))
        if not want_prop and not want_hg:
            log(f'道具: {why}，本次不用')
            return False
        label = items.KIND_NAMES.get(kind, kind)
        deadline = time.monotonic() + self.APPLY_ITEMS_TIMEOUT
        try:
            if not on_active_sheet:
                self.ensure_main_page()
                self.leave_home()
            src = self.dev.hierarchy()
            # 新版（outdoor v2）优先：进行中卡片上直出道具槽，免开面板
            used_prop = False
            v2_handled = False
            if want_prop:
                v2_res = self._use_v2_session_item(kind, label, cfg, src)
                if v2_res is not None:
                    used_prop = bool(v2_res)
                    v2_handled = True
            else:
                log(f'道具: {why}，本次只检查沙漏')
                v2_handled = bool(items.v2_hourglass_slot(src) or items.v2_prop_slots(src))
            used_hg = 0
            if want_hg:
                used_hg = self._use_v2_hourglass(label, cfg, src)
            if v2_handled or not want_prop:
                return used_prop or used_hg > 0
            plus = self._wait_prop(lambda: self.see('prop_card_add'), deadline, 8)
            if not plus:
                log(f'道具: {label}卡片上没有「+」（这个活动可能不支持道具），跳过')
                return False
            log(f'道具: 点「+」打开道具面板 ({plus[0]}, {plus[1]})')
            self.click(plus[0], plus[1])

            def _opened():
                if self.see('prop_panel_close'):
                    return 'panel'
                if self.see('prop_purchase_close'):
                    return 'purchase'
                return None

            opened = self._wait_prop(_opened, deadline, 6)
            if opened == 'purchase':
                # **没有可用道具时点「+」会直接弹「购买道具」**（打工实测：没有打工
                # 道具时进的是钻石商店，商品是波波奶茶/元气美式）。这里只关掉走人，
                # 绝不点商品、更不点「购买」。
                log(f'道具: {label}没有可用道具（点「+」直接进了购买页），关掉跳过')
                return False
            if not opened:
                log('道具: 面板没打开，跳过本次')
                return False
            before = items.parse_progress([t for t, *_ in ocr_screen(self.screen())])
            slot = items.pick_slot(self.dev.hierarchy(), self.dev.window_size()[0])
            if not slot:
                log('道具: 面板里没有可用道具（库存空了？），跳过本次')
                return False
            # 只点居中的那个槽 —— 右侧的 prop_exchange_add 是钻石购买入口，绝不碰
            log(f'道具: 点道具槽 {slot["desc"]} ({slot["cx"]}, {slot["cy"]})'
                + (f'，本次已用 {before[0]}/{before[1]}' if before else ''))
            self.click(slot['cx'], slot['cy'])
            time.sleep(1.2)
            after = items.parse_progress([t for t, *_ in ocr_screen(self.screen())])
            if before and after:
                if after[0] <= before[0]:
                    # 「限1杯」的道具在本次会话喝过以后再点，游戏只弹一句
                    # 「本次学习该道具仅能喝1杯」（2026-11-13 真机实测），数字不变。
                    # 所以这条不是错误，只是这一次点空了。
                    log(f'道具: 点完「已喝」没变化（{before[0]} → {after[0]}）：'
                        '这个道具本次会话已经用过（限1杯）或库存空了，跳过')
                    return False
                log(f'道具: 使用成功，本次会话已用 {after[0]}/{after[1]}')
            else:
                # OCR 没读到位数不影响“点下去就生效”这个事实：按用掉记，
                # 日志里标出来便于事后核对（多记一个的代价远小于每天重试）
                log('道具: 未能核对「已喝 N/M」，按已使用记账')
            items.record_use(kind, slot['desc'])
            _day, counts = items.load_usage()
            limit = items.daily_limit(cfg, kind)
            log(f'道具: 今天{label}已用 {counts.get(kind, 0)} 个'
                + (f'（上限 {limit}）' if limit > 0 else '（用完为止）'))
            return True
        except Exception as e:  # noqa: BLE001 - 用道具失败绝不影响主任务
            log(f'道具: 使用失败（不影响{label}）: {e}')
            return False
        finally:
            try:
                # 道具面板（prop_panel_close）或误入的购买页（prop_purchase_close）都要关
                close = self.see('prop_panel_close') or self.see('prop_purchase_close')
                if close:
                    self.click(close[0], close[1])
                    time.sleep(0.8)
            except Exception:  # noqa: BLE001 - 收尾识别失败不挡返回
                pass
            try:
                self.ensure_main_page()
            except Exception as e:  # noqa: BLE001 - 交给调度器的回主页面逻辑
                log(f'道具: 收尾回主页面失败（不影响主任务）: {e}')

    def finish_pending(self) -> bool:
        """pending 到点收尾：回主页面出门，结算页（学习"教师评语"/打工"打工总结"
        （含雇佣好友名称），即 end_name 的"分享"按钮）在出门页面出现——见结算页点 quit
        （落在出门页面，由后续任务继续）、on_finish() 计数，返回 True；
        活动还在进行中（计时误差）时 pend['encourage'] 则先在进行中页面就地鼓励
        （结算页没有鼓励按钮，鼓励主要靠登记 pending 时的就地点击），重新 OCR 剩余时间
        更新 until 并回主页面，返回 False；
        多轮检测既没结算页也没进行中状态时直接丢弃该 pending（不计数）并返回 True——
        不重估时间（识别不到剩余时间会按 60 秒兜底永远卡在重估循环）；结算页若稍后
        真出现，后续主任务出门时会被 wait_busy_end 的结算检测兜底计数。
        无 pending 时直接返回 True。"""
        pend = self.pending
        if pend is None:
            return True
        # 学习/打工/雇佣好友不停留在进行中页面，下一次主任务调度点出门后
        # 才会出现 end 结算页面：先回主页面再出门
        self.ensure_main_page()
        self.leave_home()
        in_progress = False
        for _attempt in range(FINISH_DETECTION_ATTEMPTS):
            screen, source = self.snapshot()
            if pend['end_name'] == 'school_end' and self._dismiss_cert_popup(screen, source):
                continue
            if self.see(pend['end_name'], screen, source):
                log(f"{pend['desc']}: 检测到结算页 {pend['end_name']}，收尾")
                if pend['end_name'] == 'adventure_end':
                    record_adventure_live([t for t, *_ in ocr_screen(screen)])
                elif pend['end_name'] in ('school_end', 'work_end'):
                    # 结算页就在屏幕上：顺手把这次收益记进收益记录页（页面自带
                    # 时间戳去重，重复检测不会记两条）
                    record_session_reward(
                        'school' if pend['end_name'] == 'school_end' else 'work',
                        [t for t, *_ in ocr_screen(screen)])
                    # 学习/打工收尾都在结算页顺手领广告奖励（点 quit 之前）
                    self.claim_settlement_ad_bonus('（收尾）')
                if pend.get('encourage'):
                    # 结算页实测没有鼓励按钮（快速 3 轮不中即放弃），仅作兜底
                    self._encourage_burst()
                self._exit_settlement(screen, source, label=pend['desc'])
                # 点完 quit/back 已落在外层页面：打时间戳标记，同场景下一轮
                # 可以直接点活动入口，省一次 back + 出门（见 adventure.run）
                self._after_pending_go_out_at = time.monotonic()
                self.pending = None
                pend['on_finish']()
                return True
            if self.see(pend['in_name'], screen, source):
                in_progress = True
                break  # 还在进行中（计时误差）：跳出检测，重估收尾时间
            time.sleep(CLICK_INTERVAL)
        if not in_progress:
            # 结算页和进行中状态都没检测到：pending 已陈旧（结算页可能已被其他任务
            # 的出门检测 wait_busy_end/_detect_settlement 顺手收尾计数，或状态丢失）。
            # 丢弃该收尾任务（不计数，避免重复计），继续正常调度
            log(f"{pend['desc']}: 出门后未检测到结算页或进行中状态，"
                f'丢弃该收尾任务（不计数），继续正常调度')
            self.pending = None
            self.ensure_main_page()
            return True
        if pend.get('encourage'):
            # 还在进行中：鼓励按钮在进行中页面常驻，离开前就地点击
            self._encourage_burst()
        secs = self.read_remaining_seconds()
        if secs is None:
            secs = DEFER_FALLBACK_SECONDS
        pend['until'] = datetime.now() + timedelta(seconds=secs + DEFER_END_MARGIN_SECONDS)
        log(f"{pend['desc']}: 尚未结束，重估剩余 {secs} 秒（{pend['until']:%H:%M:%S} 再收尾）")
        self.ensure_main_page()
        return False

    def _defer_busy(self, kind: str, screen) -> bool:
        """出门检测到进行中且 defer_wait 开启：OCR 剩余时间登记 pending 返回 True
        （on_finish 按 kind 交叉计数）；识别不到剩余时间返回 False，回退阻塞等待。
        被雇佣按召回策略处理，不做延时收尾。"""
        if kind == 'employed':
            return False
        secs = self.read_remaining_seconds(screen)
        if secs is None:
            return False
        # 记录 OCR 读取剩余时间的时刻：**必须在鼓励宠物之前**——鼓励点击耗时
        # 不能算进收尾余量（否则估算偏晚：冒险无鼓励所以准，上课/打工有鼓励就晚
        # 鼓励耗时那么多秒）
        read_at = datetime.now()
        names = {'school': ('school_in', 'school_end', '上课'),
                 'work': ('work_in', 'work_end', '打工'),
                 'adventure': ('adventure_in', 'adventure_end', '冒险')}
        in_name, end_name, desc = names[kind]
        partner_hint = ''
        if kind == 'work':
            partner = self._detect_work_partner()
            if partner:
                desc = '雇佣打工'
                partner_hint = f'（伙伴 {partner}）'
            else:
                desc = '独自打工'
        if kind in ('school', 'work'):
            # 鼓励按钮只在进行中页面常驻（结算页没有），登记 pending 离开前就地点击
            self._encourage_burst()
        until = read_at + timedelta(seconds=secs + DEFER_END_MARGIN_SECONDS)
        self.pending = {'in_name': in_name, 'end_name': end_name, 'until': until,
                        'on_finish': lambda k=kind: count_cross(k), 'desc': desc,
                        'encourage': kind in ('school', 'work')}
        log(f'检测到正在{desc}{partner_hint}，预计 {secs} 秒后结束（{until:%H:%M:%S} 收尾），先调度其他任务')
        return True

    def claim_settlement_ad_bonus(self, stage: str = '') -> int:
        """结算页（= 工资明细页）上的「看视频 +N」补贴：**每次打工结束顺手领掉**。

        打工的结算页标题就是「工资明细」，上面带着「看视频 +N」入口（带「限时补贴」
        角标）——不点就白丢一笔。领取实现见 `src/ad_bonus.py`（含广告等待、关闭 X、
        奖励弹层处理）。开关：`schedule.claim_ad_bonus`（默认开；schedule 段在
        `Runner.reload_config()` 里整体替换到各场景，改了下一轮即生效）。

        返回领到的金币数（0 = 没领到/已补贴/开关关闭）。
        **绝不抛异常**：调用方都在收尾路径上（点 quit 之前），不能被广告加载失败、
        网络抖动之类挡住——真要抛了，收尾中断、pending 丢掉、还要走恢复链路。
        """
        if not getattr(getattr(self.cfg, 'schedule', None), 'claim_ad_bonus', True):
            return 0
        try:
            got = claim_ad_bonus(self, tag=f'结算补贴{stage}')
        except Exception as e:  # noqa: BLE001 - 领补贴失败不拦收尾
            log(f'结算补贴{stage}: 领取过程出错（{type(e).__name__}: {e}），继续收尾')
            return 0
        return got

    def _detect_settlement(self, screen, source) -> str | None:
        """出门后的结算页检测（上次活动已结束未收尾，如调度器重启丢失 pending 后，
        点出门直接出现结算页）：兼容旧版（教师评语/打工总结）与新版（再学一次/再次打工/本次获得）；
        都没有但有"分享"按钮（adventure_end）=冒险结算。命中返回 'school'/'work'/'adventure'，否则 None。"""
        results = ocr_screen(screen)
        texts = [t for t, *_ in results]
        has_new_gain = any('本次获得' in t for t in texts)
        is_school = (
            any(('教师评语' in t or '再学一次' in t) for t in texts)
            or (has_new_gain and any(('学分' in t or '结课图鉴' in t) for t in texts))
        )
        if is_school:
            record_session_reward('school', texts)   # 顺手记一次收益（sig 去重）
            # 新版学习结算页可能带冰封「广告任务 · 高钙奶 +1」，当场顺手领掉
            self.claim_settlement_ad_bonus('（结算页）')
            return 'school'
        is_work = (
            any(('打工总结' in t or '再次打工' in t) for t in texts)
            or (has_new_gain and any(('工分' in t or '金币' in t) for t in texts))
        )
        if is_work:
            parsed = parse_session_reward('work', texts)
            is_employed_settle = bool(parsed.get('hired_by'))
            if not is_employed_settle:
                hf_name = getattr(getattr(self.cfg, 'hire_friend', None), 'friend_name', '') or ''
                hf_name = hf_name.strip()
                if hf_name and any(hf_name in t for t in texts):
                    # 打工总结含雇佣好友名称：同时计一次雇佣好友（打工次数由调用方计）
                    n = increment_progress(HIRE_FRIEND_PROGRESS_FILE)
                    log(f'打工总结含雇佣好友 {hf_name}，已计入雇佣好友次数（{n} 次）')
            record_session_reward(
                'work', texts,
                {'location': getattr(getattr(self.cfg, 'work', None), 'location', '')})
            # 结算页就在眼前，当场把「看视频 +N」/「广告任务 · 金币 +N」补贴领掉
            self.claim_settlement_ad_bonus('（被雇佣结算页）' if is_employed_settle else '（结算页）')
            return 'employed' if is_employed_settle else 'work'
        if self.see('adventure_end', screen, source):
            record_adventure_live(texts)
            return 'adventure'
        return None

    def dismiss_career_popup(self, screen=None) -> bool:
        """检测并处理"职业升级/获得新职业"弹窗（出门页/打工面板加载时可能弹出，
        会挡住底层页面）：先连点三次弹窗识别到的坐标（展开/交互），
        再重新截图找对应按钮点击进职业树（职业树无原生返回键），
        连续按系统返回键逐层退出。处理过返回 True（后续导航由调用方决定），
        没有弹窗返回 False。screen 为 None 时重新截图。
        """
        if screen is None:
            screen = self.screen()
        # "你将进阶成为..."（职业升级）或 "神秘人/快去职业树里看看吧"（获得新职业）
        career_upgrading = self.see('career_upgrade', screen)
        career_new_hit = self.see('career_new', screen)
        if not (career_upgrading or career_new_hit):
            return False
        popup_hit = career_upgrading or career_new_hit
        for _tap in range(3):
            self.click(popup_hit[0], popup_hit[1])
            time.sleep(CLICK_INTERVAL)
        # 点三次后界面可能已变化：找按钮必须重新截图（不能复用旧 screen 的 OCR 缓存）。
        # 职业升级按钮是"查看"，获得新职业按钮是"去看看"
        if career_upgrading:
            view = self.see('career_upgrade_view')
            btn_name = '查看'
        else:
            view = self.see('career_new_view')
            btn_name = '去看看'
        if view:
            log(f'检测到{"职业升级" if career_upgrading else "获得新职业"}弹窗，点击"{btn_name}" ({view[0]}, {view[1]})')
            self.click(view[0], view[1])
            time.sleep(CLICK_INTERVAL)
        for _back in range(4):
            self.dev.d.press('back')
            time.sleep(CLICK_INTERVAL)
            if not self.see('career_tree'):
                break
        return True

    def _classify_busy_screen(self, screen) -> tuple[str, bool] | None:
        """判定"出门后这一屏"的状态（只识别、不点击、不等待）。

        返回 (kind, settled)：
          kind ∈ {'school', 'work', 'adventure', 'employed'}；
          settled=True = 命中的是**结算页**（上次活动已结束未收尾，如调度器重启
          丢了 pending 后点出门直接出现结算页），调用方需点 quit 并计数；
          settled=False = 活动还在进行中；
        四种状态都没有返回 None。

        结算页优先：它和进行中页不会同屏，但结算页的 `xxx_end`（分享）也可能
        被 `xxx_in` 的正则误伤，先判结算页口径与 wait_busy_end 原有顺序一致。
        """
        # xpath 定位（分享按钮）source 传 None 按需 dump（结算页是低频路径）
        settle = self._detect_settlement(screen, None)
        if settle:
            return settle, True
        # 顺序约束（2026-12-28 新版被雇佣真机实测证实）：
        #   1. employed_in 必须排在最前：新版被雇佣卡片标题带「（被雇佣中）」，但底层
        #      面板仍有 content-desc="打工中"、卡片倒计时可能写「制作中」或「工作中」，
        #      排在后面会被 school_in / work_in 截胡；
        #   2. work_in 排在 school_in 之前：新版手工类打工（如「缝补帆布包」）倒计时也写
        #      「制作中」，靠底层 content-desc="打工中" 认出打工，避免被 school_in OCR
        #      「制作中」误判成上课；正常学园页不含打工关键词，不会被 work_in 误伤。
        if self.see('employed_in', screen):
            return 'employed', False
        if self.see('work_in', screen):
            return 'work', False
        if self.see('school_in', screen):
            return 'school', False
        if self.see('adventure_in', screen):
            return 'adventure', False
        return None

    def probe_activity_state(self, attempts: int = BUSY_GATE_ATTEMPTS
                             ) -> tuple[str, bool] | None:
        """启动实测：出门看一次"现在到底有没有进行中的活动"（不阻塞、不等待收尾）。

        调度器重启会丢掉内存里的 pending（"正在上课/打工"的登记），重启后宠物
        到底还在不在上课只能**实测**——不实测就只能等第一个主任务出门才发现，
        期间界面还停在上一轮的"进行中"上（用户实报："宠物去上课了，我手动召回，
        停掉调度器再启动，显示还是在上课"）。检测口径与 wait_busy_end 完全一致
        （同一套 `_classify_busy_screen`：职业弹窗、结算页、出门加载延迟都处理），
        区别只有：不阻塞等结束、被雇佣也不等到分成比例。

        返回 (kind, settled) 或 None（当前确实没有进行中的活动）：
          - settled=True：结算页，已点 quit 收尾 → 调用方按 kind 计数；
          - settled=False：活动进行中 → defer_wait 下 `_defer_busy` 已登记 pending
            （到点由 finish_pending 收尾计数），否则调用方按需要处理（本方法不等待）；
          - kind='employed'：被雇佣中，交调用方的召回策略处理（不在此阻塞）。

        调用前需在主页面（内部先 leave_home()）；返回时停在出门页/进行中页，
        由调用方 ensure_main_page() 收尾。
        """
        self.leave_home()
        time.sleep(0.5)  # 出门后活动面板有几秒加载延迟
        for attempt in range(1, attempts + 1):
            screen = self.screen()
            # 职业升级 / 获得新职业弹窗会挡住状态检测：处理完回主页面重新出门
            if self.dismiss_career_popup(screen):
                self.ensure_main_page()
                self.leave_home()
                continue
            if DeviceScenario._dismiss_cert_popup(self, screen):
                screen = self.screen()
            hit = self._classify_busy_screen(screen)
            if hit is None:
                if attempt < attempts:
                    time.sleep(0.5)
                continue
            kind, settled = hit
            if settled:
                settle_names = {'school': '学习', 'work': '打工',
                                'adventure': '冒险', 'employed': '被雇佣'}
                log(f'启动实测: 检测到{settle_names.get(kind, kind)}结算页，点 quit 收尾')
                if kind in ('school', 'work'):
                    # 结算页实测没有鼓励按钮（快速 3 轮不中即放弃），仅作兜底
                    self._encourage_burst()
                DeviceScenario._exit_settlement(self, screen, label='启动实测')
                return kind, True
            if kind == 'employed':
                try:
                    self._log_employed_eta(screen)
                except Exception:
                    pass
                return kind, False
            if self.defer_wait and self._defer_busy(kind, screen):
                return kind, False
            return kind, False
        return None

    def wait_busy_end(self, check_interval: float | None = None,
                      attempts: int = BUSY_GATE_ATTEMPTS) -> str | None:
        """出门后检测是否正在上课/工作/冒险/被雇佣中，是则等待结束并退出；
        若直接出现结算页（上次活动已结束未收尾，如调度器重启丢失 pending 后），
        点 quit 收尾（_detect_settlement：教师评语=学习/打工总结=打工/分享=冒险）。

        返回 'school' / 'work' / 'adventure' / 'employed' / None
        （等完/收尾的是哪种，用于计入对应计数）。
        check_interval=None 时用统一配置 schedule.check_interval；
        attempts: 最多检测次数，默认 BUSY_GATE_ATTEMPTS。
        """
        time.sleep(0.5)
        if check_interval is None:
            check_interval = self.check_interval
        # 整屏 OCR 匹配关键词判断进行中状态（能覆盖全部四种状态，含被雇佣；
        # 之前的 status_banner 区域方案对被雇佣面板不适用）。出门后活动面板
        # 有几秒加载延迟，未匹配到任何状态时重试几次再下结论。
        for attempt in range(1, attempts + 1):
            screen = self.screen()
            # 职业升级 / 获得新职业弹窗：处理后回主页面重新出门，
            # 重新开始本轮检测，避免挡住进行中状态检测
            if self.dismiss_career_popup(screen):
                self.ensure_main_page()
                self.leave_home()
                continue
            if DeviceScenario._dismiss_cert_popup(self, screen):
                screen = self.screen()
            hit = self._classify_busy_screen(screen)
            if hit is None:
                if attempt < attempts:
                    time.sleep(0.5)  # 两轮检测间的等待（原 CLICK_INTERVAL=1s，缩短省时）
                continue
            kind, settled = hit
            # 结算页（上次活动已结束未收尾）：点 quit 收尾并返回对应类型（计数同
            # 等完活动的语义；"打工总结"含雇佣好友名称时 _detect_settlement 已计雇佣）。
            # xpath 定位（分享/quit）source 传 None 按需 dump（结算页是低频路径）
            if settled:
                settle_names = {'school': '学习', 'work': '打工',
                                'adventure': '冒险', 'employed': '被雇佣'}
                log(f'出门后检测到{settle_names.get(kind, kind)}结算页，点 quit 收尾')
                if kind in ('school', 'work'):
                    # 结算页实测没有鼓励按钮（快速 3 轮不中即放弃），仅作兜底
                    self._encourage_burst()
                DeviceScenario._exit_settlement(self, screen, label='结算页')
                if kind == 'employed':
                    # 与 _recall_employed() 保持一致：调用方（work/school/adventure）
                    # 对 finished == 'employed' 不重复调用 count_cross
                    count_cross('employed')
                return kind
            if kind == 'school':
                if self.defer_wait and self._defer_busy('school', screen):
                    return 'school'
                log('检测到正在上课，等待这节课结束...')
                self.wait_end('school_in', 'school_end', check_interval, encourage=True)
                return 'school'
            if kind == 'work':
                if self.defer_wait and self._defer_busy('work', screen):
                    return 'work'
                log('检测到正在打工，等待这次工作结束...')
                self.wait_end('work_in', 'work_end', check_interval, encourage=True)
                return 'work'
            if kind == 'adventure':
                if self.defer_wait and self._defer_busy('adventure', screen):
                    return 'adventure'
                log('检测到正在冒险，等待这次冒险结束...')
                self.wait_end('adventure_in', 'adventure_end', check_interval)
                return 'adventure'
            # kind == 'employed'：被雇佣中，等到召回条件满足（或让利模式延后重试）
            log('检测到被雇佣中，等待召回...')
            self.wait_employed_back()
            return 'employed'
        return None

    def _recheck_busy_after_nav(self, stage: str) -> str | None:
        """出门后入口导航失败（RuntimeError）时重新检测进行中状态。

        出门后活动面板加载有几秒延迟，wait_busy_end 首轮检测窗口可能错过
        正在上课/打工/冒险/被雇佣的状态——此时点活动入口不会进入准备页，
        导航必然超时（见各场景 goto_*）。导航失败说明屏幕早已稳定，重新
        检测一次：命中则等待结束并回主页面，返回等完的类型（由调用方计数）；
        未命中返回 None，由调用方原样抛出导航异常。
        """
        log(f'{stage}: 导航失败，重新检测进行中状态...')
        finished = self.wait_busy_end()
        if finished:
            self.ensure_main_page()
            return finished
        return None
