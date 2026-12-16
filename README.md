# 元梦之星 · 星宝农场跨平台自动化脚本 (`dreamstar-farm-bot`)

一套面向《元梦之星》**星宝农场**的跨平台图像识别自动化框架，基于 **Python + OpenCV 模板匹配** 与 **多平台驱动解耦架构**。

第一阶段已实现三大基础功能：**自动收菜、自动种菜、自动浇水**，并完整支持 **Windows PC 端、Windows 安卓模拟器、安卓真机、iPhone (iOS)** 四大平台，同时预留了清晰的插件式任务接口，方便后续继续扩展牧场养殖、除草除虫、商店补货等功能。

> **合规提示**：本工具仅基于公开的屏幕图像识别与标准模拟输入接口（不修改游戏内存、不注入游戏进程、不绕过任何反作弊或验证机制），仅供个人学习与自动化研究使用。请遵守游戏用户协议，自行评估使用风险。

---

## 功能特性

- **四大平台统一支持**：
  - `pc`：Windows PC 端 / 网页云游戏（`mss` 高速截屏 + 窗口定位 + `pyautogui` 控制）
  - `emulator`：Windows 安卓模拟器（自动探测并连接 MuMu、雷电、蓝叠、夜神常见 ADB 端口）
  - `android`：安卓真机（USB 调试 / 无线 ADB，内存直出截屏不写手机存储）
  - `ios`：iPhone (iOS)（基于 WebDriverAgent HTTP API，无需越狱，自动换算 Retina 缩放比例）
- **基础三大农场任务**：
  - `harvest`（自动收菜）：支持优先点击「一键收获」或逐个识别成熟作物气泡，自动关闭收获后弹窗
  - `plant`（自动种菜）：支持「一键种植」或逐块识别空地，自动选择目标种子并确认种植
  - `water`（自动浇水）：支持「一键浇水」或逐个识别水滴图标
- **配套工具与安全特性**：
  - 内置**跨平台交互式模板采集工具**（`tools/capture_template.py`），直接从设备画面框选按钮保存
  - 支持 `--dry-run` 模拟运行与 `debug/` 识别框标注图输出，方便上线前验证识别准确率
  - 内置随机点击偏移与操作间隔抖动，支持单次巡检与 `--loop` 定时循环挂机
  - 高度可扩展的 `BaseFarmTask` 架构，后续新增养殖等功能时四大平台自动同步生效

---

## 环境要求

- Python 3.10+
- 各平台额外要求：
  - **Windows PC 端**：无需额外工具，直接安装 Python 依赖即可
  - **Windows 安卓模拟器 / 安卓真机**：需安装 [Android Platform-Tools (ADB)](https://developer.android.com/tools/releases/platform-tools) 并加入系统 `PATH`（或在 `config.yaml` 中指定 `adb.exe` 路径）；模拟器/手机需开启 **ADB 调试 / USB 调试**
  - **iPhone (iOS)**：需在电脑端配合 [WebDriverAgent (WDA)](https://github.com/appium/WebDriverAgent) 与 `tidevice` / `pymobiledevice3` 将 WDA 转发至本地端口（默认 `http://127.0.0.1:8100`）

---

## 安装与配置

### 1. 安装 Python 依赖

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

*(若使用 iPhone 端，可额外安装 `pip install tidevice`)*

### 2. 创建本地配置文件

将模板配置复制为 `config.yaml`（`config.yaml` 已加入 `.gitignore`，不会泄露你的本地设备配置）：

```powershell
copy config.example.yaml config.yaml
```

按你的设备情况编辑 `config.yaml` 中的 `drivers` 配置（示例占位符如 WDA BundleID 或设备序列号请勿提交到公开仓库）：
- **PC 端**：确认 `drivers.pc.window_title` 包含你的游戏窗口标题关键字（默认 `"元梦之星"`）
- **安卓模拟器**：保持 `emulator_type: "auto"` 自动探测，或手动指定 `serial: "127.0.0.1:16384"`
- **安卓真机**：数据线连接电脑并允许 USB 调试，`serial` 留空会自动选用第一台在线设备
- **iPhone**：先在终端运行 `tidevice wdaproxy -B *** --port 8100`（将 `***` 替换为你的 WDA BundleID），确认 `http://127.0.0.1:8100/status` 可访问

### 3. 采集按钮模板图片（关键步骤）

由于不同设备和分辨率下按钮像素尺寸不同，首次使用前请打开游戏进入**星宝农场**，运行内置截图采集工具框选按钮：

```powershell
# 示例：以安卓模拟器为例，采集“一键收获”按钮
python tools/capture_template.py --platform emulator --name harvest_all

# 依次按需采集：harvest_bubble / plant_all / empty_plot / seed_target / plant_confirm / water_all / water_icon
python tools/capture_template.py --platform emulator --name plant_all
python tools/capture_template.py --platform emulator --name seed_target
python tools/capture_template.py --platform emulator --name water_all
```

> 更多模板命名规范请参阅 [`templates/README.md`](templates/README.md)。

---

## 使用方法

### 1. 先用模拟模式验证识别效果（强烈推荐）

```powershell
# 只截屏识别并输出标注图到 debug/，不实际点击
python main.py --platform emulator --dry-run
```

检查 `debug/` 目录下的标注图，确认绿框和红点准确落在按钮上后再正式运行。

### 2. 正式运行（四大平台命令）

```powershell
# Windows PC 端（单次执行 / 循环挂机）
python main.py --platform pc
python main.py --platform pc --loop --interval 120

# Windows 安卓模拟器
python main.py --platform emulator --loop --interval 120

# 安卓真机
python main.py --platform android --loop --interval 120

# iPhone (iOS)
python main.py --platform ios --loop --interval 120

# 仅执行指定任务（例如只收菜和浇水）
python main.py --platform emulator --tasks harvest water
```

Windows 用户也可以直接双击项目根目录对应的快捷启动脚本：
- `run_pc.bat`（Windows PC 端）
- `run_emulator.bat`（Windows 安卓模拟器）
- `run_android.bat`（安卓真机）
- `run_ios.bat`（iPhone iOS 端）

---

## 后续如何扩展新功能（例如：牧场养殖）

项目采用**驱动与业务解耦**架构，后续新增功能只需 3 步，4 个平台自动生效：

1. 在 `core/tasks/` 下新建任务文件（如 `ranch.py`），继承 `BaseFarmTask` 并实现 `run(self, bot)` 方法；
2. 在 `core/tasks/__init__.py` 的 `TASK_REGISTRY` 中注册该任务；
3. 在 `config.yaml` 的 `enabled_tasks` 中追加任务名（如 `- ranch`），并采集对应按钮模板即可。

---

## 运行单元测试

```powershell
python -m unittest discover -s tests -v
```
