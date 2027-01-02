"""新版宠物学园 & 职业小镇（outdoor v2）离线单元测试。

全部输入取自 2026-12 一加 9 Pro 真机实测截图与控件树，不连设备、不加载 OCR 模型。
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
import numpy as np
import pytest

from scenarios import school, work
from src import items
from src.hire_quota import duration_minutes
from src.ocr import parse_activity_remaining
from src.progress import course_seconds
from src.scenario import DeviceScenario, parse_session_reward
from src.settings import validate_field


class _FakeSource:
    def __init__(self, xml: str):
        self.root = ET.fromstring(xml)


class TestActivityCountdown:
    """新版进行中卡片倒计时：'工作中44:59' / '制作中 10:00'，且不能误把系统时钟当倒计时。"""

    def test_v2_work_countdown_merged_token(self):
        rows = [
            ('10:21', 219, 62, 1.0),          # 顶部状态栏系统时间，必须跳过
            ('云朵梦舍', 537, 276, 1.0),
            ('工作中44:59', 810, 1131, 0.97),
        ]
        hit = parse_activity_remaining(rows)
        assert hit is not None
        assert hit[0] == 44 * 60 + 59

    def test_v2_school_countdown_split_tokens(self):
        rows = [
            ('10:06', 219, 62, 1.0),
            ('制作中', 740, 1131, 0.98),
            ('09:39', 860, 1131, 0.99),
        ]
        hit = parse_activity_remaining(rows)
        assert hit is not None
        assert hit[0] == 9 * 60 + 39

    def test_status_bar_clock_alone_is_ignored(self):
        rows = [('10:21', 219, 62, 1.0), ('宠物职业小镇', 540, 160, 1.0)]
        assert parse_activity_remaining(rows) is None

    def test_legacy_hms_still_works(self):
        rows = [('10:21', 219, 62, 1.0), ('剩余 00:44:00', 540, 1200, 0.99)]
        hit = parse_activity_remaining(rows)
        assert hit is not None
        assert hit[0] == 44 * 60


class TestV2SettlementParse:
    """新版学习/打工结算页（恭喜完成 / 本次获得 / 再学一次 / 再次打工）。"""

    def test_v2_school_settlement(self):
        texts = [
            '10:07', '恭喜亮成', '2026/12/26 10:06', '基础跨栏', 'A+',
            '本次获得', '结课图鉴', '学分+10', '力量+6', '分享', '再学一次',
        ]
        r = parse_session_reward('school', texts)
        assert r['course'] == '基础跨栏'
        assert r['grade'] == 'A+'
        assert r['credits'] == 10
        assert r['attrs'] == {'力量': 6}
        assert r['coins'] is None
        assert r['workpoints'] is None

    def test_v2_work_settlement(self):
        texts = [
            '10:14', '恭喜完成', '2026 / 12 / 26 10:13', '整理义卖摊', '非常好',
            '本次获得', '工分 +41', '金币 +341', '分享', '再次打工',
        ]
        r = parse_session_reward('work', texts)
        assert r['job'] == '整理义卖摊'
        assert r['workpoints'] == 41
        assert r['coins'] == 341
        assert r['credits'] is None


class TestV2SchoolHelpers:
    """新版宠物学园阶段识别 & 网格卡片解析。"""

    def test_detect_stage_university_scholar(self):
        rows = [
            ('进修学院', 540, 260, 0.99),
            ('大学者 III', 540, 360, 0.98),
            ('学分 661/6120', 540, 500, 0.99),
        ]
        assert school.SchoolScenario._detect_stage(rows) == '进修学院'

    def test_v2_course_cards_extraction(self):
        # 必须覆盖真实 uiautomator2 PageSource.parse 产物：tag 为类名、class 属性缺失
        xml = """
        <hierarchy>
          <androidx.recyclerview.widget.RecyclerView bounds="[33,701][1048,1864]">
            <android.widget.FrameLayout bounds="[33,701][1048,1719]">
              <android.widget.FrameLayout bounds="[399,747][687,1194]" />
              <android.widget.FrameLayout bounds="[79,747][367,1194]" />
              <android.widget.FrameLayout bounds="[720,747][1008,1194]" />
              <android.widget.FrameLayout bounds="[79,1226][367,1673]" />
            </android.widget.FrameLayout>
          </androidx.recyclerview.widget.RecyclerView>
          <androidx.recyclerview.widget.RecyclerView bounds="[180,2120][712,2304]">
            <android.widget.FrameLayout bounds="[180,2120][485,2304]">
              <android.widget.Button bounds="[180,2150][304,2274]" />
            </android.widget.FrameLayout>
          </androidx.recyclerview.widget.RecyclerView>
        </hierarchy>
        """
        cards = school.SchoolScenario._v2_course_cards(_FakeSource(xml))
        assert cards == [
            (79, 747, 367, 1194),
            (399, 747, 687, 1194),
            (720, 747, 1008, 1194),
            (79, 1226, 367, 1673),
        ]

    def test_choose_best_v2_course_hidden_career_vs_no_hidden_career(self):
        """收益优先 vs 结课图鉴优先：有紫边隐藏职业课优先高收益，未解锁时无缝退化为普通课。"""
        # 中级学园（已解锁梦境旅人）：2 短 + 3 普通长(+5) + 1 紫边职业专属长(+6, 已结课)
        mid_with_career = [
            {'idx': 0, 'mins': 20, 'completed': False, 'name': '引雷魔法入门', 'reward': 2},
            {'idx': 1, 'mins': 20, 'completed': False, 'name': '逻辑密码拼图', 'reward': 2},
            {'idx': 2, 'mins': 60, 'completed': False, 'name': '月相周期观测', 'reward': 5},
            {'idx': 3, 'mins': 60, 'completed': True, 'name': '显微切片观察', 'reward': 5},
            {'idx': 4, 'mins': 60, 'completed': True, 'name': '磁力线观测', 'reward': 5},
            {'idx': 5, 'mins': 60, 'completed': True, 'name': '梦境空间穿行', 'reward': 6},
        ]
        # 收益优先：哪怕紫边专属课已结课，仍选 +6 重修
        b_rew = school.choose_best_v2_course(mid_with_career, '长课', '收益优先')
        assert b_rew is not None and b_rew['name'] == '梦境空间穿行'
        # 结课图鉴优先：先把未结课的普通长课上满
        b_cat = school.choose_best_v2_course(mid_with_career, '长课', '结课图鉴优先')
        assert b_cat is not None and b_cat['name'] == '月相周期观测'

        # 未解锁隐藏职业（无第 6 张，普通长课同为 +5）：两种策略都自然选未结课普通课
        mid_no_career = mid_with_career[:5]
        assert school.choose_best_v2_course(mid_no_career, '长课', '收益优先')['name'] == '月相周期观测'
        assert school.choose_best_v2_course(mid_no_career, '长课', '结课图鉴优先')['name'] == '月相周期观测'

        # 全部普通长课也已结课 → 两种策略都回退首张长课重修
        mid_all_done = [{**c, 'completed': True} for c in mid_no_career]
        assert school.choose_best_v2_course(mid_all_done, '长课', '收益优先')['name'] == '月相周期观测'

    def test_v2_select_short_prefers_uncompleted_across_three_short_cards(self, monkeypatch):
        """高级学园 3 短课 + 3 长课：卡0已结课、卡1未结课 → 挑卡1，不误跳到长课。"""
        cards_info = [
            (30, True, '西餐摆盘美学', 30),
            (30, False, '针线缝制课', 30),
            (30, False, '家具工艺入门', 30),
            (90, True, '室内造景', 80),
            (90, True, '机械结构维修', 80),
            (90, True, '综合体能训练', 80),
        ]
        s = school.SchoolScenario.__new__(school.SchoolScenario)
        s.attribute = '力量'
        s.duration = '短课'
        s.strategy = '收益优先'
        s._stage = None
        s._session_kind = '短课'
        s._detected_duration = None
        s.dev = type('Dev', (), {'hierarchy': lambda self: None})()
        clicked = []
        s.screen = lambda: __import__('numpy').zeros((200, 200, 3), dtype='uint8')
        s.see = lambda name, *a, **kw: (540, 640)
        s.click = lambda x, y: clicked.append((x, y))
        s.handle_low_stat_dialog = lambda: None
        card_bounds = [
            (100, 700, 300, 1100),
            (400, 700, 600, 1100),
            (700, 700, 900, 1100),
            (100, 1200, 300, 1600),
            (400, 1200, 600, 1600),
            (700, 1200, 900, 1600),
        ]
        s._v2_course_cards = lambda src: card_bounds
        state = {'idx': 3}
        orig_click = s.click
        def _click(x, y):
            orig_click(x, y)
            for i, (x1, y1, x2, y2) in enumerate(card_bounds):
                if x1 <= x <= x2 and y1 <= y <= y2:
                    state['idx'] = i
        s.click = _click
        s._read_v2_bottom_detail = lambda screen=None, source=None: cards_info[state['idx']]
        monkeypatch.setattr(school, 'ocr_texts', lambda img: [('高级学园5年级', 540, 360, 0.99)])
        monkeypatch.setattr(school.time, 'sleep', lambda _: None)
        saved = {}
        monkeypatch.setattr(school, 'set_current_school', lambda st: saved.setdefault('stage', st))
        monkeypatch.setattr(school, 'set_current_school_duration', lambda d: saved.setdefault('dur', d))
        monkeypatch.setattr(school, 'set_current_school_course', lambda n, a, k, c: saved.update(
            course=n, attr=a, kind=k, done=c))

        s._select_course_v2(source=None)
        assert state['idx'] == 1
        assert saved == {
            'stage': '高级学园',
            'dur': '30分钟',
            'course': '针线缝制课',
            'attr': '力量',
            'kind': '短课',
            'done': False,
        }

    def test_v2_select_short_falls_back_to_card0_when_all_short_completed(self, monkeypatch):
        """进修学院 2 短课均已结课 + 4 长课未结课：选短课时遇到长课立即停扫，回退卡0进阶重修。"""
        cards_info = [
            (45, True, '下午茶席美学', 5),
            (45, True, '黑白影像美学', 5),
            (135, False, '绘本分镜', 12),
            (135, False, '舞台礼服设计', 12),
        ]
        s = school.SchoolScenario.__new__(school.SchoolScenario)
        s.attribute = '魅力'
        s.duration = '短课'
        s.strategy = '收益优先'
        s._stage = None
        s._session_kind = '短课'
        s._detected_duration = None
        s.dev = type('Dev', (), {'hierarchy': lambda self: None})()
        s.screen = lambda: __import__('numpy').zeros((200, 200, 3), dtype='uint8')
        s.see = lambda name, *a, **kw: (820, 640)
        s.handle_low_stat_dialog = lambda: None
        card_bounds = [
            (100, 700, 300, 1100),
            (400, 700, 600, 1100),
            (700, 700, 900, 1100),
            (100, 1200, 300, 1600),
        ]
        s._v2_course_cards = lambda src: card_bounds
        state = {'idx': 1}
        def _click(x, y):
            for i, (x1, y1, x2, y2) in enumerate(card_bounds):
                if x1 <= x <= x2 and y1 <= y <= y2:
                    state['idx'] = i
        s.click = _click
        s._read_v2_bottom_detail = lambda screen=None, source=None: cards_info[state['idx']]
        monkeypatch.setattr(school, 'ocr_texts', lambda img: [('进修学院', 540, 260, 0.99)])
        monkeypatch.setattr(school.time, 'sleep', lambda _: None)
        saved = {}
        monkeypatch.setattr(school, 'set_current_school', lambda st: None)
        monkeypatch.setattr(school, 'set_current_school_duration', lambda d: saved.setdefault('dur', d))
        monkeypatch.setattr(school, 'set_current_school_course', lambda n, a, k, c: saved.update(
            course=n, done=c))

        s._select_course_v2(source=None)
        assert state['idx'] == 0
        assert saved == {'dur': '45分钟', 'course': '下午茶席美学', 'done': True}

    def test_v2_select_long_scrolls_to_find_7th_hidden_career_course(self, monkeypatch):
        """高级学园 3短+3长+下滑第7张紫边专属课(+10)：收益优先自动下滑选中第7张。"""
        top_cards = [
            (30, False, '复合魔法结界', 3),
            (30, False, '立体展开推演', 3),
            (30, False, '声波共振实验', 3),
            (90, False, '几何结构推演', 8),
            (90, False, '植物嫁接培育', 8),
            (90, False, '星月周期模拟', 8),
        ]
        seventh = (90, False, '多层梦境编织', 10)
        s = school.SchoolScenario.__new__(school.SchoolScenario)
        s.attribute = '智力'
        s.duration = '长课'
        s.strategy = '收益优先'
        s._stage = None
        s._session_kind = '长课'
        s._detected_duration = None
        state = {'scrolled': False, 'selected': top_cards[0]}
        card_bounds = [
            (100, 700, 300, 1100),
            (400, 700, 600, 1100),
            (700, 700, 900, 1100),
            (100, 1200, 300, 1600),
            (400, 1200, 600, 1600),
            (700, 1200, 900, 1600),
        ]
        scrolled_bounds = [
            (100, 700, 300, 1100),
            (400, 700, 600, 1100),
            (700, 700, 900, 1100),
            (100, 1200, 300, 1600),  # 第 7 张落到底行左侧
        ]
        def _drag(x1, y1, x2, y2, dur):
            state['scrolled'] = (y2 < y1)
        s.dev = type('Dev', (), {'hierarchy': lambda self: None, 'drag': staticmethod(_drag)})()
        s.screen = lambda: __import__('numpy').zeros((2000, 1080, 3), dtype='uint8')
        s.see = lambda name, *a, **kw: (280, 640)
        s.handle_low_stat_dialog = lambda: None
        s._v2_course_cards = lambda src: scrolled_bounds if state['scrolled'] else card_bounds
        def _click(x, y):
            if not state['scrolled']:
                for i, (x1, y1, x2, y2) in enumerate(card_bounds):
                    if x1 <= x <= x2 and y1 <= y <= y2:
                        state['selected'] = top_cards[i]
            else:
                if 100 <= x <= 300 and 1200 <= y <= 1600:
                    state['selected'] = seventh
        s.click = _click
        s._read_v2_bottom_detail = lambda screen=None, source=None: state['selected']
        def _fake_ocr(img):
            if img.shape[0] == 1000:
                return [('高级学园5年级', 540, 360, 0.99)]
            return [('多层梦境编织', 200, 500, 0.99)] if state['scrolled'] else [('复合魔法结界', 200, 200, 0.99)]
        monkeypatch.setattr(school, 'ocr_texts', _fake_ocr)
        monkeypatch.setattr(school.time, 'sleep', lambda _: None)
        saved = {}
        monkeypatch.setattr(school, 'set_current_school', lambda st: None)
        monkeypatch.setattr(school, 'set_current_school_duration', lambda d: saved.setdefault('dur', d))
        monkeypatch.setattr(school, 'set_current_school_course', lambda n, a, k, c: saved.update(
            course=n, done=c))

        s._select_course_v2(source=None)
        assert state['scrolled'] is True
        assert state['selected'][2] == '多层梦境编织'
        assert saved == {'dur': '90分钟', 'course': '多层梦境编织', 'done': False}

    def test_parse_v2_grade_dropdown_and_trigger(self):
        """黑板下拉触发区定位与下拉面板已解锁/带锁格子解析。"""
        import xml.etree.ElementTree as ET
        xml = """
        <hierarchy>
          <node class="android.widget.FrameLayout" bounds="[0,0][1080,2412]">
            <node class="android.widget.FrameLayout" bounds="[189,266][891,482]">
              <node class="android.widget.ImageView" bounds="[189,266][891,482]" />
              <node class="android.widget.ImageView" bounds="[360,336][563,406]" />
              <node class="android.widget.ImageView" bounds="[574,315][650,428]" />
              <node class="android.widget.ImageView" bounds="[660,342][719,401]" />
            </node>
            <node class="android.widget.FrameLayout" bounds="[0,0][1080,2412]">
              <node class="android.widget.Button" content-desc="返回" bounds="[0,0][1080,2412]" />
              <node class="android.widget.FrameLayout" bounds="[65,471][1015,1000]">
                <node class="android.widget.FrameLayout" bounds="[405,514][675,617]">
                  <node class="android.widget.FrameLayout" bounds="[473,543][608,587]" />
                </node>
                <node class="android.widget.FrameLayout" bounds="[108,514][378,617]">
                  <node class="android.widget.FrameLayout" bounds="[180,543][305,587]" />
                </node>
                <node class="android.widget.FrameLayout" bounds="[108,644][378,747]">
                  <node class="android.widget.FrameLayout" bounds="[140,673][303,717]" />
                  <node class="android.widget.ImageView" bounds="[303,676][346,714]" />
                </node>
              </node>
            </node>
          </node>
        </hierarchy>
        """
        src = type('Src', (), {'root': ET.fromstring(xml)})()
        assert school._find_v2_grade_dropdown_trigger(src, 1080, 2412) == (689, 371)
        items = school._parse_v2_grade_dropdown(src, 1080, 2412)
        assert len(items) == 3
        assert [it['idx'] for it in items] == [0, 1, 2]
        assert [it['locked'] for it in items] == [False, False, True]
        assert items[0]['center'] == (243, 565)
        assert items[1]['center'] == (540, 565)

    def test_choose_best_v2_catalog_course(self):
        """跨学园补图鉴：过滤已结课与锁课，最短课时优先、靠前优先。"""
        cands = [
            {'idx': 0, 'mins': 10, 'completed': True, 'locked': False, 'name': '已结短课'},
            {'idx': 1, 'mins': 10, 'completed': False, 'locked': True, 'name': '锁定短课'},
            {'idx': 2, 'mins': 30, 'completed': False, 'locked': False, 'name': '未结长课'},
            {'idx': 3, 'mins': 10, 'completed': False, 'locked': False, 'name': '未结短课'},
        ]
        best = school.choose_best_v2_catalog_course(cands)
        assert best is not None and best['name'] == '未结短课'
        # 全结课或锁定 -> None
        done_only = [
            {'idx': 0, 'mins': 10, 'completed': True, 'locked': False, 'name': 'A'},
            {'idx': 1, 'mins': 30, 'completed': False, 'locked': True, 'name': 'B'},
        ]
        assert school.choose_best_v2_catalog_course(done_only) is None

    def test_cross_catalog_advances_grade_and_caches_completed(self, monkeypatch):
        """跨学园补图鉴：初级1年级全结课记入缓存，自动切到2年级并在力量页签选中未结课。"""
        s = school.SchoolScenario.__new__(school.SchoolScenario)
        s.attribute = '魅力'
        s.duration = '短课'
        s.strategy = school.STRATEGY_CROSS_CATALOG
        s._stage = '初级学园'
        s._session_kind = '短课'
        s._detected_duration = None
        s.dev = type('Dev', (), {'hierarchy': lambda self: None})()
        s.screen = lambda: __import__('numpy').zeros((2412, 1080, 3), dtype='uint8')
        s.handle_low_stat_dialog = lambda: None
        s._v2_card_is_locked = lambda screen=None, source=None: False
        monkeypatch.setattr(school.time, 'sleep', lambda _: None)

        # 初级学园 2 个年级：0(1年级全结课), 1(2年级力量页签有未结课)
        state = {'grade': 0, 'tab': '智力', 'card': 0}
        dd = [
            {'idx': 0, 'bounds': (100, 514, 370, 617), 'center': (235, 565), 'locked': False},
            {'idx': 1, 'bounds': (400, 514, 670, 617), 'center': (535, 565), 'locked': False},
        ]
        s._open_v2_grade_dropdown = lambda source=None: dd
        s._close_v2_grade_dropdown = lambda: None
        tab_pos = {'智力': (200, 780), '力量': (500, 780), '魅力': (800, 780)}
        s.see = lambda name, *a, **kw: tab_pos.get(name.replace('school_tab_', '')) if name.startswith('school_tab_') else None
        card_bounds = [(100, 900, 350, 1300), (400, 900, 650, 1300)]
        s._v2_course_cards = lambda src: card_bounds

        def _click(x, y):
            for it in dd:
                if (x, y) == it['center']:
                    state['grade'] = it['idx']
                    return
            for attr, pos in tab_pos.items():
                if (x, y) == pos:
                    state['tab'] = attr
                    return
            for idx, (x1, y1, x2, y2) in enumerate(card_bounds):
                if x1 <= x <= x2 and y1 <= y <= y2:
                    state['card'] = idx
                    return
        s.click = _click

        catalog_data = {
            (0, '智力'): [(10, True, '智1A', 2), (30, True, '智1B', 5)],
            (0, '力量'): [(10, True, '力1A', 2), (30, True, '力1B', 5)],
            (0, '魅力'): [(10, True, '魅1A', 2), (30, True, '魅1B', 5)],
            (1, '智力'): [(10, True, '智2A', 3), (30, True, '智2B', 6)],
            (1, '力量'): [(10, True, '力2A', 3), (30, False, '力2长未结', 6)],
            (1, '魅力'): [(10, False, '魅2A', 3), (30, False, '魅2B', 6)],
        }
        s._read_v2_bottom_detail = lambda screen=None, source=None: catalog_data[(state['grade'], state['tab'])][state['card']]
        saved = {}
        monkeypatch.setattr(school, 'set_current_school', lambda st: saved.update(stage=st))
        monkeypatch.setattr(school, 'set_current_school_duration', lambda d: saved.update(dur=d))
        monkeypatch.setattr(school, 'set_current_school_course', lambda n, a, k, c: saved.update(
            course=n, attr=a, kind=k, done=c))

        s._select_course_v2(source=None)
        assert state == {'grade': 1, 'tab': '力量', 'card': 1}
        assert saved == {
            'stage': '初级学园', 'dur': '30分钟',
            'course': '力2长未结', 'attr': '力量', 'kind': '长课', 'done': False,
        }
        cache = school.load_catalog_done()
        assert cache['done_grades']['初级学园'] == [0]
        assert cache['done_academies'] == []

    def test_cross_catalog_marks_done_academy_and_falls_back_to_highest(self, monkeypatch):
        """全部学园所有已解锁年级均已结课时：低学园写进 done_academies，最终回最高学园走收益优先。"""
        s = school.SchoolScenario.__new__(school.SchoolScenario)
        s.attribute = '魅力'
        s.duration = '短课'
        s.strategy = school.STRATEGY_CROSS_CATALOG
        s._stage = '初级学园'
        s._session_kind = '短课'
        s._detected_duration = None
        s.dev = type('Dev', (), {'hierarchy': lambda self: None})()
        s.screen = lambda: __import__('numpy').zeros((2412, 1080, 3), dtype='uint8')
        s.handle_low_stat_dialog = lambda: None
        s._close_v2_grade_dropdown = lambda: None
        s.click = lambda x, y: None
        monkeypatch.setattr(school.time, 'sleep', lambda _: None)

        entered = []
        s._return_to_school_map = lambda: True
        def _enter_by_desc(desc, name, source=None):
            entered.append(name)
            s._stage = name
            return True
        s._enter_academy_by_desc = _enter_by_desc
        # 初级/中级/高级无锁（全毕业），进修带 1 个未解锁锁阶段
        def _open_dd(source=None):
            if s._stage == '进修学院':
                return [
                    {'idx': 0, 'bounds': (0, 0, 10, 10), 'center': (5, 5), 'locked': False},
                    {'idx': 1, 'bounds': (0, 0, 10, 10), 'center': (5, 5), 'locked': True},
                ]
            return [{'idx': 0, 'bounds': (0, 0, 10, 10), 'center': (5, 5), 'locked': False}]
        s._open_v2_grade_dropdown = _open_dd
        s._scan_v2_grade_all_tabs = lambda ac, gi: (False, True)

        fallback_called = []
        s._enter_highest_academy = lambda source=None: (entered.append('HIGHEST') or True)
        orig_sel = school.SchoolScenario._select_course_v2
        def _spy_sel(self, source=None, override_strategy=None):
            if override_strategy is not None:
                fallback_called.append(override_strategy)
                return
            return orig_sel(self, source=source, override_strategy=override_strategy)
        monkeypatch.setattr(school.SchoolScenario, '_select_course_v2', _spy_sel)

        s._select_course_v2(source=None)
        assert fallback_called == [school.STRATEGY_REWARD]
        assert entered == ['中级学园', '高级学园', '进修学院', 'HIGHEST']
        cache = school.load_catalog_done()
        # 初级/中级/高级无锁阶段 → 标记 done_academies；进修还有带锁阶段 → 不标 done_academies
        assert set(cache['done_academies']) == {'初级学园', '中级学园', '高级学园'}
        assert cache['done_grades']['进修学院'] == [0]

    def test_settings_and_tg_bot_accept_cross_catalog_strategy(self):
        from src import settings, tg_bot
        ok, val = settings.validate_field('school.strategy', '跨学园补图鉴')
        assert ok is True and val == '跨学园补图鉴'
        assert '跨学园补图鉴' in tg_bot.OPTIONS['school_strategy']


class TestV2WorkCommission:
    """新版职业小屋 2×2 随机委托选卡与地点确认。"""

    def test_choose_exact_duration_highest_quality_coins(self):
        cards = [
            {'idx': 0, 'name': '敲稳旧木凳', 'mins': 10, 'coins': 50},
            {'idx': 1, 'name': '缝补帆布包', 'mins': 10, 'coins': 53},
            {'idx': 2, 'name': '整理义卖摊', 'mins': 45, 'coins': 284},
            {'idx': 3, 'name': '打理小花圃', 'mins': 45, 'coins': 254},
        ]
        best = work.choose_best_commission(cards, target_mins=45)
        assert best is not None and best['name'] == '整理义卖摊'

    def test_choose_fallback_closest_duration_and_highest_rate(self):
        # 实测云朵梦舍场景：只刷出 1 张 45 分钟 + 3 张 240 分钟
        cards = [
            {'idx': 0, 'name': '梦境课助教', 'mins': 45, 'coins': 414},
            {'idx': 1, 'name': '探索海市蜃楼', 'mins': 240, 'coins': 1750},
            {'idx': 2, 'name': '举办梦境派对', 'mins': 240, 'coins': 1810},
            {'idx': 3, 'name': '构建重逢美梦', 'mins': 240, 'coins': 2110},
        ]
        # 目标 10 分钟但没刷出 → 挑最近的 45 分钟
        best_10 = work.choose_best_commission(cards, target_mins=10)
        assert best_10 is not None and best_10['name'] == '梦境课助教'
        # 目标 4 小时(240 分钟) → 3 张 240 分钟里挑橙色最高金币 2110
        best_240 = work.choose_best_commission(cards, target_mins=240)
        assert best_240 is not None and best_240['name'] == '构建重逢美梦'

    def test_v2_work_panel_location_detected(self, monkeypatch):
        scen = work.WorkScenario.__new__(work.WorkScenario)
        scen.location = '云朵梦舍'
        screen = np.zeros((2412, 1080, 3), dtype=np.uint8)
        rows = [
            ('云朵梦舍', 537, 276, 1.0),
            ('织梦师', 538, 394, 1.0),
            ('工作委托', 150, 770, 0.99),
            ('开始打工', 878, 2211, 1.0),
        ]
        monkeypatch.setattr(work, 'ocr_fullscreen', lambda _s: rows)
        assert scen.panel_location(screen) == '云朵梦舍'
        assert scen.is_correct_place_panel(screen) is True

    def test_v2_job_cards_extraction(self):
        xml = """
        <hierarchy>
          <node content-desc="返回" bounds="[54,101][167,214]" />
          <node content-desc="委托小手册" bounds="[228,726][328,826]" />
          <node content-desc="免费刷新委托清单" bounds="[921,726][1003,826]" />
          <node content-desc="梦境课助教" bounds="[79,838][527,1271]" />
          <node content-desc="探索海市蜃楼" bounds="[560,838][1008,1271]" />
          <node content-desc="举办梦境派对" bounds="[79,1304][527,1737]" />
          <node content-desc="构建重逢美梦" bounds="[560,1304][1008,1737]" />
          <node content-desc="雇佣" bounds="[680,1942][826,2088]" />
          <node content-desc="开始打工" bounds="[745,2153][1015,2272]" />
        </hierarchy>
        """
        cards = work.WorkScenario._v2_job_cards(_FakeSource(xml))
        assert [c['name'] for c in cards] == [
            '梦境课助教', '探索海市蜃楼', '举办梦境派对', '构建重逢美梦',
        ]


class TestV2PropsAndSettings:
    """新版进行中直出道具栏解析、0 库存防护与 4小时/240分钟 配置支持。"""

    def test_v2_prop_slots_ignores_tutorial_dummy(self):
        xml = """
        <hierarchy>
          <node content-desc="outdoor_v2_prop_999888777000111" bounds="[259,1907][426,2118]" />
          <node content-desc="outdoor_v2_prop_2" bounds="[437,1907][604,2118]" />
          <node content-desc="outdoor_v2_prop_1" bounds="[259,1907][426,2118]" />
        </hierarchy>
        """
        slots = items.v2_prop_slots(_FakeSource(xml))
        assert [s['desc'] for s in slots] == ['outdoor_v2_prop_1', 'outdoor_v2_prop_2']

    def test_parse_v2_slot_stock_skips_bonus_text(self):
        assert items.parse_v2_slot_stock(['+500金币', '65']) == 65
        assert items.parse_v2_slot_stock(['0', '+500金币']) == 0
        assert items.parse_v2_slot_stock(['+500金币']) is None

    def test_four_hour_work_duration_supported_everywhere(self):
        ok, val = validate_field('work.duration', '4小时')
        assert ok is True and val == '4小时'
        assert duration_minutes('4小时') == 240
        assert duration_minutes('240分钟') == 240
        assert course_seconds('240分钟') == 240 * 60
        assert course_seconds('4小时') == 4 * 3600

    def test_hire_name_ellipsis_matches_employ_panel(self):
        """配置里好友轮播截断名 '柠檬..' 必须能匹配雇佣面板里不带省略号的 '主人: 柠檬'。"""
        items_ocr = [
            ('张二狗', 380, 1400, 0.99),
            ('主人: 柠檬', 420, 1450, 0.99),
            ('金币+39%', 560, 1490, 0.99),
            ('雇佣', 912, 1430, 0.99),
        ]
        picked = work.pick_employ_button(items_ocr, 1080, '柠檬..')
        assert picked is not None
        assert picked[3] == 'name' and picked[0] == 912

    def test_hire_target_reopens_panel_before_fallback(self, monkeypatch):
        """下拉查找目标好友未果/对方很累后，回落收益最高前必须重开面板回到顶部（不靠下拉手势免得拖关抽屉）。"""
        scen = work.WorkScenario.__new__(work.WorkScenario)
        scen.hire_name = '柠檬..'
        scen.hire_wait_action = '去冒险'
        scen._hired_name = ''
        events: list[str] = []
        clicks: list[tuple[int, int]] = []

        scen._close_employ_panel = lambda: events.append('close')
        scen._open_employ_panel = lambda: events.append('open')
        scen.click = lambda x, y: clicks.append((x, y))
        scen.screen = lambda: np.zeros((2412, 1080, 3), dtype=np.uint8)

        def fake_find(_name):
            scen._employ_scrolls = 3
            return {'status': '对方今天很累了', 'text': '张二狗', 'x': 200, 'y': 1400}, 'tired'

        scen._find_employ_row = fake_find
        monkeypatch.setattr(work, 'ocr_fullscreen', lambda _s: [
            ('揪揪', 360, 1400, 0.99),
            ('金币+46%', 560, 1460, 0.99),
            ('雇佣', 912, 1430, 0.99),
            ('雇佣+', 753, 2060, 0.99),  # 底层按钮绝不能误点
        ])
        monkeypatch.setattr(work.time, 'sleep', lambda _s: None)
        scen._hire_target_or_wait()
        assert events == ['close', 'open']
        assert clicks == [(912, 1430)]

    def test_smart_commission_strategies(self):
        cards = [
            {'idx': 0, 'name': '蓝短单', 'mins': 45, 'coins': 225, 'points': 41, 'quality': '蓝'},
            {'idx': 1, 'name': '紫大单', 'mins': 240, 'coins': 1810, 'points': 156, 'quality': '紫'},
            {'idx': 2, 'name': '橙大单', 'mins': 240, 'coins': 2110, 'points': 156, 'quality': '橙'},
            {'idx': 3, 'name': '蓝快单', 'mins': 10, 'coins': 53, 'points': 10, 'quality': '蓝'},
        ]
        # 最高单位金币：橙 240分 (8.79/分) 胜过 蓝 45分 (5.00/分) 与 蓝 10分 (5.30/分)
        assert work.choose_best_commission(cards, '最高单位金币')['name'] == '橙大单'
        # 最高工分效率：蓝 10分 (1.00工分/分) 胜过 45分 (0.91) 与 240分 (0.65)
        assert work.choose_best_commission(cards, '最高工分效率')['name'] == '蓝快单'
        # 最高单次金币：橙 240分 (2110金)
        assert work.choose_best_commission(cards, '最高单次金币')['name'] == '橙大单'

    def test_should_refresh_commissions(self):
        low_cards = [
            {'idx': 0, 'name': 'A', 'mins': 45, 'coins': 254, 'quality': '紫'},
            {'idx': 1, 'name': 'B', 'mins': 10, 'coins': 50, 'quality': '蓝'},
        ]
        high_cards = [
            {'idx': 0, 'name': 'A', 'mins': 45, 'coins': 414, 'quality': '橙'},
            {'idx': 1, 'name': 'B', 'mins': 240, 'coins': 1750, 'quality': '紫'},
        ]
        # 仅无目标时长：已有 45分不刷，无 2小时才刷；智能策略不刷
        assert work.should_refresh_commissions(low_cards, '45分钟', '仅无目标时长')[0] is False
        assert work.should_refresh_commissions(low_cards, '2小时', '仅无目标时长')[0] is True
        assert work.should_refresh_commissions(low_cards, '最高单位金币', '仅无目标时长')[0] is False
        # 低品质免费刷新：全蓝/紫要刷；有橙卡不刷
        assert work.should_refresh_commissions(low_cards, '最高单位金币', '低品质免费刷新')[0] is True
        assert work.should_refresh_commissions(high_cards, '最高单位金币', '低品质免费刷新')[0] is False
        # 关闭：从不刷新
        assert work.should_refresh_commissions(low_cards, '2小时', '关闭')[0] is False

    def test_classify_card_quality_hsv(self):
        import cv2
        card = {'x1': 0, 'y1': 0, 'x2': 400, 'y2': 400}
        for q, hue in [('红', 2), ('橙', 20), ('蓝', 105), ('紫', 142)]:
            hsv = np.zeros((400, 400, 3), dtype=np.uint8)
            hsv[:, :, 0] = hue
            hsv[:, :, 1] = 200
            hsv[:, :, 2] = 220
            bgr = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
            assert work.classify_card_quality(bgr, card) == q
        # 彩钻：左上角宝石区 [0.035..0.125]（14..50）内同时含红/绿/蓝/紫多个高饱和色相面
        hsv_r = np.zeros((400, 400, 3), dtype=np.uint8)
        hsv_r[14:32, 14:32, 0] = 2     # 红
        hsv_r[14:32, 32:50, 0] = 60    # 绿/青
        hsv_r[32:50, 14:32, 0] = 105   # 蓝
        hsv_r[32:50, 32:50, 0] = 142   # 紫
        hsv_r[:, :, 1] = 220
        hsv_r[:, :, 2] = 230
        bgr_r = cv2.cvtColor(hsv_r, cv2.COLOR_HSV2BGR)
        assert work.classify_card_quality(bgr_r, card) == '彩'
        assert work.should_refresh_commissions(
            [{'idx': 0, 'name': '彩卡', 'mins': 45, 'coins': 500, 'quality': '彩'}],
            '最高单位金币', '低品质免费刷新',
        )[0] is False

    def test_mark_tired_today_skips_repeat_visits(self):
        from src import hire_quota as hq
        assert hq.is_tired_today('柠檬..') is False
        assert hq.is_full('柠檬..', 4.0) is False
        hq.mark_tired_today('柠檬..')
        assert hq.is_tired_today('柠檬..') is True
        assert hq.is_full('柠檬..', 4.0) is True
        assert hq.is_full('柠檬..', 0) is True

    def test_parse_v2_duration_and_trailing_plus(self):
        assert work._parse_v2_duration_mins('①45分钟') == 45
        assert work._parse_v2_duration_mins('①45分') == 45
        assert work._parse_v2_duration_mins('145分钟') == 45  # 时钟图标 ① 粘连成 '1'
        assert work._parse_v2_duration_mins('120分钟') == 120  # 2 小时不能被拆
        assert work._parse_v2_duration_mins('240分钟') == 240
        assert work._parse_v2_duration_mins('工分+54') is None
        m = work._V2_REWARD_PLUS_RE.search('96+')
        assert m is not None and int(m.group(1) or m.group(2)) == 96


class TestHourglassAndSettings:
    def test_compute_hourglass_taps(self):
        assert items.compute_hourglass_taps(100, 80, 45 * 60) == 20
        assert items.compute_hourglass_taps(85, 80, 45 * 60) == 5
        assert items.compute_hourglass_taps(75, 80, 45 * 60) == 0
        # 10分钟课至少保留 1 分钟，不把整节课点穿到结算页
        assert items.compute_hourglass_taps(100, 0, 10 * 60) == 9
        assert items.compute_hourglass_taps(None, 80, 45 * 60) == 0

    def test_v2_hourglass_slot_found(self):
        xml = """
        <hierarchy>
          <android.widget.FrameLayout content-desc="outdoor_v2_prop_999888777000111" bounds="[257,1961][432,2136]" />
          <android.widget.FrameLayout content-desc="outdoor_v2_prop_2" bounds="[432,1961][607,2136]" />
        </hierarchy>
        """
        src = _FakeSource(xml)
        hg = items.v2_hourglass_slot(src)
        assert hg is not None and hg['desc'] == items.V2_HOURGLASS_DESC
        assert [s['desc'] for s in items.v2_prop_slots(src)] == ['outdoor_v2_prop_2']

    def test_new_settings_validation(self):
        from src.settings import validate_field
        for v in ('最高单位金币', '最高工分效率', '最高单次金币', '10分钟', '45分钟', '2小时', '4小时'):
            assert validate_field('work.duration', v) == (True, v)
        assert validate_field('work.duration', '不存在')[0] is False
        for v in ('仅无目标时长', '低品质免费刷新', '免费+刷新券刷橙红', '关闭'):
            assert validate_field('work.refresh_mode', v) == (True, v)
        assert validate_field('items.hourglass_enabled', True) == (True, True)
        assert validate_field('items.hourglass_threshold', 80) == (True, 80)
        assert validate_field('items.hourglass_threshold', 101)[0] is False
        assert validate_field('employed.action', '立刻召回') == (True, '立刻召回')
        assert validate_field('employed.action', '等到25/75（小于45min）') == (True, '等到25/75（小于45min）')

    def test_v2_work_settlement_hired_pet_and_ad_coins(self):
        from src.scenario import parse_session_reward
        toks = [
            '18:18', '恭喜亮成', '2026/12/26 17:33', '破解幻境迷宫',
            '嘻嘻', '主人：Yoke', '很好', '本次获得', '广告任务',
            '工分+54', '金币+836', '金币+198', '分享', '再次打工',
        ]
        r = parse_session_reward('work', toks)
        assert r['job'] == '破解幻境迷宫'
        assert r['coins'] == 836
        assert r['workpoints'] == 54
        assert r['ad_coins'] == 198
        assert r['hired_pet'] == '嘻嘻'
        assert r['hired_owner'] == 'Yoke'
        assert r['pet'] == ''
        assert r['owner'] == ''

    def test_v2_work_settlement_employed_by_other_and_ad_coins(self):
        from src.scenario import parse_session_reward
        toks = [
            '22:30', '恭喜完成', '2026 / 12 / 26 22:20', '驱赶梦魔',
            '雇主：杨萌萌 >', '主人：Serena', '好', '本次获得',
            '金币 +139', '广告任务', '金币 +58', '分享', '再次打工',
        ]
        r = parse_session_reward('work', toks)
        assert r['job'] == '驱赶梦魔'
        assert r['coins'] == 139
        assert r['ad_coins'] == 58
        assert r['hired_by'] == '杨萌萌'
        assert r['hired_by_owner'] == 'Serena'
        assert r['hired_pet'] == ''
        assert r['hired_owner'] == ''
        assert r['pet'] == ''
        assert r['owner'] == ''

    def test_find_ad_task_target_work_coins(self):
        from src.ad_bonus import _find_ad_task_target
        texts = [
            ('本次获得', 540, 1550, 0.99),
            ('金币 +139', 410, 1830, 0.99),
            ('广告任务', 660, 1640, 0.99),
            ('金币 +58', 630, 1830, 0.99),
        ]
        hit = _find_ad_task_target(texts, 1080, 2400)
        assert hit is not None
        x, y, label, cnt = hit
        assert label == '金币 +58' and cnt == 58
        assert 580 <= x <= 680 and 1700 <= y <= 1780

    def test_recall_employed_claims_ad_bonus_and_exits(self, monkeypatch):
        import numpy as np
        from src import scenario as sc
        s = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s.cfg = None
        calls = []
        monkeypatch.setattr(sc.time, 'sleep', lambda _t: None)
        monkeypatch.setattr(sc, 'ocr_screen', lambda _img: [
            ('恭喜完成', 540, 200, 0.99),
            ('2026 / 12 / 26 22:20', 540, 300, 0.99),
            ('驱赶梦魔', 250, 500, 0.99),
            ('雇主：杨萌萌', 400, 900, 0.99),
            ('主人：Serena', 400, 960, 0.99),
            ('本次获得', 540, 1550, 0.99),
            ('金币 +139', 410, 1830, 0.99),
            ('广告任务', 660, 1640, 0.99),
            ('金币 +58', 630, 1830, 0.99),
            ('再次打工', 800, 2150, 0.99),
        ])
        monkeypatch.setattr(sc, 'count_cross', lambda k: calls.append(('count', k)))
        s.screen = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        s.snapshot = lambda: (np.zeros((10, 10, 3), dtype=np.uint8), object())
        s.click = lambda x, y: calls.append(('click', x, y))
        def _fake_see(name, screen=None, source=None):
            if name == 'employed_come_back_confirm':
                return (540, 1200, 1.0)
            if name == 'employed_end':
                return (300, 2150, 1.0)
            return None
        s.see = _fake_see
        s.claim_settlement_ad_bonus = lambda stage='': (calls.append(('ad', stage)) or 58)
        s._exit_settlement = lambda *a, **kw: calls.append(('exit', kw.get('label', '')))
        s._recall_employed()
        assert ('ad', '（被雇佣召回）') in calls
        assert ('exit', '被雇佣召回') in calls
        assert ('count', 'employed') in calls

    def test_v2_employed_in_beats_work_and_school_making_and_parses_remaining(self, monkeypatch):
        """2026-12-28 真机实测回归：新版被雇佣卡片标题带「（被雇佣中）」，
        但底层带 content-desc="打工中" 且进度文案可能是「制作中 09:02」，
        必须判成 employed（不能被 school_in 的「制作中」或 work_in 的「打工中」截胡），
        且 see_employed_remaining 能解析出 09:02 = 542 秒。"""
        import numpy as np
        from src import scenario as sc
        from src import locators as loc

        ocr_hits = [
            ('云朵梦舍', 537, 276, 1.00),
            ('织梦师', 537, 394, 1.00),
            ('工分703/680', 538, 543, 1.00),
            ('缝补帆布包（被雇佣中)', 280, 777, 0.98),
            ('10分钟', 650, 778, 1.00),
            ('制作中 09:02', 810, 1131, 0.95),
            ('预计获得', 117, 2252, 1.00),
            ('74', 300, 2252, 1.00),
            ('召回', 924, 2252, 1.00),
        ]
        monkeypatch.setattr(sc, 'ocr_screen', lambda _img: ocr_hits)
        monkeypatch.setattr(loc, '_ocr_texts_cached', lambda _img, _b=None: ocr_hits)

        class _FakeDev:
            def find_xpath(self, path, source=None):
                # 模拟新版城镇底层面板的 content-desc="打工中"
                if '打工中' in path:
                    return (880, 2212)
                return None
            def find_xpath_bounds(self, path, source=None):
                return None
            def find_ui(self, sel):
                return None

        s = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s.dev = _FakeDev()
        s.cfg = None
        img = np.zeros((2412, 1080, 3), dtype=np.uint8)
        assert s._classify_busy_screen(img) == ('employed', False)
        rem = s.see_employed_remaining(img)
        assert rem is not None and rem[0] == 9 * 60 + 2

    def test_v2_self_crafting_work_not_misclassified_as_school(self, monkeypatch):
        """自己打手工类工（无「被雇佣中」，卡片写「制作中 09:02」，底层带 content-desc="打工中"）
        应识别为 work 而非 school。"""
        import numpy as np
        from src import scenario as sc
        from src import locators as loc

        ocr_hits = [
            ('云朵梦舍', 537, 276, 1.00),
            ('缝补帆布包', 280, 777, 0.98),
            ('10分钟', 650, 778, 1.00),
            ('制作中 09:02', 810, 1131, 0.95),
            ('预计获得', 117, 2252, 1.00),
            ('召回', 924, 2252, 1.00),
        ]
        monkeypatch.setattr(sc, 'ocr_screen', lambda _img: ocr_hits)
        monkeypatch.setattr(loc, '_ocr_texts_cached', lambda _img, _b=None: ocr_hits)

        class _FakeDev:
            def find_xpath(self, path, source=None):
                if '打工中' in path:
                    return (880, 2212)
                return None
            def find_xpath_bounds(self, path, source=None):
                return None
            def find_ui(self, sel):
                return None

        s = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s.dev = _FakeDev()
        s.cfg = None
        img = np.zeros((2412, 1080, 3), dtype=np.uint8)
        assert s._classify_busy_screen(img) == ('work', False)

    def test_v2_detect_settlement_distinguishes_employed_from_self_work(self, monkeypatch):
        """被雇佣自然结束结算页（带「雇主：xxx」）应判为 employed 结算，
        不误计 hire_friend 也不返回 work 误计自己打工时长。"""
        import numpy as np
        from types import SimpleNamespace
        from src import scenario as sc

        ocr_hits = [
            ('恭喜完成', 540, 200, 0.99),
            ('2026 / 12 / 28 10:39', 540, 300, 0.99),
            ('缝补帆布包', 250, 500, 0.99),
            ('雇主：杨小喵 >', 400, 900, 0.99),
            ('主人：喵帕斯～', 400, 960, 0.99),
            ('本次获得', 540, 1550, 0.99),
            ('金币 +74', 410, 1830, 0.99),
            ('再次打工', 800, 2150, 0.99),
        ]
        monkeypatch.setattr(sc, 'ocr_screen', lambda _img: ocr_hits)
        recorded = []
        monkeypatch.setattr(sc, 'record_session_reward', lambda *a, **kw: recorded.append(a))
        hired_inc = []
        monkeypatch.setattr(sc, 'increment_progress', lambda f: hired_inc.append(f) or 1)

        s = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s.cfg = SimpleNamespace(
            hire_friend=SimpleNamespace(friend_name='杨小喵'),
            work=SimpleNamespace(location='云朵梦舍'),
        )
        ad_stages = []
        s.claim_settlement_ad_bonus = lambda stage='': ad_stages.append(stage) or 0
        img = np.zeros((10, 10, 3), dtype=np.uint8)

        assert s._detect_settlement(img, None) == 'employed'
        assert hired_inc == [], '被雇佣结算页不能把雇主误计进雇佣好友次数'
        assert len(recorded) == 1
        assert ad_stages == ['（被雇佣结算页）']

    def test_work_eta_three_states_and_early_recall_clear(self):
        """首页底栏 work_eta 必须分清：雇佣打工（含伙伴）、被雇佣（含雇主）、独自打工，
        且被雇佣提前召回结算后立即清掉倒计时。"""
        from datetime import datetime, timedelta
        import dashboard

        until = datetime.now() + timedelta(minutes=20)
        hhmmss = until.strftime('%H:%M:%S')
        start = '[01:00:00] 调度引擎: task_queue'

        # 1. 雇佣打工（带伙伴）
        eta1 = dashboard.work_eta([
            start,
            f'[01:01:00] 检测到正在雇佣打工（伙伴 张二狗），预计 1200 秒后结束（{hhmmss} 收尾），先调度其他任务',
        ])
        assert eta1 is not None
        assert eta1['kind'] == '雇佣打工'
        assert eta1.get('partner') == '张二狗'
        assert eta1['remaining'] > 0

        # 2. 主动开工的雇佣打工（带伙伴）
        eta1b = dashboard.work_eta([
            start,
            f'[01:01:00] 雇佣打工: 进行中（伙伴 张二狗），预计 1200 秒后结束（{hhmmss} 收尾），先调度其他任务',
        ])
        assert eta1b is not None
        assert eta1b['kind'] == '雇佣打工'
        assert eta1b.get('partner') == '张二狗'

        # 3. 独自打工（未雇佣）
        eta2 = dashboard.work_eta([
            start,
            f'[01:01:00] 检测到正在独自打工，预计 1200 秒后结束（{hhmmss} 收尾），先调度其他任务',
        ])
        assert eta2 is not None
        assert eta2['kind'] == '独自打工'
        assert 'partner' not in eta2

        # 4. 被雇佣（带雇主）
        eta3 = dashboard.work_eta([
            start,
            f'[01:01:00] 检测到正在被雇佣（雇主 杨小喵），预计 1200 秒后结束（{hhmmss} 收尾）',
        ])
        assert eta3 is not None
        assert eta3['kind'] == '被雇佣'
        assert eta3.get('partner') == '杨小喵'

        # 5. 被雇佣提前召回结算完 → 清掉旧倒计时
        eta3_cleared = dashboard.work_eta([
            start,
            f'[01:01:00] 检测到正在被雇佣（雇主 杨小喵），预计 1200 秒后结束（{hhmmss} 收尾）',
            '[01:05:00] 出门时等完了一次被雇佣，已计入被雇佣次数（1 次）',
        ])
        assert eta3_cleared is None

    def test_defer_busy_work_distinguishes_hired_partner_vs_solo(self, monkeypatch):
        """_defer_busy('work') 靠 XML `content-desc="伙伴 <宠物名>"` 区分雇佣打工与独自打工。"""
        import xml.etree.ElementTree as ET
        import numpy as np
        from src import scenario as sc

        logs = []
        monkeypatch.setattr(sc, 'log', lambda msg: logs.append(msg))

        class _FakeDev:
            def __init__(self, xml_str):
                self._xml = xml_str
            def hierarchy(self):
                return ET.fromstring(self._xml)

        img = np.zeros((10, 10, 3), dtype=np.uint8)

        # 有伙伴 → 雇佣打工
        s1 = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s1.dev = _FakeDev('<hierarchy><node content-desc="伙伴 张二狗" /></hierarchy>')
        s1.cfg = None
        s1.read_remaining_seconds = lambda _img=None: 600
        s1._encourage_burst = lambda: None
        assert s1._defer_busy('work', img) is True
        assert s1.pending['desc'] == '雇佣打工'
        assert any('检测到正在雇佣打工（伙伴 张二狗）' in m for m in logs)

        # 无伙伴 → 独自打工
        logs.clear()
        s2 = sc.DeviceScenario.__new__(sc.DeviceScenario)
        s2.dev = _FakeDev('<hierarchy><node content-desc="打工中" /></hierarchy>')
        s2.cfg = None
        s2.read_remaining_seconds = lambda _img=None: 600
        s2._encourage_burst = lambda: None
        assert s2._defer_busy('work', img) is True
        assert s2.pending['desc'] == '独自打工'
        assert any('检测到正在独自打工，预计 600 秒后结束' in m for m in logs)
