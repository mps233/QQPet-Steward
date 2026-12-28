<p align="center">
  <img src="docs/cover.png" alt="QQPet-Steward：应用图标与名称，背景为游戏房间" width="100%">
</p>

<h1 align="center">QQPet-Steward</h1>

<p align="center">让 QQ 宠物自动上课、打工、冒险，提供 macOS / Windows 原生 App 与手机可用的浏览器仪表盘。</p>

<p align="center"><a href="README.en.md">English</a></p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white"></a>
  <a href="https://github.com/openatx/uiautomator2"><img alt="uiautomator2" src="https://img.shields.io/badge/uiautomator2-3.2+-2C8EBB"></a>
  <a href="https://github.com/RapidAI/RapidOCR"><img alt="RapidOCR" src="https://img.shields.io/badge/OCR-RapidOCR-FF6F00"></a>
  <a href="https://react.dev/"><img alt="React 18" src="https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black"></a>
  <a href="https://tauri.app/"><img alt="Tauri 2" src="https://img.shields.io/badge/Tauri-2-24C8DB?logo=tauri&logoColor=white"></a>
  <a href="https://developer.android.com/tools/adb"><img alt="Android / adb" src="https://img.shields.io/badge/Android-adb-3DDC84?logo=android&logoColor=white"></a>
  <a href="https://github.com/mps233/QQPet-Steward/blob/main/LICENSE"><img alt="许可证：GPL-3.0" src="https://img.shields.io/github/license/mps233/QQPet-Steward"></a>
  <a href="https://github.com/mps233/QQPet-Steward/releases/latest"><img alt="最新版本" src="https://img.shields.io/github/v/release/mps233/QQPet-Steward"></a>
</p>

## 简介

QQPet-Steward 通过 adb 连接 Android 手机或模拟器，结合 uiautomator2 与 RapidOCR 自动完成 QQ 宠物的上课、打工、冒险、护理与好友互动。macOS / Windows 原生 App 内置全部运行环境，开箱即用，同一局域网下的手机扫码即可远程控制。场景与 OCR 底座源自 [qq-pet-copilot](https://github.com/490720818/qq-pet-copilot)（GPL-3.0），完整差异见 [MAC-PORT.md](MAC-PORT.md)。

## 界面

<img src="docs/screens/overview-adventure.png" alt="左：总览页；右：冒险手账页" width="100%">

*左：总览——宠物资料、今日数据、任务列表与运行控制。右：冒险手账——收益走势、果冻属性气泡与冒险设置双页签。*

<img src="docs/screens/school-work.png" alt="左：学习设置页（宠物学园）；右：打工设置页（职业小镇）" width="100%">

*左：学习设置——按当前学园展示课程档位、紫边隐藏职业选课策略与配额道具。右：打工设置——选卡策略、刷新方式、好友雇佣与动态运行状态。*

<img src="docs/screens/career-logs.png" alt="左：职业树页；右：收益记录页" width="100%">

*左：职业树——属性数值与各阶段职业路线、解锁星级。右：收益记录——学习与打工的逐次收益汇总。*

<img src="docs/screens/notifications-settings.png" alt="左：通知页；右：设置页" width="100%">

*左：通知——飞书、Telegram 等推送渠道配置。右：设置——学习/打工可视化设置、护理、系统与手机遥控入口。*

## 核心特性

- **学习与打工** — 适配新版宠物学园与职业小镇：按学院与策略自动选课/选卡、刷新橙红委托、优先雇佣指定好友与被雇佣托管，支持道具、晨光沙漏加速与结算广告奖励。
- **冒险与日常** — 连续冒险并记录每次收益（支持「天色不对」自动召回）；按需喂食洗澡、好友踩踩 / 摸摸 / PK / 护理、昼夜福袋（含分享领双倍）与每日福利 / 分享领金币。
- **队列调度与防风控** — 独立任务开关、优先级与长任务延时收尾；支持定时休眠、区间随机间隔与分级自愈，识别到疑似外挂限制弹窗时立即截图告警并停机保护。
- **可视化仪表盘与遥控** — 涵盖总览、冒险手账、学园/小镇设置、职业树、收益日志与实时画面，支持静/动态房间背景与局域网手机扫码遥控。
- **多渠道通知与反控** — 支持桌面通知、飞书、Telegram、OnePush 推送与日报，并可通过 Telegram 机器人白名单指令远程启停与改配。

## 快速开始

### 准备

- **电脑**：macOS 26+（Apple Silicon）或 Windows x64。
- **设备**：一台可通过 adb 连接的 Android 手机或模拟器，已登录 QQ 且宠物功能可用。

### 下载安装

从 [Releases](https://github.com/mps233/QQPet-Steward/releases/latest) 下载对应安装包（随包提供 Python、adb 与 OCR 模型，均支持应用内通过 `latest.json` 自动检查更新）：

- **macOS**：下载 `*_macos_arm64.dmg` 或 `.zip` 拖入应用程序。
- **Windows**：下载 `*_windows_x64-setup.exe` 安装（缺 WebView2 时会自动补装，关窗后常驻托盘），或下载 `*-native.zip` 免安装运行。

> 提示：macOS 为 ad-hoc 签名、Windows 暂无代码签名，首次打开系统可能弹窗提示；各版本均附 `SHA256SUMS.txt` 校验值。

### 开始使用

1. 打开 App，按四步新手引导完成设备连接、主页确认与任务勾选。
2. 点击右栏 **启动** 即可托管（单机仅运行一个调度器）。
3. **手机遥控**：打开 **设置 → 手机遥控**，扫码即可在局域网手机上操作（一次性票据 5 分钟有效，可随时撤销）。
4. **Telegram 控制**：在 **设置 → 连接与机器人** 填入 Bot Token 与白名单 Chat ID，支持 `/status`、`/get`、`/set`、`/run`、`/halt`、`/pause`、`/resume`、`/log` 等指令。

<details>
<summary>源码运行与自行构建</summary>

**前提**：Python 3.13 与 Android `platform-tools`（macOS / Windows 受支持，Linux 未验证）。

```bash
# macOS 源码运行（推荐交 launchd 长期托管 8787 端口）
brew install android-platform-tools
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp config.example.yaml config.yaml   # macOS 记得将 adb.path 改为空字符串
./tools/launchd/install.sh
```

- 源码仪表盘首次访问需输入 `runs/dashboard_access.token` 中的访问码；仅终端调试调度器时用 `./run.sh`（不要与仪表盘同时启动）。
- Windows 源码：`py -3.13 -m venv .venv` 安装依赖后，分别运行 `.venv\Scripts\python dashboard.py --port 8787` 与 `.venv\Scripts\python scenarios\runner.py`。

**自行构建桌面 App**（产物分别在 `desktop/macos/target/release/bundle/macos/` 与 `dist/`，详见 [desktop/macos/README.md](desktop/macos/README.md)、[desktop/windows/README.md](desktop/windows/README.md)）：

```bash
# macOS
desktop/macos/scripts/build-macos.sh
```

```powershell
# Windows
.venv\Scripts\python.exe desktop\windows\build_native.py
```

</details>

## 配置与机制提示

常规选项直接在仪表盘修改即可（保存后下一轮生效；adb 连接与调度引擎需重启调度器）。桌面版数据目录位于 macOS `~/Library/Application Support/QQPetCopilot`、Windows `%LOCALAPPDATA%\QQPetCopilot`，可用环境变量 `QQPET_DATA_DIR` 覆盖。

两个游戏机制建议先了解：

- **护理勋章必须手动护理**：一键护理不计入勋章进度，冲勋章请将 `care.method` / `friend_care.method` 设为 `ocr检测`。
- **学习与打工有疲劳档**：合计满 8 小时收益降为 25%、满 12 小时降为 10%（晨光沙漏加速不计入 8 小时疲劳）；设置页提供合计停止点，达上限后自动转去冒险。

<details>
<summary>常用配置项速查（完整字段见 config.example.yaml）</summary>

| 配置 | 作用 |
| --- | --- |
| `adb.path` / `adb.device_serial` | adb 路径与设备序列号（单机且在 PATH 中可留空） |
| `control.method` | 输入方案：`injectInputEvent`（真机默认）或 `minitouch`（模拟器更快） |
| `school.*` | 学科、短/长课档位、选课策略（收益优先 / 结课图鉴优先）与每日上限 |
| `work.*` | 打工地点、智能选卡或 10m/45m/2h/4h 工时、委托刷新策略、雇佣好友设置 |
| `items.*` | 学习/打工道具每日上限、晨光沙漏自动加速开关与保留阈值 |
| `schedule.*` | 学工配额、停止点、金币阈值、定时休眠时段与随机间隔延迟 |
| `adventure.*` / `employed.*` | 冒险次数、连跑批数、时间窗与路线；被雇佣检查与自动托管 |
| `gift_bag.*` / `daily_share.*` | 福袋扫描间隔与分享双倍；每日分享领金币与分享对象 |
| `visit.*` / `touch.*` / `pk.*` | 踩踩、摸摸、PK 次数与规则 |
| `care.*` / `friend_care.*` | 护理阈值、方式与好友护理设置 |
| `tasks.*` / `recover.method` | 任务优先级、重试退避与异常恢复方式（有锁屏密码勿用重启设备） |
| `notify.*` / `tgbot.*` | 告警、日报渠道与 Telegram 反向控制 |

</details>

## 项目结构

```text
scenarios/   调度器、任务队列与各游戏场景
src/         设备控制、OCR、定位、配置、进度与通知
web/         React 仪表盘（构建到 web/dist）
dashboard.py 本机 HTTP 服务与 API
desktop/     macOS 与 Windows 原生 App 打包
tools/       校准、资源抓取与 launchd 脚本
tests/       单元测试
```

## 致谢与声明

感谢 [qq-pet-copilot](https://github.com/490720818/qq-pet-copilot)、[uiautomator2](https://github.com/openatx/uiautomator2)、[RapidOCR](https://github.com/RapidAI/RapidOCR)、[minitouch](https://github.com/DeviceFarmer/minitouch) 与 [qqpet-module-opener](https://github.com/yikehuang/qqpet-module-opener)。

本项目基于 [GPL-3.0](LICENSE) 开源，仅供学习研究自动化与 OCR 技术使用；自动化操作可能违反游戏服务条款，相关风险由使用者自行承担。QQ 宠物及相关素材归腾讯所有，本项目与腾讯无关联。
