"""好友名单缓存（runs/friends_cache.json）防污染单元测试。"""
from __future__ import annotations

import json

import scenarios.visit as visit_mod


def test_legacy_unverified_friends_cache_auto_resets():
    """旧版未带 verified 标记的缓存（可能混入历史 PK 路人）首次写入时自动清空重建。"""
    visit_mod.FRIENDS_CACHE_FILE.write_text(
        json.dumps({'names': ['路人A', '路人B', '路人C'], 'source': 'friend_list_content_desc'}),
        encoding='utf-8',
    )
    visit_mod.save_friends_cache(['好友 喵帕斯～', '好友 ㅤ'])
    data = json.loads(visit_mod.FRIENDS_CACHE_FILE.read_text(encoding='utf-8'))
    assert data['verified'] is True
    assert data['names'] == ['喵帕斯～']


def test_next_friend_excludes_non_friends_from_cache(monkeypatch):
    """PK（allow_non_friend=True）和踩踩遇到系统推荐非好友时，绝不把路人写入缓存。"""
    monkeypatch.setattr(visit_mod.time, 'sleep', lambda _s: None)

    sc = visit_mod.VisitScenario.__new__(visit_mod.VisitScenario)
    sc._friends = ['好友 真实好友A']
    sc._friend_index = 0
    sc._friends_exhausted = False
    sc.click = lambda x, y: None

    # 轮播提前渲染出真实好友B 和 路人C
    sc._friend_items = lambda: [
        ('好友 真实好友A', 135, 2196),
        ('好友 真实好友B', 420, 2196),
        ('好友 路人C', 708, 2196),
    ]

    # 切到真实好友B：is_non_friend_page=False → 记入缓存
    sc.is_non_friend_page = lambda screen=None: False
    assert sc.next_friend(allow_non_friend=True) is True
    data = json.loads(visit_mod.FRIENDS_CACHE_FILE.read_text(encoding='utf-8'))
    assert data['names'] == ['真实好友B']

    # 切到路人C：is_non_friend_page=True（PK 允许继续，但绝不写入缓存）
    sc.is_non_friend_page = lambda screen=None: True
    assert sc.next_friend(allow_non_friend=True) is True
    data = json.loads(visit_mod.FRIENDS_CACHE_FILE.read_text(encoding='utf-8'))
    assert data['names'] == ['真实好友B']

    # 踩踩（allow_non_friend=False）碰到分界点时，用完整核验名单覆盖缓存
    sc._friend_index = 1
    sc._friends = ['好友 真实好友A', '好友 真实好友B', '好友 路人C']
    assert sc.next_friend(allow_non_friend=False) is False
    data = json.loads(visit_mod.FRIENDS_CACHE_FILE.read_text(encoding='utf-8'))
    assert data['names'] == ['真实好友A', '真实好友B']
