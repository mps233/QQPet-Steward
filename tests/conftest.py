"""pytest 公共配置与隔离夹具。

**为什么需要这个文件**：本项目所有进度/状态都写在 `runs/` 下（见
docs/review/07-进程间契约.md），而 `tools/test_state_freshness.py` 的注释里
记着一条历史教训——"测试时不要污染真实进度文件：涉及计数时把进度文件重定向
到临时目录"。

这里把这件事自动化：任何测试运行期间，各模块里指向 `runs/` 的文件常量都会被
重定向到 tmp_path。这样测试永远不会写到真实进度。

约定：
- 测试需要文件系统时用 `repo_root`（只读）或 `runs_dir`（可写的临时 runs/）。
- 新增模块若在模块级持有 `runs/` 下的 Path 常量，请把模块名加进 `_PATCH_MODULES`。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 模块级持有 runs/ 路径常量的模块（import 后逐个 monkeypatch）
_PATCH_MODULES = (
    'dashboard',
    'src.progress',
    'src.progress_store',
    'src.queue_status',
    'src.status_cache',
    'src.instance',
    'src.hire_quota',
    # 学习/打工用道具的每日账本 runs/item_usage.json
    'src.items',
    'src.fatigue',
    'src.notify',
    'src.notification_outbox',
    'src.daily_summary',
    'src.career_watch',
    # 摸摸的当天完成标记 runs/touch_progress.json
    'scenarios.touch',
    # 踩踩的已核验好友缓存 runs/friends_cache.json
    'scenarios.visit',
    # 跨学园补图鉴的已完成缓存 runs/school_catalog_done.json
    'scenarios.school',
    # 新年圆梦 · 好事发生活动进度 runs/newyear_event_progress.json
    'scenarios.newyear_event',
    # runner 在模块级 by-value 导入了各进度文件常量（ADVENTURE_PROGRESS_FILE 等）；
    # 不 patch 它的话，test_task_done_consistency 会读到真实 runs/ 里的当天冒险次数
    # （调度器跑到 5 次以上时该测试就会误判、与真实进度耦合）。
    'scenarios.runner',
    # 客户端协议票据/设备令牌（runs/client_protocol.json）。鉴权测试必须
    # 使用临时 store，绝不能碰真实配对状态。
    'src.client_protocol',
    # TG 控制机器人的轮询游标 runs/tgbot_state.json —— 不重定向的话，
    # 测试里的 Worker 会读到真实 bot 的 offset（看起来"没收到消息"），
    # 更糟的是可能把它写坏。
    'src.tg_bot',
    # 从手机 QQ ActionSnapshots 同步的真实宠物立绘缓存 runs/my_pet_avatar.*
    'src.pet_avatar',
)


@pytest.fixture(autouse=True)
def isolate_runs(tmp_path, monkeypatch):
    """把各模块里指向真实 runs/ 的 Path 常量重定向到 tmp_path/runs。

    做法：import 目标模块，扫描其模块级大写属性，凡是值里含 'runs' 的 Path，
    替换为 `tmp_path/runs/<原文件名>`。这样不需要每个测试自己处理，
    也不会因为某个模块漏改而写坏真实数据。
    """
    fake_runs = tmp_path / 'runs'
    fake_runs.mkdir()

    for name in _PATCH_MODULES:
        try:
            mod = __import__(name, fromlist=['*'])
        except Exception:                      # noqa: BLE001
            # 模块不存在或导入失败（例如可选依赖缺失）不该让所有测试失败
            continue
        for attr in dir(mod):
            if not (attr.isupper() and isinstance(getattr(mod, attr, None), Path)):
                continue
            original = getattr(mod, attr)
            if 'runs' not in original.parts:
                continue
            monkeypatch.setattr(mod, attr, fake_runs / original.name, raising=False)

    # src.progress.log() 是在调用时用模块级 PROJECT_ROOT 拼 runs/logs/ 的
    # （不是上面的 Path 常量），不重定向的话所有会打日志的测试都会写进真实
    # runs/logs/<日期>.log —— 排查问题时会把测试日志当成真机运行记录。
    try:
        import src.progress as _progress
        monkeypatch.setattr(_progress, 'PROJECT_ROOT', tmp_path, raising=False)
    except Exception:                          # noqa: BLE001
        pass

    yield fake_runs


@pytest.fixture
def repo_root() -> Path:
    """仓库根（只读用途——读取源码/文档做断言）。"""
    return ROOT


@pytest.fixture
def runs_dir(isolate_runs) -> Path:
    """隔离后的 runs/ 目录（可写）。"""
    return isolate_runs
