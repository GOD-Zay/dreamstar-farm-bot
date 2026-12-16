# 元梦之星 · 星宝农场全能跨平台自动化脚本 (`dreamstar-farm-bot`)

一套面向《元梦之星》**星宝农场**全玩法的跨平台图像识别自动化系统，基于 **Python + OpenCV（Canny 边缘竞争分类 + 色彩双重校验 + 自适应分辨率缩放）** 与 **R 键原点确定性复位 3D 雷达坐标架构**。

已在 **WeGame PC 端真实《元梦之星》满级农场** 完成全流程实机闭环验证：自动清空整片 **48 块东西双区农田（收割 + 选种连播 + 浇水 + 仙品巨花保护）**、**15 格全区域牧场动物（收获 + 饥饿识别一键补粮）**、**110 米鱼塘全自动清塘钓鱼（25 FPS 金黄咬钩检测秒提竿 + 防落水微退补偿）**、**神像每日祈福**、**星宝餐厅巡检** 与 **仓库分类批量售卖**。

> **合规提示**：本工具仅基于公开的屏幕图像识别与标准键鼠/触控模拟接口（不修改游戏内存、不注入游戏进程、不绕过任何反作弊或验证机制），仅供个人学习与自动化研究使用。请遵守游戏用户协议，自行评估使用风险。

---

## 核心技术与全农场功能矩阵

### 1. 实机打通的 9 大农场任务模块

| 任务标识 | 模块名称 | 实机验证机制说明 |
| --- | --- | --- |
| `patrol_farm` | **全农田激光标定巡田** | R 键原点复位 + 针对 30° 偏转菱形农田的横向 15 步切片与右后边缘补扫；白底地块卡片门控极速跳过石板路；单格动态完成 **收菜 → 空地校验 (`card_empty_plot`) → 连播 → 浇水**，内置仙品巨花（如 `protect_bawanghua` 霸王吞吞花）自动保护跳过 |
| `ranch` | **牧场全区域养殖巡检** | 绕开桥右摆件横向 7 切片覆盖全部 **15 格动物栖架**（猫头鹰、水豚、瑞兽等）；收获后动态等待「丰收」横幅结束，双重校验 `card_hungry` + `action_feed_bowl` 自动补粮 |
| `fishing` | **鱼塘全自动清塘钓鱼** | 自动导航至后方木栈道钓鱼台，区分首竿举竿与续竿持饵态，25 FPS 高频边缘匹配金黄咬钩信号 (`action_fish_bite` 置信度 ~0.90) 秒提竿，内置 5.4s 举鱼庆祝等待与 `0.15s` 防落水后退补偿，直至全塘钓空 |
| `bless` | **神像每日自动祈福** | 从中心桥后撤抵达神像，识别 `今日可祈福` 并自动选择目标精灵（水精灵·伊芙 / 精灵商人·星巴达 / 云精灵·伦克） |
| `restaurant` | **星宝餐厅自动巡检** | 沿西侧无遮挡路线登上星宝餐厅木露台，点击左下角餐厅菜单看板（规避 `E` 键门牌改名框）完成巡检 |
| `sell` | **仓库自动批量售卖** | 打开仓库（支持 `B` 键），按配置切换 `作物 / 动物 / 水产 / 加工` 分页执行批量售卖（默认独立按需调用，防止误卖餐厅未锁定食材） |
| `harvest` / `plant` / `water` | **独立单步任务** | 支持原地或一键收菜、种菜、浇水单独调用 |

### 2. 针对 3D 游戏实测痛点的工程突破
- **R 键确定性原点复位**：每次切片前自动复位至中心木桥原点（PC 按 `R` 键 / 移动端点击右下角复位钮），彻底根治 3D 农田走位累积误差与碰撞卡死。
- **Canny 边缘竞争分类 + 色彩防伪校验**：完美解决右下角半透明交互圆钮受 3D 动态背景干扰的问题，并通过 BGR 亮黄色彩门控杜绝灰底提示条误判为「选择」按钮。
- **Unreal Engine Slate 悬停帧适配**：PC 点击前先平滑移动光标停留数帧更新 `HoveredWidget`，解决 UE 滚动列表（`养殖列表`）偶发吞点击问题。
- **自适应窗口分辨率缩放**：内置 `reference_height: 939` 自动模板缩放缓存，玩家缩放游戏窗口后无需重截模板即可自适应匹配。
- **0 磁盘冗余保护**：正常运行截屏全在内存中完成（0 磁盘写入）；调试模式下自动按 `max_debug_images: 10` 滚动清理旧图。

### 3. 四大平台统一驱动架构
- `pc`：Windows PC 端 / WeGame / 网页云游戏（`mss` + 精确窗口标题匹配 + `pyautogui`）
- `emulator`：Windows 安卓模拟器（自动探测 MuMu、雷电、蓝叠、夜神 ADB 端口）
- `android`：安卓真机（USB 调试 / 无线 ADB，内存直出截屏）
- `ios`：iPhone (iOS)（WebDriverAgent HTTP API，无需越狱，自动换算 Retina 缩放比例）

---

## 安装与配置

### 1. 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

> **Windows PC (WeGame) 权限提示**：WeGame 启动的《元梦之星》进程默认以管理员权限运行，请以**管理员身份**打开终端运行脚本（否则 Windows UIPI 安全隔离会拦截模拟键鼠输入）。

### 2. 个性化配置

```powershell
copy config.example.yaml config.yaml
```

可在 `config.yaml` 中自由组合 `enabled_tasks`（默认启用 `patrol_farm`、`ranch`、`fishing`、`bless` 四大日常主力任务）以及调整目标种子 `seed_template`、仙品保护列表 `protect_templates` 等参数。（若在 iPhone 端配合 WDA 使用，运行 `tidevice wdaproxy -B *** --port 8100` 时请将 `***` 替换为你本地签名的 WDA BundleID，切勿将个人设备序列号提交至公开仓库。）

---

## 使用方法

```powershell
# 一键运行默认全农场日常流水线（全田收种浇 + 牧场15格收喂 + 鱼塘清塘钓鱼 + 神像祈福）
python main.py --platform pc

# 开启定时循环挂机巡检（例如每 3 分钟巡检一轮）
python main.py --platform pc --loop --interval 180

# 按需单独运行指定模块
python main.py --platform pc --tasks patrol_farm
python main.py --platform pc --tasks ranch
python main.py --platform pc --tasks fishing
python main.py --platform pc --tasks bless restaurant
python main.py --platform pc --tasks sell

# 模拟运行（只截屏识别验证，不执行实际点击/走位）
python main.py --platform pc --dry-run

# 其他平台启动（首次在新分辨率移动设备上运行前，可用 tools/capture_template.py 采集对应模板）
python main.py --platform emulator --loop
python main.py --platform android --loop
python main.py --platform ios --loop
```

Windows 用户也可直接双击根目录的 `run_pc.bat`、`run_emulator.bat`、`run_android.bat`、`run_ios.bat`。

---

## 运行单元测试

```powershell
python -m unittest discover -s tests -v
```
