# 元梦之星 · 星宝农场跨平台自动化脚本 (`dreamstar-farm-bot`)

一套面向《元梦之星》**星宝农场**的跨平台图像识别自动化框架，基于 **Python + OpenCV（支持 Canny 边缘特征匹配，免疫 3D 半透明背景干扰）** 与 **多平台驱动解耦架构**。

已在 **WeGame PC 端真实《元梦之星》游戏窗口**完成端到端实测验证，支持 **智能巡田一条龙（收菜 / 种菜 / 浇水 + 仙品作物保护）、牧场养殖巡检、仓库自动批量售卖**，并完整覆盖 **Windows PC 端、Windows 安卓模拟器、安卓真机、iPhone (iOS)** 四大平台。

> **合规提示**：本工具仅基于公开的屏幕图像识别与标准模拟输入接口（不修改游戏内存、不注入游戏进程、不绕过任何反作弊或验证机制），仅供个人学习与自动化研究使用。请遵守游戏用户协议，自行评估使用风险。

---

## 功能特性

- **四大平台统一支持**：
  - `pc`：Windows PC 端 / WeGame / 网页云游戏（`mss` 高速截屏 + **精确窗口标题匹配** + `pyautogui` 点击与 WASD 移动；已内置 1600×900 窗口实测模板）
  - `emulator`：Windows 安卓模拟器（自动探测并连接 MuMu、雷电、蓝叠、夜神常见 ADB 端口）
  - `android`：安卓真机（USB 调试 / 无线 ADB，内存直出截屏不写手机存储）
  - `ios`：iPhone (iOS)（基于 WebDriverAgent HTTP API，无需越狱，自动换算 Retina 缩放比例）
- **实测打通的完整星宝农场任务体系**：
  - `patrol_farm`（**3D 智能巡田一条龙，推荐**）：蛇形走位遍历农田，通过 **Canny 边缘竞争识别**精准判断右下角半透明主交互按钮状态，自动完成 **收菜 → 种菜（手持直种 / 打开养殖列表选种子）→ 浇水** 闭环；内置**珍稀/仙品作物保护**（如 `protect_bawanghua` 霸王吞吞花），遇到自动跳过不误收！
  - `harvest` / `plant` / `water`：独立的收菜、种菜、浇水任务（兼容一键按钮、3D 主交互按钮及多点图标识别）
  - `ranch`（**牧场养殖巡检**）：走位巡检牧场，自动识别并收获动物产物、投喂饲料
  - `sell`（**仓库自动批量售卖**）：自动打开仓库（支持快捷键 `B`），按配置切换作物/动物/水产/加工标签并点击批量售卖后返回农场
- **硬盘空间与安全保护**：
  - 正常运行时截屏仅在内存中处理，**0 磁盘占用**
  - 开启 `--dry-run` 或 `--save-debug` 时自动按 `max_debug_images`（默认 10 张）清理旧调试图，防止占满硬盘
  - 内置跨平台交互式模板采集工具（`tools/capture_template.py`）

---

## 环境要求

- Python 3.10+
- 各平台额外要求：
  - **Windows PC 端（WeGame）**：如果游戏以管理员权限运行，请以**管理员身份**运行终端或启动脚本（避免 Windows UIPI 权限隔离拦截鼠标输入）；建议游戏窗口保持 1600×900 完整显示在主屏内
  - **Windows 安卓模拟器 / 安卓真机**：需安装 [Android Platform-Tools (ADB)](https://developer.android.com/tools/releases/platform-tools) 并开启 ADB/USB 调试
  - **iPhone (iOS)**：需在电脑端配合 WebDriverAgent (WDA) 与 `tidevice` 转发至本地端口（示例：`tidevice wdaproxy -B *** --port 8100`）

---

## 安装与配置

### 1. 安装 Python 依赖

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 创建本地配置文件

将模板配置复制为 `config.yaml`（`config.yaml` 已加入 `.gitignore`，不会上传个人配置）：

```powershell
copy config.example.yaml config.yaml
```

按需在 `config.yaml` 中调整：
- `enabled_tasks`：默认 `["patrol_farm"]`，可按需追加 `ranch`（牧场养殖）、`sell`（仓库批量售卖）
- `tasks.patrol_farm.patrol_rows` / `patrol_cols`：按你的农田行列大小调整蛇形巡田范围
- `tasks.patrol_farm.protect_templates`：配置不想被自动收掉的展示型/仙品作物模板

### 3. 采集按钮模板图片

- **Windows PC 端（1600×900 窗口）**：仓库已内置 17 个实测按钮模板（位于 `templates/pc/`），可直接 `--dry-run` 测试；
- **其他分辨率或移动端平台**：打开游戏进入星宝农场后，运行内置截图工具框选保存按钮：

```powershell
python tools/capture_template.py --platform emulator --name action_harvest
```

---

## 使用方法

### 1. 先用模拟模式验证识别效果（不真正点击）

```powershell
python main.py --platform pc --tasks patrol_farm --dry-run
```

### 2. 正式运行

```powershell
# 3D 智能巡田一条龙（单次 / 循环定时挂机）
python main.py --platform pc --tasks patrol_farm
python main.py --platform pc --tasks patrol_farm --loop --interval 120

# 组合运行：巡田收种浇 + 牧场巡检 + 仓库批量售卖
python main.py --platform pc --tasks patrol_farm ranch sell

# 安卓模拟器 / 安卓真机 / iPhone 端
python main.py --platform emulator --loop --interval 120
python main.py --platform android --loop --interval 120
python main.py --platform ios --loop --interval 120
```

Windows 用户也可直接双击根目录的快捷脚本：`run_pc.bat`、`run_emulator.bat`、`run_android.bat`、`run_ios.bat`。

---

## 运行单元测试

```powershell
python -m unittest discover -s tests -v
```
