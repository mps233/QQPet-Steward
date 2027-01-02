"""「新年圆梦 · 好事发生」活动场景单元测试（离线无设备）。"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import scenarios.newyear_event as ny
from src.config import Config, NewYearEventConfig
from src.scenario import DeviceScenario, StatBlocked


def _node(desc: str, bounds: str, cls: str = 'android.widget.Button', text: str = '') -> str:
    return (
        f'<node class="{cls}" text="{text}" content-desc="{desc}" '
        f'bounds="{bounds}" clickable="false" />'
    )


def _wrap(*nodes: str) -> str:
    return '<hierarchy>' + ''.join(nodes) + '</hierarchy>'


EVENT_MAIN_XML = _wrap(
    _node('新年小事', '[84,2165][531,2332]'),
    _node('好运商城', '[550,2165][984,2332]'),
    _node('签到分享', '[1015,279][1080,455]'),
    _node('活动规则', '[1015,465][1080,641]'),
    _node('完成 1 次出门打工，领取奖励', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
    _node('上一个任务', '[101,860][242,1001]'),
    _node('下一个任务', '[504,860][645,1001]'),
    _node('立即领取', '[124,1050][624,1151]'),
    _node('第1天，解锁新年广播操课程图鉴，去完成', '[45,1365][277,1688]', cls='android.widget.FrameLayout'),
    _node('第1天，去完成按钮', '[45,1597][277,1678]'),
    _node('第2天，解锁辞旧大扫除课程图鉴，待解锁', '[298,1365][530,1688]', cls='android.widget.FrameLayout'),
    _node('第2天，待解锁按钮', '[298,1597][530,1678]'),
    _node('第3天，完成做份新年早餐课程，待解锁', '[550,1365][782,1688]', cls='android.widget.FrameLayout'),
    _node('第3天，待解锁按钮', '[550,1597][782,1678]'),
    _node('第3日好礼', '[656,1319][823,1424]'),
    _node('小事完成进度0/7，点击查看圆梦礼盒', '[800,1733][1037,2061]'),
    _node('返回', '[32,96][145,209]'),
)


def test_parse_event_entry():
    xml = _wrap(
        _node('装扮', '[894,108][1020,234]'),
        _node('元旦活动', '[894,282][1020,408]'),
        _node('金币胶囊', '[648,282][849,366]'),
    )
    assert ny.find_event_entry(xml, 1080, 2412) == (957, 345)
    assert ny.find_event_entry(_wrap(_node('装扮', '[894,108][1020,234]')), 1080, 2412) is None


def test_parse_checkin_modal_states():
    xml_unclaimed = _wrap(
        _node('签到分享弹窗蒙层', '[0,0][1080,2412]'),
        _node('第1档，需5元气，已领取', '[147,1274][309,1436]'),
        _node('第2档，需10元气，可领取', '[330,1274][492,1436]'),
        _node('第3档，需15元气，未解锁', '[514,1274][676,1436]'),
        _node('首次分享得5元气值', '[146,1587][529,1706]'),
        _node('领取今日元气值', '[551,1587][934,1706]'),
        _node('关闭', '[504,1814][577,1887]'),
    )
    info = ny.parse_checkin_modal(xml_unclaimed, 1080, 2412)
    assert info['checked_in'] is False
    assert info['checkin_btn'][0] == '领取今日元气值'
    assert info['share_pt'] == (337, 1646)
    assert info['share_desc'] == '首次分享得5元气值'
    assert info['shared_today'] is False
    assert info['close_pt'] == (540, 1850)
    assert [t['state'] for t in info['tiers']] == ['claimed', 'claimable', 'locked']

    xml_share_claimable = xml_unclaimed.replace('领取今日元气值', '已领取').replace('首次分享得5元气值', '立即领取')
    info_sc = ny.parse_checkin_modal(xml_share_claimable, 1080, 2412)
    assert info_sc['checked_in'] is True
    assert info_sc['shared_today'] is False
    assert info_sc['share_pt'] is None
    assert info_sc['share_claim_pt'] == (337, 1646)
    assert info_sc['share_claim_desc'] == '立即领取'

    xml_claimed = xml_unclaimed.replace('领取今日元气值', '已领取').replace('首次分享得5元气值', '立即分享')
    info2 = ny.parse_checkin_modal(xml_claimed, 1080, 2412)
    assert info2['checked_in'] is True
    assert info2['shared_today'] is True
    assert info2['share_pt'] == (337, 1646)
    assert info2['share_claim_pt'] is None


def test_checkin_share_claims_left_button_even_if_shared_flag_true(monkeypatch):
    """分享完成后左侧按钮变为「立即领取」，即使旧进度 shared=True 也应点击领取并顺手领新解锁档位。"""
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    modal_claim_share = _wrap(
        _node('签到分享弹窗蒙层', '[0,0][1080,2412]'),
        _node('第3档，需15元气，已领取', '[460,1274][622,1436]'),
        _node('第4档，需20元气，未解锁', '[643,1274][805,1436]'),
        _node('立即领取', '[146,1587][529,1706]'),
        _node('已领取', '[551,1587][934,1706]'),
        _node('关闭', '[504,1814][577,1887]'),
    )
    modal_tier4_ready = _wrap(
        _node('签到分享弹窗蒙层', '[0,0][1080,2412]'),
        _node('第3档，需15元气，已领取', '[460,1274][622,1436]'),
        _node('第4档，需20元气，可领取', '[643,1274][805,1436]'),
        _node('第5档，需25元气，未解锁', '[827,1274][957,1436]'),
        _node('立即分享', '[146,1587][529,1706]'),
        _node('已领取', '[551,1587][934,1706]'),
        _node('关闭', '[504,1814][577,1887]'),
    )
    modal_all_done = modal_tier4_ready.replace('第4档，需20元气，可领取', '第4档，需20元气，已领取')
    reward_popup = _wrap(_node('关闭奖励弹窗', '[0,0][1080,2412]'))
    # 0: event page -> click 签到分享
    # 1: modal with 立即领取 -> click (337, 1646)
    # 2: modal with 立即分享 & 第4档可领取 -> click tier4 (724, 1355)
    # 3: reward popup -> click dismiss
    # 4: modal all done -> click close (540, 1850)
    # 5: event page
    scen = _make_stub_scenario([
        EVENT_MAIN_XML,
        modal_claim_share,
        modal_tier4_ready,
        reward_popup,
        modal_all_done,
        EVENT_MAIN_XML,
    ])
    st = ny.load_event_state()
    st['checked_in'] = True
    st['shared'] = True
    res = scen._do_checkin_share(st)
    assert res['shared'] is True
    assert res['tiers_claimed'] == 1
    assert (337, 1646) in scen.clicks
    assert (724, 1355) in scen.clicks


def test_parse_daily_task_card():
    card = ny.parse_daily_task_card(EVENT_MAIN_XML, 1080, 2412)
    assert card is not None
    assert card['title'] == '完成 1 次出门打工'
    assert card['state'] == 'claimable'
    assert card['btn_pt'] == (374, 1100)
    assert card['next_pt'] == (574, 930)

    xml_done = _wrap(
        _node('完成 1 次出门打工，已领取', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
        _node('已完成去抽奖', '[124,1050][624,1151]'),
        _node('下一个任务', '[504,860][645,1001]'),
    )
    card_done = ny.parse_daily_task_card(xml_done, 1080, 2412)
    assert card_done['state'] == 'claimed'

    xml_todo = _wrap(
        _node('完成 1 节课程，去完成', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
        _node('去完成', '[124,1050][624,1151]'),
        _node('下一个任务', '[504,860][645,1001]'),
    )
    card_todo = ny.parse_daily_task_card(xml_todo, 1080, 2412)
    assert card_todo['state'] == 'todo'


def test_parse_seven_day_grid():
    grid = ny.parse_seven_day_grid(EVENT_MAIN_XML, 1080, 2412)
    assert len(grid['days']) == 3
    assert grid['days'][0]['course_name'] == '新年广播操'
    assert grid['days'][0]['state'] == 'todo'
    assert grid['days'][0]['btn_pt'] == (161, 1637)
    assert grid['days'][1]['state'] == 'locked'
    assert grid['day3_gift']['claimable'] is False
    assert grid['dream_box']['done_count'] == 0
    assert grid['dream_box']['claimable'] is False

    xml_ready = _wrap(
        _node('第3日好礼，可领取', '[656,1319][823,1424]'),
        _node('小事完成进度7/7，点击查看圆梦礼盒', '[800,1733][1037,2061]'),
    )
    grid2 = ny.parse_seven_day_grid(xml_ready, 1080, 2412)
    assert grid2['day3_gift']['claimable'] is True
    assert grid2['dream_box']['claimable'] is True


def test_state_persistence_and_day_rollover():
    day1 = datetime(2027, 1, 1, 12, 0, 0)
    day2 = day1 + timedelta(days=1)
    st = ny.load_event_state(day1)
    st['checked_in'] = True
    st['shared'] = True
    st['pending_courses'] = ['新年广播操']
    st['dream_box_claimed'] = True
    ny.save_event_state(st)

    st_same = ny.load_event_state(day1)
    assert st_same['checked_in'] is True
    assert st_same['pending_courses'] == ['新年广播操']

    st_next = ny.load_event_state(day2)
    assert st_next['date'] == '2027-01-02'
    assert st_next['checked_in'] is False
    assert st_next['shared'] is False
    assert st_next['pending_courses'] == []
    assert st_next['dream_box_claimed'] is True


def _make_stub_scenario(xml_sequence: list[str], *, see_map: dict | None = None):
    scen = ny.NewYearEventScenario.__new__(ny.NewYearEventScenario)
    scen.cfg = Config(newyear_event=NewYearEventConfig())
    scen.pending = None
    scen.defer_wait = True
    scen.last_run_at = None
    scen.care_fn = lambda: None

    idx = {'i': 0}
    clicks: list[tuple[int, int]] = []

    def dump_hierarchy():
        i = min(idx['i'], len(xml_sequence) - 1)
        return xml_sequence[i]

    def click(x, y):
        clicks.append((x, y))
        idx['i'] += 1

    scen.dev = SimpleNamespace(
        window_size=lambda: (1080, 2412),
        d=SimpleNamespace(dump_hierarchy=dump_hierarchy),
        drag=lambda *a, **kw: None,
    )
    scen.click = click
    scen.clicks = clicks
    scen.ensure_main_page = lambda: None
    scen.go_back = lambda: None
    scen.screen = lambda: None
    see_dict = dict(see_map or {})
    scen.see = lambda name, *a, **kw: see_dict.get(name)
    scen.care_once = lambda: None
    return scen


def test_run_returns_false_when_entry_absent(monkeypatch):
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    main_no_event = _wrap(_node('金币胶囊', '[648,282][849,366]'))
    scen = _make_stub_scenario([main_no_event], see_map={'main_sign': (700, 320, 1.0)})
    assert scen.run() is False
    assert ny.load_event_state()['event_absent_date'] == ny._today_str()


def test_claim_daily_tasks_carousel(monkeypatch):
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    task0 = _wrap(
        _node('完成 1 次出门打工，领取奖励', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
        _node('立即领取', '[124,1050][624,1151]'),
        _node('下一个任务', '[504,860][645,1001]'),
    )
    reward = _wrap(_node('关闭奖励弹窗', '[0,0][1080,2412]'))
    task1 = _wrap(
        _node('完成 1 节课程，去完成', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
        _node('去完成', '[124,1050][624,1151]'),
        _node('下一个任务', '[504,860][645,1001]'),
    )
    task0_done = _wrap(
        _node('完成 1 次出门打工，已领取', '[10,651][737,1201]', cls='android.widget.FrameLayout'),
        _node('已完成去抽奖', '[124,1050][624,1151]'),
        _node('下一个任务', '[504,860][645,1001]'),
    )
    # 0: task0 -> click claim -> 1: reward -> click dismiss -> 2: task1 -> click next -> 3: task0_done
    scen = _make_stub_scenario([task0, reward, task1, task0_done])
    st = ny.load_event_state()
    claimed, all_claimed, _states = scen._claim_daily_tasks(st)
    assert claimed == 1
    assert all_claimed is False
    assert st['need_daily_study'] is True
    assert st['need_daily_work'] is False
    assert scen.clicks[0] == (374, 1100)  # 立即领取
    assert scen.clicks[1] == (540, int(2412 * 0.83))  # 关闭奖励弹窗


def test_run_special_course_starts_and_registers_pending(monkeypatch):
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    main_with_event = _wrap(
        _node('金币胶囊', '[648,282][849,366]'),
        _node('元旦活动', '[894,282][1020,408]'),
    )
    school_ready = _wrap(
        _node('智力', '[73,571][438,701]'),
        _node('去学习', '[745,2153][1015,2272]'),
    )
    # Sequence of XMLs across clicks:
    # 0: main -> click entry
    # 1: event page -> click Day 1 button
    # 2: school page -> click 去学习
    # 3: in class
    scen = _make_stub_scenario(
        [main_with_event, EVENT_MAIN_XML, school_ready, _wrap(_node('学习中', '[745,2153][1015,2272]'))],
    )
    see_calls = {'n': 0}

    def fake_see(name, *a, **kw):
        if name == 'school_in':
            see_calls['n'] += 1
            return (880, 2210, 1.0)
        return None

    scen.see = fake_see

    school_host = DeviceScenario.__new__(DeviceScenario)
    school_host.defer_wait = True
    school_host.pending = None
    school_host.see = lambda name, *a, **kw: None
    school_host.ensure_main_page = lambda: None
    school_host.apply_session_items = lambda *a, **kw: None
    captured_cb = {}

    def fake_defer_busy_end(in_name, end_name, on_finish, desc, encourage=False):
        school_host.pending = {'desc': desc, 'until': datetime.now() + timedelta(minutes=30)}
        captured_cb['fn'] = on_finish
        return True

    school_host.defer_busy_end = fake_defer_busy_end

    # Seed pending course state
    st = ny.load_event_state()
    st['pending_courses'] = ['新年广播操']
    ny.save_event_state(st)

    woken = []
    ok = scen.run_special_course(school_scen=school_host, on_course_finish=lambda name: woken.append(name))
    assert ok is True
    assert school_host.pending is not None
    assert '新年广播操' in school_host.pending['desc']

    # Simulate class finish callback
    monkeypatch.setattr(ny, 'count_cross', lambda kind: None)
    captured_cb['fn']()
    assert woken == ['新年广播操']
    assert ny.load_event_state()['pending_courses'] == []


def test_run_special_course_raises_stat_blocked_on_low_energy(monkeypatch):
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    main_with_event = _wrap(
        _node('金币胶囊', '[648,282][849,366]'),
        _node('元旦活动', '[894,282][1020,408]'),
    )
    school_low = _wrap(
        _node('智力', '[73,571][438,701]'),
        _node('你的宠物体力不足，请回家补充体力', '[100,2150][980,2260]'),
    )
    scen = _make_stub_scenario([main_with_event, EVENT_MAIN_XML, school_low])
    scen._leave_event_page = lambda: None
    cared = []
    scen.care_once = lambda: cared.append(True)
    with pytest.raises(StatBlocked):
        scen.run_special_course()
    assert cared == [True]


def test_settings_validation_for_newyear_event():
    import src.settings as S

    ok, val = S.validate_field('newyear_event.interval_seconds', 1200)
    assert ok and int(val) == 1200
    ok_bad, _ = S.validate_field('newyear_event.interval_seconds', 0)
    assert not ok_bad
    ok_ord, val_ord = S.validate_field('tasks.order', 'daily_gift>newyear_event>care>work')
    assert ok_ord and 'newyear_event' in val_ord
    ok_bool, val_bool = S.validate_field('newyear_event.auto_course', False)
    assert ok_bool and val_bool is False
    ok_draw, val_draw = S.validate_field('newyear_event.auto_draw', True)
    assert ok_draw and val_draw is True
    ok_cd, val_cd = S.validate_field('newyear_event.complete_daily_tasks', False)
    assert ok_cd and val_cd is False


def test_parse_shop_and_draw_safety():
    shop_xml = _wrap(
        _node('99星币1抽', '[68,1783][535,1967]'),
        _node('99钻石1抽', '[547,1783][1014,1967]'),
    )
    assert ny.parse_shop_draw_button(shop_xml, 1080, 2412) == (301, 1875)
    # 绝不误点钻石按钮
    diamond_only = _wrap(_node('99钻石1抽', '[547,1783][1014,1967]'))
    assert ny.parse_shop_draw_button(diamond_only, 1080, 2412) is None

    confirm_star = _wrap(
        _node('关闭', '[0,0][1080,2412]', cls='android.widget.FrameLayout'),
        _node('关闭', '[972,1694][1037,1759]'),
        _node('好运抽奖', '[66,1842][247,2011]', cls='android.widget.ImageView'),
        _node('未同意《好运商店抽奖活动规则》', '[43,2056][184,2175]', cls='android.widget.CheckBox'),
        _node('99星币 支付', '[43,2191][1037,2321]'),
    )
    dlg = ny.parse_draw_confirm_dialog(confirm_star, 1080, 2412)
    assert dlg is not None
    assert dlg['agreed'] is False
    assert dlg['checkbox_pt'] == (113, 2115)
    assert dlg['pay_pt'] == (540, 2256)
    assert dlg['close_pt'] == (1004, 1726)

    # 钻石支付弹窗必须拒付（pay_pt=None）
    confirm_diamond = confirm_star.replace('99星币 支付', '99钻石 支付')
    dlg_d = ny.parse_draw_confirm_dialog(confirm_diamond, 1080, 2412)
    assert dlg_d is not None and dlg_d['pay_pt'] is None

    res_xml = _wrap(
        _node('恭喜获得', '[303,458][777,628]'),
        _node('·飘带舞会 头饰·', '[281,627][788,1081]'),
        _node('立即查看', '[260,1569][820,1710]'),
        _node('关闭', '[472,1770][608,1906]'),
    )
    res = ny.parse_draw_result_modal(res_xml, 1080, 2412)
    assert res == {'prize': '飘带舞会 头饰', 'close_pt': (540, 1838)}


def test_star_coin_draw_batch_198_policy():
    """验证 198 星币凑满 2 抽策略：
    - 常规日：未完成抽奖任务时需满 198 才开抽（上限 2 次），完成后攒币留给明天；
    - 活动最后一天（2027-01-08）：完成后按 99/抽清完剩余星币避免过期。
    """
    plan = ny.NewYearEventScenario.plan_star_coin_draws

    # 常规日、当日抽奖任务未完成、0 抽 → 需 198，最多 2 抽
    ok, need, mx, _ = plan({'need_daily_draw': True, 'draws_today': 0}, today_str='2027-01-03')
    assert (ok, need, mx) == (True, 198, 2)

    # 常规日、已抽 1 次 → 只需再凑 99 补满第 2 抽
    ok, need, mx, _ = plan({'need_daily_draw': True, 'draws_today': 1}, today_str='2027-01-03')
    assert (ok, need, mx) == (True, 99, 1)

    # 常规日、当日抽奖任务已完成 → 不抽，留给明天凑 198
    ok, need, mx, _ = plan({'need_daily_draw': False, 'draws_today': 2}, today_str='2027-01-03')
    assert (ok, mx) == (False, 0)

    # 活动最后一天、抽奖任务已完成 → 按 99 清完所有余币
    ok, need, mx, _ = plan({'need_daily_draw': False, 'draws_today': 2}, today_str='2027-01-08')
    assert (ok, need, mx) == (True, 99, ny.MAX_DRAWS_PER_RUN)

    # 活动最后一天、其余产币任务均已做完、仅剩抽奖任务 → 即使不足 198 也清完 >=99 余币
    ok, need, mx, _ = plan(
        {'need_daily_draw': True, 'draws_today': 0, 'checked_in': True, 'other_daily_todo': False, 'pending_courses': []},
        today_str='2027-01-08',
    )
    assert (ok, need, mx) == (True, 99, ny.MAX_DRAWS_PER_RUN)


def test_star_coin_auto_draw_flow(monkeypatch):
    monkeypatch.setattr(ny.time, 'sleep', lambda _s: None)
    shop_xml = _wrap(
        _node('星币', '[665,110][837,196]'),
        _node('99星币1抽', '[68,1783][535,1967]'),
        _node('99钻石1抽', '[547,1783][1014,1967]'),
        _node('新年小事', '[84,2165][531,2332]'),
        _node('好运商城', '[550,2165][984,2332]'),
    )
    confirm_unchecked = _wrap(
        _node('关闭', '[972,1694][1037,1759]'),
        _node('未同意《好运商店抽奖活动规则》', '[43,2056][184,2175]', cls='android.widget.CheckBox'),
        _node('99星币 支付', '[43,2191][1037,2321]'),
    )
    confirm_checked = confirm_unchecked.replace('未同意', '已同意')
    result_xml = _wrap(
        _node('恭喜获得', '[303,458][777,628]'),
        _node('·破壳快乐 面饰·', '[281,627][788,1081]'),
        _node('关闭', '[472,1770][608,1906]'),
        _node('新年小事', '[84,2165][531,2332]'),
    )

    # 1) 常规日只有 126 星币（< 198）→ 绝不开抽，直接留待凑满 198
    scen_low = _make_stub_scenario([EVENT_MAIN_XML])
    scen_low._read_star_coins = lambda _xml=None: 126
    st_low = ny.load_event_state()
    st_low['need_daily_draw'] = True
    assert scen_low._do_star_coin_draws(st_low, today_str='2027-01-03') == 0
    assert scen_low.clicks == []

    # 2) 常规日凑满 310 星币 → 连抽 2 次即停（绝不花掉第 3 抽的 99，留给明天凑 198）
    # 0: home -> click 好运商城
    # 1: shop (310) -> click 99星币1抽
    # 2: confirm_unchecked -> click checkbox
    # 3: confirm_checked -> click 99星币 支付
    # 4: result_xml -> click 关闭
    # 5: shop (211) -> click 99星币1抽
    # 6: confirm_checked -> click 99星币 支付
    # 7: result_xml -> click 关闭 -> 达到上限 2 抽 -> click 新年小事
    scen = _make_stub_scenario([
        EVENT_MAIN_XML,
        shop_xml, confirm_unchecked, confirm_checked, result_xml,
        shop_xml, confirm_checked, result_xml, shop_xml,
    ])
    balances = iter([310, 310, 211])
    scen._read_star_coins = lambda _xml=None: next(balances, 112)
    st = ny.load_event_state()
    st['need_daily_draw'] = True
    draws = scen._do_star_coin_draws(st, today_str='2027-01-03')
    assert draws == 2
    assert st['draws_today'] == 2
    # 确认点了：99星币1抽 -> 勾选同意 -> 99星币 支付 -> 关闭结果 -> 切回新年小事
    assert scen.clicks.count((301, 1875)) == 2
    assert (113, 2115) in scen.clicks
    assert scen.clicks.count((540, 2256)) == 2
    assert scen.clicks.count((540, 1838)) == 2
    assert (307, 2248) in scen.clicks


def test_runner_prioritizes_school_for_daily_study_task():
    from scenarios.runner import TaskQueueRunner, _QueueTask
    from tests.test_main_choice_priority import _make_runner, _make_tasks

    r = _make_runner(main_order=['work', 'school', 'adventure'])
    ny_scen = ny.NewYearEventScenario.__new__(ny.NewYearEventScenario)
    ny_scen.cfg = Config(newyear_event=NewYearEventConfig(enabled=True, complete_daily_tasks=True))
    r.newyear_event = ny_scen

    st = ny.load_event_state()
    st['need_daily_study'] = True
    st['need_daily_work'] = False
    ny.save_event_state(st)

    tasks = _make_tasks(('work', 'school', 'adventure', 'newyear_event'))
    # work 在 main_order 最前面，但因为每日任务需要上课，优先返回 school
    assert r._select_main_choice(tasks, {}) == 'school'

    # 每日任务完成后恢复原 main_order（work 优先）
    st['need_daily_study'] = False
    ny.save_event_state(st)
    assert r._select_main_choice(tasks, {}) == 'work'
