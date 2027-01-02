/**
 * 设置页的字段定义（数据驱动）。
 *
 * 字段名与 `dashboard.py` 的 `apply_settings` 映射表**逐字对应** —— 前端只发
 * `{字段名: 值}`，后端负责校验并写回 config.yaml（ruamel 往返，保留注释）。
 * 所以这里不需要知道配置键（`tasks.school.enabled` 那些），只需知道字段名与控件类型。
 *
 * 结构：一级菜单（MENU）→ 二级分组（GROUPS）→ 分组内若干节（sections）。
 * 分节不是为了好看：设置项合并成 8 页后，一页里 8~11 项必须按"学习 / 职业监控"
 * 这种语义再分一层，否则又是一堵墙。
 */

/** `secret` = 凭据类输入（Token / API Key）：
 *  **只写不回显** —— 后端 `editable_snapshot()` 只下发 `<key>_set`（bool），原值永不下发，
 *  所以前端拿不到"当前值"，输入框始终是空的，留空 = 保持不变。 */
export type FieldKind = 'bool' | 'int' | 'text' | 'select' | 'secret'

export interface FieldDef {
  key: string
  label: string
  kind: FieldKind
  /** select 的选项；也支持用 `'@work_locations'` 这种从 editable 里取选项的写法 */
  opts?: string[]
  /** text 字段的快捷可选列表；支持 `'@friends'` 展开为好友列表缓存（含搜索展开） */
  presets?: string[]
  /** select 的显示文案（值 → 界面上的中文），不写就直接显示值 */
  optLabels?: Record<string, string>
  /** 依赖另一个 bool 字段：它为 false 时本项**置灰不可选**
   *  （如"等他空闲时"依赖"等TA空闲"——开关没开就没什么可等的） */
  enabledWhen?: string
  /** 行内说明。手机上没有 hover，**所有提示都必须显示出来**，不能只写 title。 */
  tip?: string
  placeholder?: string
  unit?: string
}

export interface SectionDef {
  title: string
  fields: FieldDef[]
  /** 附加块：收益档说明表 / TG 运行状态 / 无线固定端口 */
  extra?: 'efficiency' | 'tgbot-status' | 'adb-wireless'
  /** 卡片底部的两列小字说明 */
  notes?: { t: string; b: string }[]
}

export interface GroupDef {
  id: string
  title: string
  /** 一级菜单里的一行说明（合并后光看标题不知道里面有什么） */
  desc: string
  sections: SectionDef[]
}

const CARE_METHODS = ['ocr检测', '一键护理']

/** 二级分组：id 是 `?grp=<id>` 直开用的值（旧的单页 id 有别名，见 SettingsPage） */
export const GROUPS: Record<string, GroupDef> = {
  /** 学习 / 打工 / 冒险已迁至独立 1:1 可视化配置页（SchoolConfigPage / WorkConfigPage / AdvPage），
   *  这里只保留菜单注册项与直链别名，不再重复渲染旧表单。 */
  school: {
    id: 'school',
    title: '学习设置',
    desc: '科目、课时档位、道具、职业解锁监控',
    sections: [],
  },
  work: {
    id: 'work',
    title: '打工设置',
    desc: '选卡策略、刷新、雇佣好友、被雇佣托管',
    sections: [],
  },
  adventure: {
    id: 'adventure',
    title: '冒险设置',
    desc: '冒险路线、每日次数、连跑批次、开始时间与天色策略',
    sections: [],
  },
  events: {
    id: 'events',
    title: '活动设置',
    desc: '限时活动：好事发生签到分享、每日任务、7 日限定课、星币抽奖',
    sections: [
      {
        title: '好事发生活动',
        fields: [
          { key: 'newyear_event_enabled', label: '启用好事发生活动', kind: 'bool', tip: '主页面右侧「好事发生」元旦活动：自动签到分享、领元气档位与每日任务星币，并优先上 7 日限定课；活动结束后入口消失自动跳过' },
          { key: 'newyear_event_checkin_share', label: '自动签到分享与领档位', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '每日自动签到（+5元气）、首次分享（+5元气）并领取已解锁的金币/星币档位奖励' },
          {
            key: 'newyear_event_share_target',
            label: '活动分享给谁',
            kind: 'text',
            enabledWhen: 'newyear_event_checkin_share',
            presets: ['我的电脑', '@friends'],
            placeholder: '留空自动复用每日分享或福袋的分享对象',
            tip: '留空依次复用「每日分享」或「福袋」配置的分享对象；都未配置时只签到和领档位、跳过分享',
          },
          { key: 'newyear_event_claim_daily', label: '自动领每日任务星币', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '轮播检查 4 个每日任务（打工/上课/抽奖等），完成即领星币防止 0 点过期' },
          { key: 'newyear_event_complete_daily', label: '优先完成每日任务', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '当日有未完成的上课/打工每日任务（如累计上课 4 次）时，在配额与金币允许下临时优先调度，完成后自动恢复原主任务顺序' },
          { key: 'newyear_event_auto_course', label: '空闲优先上 7 日限定课', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '宠物空闲且当天有已解锁未完成的「新年好事」30 分钟限定课时，自动直达上课（拿全属性+11与限定图鉴），下课立即领 100 星币' },
          { key: 'newyear_event_auto_draw', label: '好运商城星币自动抽奖', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '当日「参与 2 次抽奖」未完成且星币满 198 时，自动连抽 2 次（仅用星币、绝不消费钻石）并立即领 40 星币奖励；已完成当日抽奖任务则攒币留给明天凑 198，活动最后一天清完剩余星币' },
          { key: 'newyear_event_claim_milestone', label: '自动领第3日好礼与圆梦礼盒', kind: 'bool', enabledWhen: 'newyear_event_enabled', tip: '自动领取第 3 天元气滤镜面饰与 7/7 绵羊抱抱帽头饰 + 50 星币礼盒' },
          { key: 'newyear_event_interval', label: '巡检间隔', kind: 'int', unit: '秒', enabledWhen: 'newyear_event_enabled', tip: '每隔多久进活动页检查并领取刚完成的每日任务与礼盒，默认 1800 秒（30 分钟）' },
        ],
      },
    ],
  },
  limits: {
    id: 'limits',
    title: '限额与调度',
    desc: '每日配额、道具用量、休眠节流、合计停止点、主任务优先级',
    sections: [
      {
        title: '今日配额',
        fields: [
          { key: 'study_quota_hours', label: '今日学习', kind: 'int', unit: '小时', tip: '0 = 今天不学；24 ≈ 不限' },
          { key: 'work_quota_hours', label: '今日打工', kind: 'int', unit: '小时', tip: '0 = 今天不打工；24 ≈ 不限' },
          { key: 'coin_threshold', label: '金币阈值', kind: 'int', unit: '金币', tip: '金币 >= 该值时优先学习，低于则先打工' },
        ],
      },
      {
        title: '道具',
        fields: [
          { key: 'items_enabled', label: '学习/打工用道具', kind: 'bool', tip: '上课、打工开始时自动用进行中卡片底部的增益道具（高钙奶/咕噜酸奶等，提高属性与 A+ 概率）。每次用 1 个，绝不点 0 库存/钻石购买' },
          { key: 'items_study_per_day', label: '每天学习用几个', kind: 'int', unit: '个', enabledWhen: 'items_enabled', tip: '0 = 不用；-1 = 用完（不限每天，每节课 1 个，一直上到库存见底）' },
          { key: 'items_work_per_day', label: '每天打工用几个', kind: 'int', unit: '个', enabledWhen: 'items_enabled', tip: '学习能用的道具和打工能用的道具不一样（由游戏按上下文过滤），两边的用量分开算' },
          { key: 'items_hourglass_enabled', label: '晨光沙漏自动加速', kind: 'bool', tip: '独立于上方道具开关：晨光沙漏免费随时间自动回复充能（上限 100），且加速不计入每日 8 小时疲劳累计时长' },
          { key: 'items_hourglass_threshold', label: '沙漏保留下限', kind: 'int', unit: '个', enabledWhen: 'items_hourglass_enabled', tip: '库存超过该值时，在学习/打工开始后自动消耗超出部分加速（每次 -1 分钟，单次最多 20 次）。设 80 = 防满 100 溢出浪费，设 0 = 尽量用完' },
        ],
        notes: [
          { t: '用的是什么', b: '新版直接在进行中卡片底部点击有库存的道具槽（高钙奶/咕噜酸奶/晨光沙漏）；旧版兼容走「+ → 道具面板」。' },
          { t: '不碰什么', b: '库存为 0 的道具槽与钻石购买入口固定绕开，绝不花钻。沙漏加速时至少保留 1 分钟余量，避免连点打断收尾登记。' },
        ],
      },
      {
        title: '休眠与节流',
        fields: [
          { key: 'quiet_enabled', label: '启用定时休眠', kind: 'bool', tip: '在下方休眠时段内暂停全部托管操作，到点自动恢复，避免 24 小时连续机械轮询' },
          { key: 'quiet_range', label: '休眠时段', kind: 'text', enabledWhen: 'quiet_enabled', placeholder: '01:00-07:30', tip: 'HH:MM-HH:MM，支持跨零点（如 23:30-07:30）' },
          { key: 'quiet_jitter_min', label: '休眠起止随机偏移', kind: 'int', unit: '分钟', enabledWhen: 'quiet_enabled', tip: '0 = 准点；填如 15 则每天入睡和唤醒各自在 0~15 分钟范围内随机取一个偏移' },
          { key: 'task_jitter_max', label: '任务间隔随机延迟', kind: 'int', unit: '秒', tip: '0 = 不加；填如 30 则每轮任务间隔在 0~30 秒范围内随机取一个额外停顿' },
        ],
      },
      {
        title: '停止点',
        fields: [
          { key: 'stop_total_hours', label: '合计满则停止', kind: 'int', unit: '小时', tip: '学习+打工合计满这个小时数就两项都停（转冒险）。0 = 不限' },
        ],
        extra: 'efficiency',
      },
      {
        title: '主任务优先级',
        fields: [
          { key: 'main_order', label: '优先级', kind: 'text', placeholder: 'school>work>adventure', tip: '用 > 分隔，越靠前越优先。三个主任务：学习/打工/冒险（任务列表也可以直接拖动排序；雇好友已并入打工，不再是独立主任务）' },
        ],
      },
    ],
  },
  care: {
    id: 'care',
    title: '护理',
    desc: '体力清洁阈值、护理方式、好友护理',
    sections: [
      {
        title: '自己',
        fields: [
          { key: 'care_enabled', label: '启用护理', kind: 'bool' },
          { key: 'care_energy', label: '体力阈值', kind: 'int', unit: '点', tip: '低于该值就喂食' },
          { key: 'care_clean', label: '清洁阈值', kind: 'int', unit: '点', tip: '低于该值就洗澡' },
          { key: 'care_method', label: '护理方式', kind: 'select', opts: CARE_METHODS, tip: '要拿护理勋章必须用「ocr检测」——一键护理不计入勋章进度' },
          { key: 'care_exchange', label: '补货数量', kind: 'int', unit: '个', tip: '金币补货时一次买多少个（兑换食物/购买洗澡道具共用）' },
          { key: 'care_only_before_main', label: '仅在主任务前检查护理', kind: 'bool', tip: '开启后空闲或挂机期间不再定时点开状态面板巡检，只在准备学习/打工/冒险前自动检查一次，大幅降低高频点击' },
          { key: 'care_interval', label: '检查间隔', kind: 'int', unit: '秒', enabledWhen: undefined, tip: '固定间隔或随机范围下限；不想高频点面板建议设 600~900 秒' },
          { key: 'care_interval_max', label: '间隔随机上限', kind: 'int', unit: '秒', tip: '0 = 固定间隔；填大于上方检查间隔的值（如 1200），每次巡检后就在最小~最大范围内随机取下一次等待时间' },
        ],
      },
      {
        title: '好友护理',
        fields: [
          { key: 'friend_care_enabled', label: '启用好友护理', kind: 'bool', tip: '好友护理已并入「护理」任务：护理每轮检查完自己之后，到点就顺路去好友家护理一次。关掉只做自己的护理' },
          { key: 'friend_care_name', label: '好友', kind: 'text', placeholder: '宠物名或主人名', tip: '留空则不会做，需要填一个好友' },
          { key: 'friend_care_range', label: '时间段', kind: 'text', placeholder: '00:00-00:00', tip: 'HH:MM-HH:MM；起止相同 = 全天' },
          { key: 'friend_care_interval', label: '间隔', kind: 'int', unit: '秒' },
          { key: 'friend_care_method', label: '方式', kind: 'select', opts: CARE_METHODS },
        ],
      },
    ],
  },
  social: {
    id: 'social',
    title: '好友互动',
    desc: '每日福利、踩踩、摸摸、PK、福袋',
    sections: [
      {
        title: '每日福利',
        fields: [
          { key: 'daily_gift_enabled', label: '每天领衣橱道具', kind: 'bool', tip: '主页面右上角「装扮」→「道具」：领每日福利（免费），并看广告领「看广告礼包」（每天各一次）' },
          { key: 'daily_share_enabled', label: '每日分享领金币', kind: 'bool', enabledWhen: 'daily_gift_enabled', tip: '主页面左侧第 2 个橙色纸飞机「分享」按钮：每天自动分享给指定对象并领取金币奖励（已领过自动跳过，并入「每日福利」每天执行一次）' },
          {
            key: 'daily_share_target',
            label: '每日分享给谁',
            kind: 'text',
            enabledWhen: 'daily_share_enabled',
            presets: ['我的电脑', '@friends'],
            placeholder: '留空则复用福袋分享对象，或点下方快捷选择',
            tip: '留空自动复用下方「福袋」选好的分享对象；也可单独指定「我的电脑」、好友或群聊名，找不到目标会自动取消、绝不乱发',
          },
          { key: 'claim_ad_bonus', label: '结算看广告领奖励', kind: 'bool', tip: '学习/打工/被雇佣召回进入结算页时，顺手看广告领额外奖励（新版学习「广告任务 · 高钙奶」、打工「广告任务 · 金币」及旧版补贴）' },
        ],
      },
      {
        title: '踩踩',
        fields: [
          { key: 'visit_enabled', label: '启用踩踩', kind: 'bool' },
          { key: 'visit_times', label: '每天次数', kind: 'int', unit: '次' },
        ],
      },
      {
        title: '摸摸',
        fields: [
          { key: 'touch_enabled', label: '启用摸摸', kind: 'bool', tip: '只摸有火花的好友，碰到没有火花（待重燃）的好友就停止' },
          { key: 'touch_seconds', label: '每个好友摸几秒', kind: 'int', unit: '秒', tip: '按住好友家的宠物来回拖动（像洗澡搓洗，不是点按）；金币彩蛋由服务端按火花关系随机下发' },
        ],
      },
      {
        title: 'PK',
        fields: [
          { key: 'pk_enabled', label: '启用 PK', kind: 'bool' },
          { key: 'pk_times', label: '每天次数', kind: 'int', unit: '次' },
          { key: 'pk_only', label: '只打', kind: 'text', placeholder: '宠物名/主人名，逗号分隔', tip: '留空 = 不限制；填了就只打名单里的' },
          { key: 'pk_skip', label: '跳过', kind: 'text', placeholder: '宠物名/主人名，逗号分隔' },
          { key: 'pk_helper', label: '打手', kind: 'text', placeholder: '宠物名/主人名，逗号分隔', tip: '不在名单里的会解雇、空位从宠友列表雇第一个可雇的' },
          { key: 'pk_helper_fallback', label: '打手兜底', kind: 'bool', tip: '开 = 名单都不可雇时自动雇战力最高的' },
          { key: 'pk_max_level', label: '等级上限', kind: 'int', tip: '-1 = 只打比自己低的；-2 = 只打比打手低的；0 = 不限' },
        ],
      },
      {
        title: '福袋',
        fields: [
          { key: 'gift_bag_enabled', label: '启用福袋', kind: 'bool', tip: '自己家和好友家的福袋都会扫；有可领的才进好友家' },
          { key: 'gift_bag_share_double', label: '分享领双倍', kind: 'bool', tip: '领完福袋弹出「分享金币翻倍」时，自动分享给下方选中的对象拿双倍金币' },
          {
            key: 'gift_bag_share_target',
            label: '分享给谁',
            kind: 'text',
            enabledWhen: 'gift_bag_share_double',
            presets: ['我的电脑', '@friends'],
            placeholder: '点下方快捷选择，或输入 QQ 好友备注 / 群聊名',
            tip: '可一键选「我的电脑」或好友，也可手输任意 QQ 好友备注/群聊名；留空不分享，找不到目标会自动取消、绝不乱发',
          },
          { key: 'gift_bag_range', label: '时间段', kind: 'text', placeholder: '00:00-00:00', tip: 'HH:MM-HH:MM；起止相同 = 全天' },
          { key: 'gift_bag_interval', label: '扫描间隔', kind: 'int', unit: '秒', tip: '福袋 24 小时不领会过期，建议保持默认的半小时（也可当随机范围下限）' },
          { key: 'gift_bag_interval_max', label: '间隔随机上限', kind: 'int', unit: '秒', tip: '0 = 固定间隔；填大于扫描间隔的值（如 2400），每次在最小~最大范围内随机取下一次扫描时间' },
        ],
      },
    ],
  },
  system: {
    id: 'system',
    title: '连接与机器人',
    desc: 'ADB 连接、TG 控制机器人',
    sections: [
      {
        title: '手机连接（ADB）',
        fields: [
          { key: 'adb_path', label: 'adb 路径', kind: 'text', placeholder: '留空自动探测', tip: '改完需重启调度器才生效' },
          { key: 'adb_serial', label: '设备序列号', kind: 'text', placeholder: 'adb devices 查看' },
        ],
        extra: 'adb-wireless',
        notes: [
          { t: '断网自愈', b: '无线调试端口变更时，程序会自动通过 mDNS 查找同一台手机的新端口并重连；点上方「固定 5555 端口」后切 Wi-Fi 也不会换端口。' },
          { t: '生效', b: 'adb 路径与序列号属于连接层，改完需要重启调度器；其它设置下一轮调度自动生效。' },
        ],
      },
      {
        title: 'TG 控制机器人',
        fields: [
          { key: 'tgbot_enabled', label: '启用控制机器人', kind: 'bool', tip: '开 = 让 Telegram 机器人收指令；关 = 完全不响应消息（通知推送不受影响，那是「通知」页的事）' },
          { key: 'tgbot_token', label: 'Bot Token', kind: 'secret', tip: '跟 @BotFather 发 /newbot 拿到的 Token（形如 123456789:AAE…）。只写入、不回显：留空保持不变，输入新值替换，点「清除凭据」明确删除' },
          { key: 'tgbot_allowed_chats', label: '允许操作的 chat id', kind: 'text', placeholder: '逗号分隔，留空 = 只认通知里的 telegram_chat_id', tip: '只有这些 chat id 能发指令改配置，其它人发来一律忽略；留空则只认「通知」里配的 telegram_chat_id。多个用逗号分隔（群/频道是 -100 开头的负数）' },
          { key: 'tgbot_llm_enabled', label: '自然语言解析', kind: 'bool', tip: '开 = 你说的话交给模型解析成要改的配置项（能听懂"把护理阈值调到 50"这种）；关 = 纯指令模式，只认固定命令' },
          { key: 'tgbot_llm_base_url', label: 'LLM base_url', kind: 'text', enabledWhen: 'tgbot_llm_enabled', placeholder: 'https://api.deepseek.com/v1', tip: 'OpenAI 兼容接口的 base_url，末尾要到 /v1 这一层（例：https://api.deepseek.com/v1）' },
          { key: 'tgbot_llm_model', label: 'LLM 模型', kind: 'text', enabledWhen: 'tgbot_llm_enabled', placeholder: 'deepseek-chat', tip: '模型名，要和上面的 base_url 属于同一家（例：deepseek-chat、gpt-4o-mini）' },
          { key: 'tgbot_llm_api_key', label: 'LLM API Key', kind: 'secret', enabledWhen: 'tgbot_llm_enabled', tip: '上面那家服务的 API Key。只写入、不回显：留空保持不变，输入新值替换，点「清除凭据」明确删除' },
        ],
        extra: 'tgbot-status',
        notes: [
          { t: '谁能用', b: '只有「允许操作的 chat id」里的会话能改配置；留空时只认「通知 → Telegram Bot」里配的 Chat ID，等于"只有我自己那个会话"。' },
          { t: '凭据', b: 'Bot Token 与 API Key 仅写入、不回传原值。留空保持不变，要删除就点「清除凭据」。' },
          { t: '模型', b: '关掉「自然语言解析」就是纯指令模式，不需要填 base_url / 模型 / 密钥。' },
        ],
      },
    ],
  },
  /** 访问码页没有普通字段：表单在 SettingsPage 里单独渲染（要换发 Cookie、二次确认），
   *  这里注册 id/标题，好让它照常出现在一级菜单与 `?grp=access` 直达。 */
  access: {
    id: 'access',
    title: '仪表盘访问码',
    desc: '更换访问码、管理登录会话',
    sections: [],
  },
  /** Remote pairing is rendered as a bespoke panel, not schema fields. */
  remote: {
    id: 'remote',
    title: '手机遥控',
    desc: '配对手机、查看和撤销设备',
    sections: [],
  },
}

/** 一级菜单：4 个分区（核心任务 / 限额与调度 / 日常互动 / 系统）。 */
export const MENU: { section: string; items: { id: string; title: string }[] }[] = [
  {
    section: '核心任务',
    items: [
      { id: 'school', title: '学习设置' },
      { id: 'work', title: '打工设置' },
      { id: 'adventure', title: '冒险设置' },
      { id: 'events', title: '活动设置' },
    ],
  },
  {
    section: '限额',
    items: [
      { id: 'limits', title: '限额与调度' },
    ],
  },
  {
    section: '日常互动',
    items: [
      { id: 'care', title: '护理' },
      { id: 'social', title: '好友互动' },
    ],
  },
  {
    section: '系统',
    items: [
      { id: 'system', title: '连接与机器人' },
      { id: 'remote', title: '手机遥控' },
      { id: 'access', title: '仪表盘访问码' },
    ],
  },
]

/** 旧的二级页 id → 新分组：用户可能存过 `?tab=set&grp=quota` 这种直链。 */
export const LEGACY_GROUP_ALIASES: Record<string, string> = {
  quota: 'limits',
  fatigue: 'limits',
  schedule: 'limits',
  friend_care: 'care',
  visit: 'social',
  touch: 'social',
  pk: 'social',
  gift_bag: 'social',
  newyear_event: 'events',
  employed: 'work',
  career: 'school',
  adv: 'adventure',
  adb: 'system',
  tgbot: 'system',
}

/** 展开 `'@work_locations'` 这类"选项来自后端"的写法 */
export function resolveOpts(opts: string[] | undefined, editable: Record<string, unknown>): string[] {
  if (!opts) return []
  if (opts.length === 1 && opts[0]?.startsWith('@')) {
    const v = editable[opts[0].slice(1)]
    return Array.isArray(v) ? v.map(String) : []
  }
  return opts
}
