"""元梦之星 · 星宝农场可视化图形控制台（Tkinter High-DPI 桌面界面）。

支持：
1. 细粒度勾选要执行的农场操作（收菜、种菜、浇水、仙品保护、牧场收产物、牧场补饲料、
   喂宠物、码头领宝箱、钓鱼、水族箱收金币、星宝餐厅经营补食材、小屋6台加工器、
   随机NPC领礼、神像祈福、农耕小推车巡航、温泉泡澡喝茶、仓库批量售卖）；
2. 一键快捷预设（全套日常推荐 / 仅农田收种浇 / 仅牧场与钓鱼 / 仅餐厅与小屋 / 小推车套餐 / 清空全不选）；
3. 平台选择、祈福精灵选择、最大钓鱼次数、定时循环挂机与模拟运行 (Dry-Run) 开关；
4. Windows 管理员权限实时检测与一键 UAC 提权重启（解决 WeGame UIPI 键鼠拦截问题）；
5. 后台工作线程执行 + 线程安全彩色实时日志面板 + F9 开始 / F10 随时优雅停止 + 配置持久化保存。
"""

from __future__ import annotations

import copy
import ctypes
import logging
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

import yaml

from core.bot import FarmBot
from core.config import load_config
from core.vision import VisionEngine
from drivers import create_driver

logger = logging.getLogger(__name__)

PLATFORM_OPTIONS: List[Tuple[str, str]] = [
    ("pc", "Windows PC 端 (WeGame / 云游戏)"),
    ("emulator", "Windows 安卓模拟器 (MuMu/雷电/蓝叠/夜神)"),
    ("android", "安卓真机 (USB / 无线 ADB)"),
    ("ios", "iPhone 真机 (iOS WebDriverAgent)"),
]

SPIRIT_OPTIONS: List[Tuple[str, str]] = [
    ("water", "水精灵·伊芙（奇迹农场加成）"),
    ("merchant", "精灵商人·星巴达（出售收益加成）"),
    ("cloud", "云精灵·伦克（丰收经验加成）"),
]


def is_windows_admin() -> bool:
    """检测当前进程在 Windows 下是否具有管理员权限。"""
    if os.name != "nt":
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def enable_windows_high_dpi() -> None:
    """开启 Windows 高分屏 DPI 感知，防止 2K/4K 显示器上界面字体发虚。"""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def extract_selections_from_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """从配置字典还原 GUI 各复选框与参数控件的状态（农田与牧场统一由农耕小推车 cart 执行）。"""
    enabled = set(cfg.get("enabled_tasks", []) or [])
    tasks_cfg = cfg.get("tasks", {}) or {}
    cart_cfg = tasks_cfg.get("cart", {}) or {}
    pf_cfg = tasks_cfg.get("patrol_farm", {}) or {}
    ranch_cfg = tasks_cfg.get("ranch", {}) or {}
    mf_cfg = tasks_cfg.get("miracle_farm", {}) or {}
    fish_cfg = tasks_cfg.get("fishing", {}) or {}
    bless_cfg = tasks_cfg.get("bless", {}) or {}
    loop_cfg = cfg.get("loop", {}) or {}
    pc_drv_cfg = (cfg.get("drivers", {}) or {}).get("pc", {}) or {}

    cart_enabled = "cart" in enabled
    pf_legacy = "patrol_farm" in enabled
    ranch_legacy = "ranch" in enabled
    mf_enabled = "miracle_farm" in enabled

    if cart_enabled:
        crop_default = bool(cart_cfg.get("do_crops", True))
        ranch_default = bool(cart_cfg.get("do_ranch", True))
        do_crop_h = bool(cart_cfg.get("do_crop_harvest", crop_default))
        do_crop_p = bool(cart_cfg.get("do_crop_plant", crop_default))
        do_crop_w = bool(cart_cfg.get("do_crop_water", crop_default))
        do_ranch_h = bool(cart_cfg.get("do_ranch_harvest", ranch_default))
        do_ranch_f = bool(cart_cfg.get("do_ranch_feed", ranch_default))
        protect_rare = bool(cart_cfg.get("avoid_centerpiece", False))
    else:
        do_crop_h = bool(pf_legacy and pf_cfg.get("do_harvest", True)) or ("harvest" in enabled)
        do_crop_p = bool(pf_legacy and pf_cfg.get("do_plant", True)) or ("plant" in enabled)
        do_crop_w = bool(pf_legacy and pf_cfg.get("do_water", True)) or ("water" in enabled)
        do_ranch_h = bool(ranch_legacy and ranch_cfg.get("do_harvest", True))
        do_ranch_f = bool(ranch_legacy and ranch_cfg.get("do_feed", True))
        protect_rare = bool(cart_cfg.get("avoid_centerpiece", False))

    return {
        # 农田小推车细粒度开关
        "do_crop_harvest": do_crop_h,
        "do_crop_plant": do_crop_p,
        "do_crop_water": do_crop_w,
        "protect_rare_crop": protect_rare,
        # 牧场小推车、宠物与码头
        "do_ranch_harvest": do_ranch_h,
        "do_ranch_feed": do_ranch_f,
        "task_pet": "pet" in enabled,
        "task_ranch_gift": "ranch_gift" in enabled,
        # 鱼塘与水族箱
        "task_fishing": "fishing" in enabled,
        "task_aquarium": "aquarium" in enabled,
        # 室内餐厅与小屋
        "task_restaurant": "restaurant" in enabled,
        "task_cabin": "cabin" in enabled,
        # 奇迹农场收菜与卖菜
        "do_mf_harvest": bool(mf_enabled and mf_cfg.get("do_harvest", True)),
        "do_mf_sell": bool(mf_enabled and mf_cfg.get("do_sell", True)),
        # 奇遇、祈福、温泉与售卖
        "task_npc": "npc" in enabled,
        "task_bless": "bless" in enabled,
        "task_hotspring": "hotspring" in enabled,
        "task_sell": "sell" in enabled,
        # 运行参数
        "platform": str(cfg.get("platform", "pc")),
        "preferred_spirit": str(bless_cfg.get("preferred_spirit", "water")),
        "max_catches": int(fish_cfg.get("max_catches", 35)),
        "loop_enabled": False,
        "interval_sec": int(loop_cfg.get("interval_sec", 180)),
        "background_mode": bool(pc_drv_cfg.get("background_mode", True)),
        "dry_run": bool(cfg.get("dry_run", False)),
    }


def build_runtime_config(base_cfg: Dict[str, Any], selections: Dict[str, Any]) -> Dict[str, Any]:
    """将 GUI 界面勾选的各项细粒度操作与参数编译为 FarmBot 标准运行配置（农田与牧场统一走小推车 cart）。"""
    cfg = copy.deepcopy(base_cfg)
    cfg["platform"] = str(selections.get("platform", "pc"))
    cfg["dry_run"] = bool(selections.get("dry_run", False))

    drivers_cfg = cfg.setdefault("drivers", {})
    pc_cfg = drivers_cfg.setdefault("pc", {})
    pc_cfg["background_mode"] = bool(selections.get("background_mode", pc_cfg.get("background_mode", True)))

    cfg.setdefault("loop", {})
    cfg["loop"]["interval_sec"] = max(10, int(selections.get("interval_sec", 180)))

    tasks_cfg = cfg.setdefault("tasks", {})
    # 清理已废弃的旧版徒步配置键
    for deprecated_key in ("patrol_farm", "ranch", "harvest", "plant", "water"):
        tasks_cfg.pop(deprecated_key, None)

    enabled_tasks: List[str] = []

    # 1. 全图 5 位居民 NPC 对话领礼（户外伙伴 + 5 栋居民小屋进门领礼）
    if selections.get("task_npc"):
        enabled_tasks.append("npc")

    # 2. 田牧中间宠物喂食
    if selections.get("task_pet"):
        enabled_tasks.append("pet")

    # 3. 大型水族箱收金币
    if selections.get("task_aquarium"):
        enabled_tasks.append("aquarium")

    # 4. 牧场右码头栈道宝箱
    if selections.get("task_ranch_gift"):
        enabled_tasks.append("ranch_gift")

    # 5. 农场小屋 6 台加工器
    if selections.get("task_cabin"):
        enabled_tasks.append("cabin")

    # 6. 星宝餐厅室内经营补食材、接待贵宾与继续接受新预约
    if selections.get("task_restaurant"):
        enabled_tasks.append("restaurant")
        r_cfg = tasks_cfg.setdefault("restaurant", {})
        r_cfg["auto_receive_guests"] = bool(r_cfg.get("auto_receive_guests", True))
        r_cfg["auto_invite_new_guests"] = bool(r_cfg.get("auto_invite_new_guests", True))

    # 7. 农耕小推车统一执行：农田（收菜/种菜/浇水，默认收获霸王花等全部作物）+ 牧场（收获动物产物/自动补满饲料）
    protect_rare = bool(selections.get("protect_rare_crop", False))
    crop_h = bool(selections.get("do_crop_harvest"))
    crop_p = bool(selections.get("do_crop_plant"))
    crop_w = bool(selections.get("do_crop_water"))
    ranch_h = bool(selections.get("do_ranch_harvest"))
    ranch_f = bool(selections.get("do_ranch_feed"))

    if crop_h or crop_p or crop_w or ranch_h or ranch_f:
        enabled_tasks.append("cart")
        cart_cfg = tasks_cfg.setdefault("cart", {})
        cart_cfg["do_crops"] = bool(crop_h or crop_p or crop_w)
        cart_cfg["do_crop_harvest"] = crop_h
        cart_cfg["do_crop_plant"] = crop_p
        cart_cfg["do_crop_water"] = crop_w
        cart_cfg["avoid_centerpiece"] = protect_rare
        cart_cfg["self_check"] = bool(cart_cfg.get("self_check", True))
        cart_cfg["max_self_check_rounds"] = int(cart_cfg.get("max_self_check_rounds", 3))
        cart_cfg["do_ranch"] = bool(ranch_h or ranch_f)
        cart_cfg["do_ranch_harvest"] = ranch_h
        cart_cfg["do_ranch_feed"] = ranch_f
        cart_cfg["do_fishing"] = False

    # 8. 110米鱼塘自动钓鱼与钓空自动撒饵
    if selections.get("task_fishing"):
        enabled_tasks.append("fishing")
        f_cfg = tasks_cfg.setdefault("fishing", {})
        f_cfg["max_catches"] = max(1, int(selections.get("max_catches", 35)))
        f_cfg["auto_scatter_bait"] = bool(f_cfg.get("auto_scatter_bait", True))

    # 9. 神像每日自动祈福
    if selections.get("task_bless"):
        enabled_tasks.append("bless")
        b_cfg = tasks_cfg.setdefault("bless", {})
        b_cfg["preferred_spirit"] = str(selections.get("preferred_spirit", "water"))

    # 10. 奇迹农场自动收菜与卖菜（支持只勾收菜、只勾卖菜或同时勾选）
    mf_h = bool(selections.get("do_mf_harvest"))
    mf_s = bool(selections.get("do_mf_sell"))
    if mf_h or mf_s:
        enabled_tasks.append("miracle_farm")
        mf_cfg = tasks_cfg.setdefault("miracle_farm", {})
        mf_cfg["do_harvest"] = mf_h
        mf_cfg["do_sell"] = mf_s

    # 11. 仓库批量售卖
    if selections.get("task_sell"):
        enabled_tasks.append("sell")

    # 12. 温泉泡澡喝茶始终放在整个流水线末尾，方便任务全部办完后在温泉挂机涨经验
    if selections.get("task_hotspring"):
        enabled_tasks.append("hotspring")

    cfg["enabled_tasks"] = enabled_tasks
    return cfg


class QueueLogHandler(logging.Handler):
    """线程安全的日志处理器：将后台任务日志推入队列供 Tkinter 主线程渲染。"""

    def __init__(self, log_queue: "queue.Queue[Tuple[str, str]]") -> None:
        super().__init__()
        self.log_queue = log_queue
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.log_queue.put_nowait((record.levelname, msg))
        except Exception:
            pass


class DreamStarFarmGUI:
    """《元梦之星》星宝农场可视化控制界面。"""

    def __init__(self, root: tk.Tk, config_path: str = "config.yaml") -> None:
        self.root = root
        self.config_path = Path(config_path)
        self.base_config = load_config(self.config_path)

        self.log_queue: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self.worker_thread: Optional[threading.Thread] = None
        self.active_bot: Optional[FarmBot] = None
        self._closing = False

        self.bool_vars: Dict[str, tk.BooleanVar] = {}
        self._setup_window()
        self._setup_styles()
        self._init_variables()
        self._build_layout()
        self._attach_logging()
        self._poll_log_queue()

    def _setup_window(self) -> None:
        self.root.title("元梦之星 · 星宝农场全能自动化控制台")
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        win_w = min(max(1180, int(sw * 0.63)), sw - 70)
        win_h = min(max(920, int(sh * 0.82)), sh - 70)
        pos_x = max(20, (sw - win_w) // 2)
        pos_y = max(20, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.minsize(1020, 720)
        self.root.configure(bg="#F4F6FA")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<F9>", lambda _e: self.start_execution())
        self.root.bind("<F10>", lambda _e: self.stop_execution())
        # 启动时自动置顶唤醒一次，避免被其他窗口遮挡看不到界面
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(400, lambda: self.root.attributes("-topmost", False))

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")

        bg_card = "#FFFFFF"
        style.configure("Card.TLabelframe", background=bg_card)
        style.configure(
            "Card.TLabelframe.Label",
            background=bg_card,
            foreground="#0F172A",
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        style.configure(
            "Card.TCheckbutton",
            background=bg_card,
            foreground="#1E293B",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Card.TLabel",
            background=bg_card,
            foreground="#334155",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Preset.TButton",
            font=("Microsoft YaHei UI", 9),
            padding=(8, 4),
        )

    def _init_variables(self) -> None:
        initial = extract_selections_from_config(self.base_config)
        checkbox_keys = [
            "do_crop_harvest",
            "do_crop_plant",
            "do_crop_water",
            "protect_rare_crop",
            "do_ranch_harvest",
            "do_ranch_feed",
            "task_pet",
            "task_ranch_gift",
            "task_fishing",
            "task_aquarium",
            "task_restaurant",
            "task_cabin",
            "do_mf_harvest",
            "do_mf_sell",
            "task_npc",
            "task_bless",
            "task_hotspring",
            "task_sell",
            "loop_enabled",
            "background_mode",
            "dry_run",
        ]
        for key in checkbox_keys:
            self.bool_vars[key] = tk.BooleanVar(value=bool(initial.get(key, False)))

        self.platform_var = tk.StringVar(value=str(initial.get("platform", "pc")))
        self.spirit_var = tk.StringVar(value=str(initial.get("preferred_spirit", "water")))
        self.max_catches_var = tk.IntVar(value=int(initial.get("max_catches", 35)))
        self.interval_var = tk.IntVar(value=int(initial.get("interval_sec", 180)))
        self.selected_count_var = tk.StringVar(value="")

        for k, var in self.bool_vars.items():
            if k not in ("loop_enabled", "background_mode", "dry_run", "protect_rare_crop"):
                var.trace_add("write", lambda *_a: self._refresh_selected_summary())

    def _build_layout(self) -> None:
        # ==================== 顶部标题与权限状态栏 ====================
        header = tk.Frame(self.root, bg="#1E293B", padx=18, pady=12)
        header.pack(fill=tk.X)

        title_box = tk.Frame(header, bg="#1E293B")
        title_box.pack(side=tk.LEFT)
        tk.Label(
            title_box,
            text="🌟 元梦之星 · 星宝农场全能自动化控制台",
            bg="#1E293B",
            fg="#F8FAFC",
            font=("Microsoft YaHei UI", 14, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="勾选下方需要执行的操作（如只收菜、只钓鱼或全套日常），点击右侧【开始执行】即可自动完成",
            bg="#1E293B",
            fg="#94A3B8",
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=(2, 0))

        status_box = tk.Frame(header, bg="#1E293B")
        status_box.pack(side=tk.RIGHT)

        self.run_status_lbl = tk.Label(
            status_box,
            text="● 空闲待命",
            bg="#334155",
            fg="#E2E8F0",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.run_status_lbl.pack(side=tk.RIGHT, padx=(8, 0))

        if is_windows_admin():
            tk.Label(
                status_box,
                text="✔ 管理员权限已就绪",
                bg="#065F46",
                fg="#D1FAE5",
                font=("Microsoft YaHei UI", 9, "bold"),
                padx=10,
                pady=4,
            ).pack(side=tk.RIGHT)
        else:
            tk.Button(
                status_box,
                text="⚠ 当前非管理员：点此一键提权重启",
                bg="#D97706",
                fg="#FFFFFF",
                activebackground="#B45309",
                activeforeground="#FFFFFF",
                relief=tk.FLAT,
                font=("Microsoft YaHei UI", 9, "bold"),
                padx=10,
                pady=3,
                cursor="hand2",
                command=self._relaunch_as_admin,
            ).pack(side=tk.RIGHT)

        # ==================== 主体左右分栏 ====================
        body = tk.Frame(self.root, bg="#F4F6FA", padx=14, pady=10)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(0, weight=5)
        body.columnconfigure(1, weight=6)
        body.rowconfigure(0, weight=1)

        # ---------- 左侧：操作勾选区 ----------
        left_col = tk.Frame(body, bg="#F4F6FA")
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        preset_bar = ttk.LabelFrame(left_col, text="【快捷方案预设】（也可在下方自由单选/多选）", style="Card.TLabelframe", padding=(10, 6))
        preset_bar.pack(fill=tk.X, pady=(0, 8))

        presets = [
            ("全选日常+奇迹", self._preset_full_daily),
            ("仅小推车田+牧", self._preset_cart_combo),
            ("仅小推车农田", self._preset_crops_only),
            ("仅奇迹农场", self._preset_miracle_only),
            ("仅餐厅+小屋", self._preset_indoors_only),
            ("清空全不选", self._preset_clear_all),
        ]
        for idx, (label, callback) in enumerate(presets):
            preset_bar.columnconfigure(idx % 3, weight=1)
            ttk.Button(
                preset_bar,
                text=label,
                style="Preset.TButton",
                command=callback,
            ).grid(row=idx // 3, column=idx % 3, sticky="ew", padx=3, pady=2)

        # 1. 农田小推车作业卡片
        crop_card = ttk.LabelFrame(left_col, text="【农田小推车作业】单遍逐格驻留办妥 + 完工三视角视觉自检补漏", style="Card.TLabelframe", padding=(12, 6))
        crop_card.pack(fill=tk.X, pady=(0, 7))
        crop_card.columnconfigure(0, weight=1)
        crop_card.columnconfigure(1, weight=1)
        ttk.Checkbutton(crop_card, text="小推车收菜（全田48格成熟收获）", variable=self.bool_vars["do_crop_harvest"], style="Card.TCheckbutton").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(crop_card, text="小推车种菜（车上持种自动连播）", variable=self.bool_vars["do_crop_plant"], style="Card.TCheckbutton").grid(row=0, column=1, sticky="w", pady=2)
        ttk.Checkbutton(crop_card, text="小推车浇水（干涸地块自动浇水）", variable=self.bool_vars["do_crop_water"], style="Card.TCheckbutton").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Checkbutton(crop_card, text="保护仙品巨花（默认不勾=照常收获霸王吞吞花）", variable=self.bool_vars["protect_rare_crop"], style="Card.TCheckbutton").grid(row=1, column=1, sticky="w", pady=2)

        # 2. 牧场小推车、宠物与码头卡片
        ranch_card = ttk.LabelFrame(left_col, text="【牧场小推车养殖、宠物与码头宝箱】", style="Card.TLabelframe", padding=(12, 6))
        ranch_card.pack(fill=tk.X, pady=(0, 7))
        ranch_card.columnconfigure(0, weight=1)
        ranch_card.columnconfigure(1, weight=1)
        ttk.Checkbutton(ranch_card, text="小推车收获动物产物（15格斜率全扫）", variable=self.bool_vars["do_ranch_harvest"], style="Card.TCheckbutton").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(ranch_card, text="小推车自动补满饲料（双遍防漏喂）", variable=self.bool_vars["do_ranch_feed"], style="Card.TCheckbutton").grid(row=0, column=1, sticky="w", pady=2)
        ttk.Checkbutton(ranch_card, text="田牧中间宠物喂食（如小三花）", variable=self.bool_vars["task_pet"], style="Card.TCheckbutton").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Checkbutton(ranch_card, text="牧场右码头领宝箱（弹射器直达）", variable=self.bool_vars["task_ranch_gift"], style="Card.TCheckbutton").grid(row=1, column=1, sticky="w", pady=2)

        # 3. 鱼塘与水族箱卡片
        aqua_card = ttk.LabelFrame(left_col, text="【鱼塘垂钓与水族箱】", style="Card.TLabelframe", padding=(12, 6))
        aqua_card.pack(fill=tk.X, pady=(0, 7))
        aqua_card.columnconfigure(0, weight=1)
        aqua_card.columnconfigure(1, weight=1)
        ttk.Checkbutton(aqua_card, text="110米鱼塘自动钓鱼（咬钩秒提竿 + 钓空自动撒饵）", variable=self.bool_vars["task_fishing"], style="Card.TCheckbutton").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(aqua_card, text="钓鱼台左侧水族箱收集储蓄金币", variable=self.bool_vars["task_aquarium"], style="Card.TCheckbutton").grid(row=0, column=1, sticky="w", pady=2)

        # 4. 奇迹农场收菜与卖菜卡片
        mf_card = ttk.LabelFrame(left_col, text="【奇迹农场】从起始点向右进入（自动收菜 / 卖菜 & 自动返回星宝农场）", style="Card.TLabelframe", padding=(12, 6))
        mf_card.pack(fill=tk.X, pady=(0, 7))
        mf_card.columnconfigure(0, weight=1)
        mf_card.columnconfigure(1, weight=1)
        ttk.Checkbutton(mf_card, text="奇迹农场收菜（小旋风全收 + 自动采摘巡田）", variable=self.bool_vars["do_mf_harvest"], style="Card.TCheckbutton").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(mf_card, text="奇迹农场卖菜（果实仓库一键批量出售）", variable=self.bool_vars["do_mf_sell"], style="Card.TCheckbutton").grid(row=0, column=1, sticky="w", pady=2)

        # 5. 餐厅与小屋室内卡片
        indoor_card = ttk.LabelFrame(left_col, text="【餐厅与小屋室内】自动进门处理 & 自动出门回农场", style="Card.TLabelframe", padding=(12, 6))
        indoor_card.pack(fill=tk.X, pady=(0, 7))
        ttk.Checkbutton(
            indoor_card,
            text="星宝餐厅室内经营（收金币 + 补满食材 + 自动接待红毯贵宾 + 接待后继续接受新嘉宾预约 + 出门）",
            variable=self.bool_vars["task_restaurant"],
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            indoor_card,
            text="农场小屋 6 台加工器（进大西瓜屋收取全部成品 + 自动续投原料加工 + 出门）",
            variable=self.bool_vars["task_cabin"],
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=2)

        # 6. 奇遇、祈福与温泉卡片
        extra_card = ttk.LabelFrame(left_col, text="【5位NPC礼物全收、祈福与温泉挂机】", style="Card.TLabelframe", padding=(12, 6))
        extra_card.pack(fill=tk.X)
        extra_card.columnconfigure(0, weight=1)
        extra_card.columnconfigure(1, weight=1)
        ttk.Checkbutton(extra_card, text="全图 5 位 NPC 领礼（含居民小屋进屋全收）", variable=self.bool_vars["task_npc"], style="Card.TCheckbutton").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(extra_card, text="神像每日自动祈福", variable=self.bool_vars["task_bless"], style="Card.TCheckbutton").grid(row=0, column=1, sticky="w", pady=2)
        ttk.Checkbutton(
            extra_card,
            text="完工后弹射飞往深处温泉坐下泡澡 + 按 Q 喝茶领 24% 经验增益",
            variable=self.bool_vars["task_hotspring"],
            style="Card.TCheckbutton",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Checkbutton(
            extra_card,
            text="仓库自动批量售卖（谨慎勾选，防止误卖未锁定的餐厅/加工器原料）",
            variable=self.bool_vars["task_sell"],
            style="Card.TCheckbutton",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=2)

        # ---------- 右侧：参数设置 + 启停控制 + 实时日志 ----------
        right_col = tk.Frame(body, bg="#F4F6FA")
        right_col.grid(row=0, column=1, sticky="nsew")
        right_col.rowconfigure(2, weight=1)
        right_col.columnconfigure(0, weight=1)

        # 参数设置卡片
        cfg_card = ttk.LabelFrame(right_col, text="【运行环境与策略参数】", style="Card.TLabelframe", padding=(12, 8))
        cfg_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        cfg_card.columnconfigure(1, weight=1)
        cfg_card.columnconfigure(3, weight=1)

        ttk.Label(cfg_card, text="运行平台:", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=4)
        self.platform_combo = ttk.Combobox(
            cfg_card,
            state="readonly",
            values=[f"{code} - {desc}" for code, desc in PLATFORM_OPTIONS],
            font=("Microsoft YaHei UI", 9),
        )
        self._set_combo_by_code(self.platform_combo, PLATFORM_OPTIONS, self.platform_var.get())
        self.platform_combo.grid(row=0, column=1, columnspan=3, sticky="ew", pady=4)

        ttk.Label(cfg_card, text="祈福精灵:", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=4)
        self.spirit_combo = ttk.Combobox(
            cfg_card,
            state="readonly",
            values=[f"{code} - {desc}" for code, desc in SPIRIT_OPTIONS],
            font=("Microsoft YaHei UI", 9),
        )
        self._set_combo_by_code(self.spirit_combo, SPIRIT_OPTIONS, self.spirit_var.get())
        self.spirit_combo.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=4)

        ttk.Label(cfg_card, text="钓鱼上限(次):", style="Card.TLabel").grid(row=1, column=2, sticky="w", padx=(0, 6), pady=4)
        ttk.Spinbox(cfg_card, from_=1, to=99, textvariable=self.max_catches_var, width=7, font=("Microsoft YaHei UI", 9)).grid(row=1, column=3, sticky="w", pady=4)

        ttk.Checkbutton(
            cfg_card,
            text="开启定时循环挂机（温泉泡澡等待下一轮）",
            variable=self.bool_vars["loop_enabled"],
            style="Card.TCheckbutton",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Label(cfg_card, text="循环间隔(秒):", style="Card.TLabel").grid(row=2, column=2, sticky="w", padx=(0, 6), pady=4)
        ttk.Spinbox(cfg_card, from_=15, to=7200, increment=30, textvariable=self.interval_var, width=7, font=("Microsoft YaHei UI", 9)).grid(row=2, column=3, sticky="w", pady=4)

        ttk.Checkbutton(
            cfg_card,
            text="PC 后台无感运行（不抢焦点、可被其他窗口完全遮挡、支持按显示器电源键关屏挂机；勿最小化游戏）",
            variable=self.bool_vars["background_mode"],
            style="Card.TCheckbutton",
        ).grid(row=3, column=0, columnspan=4, sticky="w", pady=2)

        ttk.Checkbutton(
            cfg_card,
            text="模拟运行模式 (Dry-Run：仅截屏识别验证，不执行实际点击/移动)",
            variable=self.bool_vars["dry_run"],
            style="Card.TCheckbutton",
        ).grid(row=4, column=0, columnspan=4, sticky="w", pady=2)

        # 启动 / 停止 / 保存大按钮栏
        ctrl_frame = tk.Frame(right_col, bg="#FFFFFF", highlightbackground="#CBD5E1", highlightthickness=1, padx=12, pady=10)
        ctrl_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        summary_row = tk.Frame(ctrl_frame, bg="#FFFFFF")
        summary_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            summary_row,
            textvariable=self.selected_count_var,
            bg="#FFFFFF",
            fg="#0F766E",
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            summary_row,
            text="快捷键: F9 开始 / 全局 F10 随时停止（后台模式下不干扰你干其他事）",
            bg="#FFFFFF",
            fg="#64748B",
            font=("Microsoft YaHei UI", 8),
        ).pack(side=tk.RIGHT)

        btn_row = tk.Frame(ctrl_frame, bg="#FFFFFF")
        btn_row.pack(fill=tk.X)

        self.start_btn = tk.Button(
            btn_row,
            text="▶ 开始执行选中操作 (F9)",
            bg="#16A34A",
            fg="#FFFFFF",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            disabledforeground="#E2E8F0",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", 11, "bold"),
            pady=8,
            cursor="hand2",
            command=self.start_execution,
        )
        self.start_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.stop_btn = tk.Button(
            btn_row,
            text="⏹ 停止执行 (F10)",
            bg="#94A3B8",
            fg="#FFFFFF",
            activebackground="#DC2626",
            activeforeground="#FFFFFF",
            disabledforeground="#F1F5F9",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", 11, "bold"),
            pady=8,
            width=16,
            state=tk.DISABLED,
            cursor="hand2",
            command=self.stop_execution,
        )
        self.stop_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.save_btn = tk.Button(
            btn_row,
            text="💾 保存配置",
            bg="#2563EB",
            fg="#FFFFFF",
            activebackground="#1D4ED8",
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", 10, "bold"),
            pady=8,
            width=12,
            cursor="hand2",
            command=self.save_current_config,
        )
        self.save_btn.pack(side=tk.LEFT)

        # 实时滚动日志控制台
        log_frame = tk.Frame(right_col, bg="#1E1E2E", highlightbackground="#CBD5E1", highlightthickness=1)
        log_frame.grid(row=2, column=0, sticky="nsew")

        log_header = tk.Frame(log_frame, bg="#111827", padx=10, pady=5)
        log_header.pack(fill=tk.X)
        tk.Label(
            log_header,
            text="📋 实时执行日志",
            bg="#111827",
            fg="#E2E8F0",
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(
            log_header,
            text="清空日志",
            bg="#374151",
            fg="#E5E7EB",
            activebackground="#4B5563",
            activeforeground="#FFFFFF",
            relief=tk.FLAT,
            font=("Microsoft YaHei UI", 8),
            padx=8,
            pady=1,
            cursor="hand2",
            command=self._clear_log_text,
        ).pack(side=tk.RIGHT)

        self.log_text = tk.Text(
            log_frame,
            bg="#1E1E2E",
            fg="#E2E8F0",
            insertbackground="#FFFFFF",
            font=("Consolas", 9),
            wrap=tk.WORD,
            relief=tk.FLAT,
            padx=10,
            pady=8,
            state=tk.DISABLED,
        )
        scrollbar = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.log_text.tag_config("INFO", foreground="#E2E8F0")
        self.log_text.tag_config("WARNING", foreground="#FBBF24")
        self.log_text.tag_config("ERROR", foreground="#F87171")
        self.log_text.tag_config("CRITICAL", foreground="#EF4444")
        self.log_text.tag_config("SUCCESS", foreground="#4ADE80")

        self._refresh_selected_summary()

    @staticmethod
    def _set_combo_by_code(combo: ttk.Combobox, options: List[Tuple[str, str]], target_code: str) -> None:
        for idx, (code, _desc) in enumerate(options):
            if code == target_code:
                combo.current(idx)
                return
        combo.current(0)

    @staticmethod
    def _get_combo_code(combo: ttk.Combobox, options: List[Tuple[str, str]]) -> str:
        val = combo.get().strip()
        for code, _desc in options:
            if val.startswith(f"{code} -"):
                return code
        return options[0][0]

    def _collect_selections(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {k: var.get() for k, var in self.bool_vars.items()}
        data["platform"] = self._get_combo_code(self.platform_combo, PLATFORM_OPTIONS)
        data["preferred_spirit"] = self._get_combo_code(self.spirit_combo, SPIRIT_OPTIONS)
        try:
            data["max_catches"] = max(1, int(self.max_catches_var.get()))
        except (tk.TclError, ValueError):
            data["max_catches"] = 35
        try:
            data["interval_sec"] = max(10, int(self.interval_var.get()))
        except (tk.TclError, ValueError):
            data["interval_sec"] = 180
        return data

    def _refresh_selected_summary(self) -> None:
        labels = [
            ("do_crop_harvest", "收菜"),
            ("do_crop_plant", "种菜"),
            ("do_crop_water", "浇水"),
            ("do_ranch_harvest", "收动物"),
            ("do_ranch_feed", "补饲料"),
            ("task_pet", "喂宠物"),
            ("task_ranch_gift", "码头宝箱"),
            ("task_fishing", "钓鱼"),
            ("task_aquarium", "水族箱"),
            ("task_restaurant", "餐厅"),
            ("task_cabin", "小屋6机"),
            ("do_mf_harvest", "奇迹收菜"),
            ("do_mf_sell", "奇迹卖菜"),
            ("task_npc", "5位NPC领礼"),
            ("task_bless", "祈福"),
            ("task_hotspring", "泡温泉"),
            ("task_sell", "售卖"),
        ]
        chosen = [name for key, name in labels if self.bool_vars[key].get()]
        if not chosen:
            self.selected_count_var.set("当前未勾选任何操作（请至少勾选 1 项）")
        else:
            preview = "、".join(chosen[:7]) + (f" 等 {len(chosen)} 项" if len(chosen) > 7 else f"（共 {len(chosen)} 项）")
            self.selected_count_var.set(f"已选操作: {preview}")

    # ==================== 快捷预设方案 ====================
    def _set_all_tasks(self, enabled_keys: List[str]) -> None:
        target = set(enabled_keys)
        for k, var in self.bool_vars.items():
            if k in ("loop_enabled", "background_mode", "dry_run", "protect_rare_crop"):
                continue
            var.set(k in target)

    def _preset_full_daily(self) -> None:
        self.bool_vars["protect_rare_crop"].set(False)
        self._set_all_tasks(
            [
                "do_crop_harvest",
                "do_crop_plant",
                "do_crop_water",
                "do_ranch_harvest",
                "do_ranch_feed",
                "task_pet",
                "task_ranch_gift",
                "task_fishing",
                "task_aquarium",
                "task_restaurant",
                "task_cabin",
                "do_mf_harvest",
                "do_mf_sell",
                "task_npc",
                "task_bless",
                "task_hotspring",
            ]
        )

    def _preset_miracle_only(self) -> None:
        self._set_all_tasks(["do_mf_harvest", "do_mf_sell"])

    def _preset_crops_only(self) -> None:
        self.bool_vars["protect_rare_crop"].set(False)
        self._set_all_tasks(["do_crop_harvest", "do_crop_plant", "do_crop_water"])

    def _preset_ranch_fish(self) -> None:
        self._set_all_tasks(["do_ranch_harvest", "do_ranch_feed", "task_pet", "task_fishing", "task_aquarium"])

    def _preset_indoors_only(self) -> None:
        self._set_all_tasks(["task_restaurant", "task_cabin"])

    def _preset_cart_combo(self) -> None:
        self.bool_vars["protect_rare_crop"].set(False)
        self._set_all_tasks(
            [
                "do_crop_harvest",
                "do_crop_plant",
                "do_crop_water",
                "do_ranch_harvest",
                "do_ranch_feed",
            ]
        )

    def _preset_clear_all(self) -> None:
        self._set_all_tasks([])

    # ==================== 日志与权限辅助 ====================
    def _attach_logging(self) -> None:
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        self._queue_handler = QueueLogHandler(self.log_queue)
        root_logger.addHandler(self._queue_handler)
        logger.info("图形控制台已就绪。勾选需要执行的操作后点击【开始执行】即可。")

    def _poll_log_queue(self) -> None:
        if self._closing:
            return
        # 支持后台挂机时在任意窗口按 F10 (0x79) 全局一键安全停止
        if os.name == "nt" and self.active_bot is not None:
            try:
                if ctypes.windll.user32.GetAsyncKeyState(0x79) & 0x8000:
                    self.stop_execution()
            except Exception:
                pass
        try:
            for _ in range(80):
                level, msg = self.log_queue.get_nowait()
                tag = "SUCCESS" if "本轮农场巡检结束" in msg or "完成，本轮执行操作数" in msg else level
                self._append_log_line(msg, tag if tag in ("INFO", "WARNING", "ERROR", "CRITICAL", "SUCCESS") else "INFO")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_log_queue)

    def _append_log_line(self, line: str, tag: str = "INFO") -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n", tag)
        # 限制文本框最大行数，防止长时间循环挂机占用过多内存
        line_count = int(self.log_text.index("end-1c").split(".")[0])
        if line_count > 1200:
            self.log_text.delete("1.0", "200.0")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log_text(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _relaunch_as_admin(self) -> None:
        if os.name != "nt":
            return
        script_path = str(Path(sys.argv[0]).resolve())
        params = f'"{script_path}"'
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(Path.cwd()), 1)
        if ret > 32:
            self._on_close()
        else:
            messagebox.showwarning("提权取消", "未授予管理员权限。若控制 WeGame PC 端《元梦之星》，建议以管理员权限运行。")

    # ==================== 配置保存与后台执行 ====================
    def save_current_config(self, silent: bool = False) -> Dict[str, Any]:
        selections = self._collect_selections()
        runtime_cfg = build_runtime_config(self.base_config, selections)
        try:
            with self.config_path.open("w", encoding="utf-8") as f:
                yaml.safe_dump(runtime_cfg, f, allow_unicode=True, sort_keys=False)
            self.base_config = runtime_cfg
            if not silent:
                logger.info("已将当前勾选与参数保存至配置文件: %s", self.config_path)
        except Exception as exc:
            logger.error("保存配置文件失败: %s", exc)
            if not silent:
                messagebox.showerror("保存失败", f"写入 {self.config_path} 失败:\n{exc}")
        return runtime_cfg

    def start_execution(self) -> None:
        if self.worker_thread is not None and self.worker_thread.is_alive():
            return

        selections = self._collect_selections()
        runtime_cfg = build_runtime_config(self.base_config, selections)
        enabled_tasks = runtime_cfg.get("enabled_tasks", [])
        if not enabled_tasks:
            messagebox.showwarning("尚未选择操作", "请先在左侧至少勾选一项要执行的农场操作（例如：自动收菜、钓鱼等）！")
            return

        if runtime_cfg["platform"] == "pc" and not runtime_cfg["dry_run"] and not is_windows_admin():
            proceed = messagebox.askyesno(
                "管理员权限提醒",
                "检测到当前未以管理员权限运行！\n"
                "WeGame 启动的《元梦之星》默认具有管理员权限，普通权限发送的鼠标点击和按键可能会被 Windows 拦截。\n\n"
                "是否仍要继续尝试运行？（推荐点击顶部橙色按钮一键提权重启）",
            )
            if not proceed:
                return

        # 自动记住本次选择到本地 config.yaml
        self.save_current_config(silent=True)

        loop_enabled = bool(selections.get("loop_enabled", False))
        interval_sec = int(selections.get("interval_sec", 180))

        self._set_running_ui(True)
        self.worker_thread = threading.Thread(
            target=self._worker_entry,
            args=(runtime_cfg, loop_enabled, interval_sec),
            daemon=True,
        )
        self.worker_thread.start()

    def stop_execution(self) -> None:
        if self.active_bot is not None:
            self.run_status_lbl.configure(text="● 正在安全停止...", bg="#B45309", fg="#FEF3C7")
            self.active_bot.request_stop()

    def _set_running_ui(self, running: bool) -> None:
        if running:
            self.start_btn.configure(state=tk.DISABLED, bg="#94A3B8")
            self.stop_btn.configure(state=tk.NORMAL, bg="#DC2626")
            self.run_status_lbl.configure(text="● 正在执行任务...", bg="#15803D", fg="#DCFCE7")
        else:
            self.start_btn.configure(state=tk.NORMAL, bg="#16A34A")
            self.stop_btn.configure(state=tk.DISABLED, bg="#94A3B8")
            self.run_status_lbl.configure(text="● 空闲待命", bg="#334155", fg="#E2E8F0")

    def _worker_entry(self, runtime_cfg: Dict[str, Any], loop_enabled: bool, interval_sec: int) -> None:
        platform = str(runtime_cfg.get("platform", "pc"))
        vision_cfg = runtime_cfg.get("vision", {}) or {}
        save_debug = bool(vision_cfg.get("save_debug", False) or runtime_cfg.get("dry_run", False))
        template_dir = Path(vision_cfg.get("template_dir", "templates"))

        driver = None
        try:
            driver = create_driver(platform, runtime_cfg.get("drivers", {}) or {})
            driver.connect()
            ref_h = int(vision_cfg.get("reference_height", 939 if platform == "pc" else 0))
            vision = VisionEngine(
                template_dir=template_dir,
                platform=platform,
                threshold=float(vision_cfg.get("threshold", 0.80)),
                grayscale=bool(vision_cfg.get("grayscale", False)),
                min_distance_px=int(vision_cfg.get("min_distance_px", 30)),
                debug_dir=vision_cfg.get("debug_dir", "debug"),
                save_debug=save_debug,
                max_debug_images=int(vision_cfg.get("max_debug_images", 10)),
                reference_height=ref_h,
            )
            bot = FarmBot(driver=driver, vision=vision, config=runtime_cfg)
            self.active_bot = bot
            if loop_enabled:
                bot.run_loop(interval_sec=interval_sec)
            else:
                bot.run_once()
        except Exception as exc:
            logger.exception("自动化执行异常中止: %s", exc)
        finally:
            self.active_bot = None
            if driver is not None:
                try:
                    driver.close()
                except Exception:
                    pass
            if not self._closing:
                self.root.after(0, lambda: self._set_running_ui(False))

    def _on_close(self) -> None:
        if self.active_bot is not None:
            self.active_bot.request_stop()
        self._closing = True
        try:
            logging.getLogger().removeHandler(self._queue_handler)
        except Exception:
            pass
        self.root.destroy()


def launch_gui(config_path: str = "config.yaml") -> int:
    """启动星宝农场可视化控制面板。"""
    enable_windows_high_dpi()
    root = tk.Tk()
    DreamStarFarmGUI(root, config_path=config_path)
    root.mainloop()
    return 0
