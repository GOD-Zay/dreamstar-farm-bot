"""核心模块单元测试（覆盖四大平台驱动工厂、自适应分辨率缩放、统一小推车农田/牧场双遍斜率全覆盖、5位NPC居民小屋领礼、小屋6台加工器、奇迹农场与GUI细粒度编译）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

from core.bot import FarmBot
from core.config import load_config
from core.gui import build_runtime_config, extract_selections_from_config
from core.tasks import TASK_REGISTRY
from core.tasks.base import _is_yellow_button
from core.tasks.cart import FarmCartTask
from core.vision import MatchResult, VisionEngine, imwrite_unicode
from drivers import (
    AndroidADBDriver,
    AndroidEmulatorDriver,
    DeviceDriver,
    IOSWDADriver,
    WindowsPCDriver,
    create_driver,
)


def make_pattern(seed: int, size: Tuple[int, int] = (40, 40)) -> np.ndarray:
    """生成具有独特纹理和清晰边缘轮廓的合成按钮模板。"""
    rng = np.random.default_rng(seed)
    w, h = size
    img = rng.integers(30, 230, size=(h, w, 3), dtype=np.uint8)
    cv2.rectangle(img, (2, 2), (w - 3, h - 3), (255, 255, 255), 2)
    cv2.circle(img, (w // 2, h // 2), min(w, h) // 4, (seed * 40 % 255, 180, 60), -1)
    return img


def paste(canvas: np.ndarray, patch: np.ndarray, top_left: Tuple[int, int]) -> Tuple[int, int]:
    """将 patch 贴到 canvas 上并返回其中心坐标。"""
    x, y = top_left
    h, w = patch.shape[:2]
    canvas[y : y + h, x : x + w] = patch
    return x + w // 2, y + h // 2


class MockDriver(DeviceDriver):
    """用于单元测试的模拟设备驱动。"""

    platform_name = "mock"

    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.taps: List[Tuple[int, int]] = []
        self.swipes: List[Tuple[int, int, int, int, int]] = []
        self.moves: List[Tuple[str, float]] = []
        self.keys: List[str] = []

    def connect(self) -> None:
        return None

    def screenshot(self) -> np.ndarray:
        return self.frame.copy()

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.swipes.append((x1, y1, x2, y2, duration_ms))

    def move(self, direction: str, duration_sec: float = 0.45) -> None:
        self.moves.append((direction, duration_sec))

    def press_key(self, key: str, hold_sec: float = 0.08) -> None:
        self.keys.append(key)


class TestDreamStarFarmBot(unittest.TestCase):
    def test_create_driver_all_four_platforms(self) -> None:
        cfg = {
            "pc": {"window_title": "元梦之星"},
            "emulator": {"emulator_type": "mumu"},
            "android": {"adb_path": "adb"},
            "ios": {"wda_url": "http://127.0.0.1:8100"},
        }
        self.assertIsInstance(create_driver("pc", cfg), WindowsPCDriver)
        self.assertIsInstance(create_driver("emulator", cfg), AndroidEmulatorDriver)
        self.assertIsInstance(create_driver("android", cfg), AndroidADBDriver)
        self.assertIsInstance(create_driver("ios", cfg), IOSWDADriver)
        with self.assertRaises(ValueError):
            create_driver("unknown_os", cfg)

    def test_task_registry_contains_twelve_unified_tasks_and_deletes_foot_patrol(self) -> None:
        expected = (
            "npc",
            "pet",
            "aquarium",
            "ranch_gift",
            "cabin",
            "restaurant",
            "cart",
            "fishing",
            "bless",
            "miracle_farm",
            "hotspring",
            "sell",
        )
        for name in expected:
            self.assertIn(name, TASK_REGISTRY)
        for removed in ("patrol_farm", "ranch", "harvest", "plant", "water"):
            self.assertNotIn(removed, TASK_REGISTRY)
        self.assertEqual(len(TASK_REGISTRY), 12)

    def test_auto_resolution_scaling_and_yellow_button_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            p_btn = make_pattern(31, size=(60, 60))
            imwrite_unicode(platform_dir / "btn_test.png", p_btn)

            small_canvas = np.full((450, 800, 3), 20, dtype=np.uint8)
            scaled_patch = cv2.resize(p_btn, (30, 30), interpolation=cv2.INTER_AREA)
            cx, cy = paste(small_canvas, scaled_patch, (200, 150))

            vision = VisionEngine(
                template_dir=tpl_root,
                platform="mock",
                threshold=0.80,
                reference_height=900,
            )
            match = vision.find_one(small_canvas, "btn_test")
            self.assertIsNotNone(match)
            assert match is not None
            self.assertAlmostEqual(match.x, cx, delta=2)
            self.assertAlmostEqual(match.y, cy, delta=2)

            yellow_img = np.zeros((100, 200, 3), dtype=np.uint8)
            yellow_img[20:70, 30:170] = (75, 215, 240)
            grey_img = np.full((100, 200, 3), 210, dtype=np.uint8)
            fake_match = MatchResult("plant_confirm", x=100, y=45, width=140, height=50, score=0.95)
            self.assertTrue(_is_yellow_button(yellow_img, fake_match))
            self.assertFalse(_is_yellow_button(grey_img, fake_match))

    def test_legacy_task_names_auto_remap_to_cart_and_cabin_six_machines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            canvas = np.full((939, 1616, 3), 25, dtype=np.uint8)
            p_harvest = make_pattern(21, size=(60, 60))
            imwrite_unicode(platform_dir / "action_harvest.png", p_harvest)
            c_harvest = paste(canvas, p_harvest, (1415, 780))

            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.8)

            # 1. 验证旧版配置中的 patrol_farm / ranch 自动去重升级为单次 cart 任务
            dry_driver = MockDriver(canvas)
            remapped_bot = FarmBot(
                driver=dry_driver,
                vision=vision,
                config={
                    "dry_run": True,
                    "enabled_tasks": ["patrol_farm", "ranch"],
                    "tasks": {"cart": {"do_crops": True, "do_ranch": True}},
                },
            )
            self.assertEqual([t.name for t in remapped_bot.tasks], ["cart"])
            summary = remapped_bot.run_once()
            self.assertIn("cart", summary)
            self.assertGreater(summary["cart"], 0)

            # 2. 验证小屋加工器单机收获逻辑
            cabin_driver = MockDriver(canvas)
            cabin_bot = FarmBot(
                driver=cabin_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["cabin"],
                    "tasks": {"cabin": {"navigate_from_origin": False, "do_reload": False, "edge_threshold": 0.35}},
                },
            )
            self.assertEqual(cabin_bot.run_once(), {"cabin": 1})
            self.assertEqual(cabin_driver.taps, [c_harvest])

    def test_deep_farm_tasks_and_resident_cottage_indoor_detection(self) -> None:
        """验证全农场核心任务 dry_run 流水线、普通室内/居民小屋无装修按钮室内识别及原地交互。"""
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            canvas = np.full((939, 1616, 3), 30, dtype=np.uint8)
            p_reno = make_pattern(41, size=(56, 62))
            p_aqua_e = make_pattern(42, size=(70, 70))
            p_bowl = make_pattern(43, size=(80, 80))
            p_hs = make_pattern(44, size=(90, 90))
            p_wh = make_pattern(45, size=(60, 65))
            p_mf_coin = make_pattern(46, size=(46, 46))
            p_wh[:, :] = np.clip(p_wh.astype(np.int32) + 80, 0, 255).astype(np.uint8)

            imwrite_unicode(platform_dir / "btn_indoor_reno.png", p_reno)
            imwrite_unicode(platform_dir / "btn_aquarium_collect_e.png", p_aqua_e)
            imwrite_unicode(platform_dir / "action_feed_bowl.png", p_bowl)
            imwrite_unicode(platform_dir / "action_hotspring.png", p_hs)
            imwrite_unicode(platform_dir / "btn_warehouse.png", p_wh)
            imwrite_unicode(platform_dir / "icon_mf_coin.png", p_mf_coin)

            paste(canvas, p_wh, (1525, 130))

            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.80)
            dry_driver = MockDriver(canvas)
            dry_bot = FarmBot(
                driver=dry_driver,
                vision=vision,
                config={
                    "dry_run": True,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": [
                        "npc",
                        "pet",
                        "aquarium",
                        "ranch_gift",
                        "cabin",
                        "restaurant",
                        "cart",
                        "miracle_farm",
                        "hotspring",
                    ],
                },
            )
            dry_summary = dry_bot.run_once()
            for task_name, count in dry_summary.items():
                self.assertGreaterEqual(count, 0, f"任务 {task_name} 执行异常")
            self.assertFalse(dry_bot.is_indoors(canvas))
            self.assertFalse(dry_bot.is_in_miracle_farm(canvas))
            self.assertTrue(dry_bot.is_main_hud_visible(canvas))

            # 1) 农场小屋/餐厅室内（带装修扳手图标）
            indoor_canvas = canvas.copy()
            paste(indoor_canvas, p_reno, (1468, 42))
            self.assertTrue(dry_bot.is_indoors(indoor_canvas))

            # 2) 居民 NPC 小屋室内（无装修图标，左下外围为纯黑背景且右上仓库图标可见）
            resident_room = canvas.copy()
            resident_room[640:840, 0:260] = 0
            self.assertTrue(dry_bot.is_indoors(resident_room))

            # 3) 奇迹农场子世界
            mf_canvas = canvas.copy()
            paste(mf_canvas, p_mf_coin, (922, 46))
            self.assertTrue(dry_bot.is_in_miracle_farm(mf_canvas))

            # 4) 原地水族箱、宠物与温泉验证
            spot_canvas = canvas.copy()
            c_aqua = paste(spot_canvas, p_aqua_e, (1405, 632))
            c_bowl = paste(spot_canvas, p_bowl, (1415, 775))
            spot_driver = MockDriver(spot_canvas)
            spot_bot = FarmBot(
                driver=spot_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["aquarium", "pet"],
                    "tasks": {
                        "aquarium": {"navigate_from_origin": False},
                        "pet": {"navigate_from_origin": False, "edge_threshold": 0.35},
                    },
                },
            )
            self.assertEqual(spot_bot.run_once(), {"aquarium": 1, "pet": 1})
            self.assertIn(c_aqua, spot_driver.taps)
            self.assertIn(c_bowl, spot_driver.taps)

            hs_canvas = canvas.copy()
            c_hs = paste(hs_canvas, p_hs, (1410, 770))
            hs_driver = MockDriver(hs_canvas)
            hs_bot = FarmBot(
                driver=hs_driver,
                vision=vision,
                config={
                    "dry_run": False,
                    "action_delay_sec": 0.01,
                    "jitter_sec": 0.0,
                    "tap_jitter_px": 0,
                    "enabled_tasks": ["hotspring"],
                    "tasks": {
                        "hotspring": {
                            "navigate_from_origin": False,
                            "soak_duration_sec": 0.01,
                            "drink_tea": True,
                            "edge_threshold": 0.35,
                        }
                    },
                },
            )
            self.assertEqual(hs_bot.run_once(), {"hotspring": 2})
            self.assertEqual(hs_driver.taps[0], c_hs)

    def test_gui_unified_cart_selection_and_graceful_stop(self) -> None:
        """验证 GUI 勾选收菜/种菜/浇水/牧场均统一编译为小推车 cart 任务参数及优雅停止机制。"""
        base_cfg = load_config("config.example.yaml")
        self.assertFalse(base_cfg["tasks"]["cart"]["avoid_centerpiece"])
        self.assertFalse(extract_selections_from_config(base_cfg)["protect_rare_crop"])

        sel_harvest_fish = {
            "do_crop_harvest": True,
            "do_crop_plant": False,
            "do_crop_water": False,
            "protect_rare_crop": False,
            "do_ranch_harvest": True,
            "do_ranch_feed": False,
            "task_pet": False,
            "task_ranch_gift": False,
            "task_fishing": True,
            "task_aquarium": False,
            "task_restaurant": False,
            "task_cabin": False,
            "do_mf_harvest": False,
            "do_mf_sell": False,
            "task_npc": False,
            "task_bless": False,
            "task_hotspring": False,
            "task_sell": False,
            "platform": "pc",
            "max_catches": 20,
            "preferred_spirit": "merchant",
            "interval_sec": 150,
            "dry_run": True,
        }
        built = build_runtime_config(base_cfg, sel_harvest_fish)
        self.assertEqual(built["enabled_tasks"], ["cart", "fishing"])
        self.assertTrue(built["tasks"]["cart"]["do_crop_harvest"])
        self.assertFalse(built["tasks"]["cart"]["do_crop_plant"])
        self.assertFalse(built["tasks"]["cart"]["do_crop_water"])
        self.assertFalse(built["tasks"]["cart"]["avoid_centerpiece"])
        self.assertTrue(built["tasks"]["cart"]["do_ranch_harvest"])
        self.assertFalse(built["tasks"]["cart"]["do_ranch_feed"])
        self.assertEqual(built["tasks"]["fishing"]["max_catches"], 20)
        self.assertTrue(built["drivers"]["pc"]["background_mode"])

        pc_drv = create_driver("pc", built["drivers"])
        self.assertIsInstance(pc_drv, WindowsPCDriver)
        self.assertTrue(pc_drv.background_mode)

        restored = extract_selections_from_config(built)
        self.assertTrue(restored["do_crop_harvest"])
        self.assertFalse(restored["do_crop_plant"])
        self.assertFalse(restored["do_crop_water"])
        self.assertTrue(restored["do_ranch_harvest"])
        self.assertFalse(restored["do_ranch_feed"])
        self.assertTrue(restored["task_fishing"])

        with tempfile.TemporaryDirectory() as tmp:
            canvas = np.full((360, 640, 3), 20, dtype=np.uint8)
            driver = MockDriver(canvas)
            vision = VisionEngine(template_dir=Path(tmp) / "templates", platform="mock")
            bot = FarmBot(driver=driver, vision=vision, config=built)
            bot.request_stop()
            self.assertTrue(bot.should_stop)
            self.assertEqual(bot.run_once(), {})

    def test_cart_single_pass_plot_card_dwell_and_visual_self_check(self) -> None:
        """验证农田单格状态卡分类（空地/干涸/已浇水/仙品保护）及完工视觉自检霸王吞吞花过滤。"""
        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            p_protect = make_pattern(61, size=(90, 32))
            p_basket = make_pattern(62, size=(36, 36))
            p_water = make_pattern(63, size=(36, 36))
            imwrite_unicode(platform_dir / "protect_bawanghua.png", p_protect)
            imwrite_unicode(platform_dir / "bubble_crop_harvest.png", p_basket)
            imwrite_unicode(platform_dir / "bubble_crop_water.png", p_water)

            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.80)
            base_frame = np.full((939, 1616, 3), 25, dtype=np.uint8)
            bot = FarmBot(driver=MockDriver(base_frame), vision=vision, config={"dry_run": True})
            cart = FarmCartTask({})

            # 1. 无白卡 -> none
            self.assertEqual(cart._classify_plot_card(bot, base_frame), "none")

            # 2. 短白卡 (4级农田空地: 上半部全白，下半部 y=0.375..0.408 为暗色背景) -> empty
            empty_frame = base_frame.copy()
            empty_frame[190:330, 20:170] = 240
            self.assertEqual(cart._classify_plot_card(bot, empty_frame), "empty")

            # 3. 长白卡但水条为灰底 (干涸/待收获) -> pending
            dry_frame = base_frame.copy()
            dry_frame[190:390, 20:170] = 240
            dry_frame[324:336, 66:126] = (175, 180, 182)
            self.assertEqual(cart._classify_plot_card(bot, dry_frame), "pending")

            # 4. 长白卡且水条为天蓝色 -> watered (100% 完工态)
            watered_frame = dry_frame.copy()
            watered_frame[324:336, 66:126] = (242, 188, 105)
            self.assertEqual(cart._classify_plot_card(bot, watered_frame), "watered")

            # 5. 贴上霸王吞吞花标签：默认 avoid_centerpiece=False 返回 bawanghua（驻留满 0.85s 若未成熟变空地则直接放行，不卡无水条死循环）；显式开启保护时返回 protected
            prot_frame = watered_frame.copy()
            paste(prot_frame, p_protect, (40, 210))
            self.assertEqual(cart._classify_plot_card(bot, prot_frame), "bawanghua")
            self.assertFalse(cart._is_plot_goal_satisfied("bawanghua", True, True, True, elapsed=0.20))
            self.assertTrue(cart._is_plot_goal_satisfied("bawanghua", True, True, True, elapsed=0.90))
            self.assertEqual(cart._classify_plot_card(bot, prot_frame, avoid_centerpiece=True), "protected")

            # 6. 视觉自检：深绯红花头上的霸王吞吞花菜篮与深蓝鱼塘水面伪水壶应被排除，普通泥土地块气泡应被精准检出
            inspect_frame = base_frame.copy()
            paste(inspect_frame, p_basket, (500, 220))
            inspect_frame[252:305, 480:555] = (30, 35, 185)
            paste(inspect_frame, p_water, (820, 210))
            inspect_frame[250:315, 790:875] = (210, 120, 40)
            self.assertIsNone(
                cart._find_farm_visual_defect(bot, inspect_frame, do_harvest=True, do_water=True, avoid_centerpiece=True)
            )
            c_normal = paste(inspect_frame, p_basket, (340, 240))
            defect = cart._find_farm_visual_defect(
                bot, inspect_frame, do_harvest=True, do_water=True, avoid_centerpiece=True
            )
            self.assertIsNotNone(defect)
            assert defect is not None
            self.assertEqual((defect.x, defect.y), c_normal)

            # 7. 桥头全景 5×8 透视单应性矩阵自检：悬浮水壶/菜篮气泡应能通过逆透视直接反解出精确 (row, col)
            bridge_frame = np.full((939, 1616, 3), 35, dtype=np.uint8)
            H, _ = cart._bridge_farm_homography(1616, 939)
            pt_6_4 = cv2.perspectiveTransform(np.float32([[[3.5, 5.5]]]), H)[0][0]
            bx = int(round(pt_6_4[0] + 1616 * 0.008)) - p_basket.shape[1] // 2
            by = int(round(pt_6_4[1] - 939 * 0.074)) - p_basket.shape[0] // 2
            paste(bridge_frame, p_basket, (bx, by))
            bridge_defects = cart._detect_bridge_farm_defects(
                bot, bridge_frame, do_harvest=True, do_plant=True, do_water=True, avoid_centerpiece=True
            )
            detected_coords = {(r, c) for r, c, _ in bridge_defects}
            self.assertIn((6, 4), detected_coords)

    def test_restaurant_vip_guest_reception_and_new_booking_invitation(self) -> None:
        """验证星宝餐厅红毯贵宾珊瑚红倒计时条区分，以及接待后自动点击亮黄色【接受预约】邀请新嘉宾闭环。"""
        from core.tasks.restaurant import RestaurantTask

        seated_card = np.full((939, 1616, 3), 235, dtype=np.uint8)
        self.assertFalse(RestaurantTask._has_uninvited_guest_bar(seated_card))

        uninvited_card = seated_card.copy()
        uninvited_card[325:336, 55:145] = (75, 85, 225)  # BGR 珊瑚红倒计时条
        self.assertTrue(RestaurantTask._has_uninvited_guest_bar(uninvited_card))

        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            p_accept = make_pattern(71, size=(106, 40))
            p_accept[:, :] = (90, 210, 238)  # 亮黄色【接受预约】按钮
            cv2.rectangle(p_accept, (3, 3), (102, 36), (40, 120, 160), 2)
            p_wh = make_pattern(72, size=(60, 65))
            imwrite_unicode(platform_dir / "btn_rest_accept_booking.png", p_accept)
            imwrite_unicode(platform_dir / "btn_warehouse.png", p_wh)

            # 构造含两档可接预约单的面板画面，同时贴上主界面仓库图标模拟接单后自动回到 HUD
            booking_frame = np.full((939, 1616, 3), 40, dtype=np.uint8)
            paste(booking_frame, p_wh, (1525, 130))
            c_fast = paste(booking_frame, p_accept, (1450, 290))
            c_high = paste(booking_frame, p_accept, (1450, 612))

            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.80)
            drv_high = MockDriver(booking_frame)
            bot_high = FarmBot(
                driver=drv_high,
                vision=vision,
                config={"dry_run": False, "action_delay_sec": 0.01, "jitter_sec": 0.0, "tap_jitter_px": 0},
            )
            task = RestaurantTask({"booking_preference": "highest"})
            self.assertEqual(task._accept_new_vip_bookings(bot_high, preference="highest"), 1)
            self.assertIn(c_high, drv_high.taps)

            drv_fast = MockDriver(booking_frame)
            bot_fast = FarmBot(
                driver=drv_fast,
                vision=vision,
                config={"dry_run": False, "action_delay_sec": 0.01, "jitter_sec": 0.0, "tap_jitter_px": 0},
            )
            self.assertEqual(task._accept_new_vip_bookings(bot_fast, preference="fastest"), 1)
            self.assertIn(c_fast, drv_fast.taps)

    def test_fishing_pond_card_three_states_and_empty_auto_scatter_bait(self) -> None:
        """验证鱼塘左上角状态卡三态识别（空塘 / 成熟倒计时防重撒 / 可钓）与空塘自动选饵撒饵闭环。"""
        from core.tasks.fishing import FishingTask

        base = np.full((939, 1616, 3), 35, dtype=np.uint8)
        self.assertEqual(FishingTask._classify_pond_card(base), "none")

        # 1. 0/32 空鱼塘：短白卡 + 中部天蓝水面菱形 + 下半部无白底
        empty_pond = base.copy()
        empty_pond[185:325, 25:165] = 240
        empty_pond[245:305, 45:145] = (235, 175, 95)
        self.assertEqual(FishingTask._classify_pond_card(empty_pond), "empty")

        # 2. 已撒饵等待成熟期：长白卡 + 下方亮黄色清理扫帚按钮（必须跳过重复撒饵）
        maturing_pond = base.copy()
        maturing_pond[185:370, 25:165] = 240
        maturing_pond[372:408, 62:140] = (65, 205, 238)
        self.assertEqual(FishingTask._classify_pond_card(maturing_pond), "maturing")

        # 3. 成熟可钓态：长白卡 + 无黄色扫帚按钮
        fishable_pond = base.copy()
        fishable_pond[185:370, 25:165] = 240
        self.assertEqual(FishingTask._classify_pond_card(fishable_pond), "fishable_or_other")

        with tempfile.TemporaryDirectory() as tmp:
            tpl_root = Path(tmp) / "templates"
            platform_dir = tpl_root / "mock"

            p_bait_panel = make_pattern(81, size=(88, 88))
            p_select = make_pattern(82, size=(160, 46))
            p_select[:, :] = (75, 212, 240)
            cv2.rectangle(p_select, (3, 3), (156, 42), (45, 130, 170), 2)
            p_cancel = make_pattern(83, size=(40, 40))

            imwrite_unicode(platform_dir / "action_fish_bait_panel.png", p_bait_panel)
            imwrite_unicode(platform_dir / "plant_confirm.png", p_select)
            imwrite_unicode(platform_dir / "cancel_hold.png", p_cancel)

            vision = VisionEngine(template_dir=tpl_root, platform="mock", threshold=0.80)
            fish_task = FishingTask({"auto_scatter_bait": True})

            # 处于 maturing 成熟等待期时，严禁重复触发撒饵
            mat_drv = MockDriver(maturing_pond)
            mat_bot = FarmBot(driver=mat_drv, vision=vision, config={"dry_run": False})
            self.assertEqual(fish_task._auto_scatter_bait(mat_bot, edge_th=0.35), 0)
            self.assertEqual(mat_drv.taps, [])

            # 处于 empty 空鱼塘时，自动完成打开面板 -> 选择鱼饵 -> 投撒鱼饵
            scatter_frame = empty_pond.copy()
            c_panel = paste(scatter_frame, p_bait_panel, (1410, 772))
            c_sel = paste(scatter_frame, p_select, (1220, 735))
            paste(scatter_frame, p_cancel, (1500, 706))

            sc_drv = MockDriver(scatter_frame)
            sc_bot = FarmBot(
                driver=sc_drv,
                vision=vision,
                config={"dry_run": False, "action_delay_sec": 0.01, "jitter_sec": 0.0, "tap_jitter_px": 0},
            )
            self.assertEqual(fish_task._auto_scatter_bait(sc_bot, edge_th=0.35), 1)
            self.assertIn(c_panel, sc_drv.taps)
            self.assertIn(c_sel, sc_drv.taps)


if __name__ == "__main__":
    unittest.main()
