"""账号受限/疑似外挂提示检测与立即告警停机单测（不连设备）。"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

import scenarios.runner as runner_mod
import src.scenario as sc_mod
from scenarios.runner import Runner
from src.config import Config
from src.scenario import AccountRestricted, DeviceScenario, detect_account_restriction


def test_detect_restriction_from_xml_and_parse_time():
    xml = (
        '<hierarchy>'
        '<node text="检测到你的账号疑似存在外挂行为，暂时无法使用宠物，将于2026-11-23 22:08:15自动恢复" '
        'bounds="[80,900][1000,1200]" />'
        '<node text="我知道了" bounds="[300,1220][780,1320]" />'
        '</hierarchy>'
    )
    hit = detect_account_restriction(xml=xml)
    assert hit is not None
    excerpt, recover_at = hit
    assert '外挂行为' in excerpt
    assert recover_at == '2026-11-23 22:08:15'


def test_detect_restriction_from_split_ocr_lines():
    lines = [
        '检测到你的账号疑似存在外挂行',
        '为，暂时无法使用宠物，将于',
        '2026-11-23 22:08:15自动恢复',
        '我知道了',
    ]
    hit = detect_account_restriction(texts=lines)
    assert hit is not None
    excerpt, recover_at = hit
    assert '暂时无法使用宠物' in excerpt.replace(' ', '')
    assert recover_at == '2026-11-23 22:08:15'


def test_detect_restriction_ignores_normal_screens():
    assert detect_account_restriction(texts=['Serena', '杨萌萌', '体力100', '打工中']) is None
    assert detect_account_restriction(xml='<hierarchy><node text="我知道了" /></hierarchy>') is None


def test_ensure_main_page_raises_restriction_before_back():
    sc = DeviceScenario.__new__(DeviceScenario)
    sc.cfg = Config()
    root = ET.fromstring(
        '<hierarchy>'
        '<node text="检测到你的账号疑似存在外挂行为，暂时无法使用宠物，将于2026-11-23 22:08:15自动恢复" />'
        '<node content-desc="金币" />'
        '</hierarchy>'
    )
    source = SimpleNamespace(root=root)
    sc.snapshot = lambda: (None, source)
    backs: list[int] = []
    sc.go_back = lambda *_a, **_k: backs.append(1) or True

    with pytest.raises(AccountRestricted) as exc_info:
        sc.ensure_main_page()
    assert exc_info.value.recover_at == '2026-11-23 22:08:15'
    assert backs == []


def test_runner_run_one_alerts_and_exits_without_retry_or_recover(monkeypatch):
    r = Runner.__new__(Runner)
    r.school = DeviceScenario.__new__(DeviceScenario)
    r.school.cfg = Config()

    sent: list[tuple] = []
    stopped_notes: list[str] = []
    recovered: list[int] = []

    monkeypatch.setattr(runner_mod, 'send', lambda title, body, img=None: sent.append((title, body, img)) or True)
    monkeypatch.setattr(runner_mod, 'mark_stopped', lambda note='': stopped_notes.append(note))
    r._capture_alert_image = lambda: '/tmp/fake_alert.png'
    r.recover = lambda: recovered.append(1) or True

    class _BlockedScen:
        calls = 0

        def run(self, max_rounds=1):
            self.calls += 1
            raise AccountRestricted(
                '检测到你的账号疑似存在外挂行为，暂时无法使用宠物，将于2026-11-23 22:08:15自动恢复',
                '2026-11-23 22:08:15',
            )

    scen = _BlockedScen()
    with pytest.raises(SystemExit) as exc_info:
        r.run_one(scen, '打工', fatal=False)

    assert exc_info.value.code == 2
    assert scen.calls == 1           # 绝不重试
    assert recovered == []           # 绝不重启设备
    assert len(sent) == 1
    assert '账号受限' in sent[0][0]
    assert '2026-11-23 22:08:15' in sent[0][1]
    assert sent[0][2] == '/tmp/fake_alert.png'
    assert stopped_notes and '2026-11-23 22:08:15' in stopped_notes[0]


def test_runner_checks_restriction_when_mid_task_error_occurs(monkeypatch):
    r = Runner.__new__(Runner)
    r.school = DeviceScenario.__new__(DeviceScenario)
    r.school.cfg = Config()
    r.school.check_account_restriction = lambda **_k: (_ for _ in ()).throw(
        AccountRestricted('检测到你的账号疑似存在外挂行为，暂时无法使用宠物', '2026-11-23 22:08:15')
    )

    sent: list[tuple] = []
    recovered: list[int] = []
    monkeypatch.setattr(runner_mod, 'send', lambda title, body, img=None: sent.append((title, body, img)) or True)
    monkeypatch.setattr(runner_mod, 'mark_stopped', lambda note='': None)
    r._capture_alert_image = lambda: None
    r.recover = lambda: recovered.append(1) or True

    class _FailScen:
        def run(self, max_rounds=1):
            raise RuntimeError('点击按钮超时')

    with pytest.raises(SystemExit) as exc_info:
        r.run_one(_FailScen(), '冒险', fatal=False)
    assert exc_info.value.code == 2
    assert recovered == []
    assert len(sent) == 1
    assert '2026-11-23 22:08:15' in sent[0][1]
