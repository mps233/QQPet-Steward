"""QQ 原生转发/分享选人页公共操作（福袋「分享金币翻倍」与「每日分享领金币」共用）。

官方 pet_home.apk 中两处分享都调用同一套原生链路：
  1. `QQUIModule.openChooseFriendPage` 拉起 QQ 选人页（最近聊天 + 顶部搜索框）；
  2. 选定好友/群/我的电脑后，`AIProductModule.shareArkToFriend` 弹出「发送给 XXX」确认弹窗；
  3. 点击「发送」后回到 QQ 宠物（部分 QQ 版本会先弹「已发送 → 返回QQ宠物」）。

安全底线：
  - 目标联系人必须明确非空；
  - 先在最近聊天直接找，找不到再走顶部搜索框（匹配结果时严格跳过 EditText 与界面控制文案）；
  - 仍找不到立刻取消退出，绝不乱点其他联系人。
"""
from __future__ import annotations

import html
import re
import time
from typing import Callable

from src.progress import log

# QQ 选人页里不是联系人的界面控件文字（避免误把标题/按钮当成好友点下去）
SHARE_CHROME_TEXTS = frozenset({
    '取消', '搜索', '多选', '发送', '确定', '返回', '关闭', '完成', '清空',
    '最近聊天', '创建新聊天', '更多联系人', '选择一个聊天', '发送给',
    '常用联系人', '好友', '群聊', '联系人', '我的好友', '分享', '转发',
})
SHARE_DIALOG_WAIT_STEPS = 6


def resolve_share_target(cfg, *preferred: str) -> str:
    """统一解析全局 QQ 分享对象（福袋双倍、每日分享、好事发生共用）。

    新前端通过统一入口写入 `gift_bag.share_target` 并清空其余旧覆盖字段；
    仍依次兼容历史配置中单独填在 `daily_share.share_target` / `newyear_event.share_target` 的值。
    """
    gb = getattr(cfg, 'gift_bag', None)
    ds = getattr(cfg, 'daily_share', None)
    ev = getattr(cfg, 'newyear_event', None)
    for raw in (
        *preferred,
        getattr(gb, 'share_target', '') if gb else '',
        getattr(ds, 'share_target', '') if ds else '',
        getattr(ev, 'share_target', '') if ev else '',
    ):
        s = str(raw or '').strip()
        if s:
            return s
    return ''


def iter_xml_nodes(xml: str):
    """解析 hierarchy XML 的节点，产出 `(raw_node, text, desc, (x1, y1, x2, y2))`。"""
    for m in re.finditer(r'<node[^>]*>', xml):
        node = m.group(0)
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        if not b:
            continue
        x1, y1, x2, y2 = (int(b.group(i)) for i in (1, 2, 3, 4))
        if x2 <= x1 or y2 <= y1:
            continue
        tm = re.search(r'text="([^"]*)"', node)
        dm = re.search(r'content-desc="([^"]*)"', node)
        yield (
            node,
            html.unescape(tm.group(1)) if tm else '',
            html.unescape(dm.group(1)) if dm else '',
            (x1, y1, x2, y2),
        )


def find_recipient(xml: str, target: str) -> tuple[int, int] | None:
    """在 QQ 分享/转发选人页找目标联系人（好友备注/昵称/群聊名/我的电脑）。"""
    want = target.strip()
    if not want:
        return None
    want_low = want.lower()
    exact: tuple[int, int] | None = None
    fuzzy: tuple[int, tuple[int, int]] | None = None
    for node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
        if 'EditText' in node:
            continue
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        for raw in (text, desc):
            s = raw.strip()
            if not s or s in SHARE_CHROME_TEXTS:
                continue
            s_low = s.lower()
            if s_low == want_low:
                exact = (cx, cy)
                break
            if want_low in s_low and len(s) <= len(want) + 24:
                if s.startswith('发送给') or s.startswith('分享给'):
                    continue
                score = len(s) - len(want)
                if fuzzy is None or score < fuzzy[0]:
                    fuzzy = (score, (cx, cy))
        if exact is not None:
            return exact
    return fuzzy[1] if fuzzy is not None else None


def find_search_box(xml: str) -> tuple[int, int] | None:
    """找 QQ 选人页顶部的搜索框（EditText 或「搜索」标签）。"""
    fallback: tuple[int, int] | None = None
    for node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if 'EditText' in node and cy < 1000:
            return (cx, cy)
        for raw in (text, desc):
            s = raw.strip()
            if s == '搜索' and cy < 1000:
                return (cx, cy)
            if '搜索' in s and len(s) <= 12 and cy < 1000:
                fallback = fallback or (cx, cy)
    return fallback


def find_confirm_send(xml: str) -> tuple[int, int] | None:
    """找 QQ 转发确认弹窗里的「发送」按钮。"""
    has_dialog_cue = False
    fallback_ok: tuple[int, int] | None = None
    for node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
        if 'EditText' in node:
            continue
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        for raw in (text, desc):
            s = raw.strip()
            if not s:
                continue
            if s == '发送' or re.fullmatch(r'发送\(\d+\)', s):
                return (cx, cy)
            if '发送给' in s or s == '取消':
                has_dialog_cue = True
            if s == '确定':
                fallback_ok = (cx, cy)
    return fallback_ok if has_dialog_cue else None


def find_return_to_pet(xml: str) -> tuple[int, int] | None:
    """部分 QQ 版本发送 Ark 后会弹「已发送」对话框，带「返回…」按钮。"""
    has_sent_cue = False
    ret_pt: tuple[int, int] | None = None
    for _node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        for raw in (text, desc):
            s = raw.strip()
            if not s:
                continue
            if '已发送' in s or '留在QQ' in s or '留在 QQ' in s:
                has_sent_cue = True
            if s.startswith('返回') and len(s) <= 12 and s != '返回':
                ret_pt = ret_pt or (cx, cy)
    return ret_pt if has_sent_cue else None


def find_share_reward_dismiss(xml: str) -> tuple[int, int] | None:
    """官方分享领奖成功遮罩：content-desc="点击空白处退出"（福袋双倍与每日分享共用）。"""
    for _node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
        if desc == '点击空白处退出' or text == '点击空白处退出':
            return ((x1 + x2) // 2, (y1 + y2) // 2)
    return None


def input_share_query(scenario, target: str, log_prefix: str = '分享: ') -> bool:
    """往 QQ 选人页搜索框输入目标名称（优先 u2 send_keys，支持中文）。"""
    d = getattr(scenario.dev, 'd', None)
    if d is None:
        return False
    send_keys = getattr(d, 'send_keys', None)
    if callable(send_keys):
        try:
            send_keys(target, clear=True)
            return True
        except TypeError:
            try:
                send_keys(target)
                return True
            except Exception as e:
                log(f'{log_prefix}分享搜索输入失败（{e}）')
        except Exception as e:
            log(f'{log_prefix}分享搜索输入失败（{e}）')
    set_ime = getattr(d, 'set_fastinput_ime', None)
    if callable(set_ime):
        try:
            set_ime(True)
            d.send_keys(target)
            return True
        except Exception as e:
            log(f'{log_prefix}启用 FastInputIME 输入失败（{e}）')
    return False


def exit_share_picker(
    scenario,
    is_back_fn: Callable[[str], bool],
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """安全退出 QQ 分享选人/搜索页，回到 QQ 宠物界面。"""
    for _ in range(3):
        xml = scenario.dev.d.dump_hierarchy()
        if is_back_fn(xml):
            return
        cancel_pt = None
        for _node, text, desc, (x1, y1, x2, y2) in iter_xml_nodes(xml):
            if (text == '取消' or desc == '取消') and x2 - x1 < 300 and y2 - y1 < 300:
                cancel_pt = ((x1 + x2) // 2, (y1 + y2) // 2)
                break
        if cancel_pt is not None:
            scenario.click(*cancel_pt)
        else:
            scenario.go_back()
        sleep_fn(0.8)


def pick_and_send_qq_share(
    scenario,
    picker_xml: str,
    target: str,
    *,
    log_prefix: str = '分享: ',
    is_back_fn: Callable[[str], bool],
    early_done_fn: Callable[[str], bool] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, bool]:
    """在已打开的 QQ 选人页里选定 `target` 并确认发送。

    返回 `(sent, early_done)`：
      - `sent=True` 表示已成功触发发送（或跳过确认直接完成）；
      - `early_done=True` 表示在等发送确认期间就命中了 `early_done_fn`（调用方无需再等奖励页）。
    """
    xml = picker_xml
    pt = find_recipient(xml, target)
    if pt is None:
        search_pt = find_search_box(xml)
        if search_pt is not None:
            log(f'{log_prefix}最近列表未见「{target}」，通过搜索框查找')
            scenario.click(search_pt[0], search_pt[1])
            sleep_fn(0.8)
            if input_share_query(scenario, target, log_prefix=log_prefix):
                for _ in range(2):
                    sleep_fn(1.2)
                    xml = scenario.dev.d.dump_hierarchy()
                    pt = find_recipient(xml, target)
                    if pt is not None:
                        break
    if pt is None:
        log(f'{log_prefix}分享列表中未找到「{target}」，取消分享（绝不乱发）')
        exit_share_picker(scenario, is_back_fn, sleep_fn=sleep_fn)
        return False, False

    log(f'{log_prefix}选择分享对象「{target}」({pt[0]}, {pt[1]})')
    scenario.click(pt[0], pt[1])

    for _ in range(SHARE_DIALOG_WAIT_STEPS):
        sleep_fn(1.0)
        xml = scenario.dev.d.dump_hierarchy()
        send_pt = find_confirm_send(xml)
        if send_pt is not None:
            log(f'{log_prefix}确认发送分享 ({send_pt[0]}, {send_pt[1]})')
            scenario.click(send_pt[0], send_pt[1])
            return True, False
        if early_done_fn is not None and early_done_fn(xml):
            return True, True

    log(f'{log_prefix}选择「{target}」后未见发送确认弹窗，退出分享流程')
    exit_share_picker(scenario, is_back_fn, sleep_fn=sleep_fn)
    return False, False
