"""UI 定位注册表：u2 控件选择器 + OCR 文字 + 相对坐标兜底（分辨率无关）。

取代原 templates/ 模板匹配。每个逻辑名（沿用原模板名，场景代码不用改）映射到
若干定位方式，按顺序尝试：

- xpath: u2 XPath 路径列表（d.xpath），命中返回元素中心，score 记 1.0
- xpath_ocr: [{'xpath': 路径, 'ocr': [候选文字]}]，先用 XPath 取元素范围，
       只对该范围裁剪的小图做 OCR（整屏 OCR 慢，状态文字类定位优先用这个），
       命中返回文字中心的屏幕坐标与置信度；xpath 未命中或区域内没有目标文字
       则继续尝试后续方式
- u2:  uiautomator2 控件选择器列表（原生控件树可及的范围，如系统/QQ 原生弹窗），
       命中返回控件中心，score 记 1.0
- ocr: 候选文字列表，对整屏截图做 RapidOCR，任一命中即返回文字中心与置信度
       （QQ 宠物大部分界面是 canvas 自绘渲染，游戏内按钮主要靠这个）
- rel: 720x1280 参考坐标，按当前分辨率等比换算；作为"必然命中"的点击兜底，
       只给无文字、纯图形且位置固定的元素用（如左上 back 箭头），
       不要给需要"检测是否存在"的场景用

OCR 文案是按界面推断的经验值，换游戏版本后如识别不到，
用 scenarios/runner.py --test <场景>.<方法> 真机逐屏校准本表即可。
"""
from __future__ import annotations

import numpy as np

from .ocr import find_all_text, find_text, ocr_fullscreen, ocr_texts
from .u2dev import U2Device

# OCR 命中的最低置信度
OCR_MIN_SCORE = 0.5

# 同一张 screen 连续查多个 OCR 定位时复用识别结果（一轮检测共享快照，
# 期间屏幕内容不会变；换下一张 screen 对象时自动失效）。强引用是刻意的，
# 防止只用 id(screen) 时对象释放后地址复用导致误命中缓存。
_ocr_cache: tuple[np.ndarray, tuple[int, int, int, int] | None,
                 list[tuple[str, int, int, float]]] | None = None

# 命中缓存：entry 标了 'cache': True 的定位，第一次命中后记住坐标，
# 之后 see() 直接返回缓存点、不再走任何识别（只适合位置固定的元素，如 back）。
_locate_cache: dict[str, tuple[int, int, float]] = {}

# 区域 bounds 缓存：entry 标了 'cache': True 时，see_bounds() 第一次命中后
# 记住 (x1, y1, x2, y2)，之后直接复用（只适合位置固定的裁剪区域，如 status_region）。
_bounds_cache: dict[str, tuple[int, int, int, int]] = {}

def _ocr_texts_cached(
    screen: np.ndarray, region: tuple[int, int, int, int] | None = None
) -> list[tuple[str, int, int, float]]:
    """对 screen 的指定区域 OCR；同一 screen 同一区域直接复用结果。

    整屏（region=None）走 ocr_fullscreen：先等比缩放到接近 720x1280 再识别，
    坐标已还原回原图；裁剪区域直接用原图（调用方已自行缩放）。
    """
    global _ocr_cache
    if _ocr_cache is not None and _ocr_cache[0] is screen and _ocr_cache[1] == region:
        return _ocr_cache[2]
    if region is None:
        results = ocr_fullscreen(screen)
    else:
        x1, y1, x2, y2 = region
        results = ocr_texts(screen[y1:y2, x1:x2])
    _ocr_cache = (screen, region, results)
    return results

def ocr_screen(screen: np.ndarray) -> list[tuple[str, int, int, float]]:
    """整屏 OCR（同一 screen 复用结果）；给 see() 之外的自定义解析用。"""
    return _ocr_texts_cached(screen)

# 学习/工作选择框共用前缀：三条 xpath 仅最后一段 FrameLayout 序号不同。
# 锚定"嵌套双层 RecyclerView"（选课面板里的卡片轮播），真机验证命中；
# 之前从 ckj 出发的绝对路径层级深、随页面结构漂移，容易整链失效。
# 三栏容器：头部两层锚定后，中间改用 // 后代搜索找内层 RecyclerView，尾部保持纯步进。
# 外层 RecyclerView(首命中) -> FL[1] -> FL[1] ->（中间层数不固定）-> 内层 RecyclerView[1] -> FL[1]
# 中间之所以不能写死 '/FL[1]'：2026-09-24 实测游戏更新后中间多包了一层 FrameLayout
# （实际结构是 FL[1]/FL[1]/FL[1]/RecyclerView[1]），原 "/" 步进让整条链断掉 ——
# select_box_1/3 全部定位失败，打工任务报"未定位到选择框，无法归位"，
# 重试/回主页/重启恢复三级全挂后发告警退出；而 _bounds_cache 是模块级缓存，
# 进程内早已缓存的旧 bounds 掩盖了这个问题，直到调度器重启才暴露。
# 现在头部两层仍用纯步进（解析快，且不会被页面下方其它 RecyclerView 抢中），
# 只把中间层数放开为 // —— 实测新旧结构都能命中同一个卡片容器。
# （上游同期把头部也放开成 '//RV//RV'；两种都能命中，这里保留头部步进版，
#   因为头部步进能避开页面下方其它 RecyclerView 的抢中。）
SELECT_BOX_XPATH = (
    '//androidx.recyclerview.widget.RecyclerView'
    '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
    '//androidx.recyclerview.widget.RecyclerView[1]'
    '/android.widget.FrameLayout[1]'
)

LOCATORS: dict[str, dict] = {
    # 主页面标志：金币胶囊（仅用于检测是否在主页面，不要点它——点出门用
    # leave_home）。只有自己主页面有这个元素，好友宠物页没有
    # （之前用"宠物状态"容器会被好友页误判成主页面）
    'main_sign': {
        'xpath': ['//*[@content-desc="金币胶囊"]']
    },
    # 主页面"出门"按钮（点击用）：空闲时 content-desc="出门"，进行中时变成
    # "打工"/"学习"/"冒险"/"被雇佣"（点击直达进行中面板）；xpath 优先，坐标兜底
    'leave_home': {
        'cache': True,
        'xpath': [
            '//*[@content-desc="出门"]',
            '//*[@content-desc="打工"]',
            '//*[@content-desc="学习"]',
            '//*[@content-desc="冒险"]',
            '//*[@content-desc="被雇佣"]',
        ],
        'rel': (359, 1103),
    },
    # 主页面右侧「好友」按钮（点击开好友列表面板）：
    # 面板里"这家有可领福袋"的行会带一个福袋图标，用它筛出该去哪几家，见 gift_bag.scan_friend_list
    'main_friend_btn': {
        'xpath': ['//*[@content-desc="friend"]'],
        'rel': (638, 852),
    },
    # 主页面"钱袋"= 自己家的福袋（2026-09-29 实测）：点击弹「5个福袋共 N 金币，
    # 已领 M 个」+ 领取人列表，主人自己点一次领走一个（一个人一个周期只能领一次）。
    # 有 content-desc，稳定；bounds 300x300、中心 (210,1506) @1080x2412
    # （见 scenarios/gift_bag.py 的 claim_home_bag）
    'home_bag': {
        'xpath': ['//*[@content-desc="钱袋"]'],
    },
    # 宠物状态面板展开/收起按钮（点击用）：xpath 优先，参考坐标兜底
    'pet_status': {
        'xpath': ['//*[@content-desc="宠物状态"]'],
        'rel': (520, 120),
    },
    # ---- 衣橱（主页面右上角「装扮」） ----
    # 主页面右上角黄色衣服按钮（实测 content-desc="装扮"，bounds
    # [894,108][1020,234] @1080x2412）。点它进衣橱：服饰 / 背景 / 道具。
    'wardrobe': {'xpath': ['//*[@content-desc="装扮"]']},
    # 衣橱顶部页签「服饰 / 背景 / 道具」是 canvas 自绘，控件树读不到，只能整屏 OCR。
    # 道具页签上的红点表示每日福利/看广告礼包还没领（红点不是文字，不依赖它）。
    'wardrobe_items_tab': {'ocr': ['道具']},
    # 道具页两张大卡（content-desc 可读，物品名随活动会变，只锚前缀）：
    #   未领免费 = 「领取 高钙奶 x 1」；未领广告 = 「看视频领取 高钙奶 x 3」
    #   领取后都会变成「高钙奶 x N，已领取」—— 用这个判断今天领没领过。
    'daily_gift_free': {'xpath': ['//*[starts-with(@content-desc, "领取 ")]']},
    'daily_gift_ad': {'xpath': ['//*[contains(@content-desc, "看视频领取")]']},
    'daily_gift_claimed': {'xpath': ['//*[contains(@content-desc, "已领取")]']},
    # 激励视频右上角关闭 X（SDK 自带 content-desc，2026-11 实测；
    # 没有该描述时由 src/ad_bonus.py 退回坐标点击）
    'ad_close': {'xpath': ['//*[@content-desc="点击退出关闭视频"]']},
    # 奖励弹层（衣橱每日福利/广告礼包/活动领奖）：全屏可点节点，点任意空白处关闭
    'reward_popup': {'xpath': ['//*[@content-desc="关闭奖励弹窗"]']},

    # ---- 新年圆梦 · 好事发生（2027-01-01 ~ 2027-01-08 元旦限时活动）----
    # 主页面右上角「装扮」正下方：content-desc="元旦活动"，图标文字「好事发生」
    'newyear_event_entry': {
        'xpath': ['//*[@content-desc="元旦活动"]'],
        'ocr': ['好事发生'],
    },
    # 活动主页底部双页签（用来确认已进入活动页）
    'newyear_event_page': {
        'xpath': ['//*[@content-desc="新年小事"]', '//*[@content-desc="好运商城"]'],
    },
    # 活动主页右侧黄色竖签「签到分享」
    'newyear_checkin_share': {'xpath': ['//*[@content-desc="签到分享"]']},
    # 活动主页每日任务日历卡右箭头「下一个任务」
    'newyear_next_task': {'xpath': ['//*[@content-desc="下一个任务"]']},

    # ---- 进行中活动卡片上的「道具」（学习/打工用道具，见 src/items.py）----
    # 出门页底部「正在学习 / 正在打工」卡片里那个 +（实测 content-desc
    # prop_card_add，bounds [346,2040][497,2191] @1080x2412）。
    # **主页面底部的状态卡没有这个 +**，必须先出门。
    'prop_card_add': {'xpath': ['//*[@content-desc="prop_card_add"]']},
    # 道具面板右上角关闭 ×
    'prop_panel_close': {'xpath': ['//*[@content-desc="prop_panel_close"]']},
    # 「购买道具」面板（钻石买道具）：点 + 时**没有可用道具**会直接弹这个
    # （打工实测：没有打工道具时点 + 直接进购买页，商品是波波奶茶/元气美式）。
    # 识别到它只意味着"这次没道具可用" —— 点右上角 × 关掉，绝不能点商品或「购买」。
    'prop_purchase_close': {'xpath': ['//*[@content-desc="prop_purchase_close"]']},
    # 面板右侧的「购买道具」入口（钻石买道具）：**只用来断言，绝不点击**。
    # 真机上误点会弹「购买道具」面板（购买咕噜酸奶 / 购买高钙奶 / 购买），
    # 所以抠坐标时必须把它排除在道具槽之外。
    'prop_exchange_add': {'xpath': ['//*[@content-desc="prop_exchange_add"]']},
    # 道具槽（prop_slot_1 / prop_slot_2 …）：横向 RecyclerView 里一种道具一个槽，
    # 点居中的那个 = 用它一个。多个槽要一起取，走 items.prop_slots() 直接解析控件树。
    'prop_slot': {'xpath': ['//*[starts-with(@content-desc, "prop_slot_")]']},
    # 新版出门玩法（outdoor v2）进行中卡片底部直出的道具栏：无需点 + 开面板，
    # 直接点库存 > 0 的 outdoor_v2_prop_N（库存为 0 的槽绝不能点，会弹钻石购买页）
    'prop_v2_help': {'xpath': ['//*[@content-desc="道具说明"]']},
    'prop_v2_slot': {'xpath': ['//*[starts-with(@content-desc, "outdoor_v2_prop_")]']},

    # 左上返回箭头（位置固定，cache 命中一次后直接复用坐标）
    'back': {
        'cache': True,
        'xpath': [
            '//*[@content-desc="返回"]',
            '//*[@content-desc="职业树"]/preceding-sibling::android.widget.FrameLayout[2]',
            '//*[@content-desc="history_back"]',
        ],
    },
    'quit': {'xpath': ['//*[@content-desc="返回"]']},

    # 职业升级弹窗（出门页新弹窗）：点"查看"进职业树，再用系统返回键关闭
    'career_upgrade': {'ocr': ['学院校长','你将进阶成为', '恭喜！']},
    # 获得新职业弹窗（"神秘人" + "快去职业树里看看吧"）：按钮是"去看看"，同样进职业树
    'career_new': {'ocr': ['神秘人', '快去职业树里看看吧']},
    'career_upgrade_view': {'ocr': ['查看']},
    'career_new_view': {'ocr': ['去看看']},
    # 职业树页面（查看后进入）：无原生返回键，靠系统返回键逐层退出
    'career_tree': {'ocr': ['职业树']},
    # 主页面捷径进职业树（2026-09-14 实测，比"出门→职业小镇→右上角树形图标"少两步）：
    # 主页面顶部头像/名字区（content-desc="宠物资料"）→ 宠物资料页的「职业」卡片 → 职业树。
    # 「宠物资料」是 xpath 精确匹配；「职业」卡片在宠物资料页的四个卡片之一
    # （等级/勋章/职业/战力，y≈902 一行），页面唯一，故直接按 desc 匹配。
    'pet_profile': {'xpath': ['//*[@content-desc="宠物资料"]']},
    'pet_profile_career': {'xpath': ['//*[@content-desc="职业"]']},

    # 轮播选择框：大容器 bounds 按 2:2:1 分割成左/中/右三个可见槽位中心。
    # 容器 xpath 命中一次后 cache bounds，select_box_N 由它推导（免各自 dump）
    'select_box_container': {
        'cache': True,
        # 锚定嵌套双层 RecyclerView 的内层卡片行容器（见 SELECT_BOX_XPATH 注释），
        # 不依赖会随 QQ 更新漂移的深层绝对路径。
        'xpath': [SELECT_BOX_XPATH],
    },
    # 2:2:1 分割：左 2/5 中心=1/5 宽，中 2/5 中心=3/5 宽，右 1/5 中心=9/10 宽
    'select_box_1': {'from_bounds': 'select_box_container', 'split': (1, 5)},
    'select_box_2': {'from_bounds': 'select_box_container', 'split': (3, 5)},
    'select_box_3': {'from_bounds': 'select_box_container', 'split': (9, 10)},

    # ---- 学习 ----
    # 出门地图入口：2026-09 起各建筑有专属 content-desc（study/work/adventure），
    # 直接锚定；旧的 map_blank/FrameLayout[n] 序号路径随建筑增删漂移，仅作兜底
    'school': {
        'xpath': ['//*[@content-desc="study"]',
                  '//*[@content-desc="map_blank"]/android.widget.FrameLayout[2]/android.widget.FrameLayout[1]']
               ,'ocr': ['宠物学园']},
    # 新版宠物学园地图页（点 study 后先到四所学园地图，再点 academy_1..4 进选课面板）
    'school_map': {'xpath': ['//*[@content-desc="宠物学园"]']},
    'school_tab_智力': {'xpath': ['//*[@content-desc="智力"]']},
    'school_tab_力量': {'xpath': ['//*[@content-desc="力量"]']},
    'school_tab_魅力': {'xpath': ['//*[@content-desc="魅力"]']},
    # 新版按钮文案：未结课为「去学习」，已结课重修为「进阶学习」；保留「去上课」兼容旧版
    'school_start': {
        'xpath': ['//*[@content-desc="去学习"]',
                  '//*[@content-desc="进阶学习"]',
                  '//*[@content-desc="去上课"]']
               ,'ocr': ['去学习', '进阶学习', '去上课']},
    'school_in': {
        'xpath': ['//*[@content-desc="学习中"]'],
        'ocr': ['正在学习', '学习中', '制作中'],
    },
    # 新版结算页「分享」无 content-desc，挂 OCR 兜底（再学一次/本次获得/分享）
    'school_end': {
        'xpath': ['//*[@content-desc="分享"]'],
        'ocr': ['再学一次', '分享', '本次获得'],
    },
    # 新版课程最后一节结课时先弹「恭喜结课」纪念卡，需点空白处退出才会露出结算页
    'course_cert_popup': {
        'xpath': ['//*[@content-desc="点击空白处退出"]'],
        'ocr': ['点击空白处退出', '恭喜结课'],
    },
    # 毕业标志：旧版当前学园毕业后学校面板没有"去上课"，而是"去找同学玩"；
    # 此时点"关闭"再点两次 back 回主页面，重新进学校选下一阶段课程
    'school_graduated': {'xpath': ['//*[@content-desc="去找同学玩"]']},
    'school_graduate_close': {'xpath': ['//*[@content-desc="关闭"]']},
    # 学习/打工进行中页面的"鼓励宠物"按钮（点击提升心情/互动收益；结算页没有该按钮，
    # 非阻塞调度在登记 pending 离开进行中页面前就地快速点击，见 scenario._encourage_burst）。
    # xpath 优先：复用 wait_end 已有的控件树快照，避免 u2 选择器再实时查一次
    'encourage_pet': {'xpath': ['//*[@content-desc="鼓励宠物"]']},

    # ---- 打工 ----
    'town': {
        'xpath': ['//*[@content-desc="work"]',
                  '//*[@content-desc="map_blank"]/android.widget.FrameLayout[4]/android.widget.FrameLayout[1]']
               ,'ocr': ['职业小镇']},
    # 新版职业小镇地图页（点 work 或好友家 hire 后均落在此页，8 栋建筑为 career_1..8）
    'town_map': {'xpath': ['//*[@content-desc="宠物职业小镇"]']},
    # 新版按钮文案为「开始打工」，保留「去打工」兼容旧版
    'work_start': {
        'xpath': ['//*[@content-desc="开始打工"]', '//*[@content-desc="去打工"]'],
        'ocr': ['开始打工', '去打工'],
    },
    # work_start 被体力/清洁不足挡住时：新版为「照顾一下」，旧版为「去照顾一下」
    'go_care': {
        'xpath': ['//*[@content-desc="照顾一下"]', '//*[@content-desc="去照顾一下"]'],
    },
    'work_in': {
        'xpath': ['//*[@content-desc="打工中"]'],
        'ocr': ['正在打工', '打工中', '工作中'],
    },
    # 新版结算页「分享」无 content-desc，挂 OCR 兜底（再次打工/本次获得/分享）
    'work_end': {
        'xpath': ['//*[@content-desc="分享"]'],
        'ocr': ['再次打工', '分享', '本次获得'],
    },
    # 新版委托面板：已附带雇佣伙伴时显示「伙伴 <名>」（不再出现「雇佣」入口）；
    # 「免费刷新委托清单」每天 0 点重置一次，用完变成「购买刷新券」绝不能点
    'work_partner': {'xpath': ['//*[starts-with(@content-desc, "伙伴 ")]']},
    'work_free_refresh': {'xpath': ['//*[@content-desc="免费刷新委托清单"]']},
    'work_outworker': {
        # 新版委托面板右下区域「雇佣+」按钮直接带 content-desc="雇佣"；
        # 雇佣弹窗未打开时页面唯一，后两条保留兼容旧版
        'xpath': [
            '//*[@content-desc="雇佣"]',
            '//*[@content-desc="雇佣有额外加成"]'
            '/../../preceding-sibling::android.widget.FrameLayout[1]',
            '//*[@resource-id="com.tencent.mobileqq:id/ckj"]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[2]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[4]'
            '/androidx.recyclerview.widget.RecyclerView[1]'
            '/android.widget.FrameLayout[1]/android.widget.FrameLayout[3]'
            '/android.widget.FrameLayout[4]',
        ],
    },
    'employ_close': {'xpath': ['//*[@content-desc="关闭"]']},
    # 雇佣按钮：OCR 文字"雇佣"（面板标题"宠友雇佣加成排行榜"也含"雇佣"但在左侧）。
    # 挑哪个按钮点的逻辑在 work.pick_employ_button（按整屏 OCR 结果选行）；
    # 整屏 OCR 约 0.5s，比深路径 xpath + dump 控件树（4s+）快得多。
    # xpath 供 hire_wait 按行枚举按钮（find_xpath_all，见 work.employ_rows）。
    'employ': {'xpath': ['//*[@content-desc="雇佣"]'], 'ocr': ['雇佣']},
    # 雇佣面板每行的头像（content-desc "访问宠物主页"）：点头像进该好友主页
    # （好友忙碌时可看剩余时间，见 work.py 的 hire_wait）；每行一个，用于把
    # OCR 出来的状态文字（雇佣/出门中/被雇佣中/对方今天很累了）配到具体行。
    # 与 'employ' 一样是"多点枚举"用（find_xpath_all），不要走 see() 取首点。
    'employ_avatar': {'xpath': ['//*[@content-desc="访问宠物主页"]']},

    # ---- 冒险 ----
    'adventure': {
        'cache': True,
        # 出门地图的冒险建筑入口：2026-09 起各建筑有专属 content-desc（`adventure`），
        # 直接锚定最稳（上游真机验证命中）。下面那条 map_blank 深层路径是旧版结构，
        # 官方 9.3.65 改版后已失效（不再命中），仅留作旧版兜底。
        # 已失效时的实际表现：走下面的整屏 OCR「冒险」——地图页下方那颗白胶囊标签，
        # 2026-09-28 在真机逐点验证过 (474,1782) 点它就是打开冒险面板。
        # 新版取不到 uiautomator idle state（页面一直在动），重建不了控件路径，
        # 所以不另写硬编码路径；有了 content-desc 这条也不再需要。
        'xpath': ['//*[@content-desc="adventure"]',
                  '//*[@content-desc="map_blank"]/android.widget.FrameLayout[3]/android.widget.FrameLayout[1]']
               ,'ocr': ['冒险']},
    'adventure_start': {
        # 不能加 cache：连跑衔接里要靠它判断是否真的进了冒险准备页，
        # 缓存会让 see() 在还没进准备页时也返回旧坐标（误报"已出现 adventure_start"，
        # 随后在出门页面傻点"开始"、adventure_in 永远不出现）
        # **官方 9.3.65 改版**（2026-09-28 实发）：冒险面板底部按钮文案「开始」→「出发」，
        # 旧 xpath 永远命中不到 → 导航重试 10 次失败 → 回主页面重试 → 最后走恢复链路，
        # 每轮都白跑一趟。保留「开始」兼容旧版；OCR 也把两个都挂上兜底
        # （2026-09 更新同时新增了冒险类型卡：附近走走 / 诗和远方）。
        # 依据：新面板截图 runs/error_retry2_20260928_180542.png；
        # 且「出发」在官方包 ai_pet_play_2850 命中、「附近走走/诗和远方」是服务端下发的。
        'xpath': ['//*[@content-desc="出发"]', '//*[@content-desc="开始"]'],
        'ocr': ['出发', '开始']},
    # 冒险类型卡（2026-12 新版已带原生 content-desc，保留 OCR 兜底）；
    # 选中态边框判断见 adventure.py 的 _card_selected
    'adventure_type_near': {'xpath': ['//*[@content-desc="附近走走"]'], 'ocr': ['附近走走']},
    'adventure_type_far': {'xpath': ['//*[@content-desc="诗和远方"]'], 'ocr': ['诗和远方']},
    'adventure_in': {'ocr': ['正在冒险', '冒险中']},
    'adventure_end': {'xpath': ['//*[@content-desc="分享"]'], 'ocr': ['分享', '继续冒险']},
    # 冒险进行中页面的「召回」按钮：2026-12 实测 OCR 偶将「召回」漏读成单字「召」，
    # 优先走原生 content-desc="召回"
    'adventure_recall': {'xpath': ['//*[@content-desc="召回"]'], 'ocr': ['召回']},
    # 冒险详情框（"天色不对"检测）不再用 xpath 裁剪：游戏更新会改控件层级导致
    # xpath 失效，且实测下半屏整体 OCR 更快——recall_bad_weather 直接 OCR 下半屏
    'adventure_recall_confirm': {
        # 不能加 cache：每次天气不好召回都要真实确认"确认召回"弹窗出现了，
        # 缓存会让 see() 在弹窗没出现时也返回旧坐标去点（点错页面元素、误计数）
        'xpath': ['//*[@content-desc="确认召回"]'],
        'ocr': ['确认召回', '确定召回'],
    },

    # ---- 被雇佣 ----
    # 整屏 OCR 关键词检测；不能加"雇佣规则"——它是按钮，
    # wait_employed_back 防休眠会点击命中点，点中会打开规则页；
    # "被雇佣中"标题和"剩余"标签都只是文字，点击安全。
    'employed_in': {'ocr': ['被雇佣中', '雇佣中']},
    # 召回标志不在注册表：分成比例要解析具体数值（雇佣者<=25% 且被雇佣者>=75%
    # 才命中，方向不能反），见 scenario.see_employed_sign / ocr.parse_employed_ratio
    # 召回按钮：OCR 定位——wait_employed_back 里 see_employed_sign 已对同一 screen 做整屏 OCR
    # （_ocr_texts_cached 缓存），这里直接复用，无需额外 dump/识别
    'employed_come_back': {'ocr': ['现在召回', '召回']},
    'employed_come_back_confirm': {
        # 控件树太复杂了，走u2速度太慢
        'ocr': ['确认召回', '确定召回', '确认', '确定'],
    },
    'employed_end': {'xpath': ['//*[@content-desc="分享"]']},

    # ---- 踩踩（访问好友） ----
    'visit_friends': {'xpath': ['//*[@content-desc="好友"]']},
    # 好友面板里每个好友行一个"访问"（自绘页面，无 clickable，按坐标点）；
    # see() 取第一个命中 = 最上方好友
    'visit': {'xpath': ['//*[@content-desc="访问"]', '//*[@content-desc="回访"]']},
    # 已踩标志：好友宠物页今天已踩过（踩踩按钮变成"已踩"），
    # 踩踩前检测到就跳过该好友直接切换下一个，不重复计数
    'visit_stepped': {'u2': [{'description': '已踩'}]},
    'visit_step': {
        'u2': [{'description': '踩踩'}],
    },
    # 好友列表项（content-desc 形如 "好友 <昵称>"，注意带空格前缀，
    # 和入口按钮"好友"区分）；切换逻辑见 visit.py（累积名单、按顺序切换）
    'visit_friend_item': {'xpath': ['//*[starts-with(@content-desc, "好友 ")]']},

    # ---- 摸摸（好友家的宠物） ----
    # 好友宠物页右上角的火花状态按钮：有火花时里面显示 "54天"（N 天），
    # 没有火花时显示 "待重燃"（scenarios/touch.py 裁它的 bounds 做 OCR）
    'friend_spark': {'xpath': ['//*[@content-desc="火花"]']},
    # 好友列表筛选行的「互动」排序标签（只有文字、无 content-desc / xpath）
    'friend_tab_interact': {'ocr': ['互动']},

    # ---- PK（好友对战） ----
    'pk': {'xpath': ['//*[@content-desc="PK"]']},
    'pk_in': {'ocr': ['正在PK']},  # 进行中状态：全屏 OCR 关键词（PK 页 canvas 自绘）
    # "开始"精确匹配；雇了保镖后按钮变"支付350开始"（首局支付佣金），contains 兜底
    'pk_start': {'xpath': ['//*[@content-desc="开始"]',
                           '//*[contains(@content-desc, "开始")]']},
    'pk_end': {'xpath': ['//*[@content-desc="分享"]']},
    'pk_again': {'xpath': ['//*[@content-desc="再来一局"]']},

    # ---- 好友雇佣（好友家的雇佣按钮） ----
    # 范围内带雇佣剩余 CD 倒计时（如 28:05），hire_friend.py 裁这块 OCR 判倒计时
    'hire': {'xpath': ['//*[@content-desc="hire"]']},

    # ---- 体力/清洁不足弹窗或面板禁用按钮 ----
    # 点开始上课/打工/冒险/PK 时，旧版弹整句 content-desc 提示，新版直接把底部按钮变成
    # 「体力不足」/「清洁不足」；命中后回主页面护理一次再重试当前任务
    'pet_low_energy': {
        'xpath': [
            '//*[@content-desc="你的宠物体力不足，请回家补充体力"]',
            '//*[@content-desc="体力不足"]',
        ],
    },
    'pet_low_clean': {
        'xpath': [
            '//*[@content-desc="你的宠物清洁值不足，请回家洗澡"]',
            '//*[@content-desc="清洁不足"]',
        ],
    },

    # ---- 照顾 ----
    # 宠物状态面板区域：care.read_status 只裁这块做 OCR（整屏/半屏太慢）；
    # 位置固定，cache 命中一次后 see_bounds() 直接复用 bounds。
    # 注意：该深层结构 xpath 在好友宠物页可能误命中底部好友列表栏，
    # read_status 有 OCR 结果校验（一个状态关键词都没有则回退上半屏重识别）兜底
    'status_region': {
        'cache': True,
        'xpath': ['//*[@resource-id="com.tencent.mobileqq:id/ckj"]'
                  '/android.widget.FrameLayout[1]/android.widget.FrameLayout[2]'
                  '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'
                  '/android.widget.FrameLayout[1]/android.widget.FrameLayout[5]'],
    },
    'feed': {'xpath': ['//*[@content-desc="feed"]']},
    # 一键护理按钮（content-desc 以 one_click_care 开头，后缀不固定，前缀匹配）；
    # 护理方式配置为"一键护理"时，照顾流程只点它——不读状态、不手动喂食/洗澡
    'one_click_care': {'xpath': ['//*[starts-with(@content-desc, "one_click_care")]']},
    # one_click_care 的父级"照顾区域"：踩踩时 OCR 判断是否有"exp"经验值（经验日常）
    'care_region': {'xpath': ['//*[starts-with(@content-desc, "one_click_care")]/parent::*']},
    # 一键护理后的支付确认按钮：点击护理按钮后若弹出"支付并护理"，必须点掉才完成护理
    'one_click_pay': {'xpath': ['//*[@content-desc="支付并护理"]']},
    # 饼干不足（无 feed_10）时的金币兑换食物：喂食面板点"兑换食物" ->
    # 兑换弹窗数量输入框（//*[@text="5"]，set_text 改 99，见 care.py 的 _exchange_food）
    # -> 点"支付 xx 金币"（金额不固定：前缀"支付" + 含"金币"）。
    # 页面有两个"兑换食物"节点，先匹配到的那个 bounds 虚高（y 917~1280，可见内容
    # 只有顶部 917~996）：直接点节点中心（y≈1098 的空白区）点不开弹窗，
    # 改为点其第一个子 ImageView（可见按钮图标中心，实测可点开）
    'exchange_food': {'xpath': ['//*[@content-desc="兑换食物"]/android.widget.ImageView[1]']},
    # 兑换弹窗里先点选的商品项：点它后再点数量输入框改 99（见 care.py 的 _pay_buy_popup）
    'cookie_5': {'xpath': ['//*[@content-desc="饼干，5金币"]']},
    # 香皂不足（无 shower_10）时的金币购买洗澡道具：洗澡面板点"购买洗澡道具" ->
    # 购买弹窗数量输入框（//*[@text="10"]，set_text 改 99，见 care.py 的 _buy_soap）
    # -> 点"支付 xx 金币"（与兑换食物弹窗相同，共用 exchange_pay）
    'buy_soap': {'xpath': ['//*[@content-desc="购买洗澡道具"]/android.widget.ImageView[1]']},
    # 购买弹窗里先点选的商品项：点它后再点数量输入框改 99（同 _pay_buy_popup）
    'soap_2': {'xpath': ['//*[@content-desc="香皂片，2金币"]']},
    'exchange_pay': {'xpath': ['//*[starts-with(@content-desc, "支付")'
                               ' and contains(@content-desc, "金币")]']},
    'feed_10': {
        'xpath': ['//androidx.recyclerview.widget.RecyclerView'
                  '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'],
    },
    'shower': {'xpath': ['//*[@content-desc="洗澡"]']},
    'shower_10': {
        'xpath': ['//androidx.recyclerview.widget.RecyclerView'
                  '/android.widget.FrameLayout[1]/android.widget.FrameLayout[1]'],
    },
}

def see(
    dev: U2Device, name: str, screen: np.ndarray | None = None, source=None
) -> tuple[int, int, float] | None:
    """定位名为 name 的 UI 元素，命中返回 (中心x, 中心y, score)，否则 None。

    screen: 已截好的屏幕（numpy RGB），传 None 则按需现截（仅 OCR 方式需要）。
    source: dev.hierarchy() 的控件树快照；一轮检测多个元素时共享，
        避免每个 xpath 都重新 dump 全树（dump 一次约 1-3 秒）。
    entry 标了 'cache': True 时，第一次命中后坐标记入 _locate_cache，
    之后直接返回缓存点，不再做任何识别。
    """
    entry = LOCATORS.get(name)
    if entry is None:
        raise KeyError(f'未定义的定位名: {name!r}（请在 src/locators.py 的 LOCATORS 中登记）')

    if entry.get('cache'):
        hit = _locate_cache.get(name)
        if hit:
            return hit
        result = _locate(dev, entry, screen, source)
        if result:
            _locate_cache[name] = result
        return result
    return _locate(dev, entry, screen, source)

def _locate(
    dev: U2Device, entry: dict, screen: np.ndarray | None = None, source=None
) -> tuple[int, int, float] | None:
    """按注册表 entry 的定位方式依次尝试（不含缓存逻辑）。"""
    base = entry.get('from_bounds')
    if base:
        # 由另一个定位的 bounds 推导中心（如 select_box_N 从容器 2:2:1 分割）
        bounds = see_bounds(dev, base, source)
        if not bounds:
            return None
        x1, y1, x2, y2 = bounds
        num, den = entry['split']
        w = x2 - x1
        return x1 + round(w * num / den), (y1 + y2) // 2, 1.0
    for path in entry.get('xpath', []):
        hit = dev.find_xpath(path, source)
        if hit:
            return hit[0], hit[1], 1.0

    for spec in entry.get('xpath_ocr', []):
        bounds = dev.find_xpath_bounds(spec['xpath'], source)
        if not bounds:
            continue
        if screen is None:
            screen = dev.screenshot()
        x1, y1, x2, y2 = bounds
        results = _ocr_texts_cached(screen, bounds)
        for target in spec['ocr']:
            hit = find_text(results, target)
            if hit and hit[2] >= OCR_MIN_SCORE:
                # OCR 坐标是裁剪图内的，换算回屏幕坐标
                return x1 + hit[0], y1 + hit[1], hit[2]

    for selector in entry.get('u2', []):
        hit = dev.find_ui(selector)
        if hit:
            return hit[0], hit[1], 1.0

    if 'ocr' in entry:
        if screen is None:
            screen = dev.screenshot()
        results = _ocr_texts_cached(screen)
        for target in entry['ocr']:
            hit = find_text(results, target)
            if hit and hit[2] >= OCR_MIN_SCORE:
                return hit

    if 'rel' in entry:
        x, y = dev.rel(*entry['rel'])
        return x, y, 1.0
    return None

def locate_cached(name: str) -> tuple[int, int, float] | None:
    """只查命中缓存坐标，不触发任何识别/dump；未缓存返回 None。

    给需要"多个定位共享一次控件树 dump"的调用方判断缓存是否齐了用。
    """
    return _locate_cache.get(name)


def see_bounds(dev: U2Device, name: str, source=None) -> tuple[int, int, int, int] | None:
    """定位 name 的元素范围，返回 (x1, y1, x2, y2)，未命中返回 None。

    只支持 xpath 定位；用于位置固定的裁剪区域（如宠物状态面板 status_region）。
    entry 标了 'cache': True 时，第一次命中后 bounds 记入 _bounds_cache，
    之后直接返回缓存，不再查控件树。
    """
    entry = LOCATORS.get(name)
    if entry is None:
        raise KeyError(f'未定义的定位名: {name!r}（请在 src/locators.py 的 LOCATORS 中登记）')
    if entry.get('cache'):
        hit = _bounds_cache.get(name)
        if hit:
            return hit
    for path in entry.get('xpath', []):
        bounds = dev.find_xpath_bounds(path, source)
        if bounds:
            if entry.get('cache'):
                _bounds_cache[name] = bounds
            return bounds
    return None

def see_all(
    dev: U2Device, name: str, screen: np.ndarray | None = None
) -> list[tuple[int, int, float]]:
    """定位 name 的所有命中（OCR 多点），按从上到下、从左到右排序。"""
    entry = LOCATORS.get(name)
    if entry is None:
        raise KeyError(f'未定义的定位名: {name!r}（请在 src/locators.py 的 LOCATORS 中登记）')
    if 'ocr' not in entry:
        raise ValueError(f'{name!r} 没有 ocr 定位方式，不支持多点查找')
    if screen is None:
        screen = dev.screenshot()
    results = _ocr_texts_cached(screen)
    matches: list[tuple[int, int, float]] = []
    for target in entry['ocr']:
        matches.extend(m for m in find_all_text(results, target) if m[2] >= OCR_MIN_SCORE)
    matches.sort(key=lambda m: (m[1], m[0]))
    return matches
