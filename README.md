# 元梦之星 · 星宝农场全能跨平台自动化脚本 (`dreamstar-farm-bot`)

一套面向《元梦之星》**星宝农场**全玩法深度打通的跨平台图像识别自动化系统，基于 **Python + OpenCV（Canny 边缘竞争分类 + 色彩双重校验 + 自适应分辨率缩放）**、**R 键原点确定性复位 3D 雷达坐标架构**、**桥右弹射器快速机动** 与 **室内/户外场景状态机**。

已在 **WeGame PC 端真实《元梦之星》满级农场** 完成全场景实机闭环验证：涵盖 **全图随机位置礼物盒/`...` 气泡 NPC 视觉追踪对话领奖**、**田地与牧场中间宠物自动喂食**、**钓鱼台左侧大型水族箱收金币**、**桥右弹射器飞抵牧场右码头领采购船宝箱**、**进入农场小屋巡检全部 6 台加工机器（收成品 + 续投原料 + 安全出门）**、**进入星宝餐厅室内（收离店收益 + 检查食谱 + 开始经营/补充食材 + 安全出门）**、**农耕小推车全自动巡航（农田仙品绕行收种浇 + 牧场收割补饲料 + 鱼塘岸边静止自动钓鱼）**、**48 块双区农田激光切片精准巡田**、**15 格牧场动物收喂**、**110 米鱼塘 25FPS 咬钩秒提竿**、**神像每日祈福**、**仓库分类批量售卖** 以及 **弹射直飞农场深处温泉坐下泡澡 + 按 Q 喝茶挂机涨经验**。

> **合规提示**：本工具仅基于公开的屏幕图像识别与标准键鼠/触控模拟接口（不修改游戏内存、不注入游戏进程、不绕过任何反作弊或验证机制），仅供个人学习与自动化研究使用。请遵守游戏用户协议，自行评估使用风险。

---

## 核心技术与全农场 16 大任务模块矩阵

### 1. 实机打通的 16 大农场任务模块

| 任务标识 | 模块名称 | 实机验证机制说明 |
| --- | --- | --- |
| `npc` | **全图随机 NPC 视觉追踪领礼** | 原点自动领完所有头顶带 `🎁` 礼物盒的随行伙伴（依可、角梦梦、喵小舞等），并巡检桥前访客点（如时秒秒）、西侧餐厅广场、钓鱼台精灵点；在 3D 视野内扫描 `npc_gift_bubble` 与 `npc_dots_bubble` (`...`) 动态走位追踪对话、点选选项并关闭延迟弹出的『恭喜获得』横幅 |
| `pet` | **田牧中间宠物小屋喂食** | 沿牧场左侧无遮挡步道登上蓝鲸宠物小屋（如小三花/狗狗）木栈道，识别 `action_feed_bowl` / `card_hungry` 一键投喂 |
| `aquarium` | **大型水族箱收集金币** | 导航至钓鱼台左后方巨型玻璃水族箱，边缘匹配高亮手托金币 `E` 圆钮 (`btn_aquarium_collect_e`) 一键收取储蓄金币 |
| `ranch_gift` | **牧场右侧栈道礼物宝箱** | 调用桥右**弹射装置 (`发射器 -> 码头区域`)** 2.9s 飞抵右侧竹栈道（内置步行过竹拱桥回退），顺手与码头访客 NPC（如吱吱船长）对话并走到栈道尽头领取采购船礼物宝箱 |
| `cabin` | **农场小屋 6 台加工器闭环** | 进入大西瓜屋室内（自动处理户外未拾取藏品离开确认框），按「左右各前排 2 台 + 后排花墙 1 台」精准巡检**全部 6 台加工机器**：收获成品 (`+150`) 后利用预持配方盒一键续投原料 (`75`)，完工后室内 `R` 复位踏上出门垫安全返回农场 |
| `restaurant` | **星宝餐厅室内全自动经营** | 登上餐厅木露台踏入蓝门柱中央门垫点击 `action_enter_door` 进店（规避 `E` 键门牌改名弹窗）→ 结算离店巨额金币收益 → 前往收银台电脑打开『今日菜单』→ 检查食谱槽位，并在『休息中』或食材消耗后自动点击亮黄色【开始经营】/【补充食材】补满 24h 备菜 → 安全走出餐厅大门回农场 |
| `cart` | **农耕小推车全自动巡航** | 桥前挂载小推车并开启自动作业电源：支持农田自动收种浇（内置 `avoid_centerpiece: true` 绕开东区中心 `霸王吞吞花` 等仙品巨花）、驶入牧场碰触自动『丰收』与补满饲料、停靠鱼塘岸边静止免操作自动钓鱼，结束后按空格安全跳车复位 |
| `patrol_farm` | **全农田激光标定精准巡田** | R 键原点复位 + 30° 偏转菱形农田横向 15 步切片与右后边缘补扫；单格动态完成 **收菜 → 空地校验 → 连播（缺指定种子时自动替补可用作物种子）→ 浇水**，内置仙品巨花 (`protect_bawanghua`) 自动保护跳过 |
| `ranch` | **牧场全区域 15 格养殖巡检** | 横向 7 切片覆盖全部 **15 格动物栖架**；收获后动态等待『丰收』横幅结束，双重校验 `card_hungry` + `action_feed_bowl` 自动补粮 |
| `fishing` | **110 米鱼塘清塘钓鱼** | 导航至后方木栈道钓鱼台，25 FPS 高频边缘匹配金黄咬钩信号 (`action_fish_bite`) 秒提竿，内置 5.4s 举鱼等待与防落水微退补偿 |
| `bless` | **神像每日自动祈福** | 从中心桥后撤抵达祈福神像，识别 `今日可祈福` 并自动选择目标精灵（水精灵·伊芙 / 精灵商人·星巴达 / 云精灵·伦克） |
| `hotspring` | **深处温泉坐下泡澡 + 喝茶** | 调用桥右**弹射装置 (`发射器 -> 温泉区域`)** 直飞农场深处牛奶/香料温泉，点击 `action_hotspring` 坐下泡澡并自动按 `Q` **喝茶**（激活 +24% 经验/熟练度增益）；配合 `--loop` 循环挂机时在等待间隔全程保持泡澡涨经验 |
| `sell` | **仓库自动分类批量售卖** | 打开仓库（支持 `B` 键），按配置切换 `作物 / 动物 / 水产 / 加工` 分页批量售卖（默认独立按需调用，防止误卖加工器与餐厅所需原料） |
| `harvest` / `plant` / `water` | **独立单步任务** | 支持原地或一键收菜、种菜、浇水单独调用 |

### 2. 针对 3D 游戏实测痛点的工程突破
- **室内/户外智能状态感知 (`is_indoors`)**：通过右上角装修扳手特征以 `100%` 区分度识别角色是否处于小屋/餐厅室内；任何户外任务启动复位时若发现角色身处室内，自动先走出房间大门再回中心木桥，绝不卡死在室内。
- **桥右弹射器 (`use_launcher`) 智能抢占解耦**：当随行伙伴跟到发射器旁用对话气泡 (`btn_talk_q`) 抢占 `Q` 键时，自动先完成伙伴对话领奖再打开弹射器起飞。
- **内圈图标 Canny 边缘分类 + 色彩双重防伪**：剥离半透明圆钮公共外圈，对 `Q / E / 空格 / 主交互钮` 采用 Canny 边缘竞争分类，彻底免疫草地、水面、发光牧场与室内灯光背景干扰。
- **Unreal Engine Slate 焦点激活与悬停帧适配**：连接窗口时自动轻点顶部纯天空安全像素激活 UE 原始键盘焦点，点击前平滑悬停数帧更新 `HoveredWidget`。
- **0 磁盘冗余保护**：正常运行截屏全在内存中完成（0 磁盘写入）；调试模式下自动按 `max_debug_images: 10` 滚动清理旧图，保护硬盘空间。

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

可在 `config.yaml` 中自由编排 `enabled_tasks`（默认启用 `npc -> pet -> aquarium -> ranch_gift -> cabin -> restaurant -> patrol_farm -> ranch -> fishing -> bless -> hotspring` 全农场 11 步深度流水线，也可将步行收种喂钓替换为 `cart` 小推车极速模式）。若在 iPhone 端配合 WDA 使用，运行 `tidevice wdaproxy -B *** --port 8100` 时请将 `***` 替换为你本地签名的 WDA BundleID，切勿将个人设备序列号或凭证提交至公开仓库。

---

## 使用方法

```powershell
# 一键运行默认全农场 11 步深度巡检流水线（NPC + 宠物 + 水族箱 + 码头宝箱 + 小屋6加工器 + 餐厅经营 + 全田收种浇 + 牧场15格 + 鱼塘钓鱼 + 祈福 + 温泉泡澡喝茶）
python main.py --platform pc

# 开启定时循环挂机巡检（每轮事务办完后自动坐在温泉内泡澡涨经验等待下一轮）
python main.py --platform pc --loop --interval 180

# 使用农耕小推车极速完成农田收种浇 + 牧场收喂 + 鱼塘岸边静止自动钓鱼
python main.py --platform pc --tasks cart hotspring

# 按需单独运行任意指定模块
python main.py --platform pc --tasks npc pet aquarium ranch_gift
python main.py --platform pc --tasks cabin restaurant
python main.py --platform pc --tasks patrol_farm ranch fishing bless hotspring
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
