"""职业进度自动识别：主页面 → 宠物资料 → 职业树，OCR 读取 力量/智力/魅力 → 写入 runs/career_plan.json。

用法: .venv/bin/python tools/career_sync.py
最后一行输出 JSON（供 dashboard「自动识别」按钮解析）：
  {"ok": true, "力": 1, "智": 3, "魅": 3}  或  {"ok": false, "reason": "..."}

机制：新版职业小镇已移除顶部三维条，改为复用 career_watch 捷径（宠物资料 → 职业 → 职业树）
读取职业树顶部三维（同时支持打工/学习进行中状态，不与出门活动冲突）。
"""
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from src.career_watch import _open_career_tree_legacy, _open_career_tree_shortcut, read_attrs  # noqa: E402
from src.ocr import ocr_fullscreen  # noqa: E402
from src.config import APP_ROOT  # noqa: E402
from scenarios.work import WorkScenario  # noqa: E402

PLAN_FILE = APP_ROOT / 'runs' / 'career_plan.json'


def read_tree_attrs(ws, h: int) -> dict | None:
    """读职业树顶部 力量/智力/魅力（数值异步加载，重试若干次）。"""
    got = {}
    for attempt in range(1, 8):
        got = read_attrs(ocr_fullscreen(ws.screen()), ymax=int(0.29 * h))
        if len(got) == 3:
            return got
        time.sleep(0.4 if attempt < 4 else 1.0)
    return got if len(got) == 3 else None


def main() -> None:
    ws = None
    try:
        ws = WorkScenario()
        ws.ensure_main_page()
        w, h = ws.dev.window_size()
        opened = _open_career_tree_shortcut(ws, w, h) or _open_career_tree_legacy(ws, w, h)
        if not opened:
            raise RuntimeError('未能进入职业树页面')
        attrs = read_tree_attrs(ws, h)
        if not attrs:
            raise RuntimeError('未识别到三项属性（职业树顶部数值未加载）')
        try:
            data = json.loads(PLAN_FILE.read_text('utf-8'))
        except Exception:
            data = {}
        data.update({'力': attrs['力量'], '智': attrs['智力'], '魅': attrs['魅力']})
        PLAN_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PLAN_FILE.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')
        tmp.replace(PLAN_FILE)
        print(json.dumps({'ok': True, '力': attrs['力量'], '智': attrs['智力'],
                          '魅': attrs['魅力']}, ensure_ascii=False), flush=True)
    except Exception as e:
        print(json.dumps({'ok': False, 'reason': str(e)}, ensure_ascii=False), flush=True)
    finally:
        if ws is not None:
            try:
                ws.ensure_main_page()
            except Exception:
                pass


if __name__ == '__main__':
    main()
